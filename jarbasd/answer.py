"""Responder uma sessão pelo app, conferindo tudo de novo na hora de digitar."""
import json
import re
import sys
import threading
import time
from datetime import datetime, timezone

from . import i18n, scope, sessions, sessionview, terminal
from .classify import HOME

LOG = HOME / "answers.jsonl"
CONTROL = re.compile(r"[\x00-\x1f\x7f  ]")
MODE_PREFIX = ("!", "/", "#")  # bash, comando e memória no Claude Code
_lock = threading.Lock()


class Refused(Exception):
    """A resposta não foi enviada; a mensagem vai para a tela. code: o motivo, para quem decide se tenta de novo."""

    def __init__(self, msg, code=""):
        super().__init__(msg)
        self.code = code


AGAIN = {"digitando", "caixa", "terminal", "vazia"}  # passageiros: tentar de novo depois não digita em dobro


def clean(text, slash=False):
    """slash: o card de contexto cheio pode mandar /compact (e só ele)."""
    text = " ".join(CONTROL.sub(" ", text or "").split())
    if not text:
        raise Refused(i18n.t("Empty answer."))
    if text.startswith(MODE_PREFIX) and not (slash and (text == "/compact" or text.startswith("/compact "))):
        raise Refused(i18n.t("The answer cannot start with !, / or #. Answer in the terminal."))
    if len(text) > 2000:
        raise Refused(i18n.t("Answer too long to send from the app."))
    return text


def _already_sent(session_id, since, slash=False):
    """O /compact do card não responde a parada (o marco do turno nem muda): só impede outro /compact."""
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return False
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("sessionId") == session_id and d.get("since") == since and d.get("ok") and str(d.get("typed") or "").startswith("/") == slash:
            return True
    return False


def _log(entry):
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **entry}, ensure_ascii=False) + "\n")


def _ask_on_screen(vt, question, index, label):
    """O diálogo certo está aberto: a pergunta e a opção N com esse rótulo."""
    lines = [terminal.plain(l).strip() for l in vt.split("\n")]
    text = " ".join(lines)
    if " ".join(question.split())[:60] not in text:
        return False
    return any(re.match(rf"^(❯\s*)?{index}\.\s+{re.escape(label)}", l) for l in lines)


def _questions(item):
    """As perguntas do diálogo; a de escolha única sozinha não traz a lista, então vem da própria pendência."""
    return item.get("questions") or [{"question": item.get("question", ""), "header": "", "multi": False, "options": item.get("options", [])}]


def _dialog_answers(item, answers):
    """[(pergunta, opções escolhidas na ordem do diálogo, texto escrito)] conferidas contra o diálogo que você viu."""
    qs = _questions(item)
    if not isinstance(answers, list) or len(answers) != len(qs):
        raise Refused(i18n.t("Answer every question in the dialog."))
    out = []
    for q, a in zip(qs, answers):
        a = a if isinstance(a, dict) else {}
        by = {o["label"]: o for o in q["options"]}
        labels = a.get("labels") or []
        if not isinstance(labels, list) or any(lb not in by for lb in labels):
            raise Refused(i18n.t("That option no longer exists."))
        picked = sorted({by[lb]["index"]: by[lb] for lb in labels}.values(), key=lambda o: o["index"])
        text = clean(a["text"]) if (a.get("text") or "").strip() else ""
        if text and len(q["options"]) >= 9:
            raise Refused(i18n.t("This question has too many options for a written answer. Answer in the terminal."))
        if not (picked or text) or (not q["multi"] and len(picked) + bool(text) != 1):
            raise Refused(i18n.t("Answer every question in the dialog."))
        out.append((q, picked, text))
    return out


def _lines(vt):
    return [terminal.plain(l).strip() for l in (vt or "").split("\n")]


def _shows(vt, question):
    return " ".join(question.split())[:60] in " ".join(_lines(vt))


def _row(vt, index, label, box=None):
    """A linha "N. [✔] rótulo" do diálogo (box None: sem caixa, escolha única)."""
    mark = "" if box is None else (r"\[✔\]\s+" if box else r"\[ \]\s+")
    pat = re.compile(rf"^(❯\s*)?{index}\.\s+{mark}{re.escape(label[:40])}")
    return any(pat.match(l) for l in _lines(vt))


