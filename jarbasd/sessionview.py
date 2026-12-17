"""Tela da sessão: o terminal agora, as últimas ações do transcript e a branch."""
import os
import subprocess
import time

from . import ajustes, i18n, sessions, terminal

SCREEN_LINES = 60
ACTIONS_KEPT = 40
_targets = {}  # pid -> alvo do terminal (achar custa uma chamada por bloco do Rex)

KIND = {"Bash": "comando", "Edit": "edição", "Write": "edição", "NotebookEdit": "edição", "MultiEdit": "edição",
        "Read": "leitura", "Grep": "leitura", "Glob": "leitura", "LS": "leitura",
        "Agent": "agente", "Task": "agente", "Workflow": "agente", "WebFetch": "web", "WebSearch": "web",
        "Skill": "skill", "AskUserQuestion": "pergunta", "TodoWrite": "plano", "Artifact": "artifact"}


def _kind(name):
    if name in KIND:
        return KIND[name]
    if "chrome" in name or "browser" in name.lower():
        return "navegador"
    return "ferramenta"


def _short(text, n=140):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _describe(name, i):
    if name == "Bash":
        return i.get("description") or i.get("command")
    if name in {"Edit", "Write", "NotebookEdit", "MultiEdit", "Read"}:
        return os.path.basename(str(i.get("file_path") or i.get("notebook_path") or ""))
    if name in {"Grep", "Glob"}:
        return i.get("pattern")
    if name in {"Agent", "Task"}:
        return i.get("description") or i.get("prompt")
    if name == "Skill":
        return i.get("skill")
    if name in {"WebFetch"}:
        return i.get("url")
    if name == "WebSearch":
        return i.get("query")
    if name == "Yield":
        return i18n.t("waiting for the agents")
    if name == "SendMessage":
        return i18n.t("message to {to}", to=i.get("to") or i18n.t("an agent"))
    if name == "AskUserQuestion":
        return ((i.get("questions") or [{}])[0]).get("question")
    if "chrome" in name or "browser" in name.lower():
        action = i.get("action") or name.split("__")[-1]
        return f"{action} {i.get('url') or i.get('text') or ''}".strip() if action != "javascript_exec" else i18n.t("runs a script on the page")
    return i.get("description") or name.split("__")[-1]


def actions(path, limit=ACTIONS_KEPT):
    """As últimas ações, mais nova primeiro: pedidos seus, comandos, edições, navegador, agentes."""
    out = []
    if not path:
        return out
    for e in sessions._tail_entries(path):
        if e.get("isSidechain"):
            continue
        if sessions._is_real_prompt(e) and sessions.from_agent(sessions._prompt_text(e)):
            for m in sessions.agent_messages(sessions._prompt_text(e)):
                out.append({"at": e.get("timestamp"), "kind": "agente", "from": m["from"], "color": m["color"],
                            "idle": m["idle"], "text": _short(m["text"], 200)})
            continue
        if sessions._is_real_prompt(e):
            out.append({"at": e.get("timestamp"), "kind": "você", "text": _short(sessions._prompt_text(e), 200)})
            continue
        if e.get("type") != "assistant":
            continue
        for b in e.get("message", {}).get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                name = b.get("name", "")
                out.append({"at": e.get("timestamp"), "kind": _kind(name), "text": _short(_describe(name, b.get("input") or {}))})
    return list(reversed(out[-limit:]))


def _target(pid):
    t = _targets.get(pid)
    try:
        if t and terminal.foreground_pid(t) == pid:
            return t
    except Exception:
        pass
    t = terminal.find(pid)
    if t:
        _targets[pid] = t
    return t


KEYS_TEXT_MAX = 500
_typing = {}  # sessionId -> última vez que você digitou (ou a tela rápida pediu) pelo app


def typing(session_id, now=None):
    """Você está digitando nessa sessão pelo app: o Age, o "continua" e o login automáticos esperam."""
    t = _typing.get(session_id)
    return bool(t) and (now or time.time()) - t < ajustes.get("esperaTecla")  # depois da sua última tecla, ainda espera isso


def mark_typing(session_id):
    _typing[session_id] = time.time()


def keys(agent, text=None, key=None):
    """Modo teclado: manda o texto ou uma tecla para o terminal da sessão. Não grava o que foi digitado."""
    if key is not None and key not in terminal.KEYS:
        raise ValueError(i18n.t("Unknown key."))
    if text is not None and (not isinstance(text, str) or len(text) > KEYS_TEXT_MAX):
        raise ValueError(i18n.t("Text too large."))
    t = _target(agent.get("pid")) if agent.get("pid") else None
    if not t:
        raise LookupError(i18n.t("I could not find this session's terminal."))
    mark_typing(agent["sessionId"])
    if text:
        terminal.type_text(t, text)
    if key:
        terminal.press(t, key)


def screen(pid):
    """As últimas linhas da tela, sem as cores; o cinza (texto de exemplo, rodapé) vem marcado."""
    if not pid:
        return None
    t = _target(pid)
    if not t:
        return None
    vt = terminal.screen(t)
    lines = [{"t": terminal.plain(l), "dim": "\x1b[2m" in l} for l in vt.split("\n")]
    while lines and not lines[-1]["t"].strip():
        lines.pop()
    return lines[-SCREEN_LINES:]


def branch(cwd):
    try:
        out = subprocess.run(["git", "-C", cwd or ".", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def focus(pid):
    """Traz o terminal da sessão para a frente (só no Rex). Devolve a mensagem para a tela."""
    t = _target(pid) if pid else None
    if not t:
        return i18n.t("I could not find this session's terminal.")
    if t[0] != "rex":
        return i18n.t("This session runs in tmux: tmux attach -t {name}", name=t[1])
    try:
        out = subprocess.run(["rex", "block", "focus", t[1]], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return i18n.t("I could not bring the terminal to the front.")
    return i18n.t("Done: the session's terminal is in front.") if out.returncode == 0 else i18n.t("I could not bring the terminal to the front.")


def view(agent):
    path = sessions.transcript_path(agent["sessionId"])
    return {"sessionId": agent["sessionId"], "branch": branch(agent.get("cwd")), "screen": screen(agent.get("pid")),
            "actions": actions(path)}
