"""Responder uma sessão pelo app, conferindo tudo de novo na hora de digitar."""
import json
import re
import threading
import time
from datetime import datetime, timezone

from . import scope, sessions, sessionview, terminal
from .classify import HOME

LOG = HOME / "answers.jsonl"
CONTROL = re.compile(r"[\x00-\x1f\x7f  ]")
MODE_PREFIX = ("!", "/", "#")  # bash, comando e memória no Claude Code
_lock = threading.Lock()


class Refused(Exception):
    """A resposta não foi enviada; a mensagem vai para a tela."""


def clean(text, slash=False):
    """slash: o card de contexto cheio pode mandar /compact (e só ele)."""
    text = " ".join(CONTROL.sub(" ", text or "").split())
    if not text:
        raise Refused("Resposta vazia.")
    if text.startswith(MODE_PREFIX) and not (slash and (text == "/compact" or text.startswith("/compact "))):
        raise Refused("A resposta não pode começar com !, / ou #. Responda no terminal.")
    if len(text) > 2000:
        raise Refused("Resposta longa demais para mandar pelo app.")
    return text


def _already_sent(session_id, since):
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return False
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("sessionId") == session_id and d.get("since") == since and d.get("ok"):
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


def _wait(cond, seconds=10.0, step=0.4):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def send(item, agent, label=None, text=None, auto=False, slash=False):
    """item: a pendência como o app mostrou; agent: a linha atual do `claude agents`. auto: quem digita é o Jarbas."""
    sid, since, name = item["sessionId"], item.get("since"), item.get("name")
    entry = {"sessionId": sid, "name": name, "since": since, "label": label, "text": text, "ok": False, "auto": auto}
    with _lock:
        try:
            if scope.load().get("paused"):
                raise Refused("O Jarbas está desligado. Ligue em “Atua em”, no topo.")
            if not scope.acts(agent):  # confere de novo na hora: o escopo pode ter mudado
                raise Refused("O Jarbas não atua nesta sessão. Ligue a chave dela em Sessões.")
            if auto and sessionview.typing(sid):
                raise Refused("Você está digitando nesta sessão pelo app; o Jarbas espera.")
            if not item.get("answerable"):
                raise Refused("Esta pergunta precisa ser respondida no terminal.")
            if _already_sent(sid, since):
                raise Refused("Essa pergunta já foi respondida pelo app.")
            if agent is None or agent.get("status") not in {"idle", "waiting"}:
                raise Refused("A sessão voltou a trabalhar. Atualize a tela.")
            path = sessions.transcript_path(sid)
            turn = sessions.read_turn(path) if path else None
            if not turn or sessions.turn_since(turn) != since:
                raise Refused("A sessão mudou desde que você abriu a pergunta. Atualize a tela.")

            option = None
            if label is not None:
                option = next((o for o in item.get("options", []) if o["label"] == label), None)
                if option is None:
                    raise Refused("Essa opção não existe mais.")
            if item["source"] == "ask":
                if option is None:
                    raise Refused("Para este diálogo, escolha uma das opções ou responda no terminal.")
                typed = None
            else:
                typed = clean(option["label"] if option else text, slash=slash and option is None)
                entry["typed"] = typed

            target = terminal.find(agent["pid"])
            if not target or terminal.foreground_pid(target) != agent["pid"]:
                raise Refused("Não achei o terminal desta sessão.")
            vt = terminal.screen(target)

            if item["source"] == "ask":
                q = (turn["ask"].get("questions") or [{}])[0]
                if not _ask_on_screen(vt, q.get("question", ""), option["index"], option["raw"]):
                    raise Refused("O diálogo na tela não é o que você viu. Responda no terminal.")
                terminal.type_text(target, str(option["index"]))
                ok = _wait(lambda: not (sessions.read_turn(path) or {}).get("ask"))
            else:
                if terminal.input_box(vt) != "":
                    raise Refused("Tem texto na caixa do terminal. Responda por lá para não misturar.")
                terminal.type_text(target, typed)
                same = lambda: " ".join((terminal.input_box(terminal.screen(target)) or "").split()) == typed
                if not _wait(same, 3):
                    raise Refused("Digitei, mas a caixa do terminal não mostrou o texto certo. Ele ficou lá sem Enter: confira no terminal.")
                terminal.press(target, "enter")
                if typed.startswith("/"):  # comando não vira pedido no transcript: basta a caixa esvaziar
                    ok = _wait(lambda: " ".join((terminal.input_box(terminal.screen(target)) or "").split()) != typed)
                else:
                    ok = _wait(lambda: (sessions.read_turn(path) or {}).get("prompt") == typed)
            if not ok:
                raise Refused("Digitei, mas a sessão ainda não registrou a resposta. Confira no terminal.")
            entry["ok"] = True
            return {"ok": True}
        except Refused as exc:
            entry["error"] = str(exc)
            raise
        finally:
            _log(entry)