def _type_dialog(target, dialog):
    """Responde o diálogo como no terminal, conferindo a tela a cada passo. Só envia se a revisão bater com o pedido.
    Várias perguntas: uma aba por pergunta e uma aba de revisão ("1. Submit answers"). Uma pergunta de várias
    respostas: os números marcam e um "Submit" fecha a lista. Escolha única: o número escolhe e segue."""
    screen = lambda: terminal.screen(target)
    stop = Refused(i18n.t("The dialog on screen is not the one you saw. Answer in the terminal."))
    tabs = len(dialog) > 1
    for q, picked, text in dialog:
        if not _wait(lambda: _shows(screen(), q["question"]), 4):
            raise stop
        other = len(q["options"]) + 1
        for o in picked:
            terminal.type_text(target, str(o["index"]))
            if q["multi"] and not _wait(lambda: _row(screen(), o["index"], o["raw"], True), 3):
                raise stop
        if text:
            terminal.type_text(target, str(other))
            time.sleep(0.3)
            terminal.type_text(target, text)
            if not _wait(lambda: _row(screen(), other, text, True if q["multi"] else None), 3):
                raise stop
            terminal.press(target, "enter")
        if q["multi"]:
            if tabs:
                terminal.press(target, "right")
            else:  # o "Submit" fica embaixo da lista: desce até ele, confere e confirma
                for _ in range(other + 2):
                    if any(re.match(r"^❯\s*Submit$", l) for l in _lines(screen())):
                        break
                    terminal.press(target, "down")
                    time.sleep(0.15)
                else:
                    raise stop
                terminal.press(target, "enter")
    if tabs:
        if not _wait(lambda: any(l.startswith("1. Submit answers") or l.startswith("❯ 1. Submit answers") for l in _lines(screen())), 4):
            raise stop
        review = _junto(" ".join(_lines(screen())))
        for q, picked, text in dialog:
            said = ", ".join([o["raw"] for o in picked] + ([text] if text else []))
            if _junto(said) not in review:
                raise stop
        terminal.type_text(target, "1")
    return "; ".join(", ".join([o["label"] for o in p] + ([t] if t else [])) for _, p, t in dialog)


