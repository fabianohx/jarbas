"""Responder uma sessão pelo app, conferindo tudo de novo na hora de digitar."""
import json
import re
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


AGAIN = {"digitando", "caixa", "terminal"}  # passageiros: tentar de novo depois não digita em dobro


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
                raise Refused(i18n.t("Jarbas is off. Turn it on in “Acts on”, at the top."))
            if not scope.acts(agent):  # confere de novo na hora: o escopo pode ter mudado
                raise Refused(i18n.t("Jarbas does not act on this session. Turn on its switch in Sessions."))
            if auto and sessionview.typing(sid):
                raise Refused(i18n.t("You are typing in this session from the app; Jarbas is waiting."), "digitando")
            if not item.get("answerable"):
                raise Refused(i18n.t("This question has to be answered in the terminal."))
            if _already_sent(sid, since):
                raise Refused(i18n.t("This question was already answered from the app."))
            if agent is None or agent.get("status") not in {"idle", "waiting"}:
                raise Refused(i18n.t("The session is working again. Refresh the screen."))
            path = sessions.transcript_path(sid)
            turn = sessions.read_turn(path) if path else None
            if not turn or sessions.turn_since(turn) != since:
                raise Refused(i18n.t("The session changed since you opened the question. Refresh the screen."))

            option = None
            if label is not None:
                option = next((o for o in item.get("options", []) if o["label"] == label), None)
                if option is None:
                    raise Refused(i18n.t("That option no longer exists."))
            if item["source"] == "ask":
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

            if item["source"] == "ask":
                q = (turn["ask"].get("questions") or [{}])[0]
                if not _ask_on_screen(vt, q.get("question", ""), option["index"], option["raw"]):
                    raise Refused(i18n.t("The dialog on screen is not the one you saw. Answer in the terminal."))
                terminal.type_text(target, str(option["index"]))
                ok = _wait(lambda: not (sessions.read_turn(path) or {}).get("ask"))
            else:
                if terminal.input_box(vt) != "":
                    raise Refused(i18n.t("There is text in the terminal box. Answer there so they do not mix."), "caixa")
                terminal.type_text(target, typed)
                same = lambda: " ".join((terminal.input_box(terminal.screen(target)) or "").split()) == typed
                if not _wait(same, 3):
                    raise Refused(i18n.t("I typed it, but the terminal box did not show the right text. It stayed there without Enter: check the terminal."))
                terminal.press(target, "enter")
                if typed.startswith("/"):  # comando não vira pedido no transcript: basta a caixa esvaziar
                    ok = _wait(lambda: " ".join((terminal.input_box(terminal.screen(target)) or "").split()) != typed)
                else:
                    ok = _wait(lambda: (sessions.read_turn(path) or {}).get("prompt") == typed)
            if not ok:
                raise Refused(i18n.t("I typed it, but the session has not recorded the answer yet. Check the terminal."))
            entry["ok"] = True
            return {"ok": True}
        except Refused as exc:
            entry["error"] = str(exc)
            raise
        finally:
            _log(entry)