def _tenta(fn):
    """O terminal ou o transcript não respondeu (tempo esgotado, painel fechado): None em vez de derrubar o envio no meio."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        print(f"jarbasd: falha durante o envio: {exc}", file=sys.stderr, flush=True)
        return None


def _junto(text):
    """Sem espaço nenhum: a caixa parte ao meio a palavra que não cabe na linha (um endereço, um caminho), e nada mais bateria."""
    return "".join((text or "").split())


def chegou(sid, desde, texto):
    """A sessão recebeu este texto depois de `desde`? Quem diz é o transcript, tenha o Enter sido do Jarbas ou seu."""
    palavras = (texto or "").split()
    inteiras = re.compile(r"(?<!\w)" + r"\s*".join(map(re.escape, palavras)) + r"(?!\w)")  # "botão 2" não é "botão 20"
    return any(_junto(texto) == _junto(d) or (len(palavras) > 1 and inteiras.search(d or "")) for _, d in sessions.prompts_since(sid, desde))  # uma palavra só ("Sim") vale sozinha: solta, ela aparece em qualquer resposta


def _wait(cond, seconds=10.0, step=0.4):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def send(item, agent, label=None, text=None, auto=False, slash=False, answers=None, missao=False):
    """item: a pendência como o app mostrou; agent: a linha atual do `claude agents`. auto: quem digita é o Jarbas.
    missao: a sessão é de uma missão do modo Autônomo e quem digita é o gerente dela; o nível da sessão não se aplica.
    item["vale"]: função conferida já com a vez de digitar na mão; False = você desligou, cancelou ou trocou enquanto esperava.
    answers: o diálogo de opções inteiro, [{labels, text}] por pergunta (várias perguntas, várias respostas ou escrita)."""
    sid, since, name = item["sessionId"], item.get("since"), item.get("name")
    entry = {"sessionId": sid, "name": name, "since": since, "label": label, "text": text, "ok": False, "auto": auto}
    if answers is not None:
        entry["answers"] = answers
    with _lock:
        try:
            if scope.load().get("paused"):
                raise Refused(i18n.t("Jarbas is off. Turn it on in “Acts on”, at the top."))
            if not missao and not scope.acts(agent):  # confere de novo na hora: o escopo pode ter mudado
                raise Refused(i18n.t("Jarbas does not act on this session. Turn on its switch in Sessions."))
            if item.get("vale") and not item["vale"]():
                raise Refused(i18n.t("Something changed before the next try, so I did not send it."), "mudou")
            if auto and sessionview.typing(sid):
                raise Refused(i18n.t("You are typing in this session from the app; Jarbas is waiting."), "digitando")
            if not item.get("answerable"):
                raise Refused(i18n.t("This question has to be answered in the terminal."))
            if _already_sent(sid, since, slash=slash and str(text or "").startswith("/")):
                raise Refused(i18n.t("This question was already answered from the app."))
            if agent is None or agent.get("status") not in {"idle", "waiting"}:
                raise Refused(i18n.t("The session is working again. Refresh the screen."))
            path = sessions.transcript_path(sid)
            turn = sessions.read_turn(path) if path else None
            if not turn or sessions.turn_since(turn) != since:
                raise Refused(i18n.t("The session changed since you opened the question. Refresh the screen."))

            dialog = None
            # resposta escrita num diálogo de opções: só sua, pelo app (o Jarbas sozinho só marca opções)
            if item["source"] == "ask" and (answers is not None or item.get("questions") or (text and label is None and not auto)):
                dialog = _dialog_answers(item, answers if answers is not None else [{"labels": [label] if label else [], "text": text}])
            option = None
            if label is not None and dialog is None:
                option = next((o for o in item.get("options", []) if o["label"] == label), None)
                if option is None:
                    raise Refused(i18n.t("That option no longer exists."))
            if dialog:
                typed = None
            elif item["source"] == "ask":
                if option is None:
                    raise Refused(i18n.t("For this dialog, pick one of the options or answer in the terminal."))
                typed = None
            else:
                typed = clean(option["label"] if option else text, slash=slash and option is None)
                entry["typed"] = typed

            target = terminal.find(agent["pid"])
            if not target or terminal.foreground_pid(target) != agent["pid"]:
                raise Refused(i18n.t("I could not find this session's terminal."), "terminal")
            vt = terminal.screen(target)

            if dialog:
                entry["typed"] = _type_dialog(target, dialog)
                ok = _wait(lambda: not (sessions.read_turn(path) or {}).get("ask"))
            elif item["source"] == "ask":
                q = (turn["ask"].get("questions") or [{}])[0]
                if not _ask_on_screen(vt, q.get("question", ""), option["index"], option["raw"]):
                    raise Refused(i18n.t("The dialog on screen is not the one you saw. Answer in the terminal."))
                terminal.type_text(target, str(option["index"]))
                ok = _wait(lambda: not (sessions.read_turn(path) or {}).get("ask"))
            else:
                if terminal.input_box(vt) != "":
                    raise Refused(i18n.t("There is text in the terminal box. Answer there so they do not mix."), "caixa")
                aceito = _tenta(lambda: (terminal.type_text(target, typed), True))  # daqui em diante nada escapa como exceção: quem chamou tentaria de novo e iria duas vezes

                def same():
                    caixa, certo = _junto(terminal.input_box(terminal.screen(target))), _junto(typed)
                    return caixa == certo or len(caixa) > 1 and caixa[0] == "…" and certo.endswith(caixa[1:])  # maior que a caixa: só o fim aparece. O Enter manda tudo, e a sessão confirma o texto inteiro
                vazia = lambda: _tenta(lambda: terminal.input_box(terminal.screen(target))) == ""
                if not _wait(lambda: _tenta(same), 3) and not (vazia() and _wait(lambda: _tenta(same))):  # terminal lento: espera mais antes de dizer que não pegou
                    if not aceito and vazia():  # não digitou e nenhum Enter foi dado: tentar de novo não dobra. Aceito, o texto ainda pode aparecer
                        raise Refused(i18n.t("The terminal did not take the text. Nothing was sent."), "vazia")
                    raise Refused(i18n.t("I typed it, but the terminal box did not show the right text. It stayed there without Enter: check the terminal."), "digitado")
                _tenta(lambda: terminal.press(target, "enter"))  # pode falhar com o Enter já dado: quem diz se entrou é a sessão
                if typed.startswith("/"):  # comando não vira pedido no transcript: basta a caixa esvaziar
                    ok = _wait(lambda: _tenta(lambda: not same()))
                else:
                    def entrou():
                        t = sessions.read_turn(path) or {}
                        return t.get("prompt") == typed and str(t.get("startedAt") or "") > str(since)  # o mesmo texto do pedido anterior não prova nada
                    ok = _wait(lambda: _tenta(entrou))
            if not ok:
                foi = item["source"] != "ask" and not typed.startswith("/") and vazia()  # o Enter pegou: só demora a registrar. Texto diferente na caixa (um @arquivo completado) ou tela sem resposta não é envio
                raise Refused(i18n.t("I typed it, but the session has not recorded the answer yet. Check the terminal."), "enviado" if foi else "digitado")
            entry["ok"] = True
            return {"ok": True}
        except Refused as exc:
            entry["error"] = str(exc)
            raise
        finally:
            _tenta(lambda: _log(entry))  # o disco falhou só no diário: o texto já entrou, e um erro aqui faria mandar de novo
