"""Coleta: sessões vivas do Claude Code e o fim de cada transcript."""
import json
import os
import re
import subprocess
from pathlib import Path

from . import i18n

PROJECTS_DIR = Path(os.environ.get("JARBAS_PROJECTS", Path.home() / ".claude" / "projects"))
STATUS_DIR = Path.home() / ".claude" / "sessions"
TAIL_BYTES = 1_500_000  # o fim do transcript basta: só interessa o último turno
TAIL_MAX = 24_000_000  # sem mensagem nenhuma na janela (compactação e registros internos enchem o fim): amplia até aqui
PROMPTS_MAX = 96_000_000  # um turno só, com muitos prints, já passou de 70 MB; esta leitura é uma por parada da missão
SELF_NAMES = {n for n in os.environ.get("JARBAS_SELF", "jarbas").split(",") if n}
HIDDEN_PIDS = set()  # os `claude -p` dos bots: aparecem em `claude agents` como sessão, mas são do Jarbas


def list_sessions():
    """Sessões interativas e em background ainda ativas, sem a própria sessão do Jarbas."""
    try:
        out = subprocess.run(["claude", "agents", "--json", "--all"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return []
    agents = json.loads(out.stdout or "[]")
    alive = []
    for a in agents:
        if a.get("name") in SELF_NAMES or a.get("pid") in HIDDEN_PIDS:
            continue
        if a.get("kind") == "background" and a.get("state") in {"failed", "completed", "stopped"}:
            continue
        if a.get("status") == "busy" and _only_shells(a):
            a = {**a, "status": "idle", "shells": True}
        alive.append(a)
    return alive


def _only_shells(agent):
    """O turno acabou e só sobraram comandos em segundo plano? O `claude agents` diz "busy" nos dois casos; o arquivo da
    sessão separa ("shell"). Com ela em "busy", um pedido de login ou uma pergunta ficava sem ninguém ler."""
    try:
        s = json.loads((STATUS_DIR / f"{agent.get('pid')}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return s.get("status") == "shell" and s.get("sessionId") == agent.get("sessionId")


def do_pid(pid):
    """A sessão desse processo do Claude Code, ou None."""
    try:
        return json.loads((STATUS_DIR / f"{int(pid)}.json").read_text(encoding="utf-8")).get("sessionId")
    except (OSError, ValueError):
        return None


def transcript_path(session_id):
    matches = list(PROJECTS_DIR.glob(f"*/{session_id}.jsonl"))
    return max(matches, key=lambda p: p.stat().st_mtime) if matches else None


def _tail_entries(path, tail=None):
    tail = tail or TAIL_BYTES
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - tail))
        data = f.read()
    lines = data.split(b"\n")
    if size > tail:
        lines = lines[1:]  # primeira linha cortada no meio
    for raw in lines:
        try:
            yield json.loads(raw)
        except ValueError:
            continue


# avisos e comandos do Claude Code vêm entre etiquetas com hífen (<task-notification>, <command-name>); "<button> sumiu" é você, e a colagem também
NAO_DIGITADO = re.compile(r"\s*<(?!pasted_content\b)[a-z]+[-_]")


def _is_real_prompt(entry):
    """Mensagem digitada pelo usuário (não meta, não resultado de ferramenta, não comando)."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary"):
        return False  # o resumo da compactação não é pedido seu: o turno de antes continua valendo
    content = entry.get("message", {}).get("content")
    if isinstance(content, str):
        return bool(content.strip()) and not NAO_DIGITADO.match(content)
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return False
        texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return any(t.strip() and not NAO_DIGITADO.match(t) for t in texts)
    return False


AGENT_MSG = ("Another Claude session sent a message", "<teammate-message")


def from_agent(text):
    """Mensagem de outra sessão ou de um agente da equipe, entregue como se fosse um prompt."""
    return (text or "").lstrip().startswith(AGENT_MSG)


TEAMMATE = re.compile(r"<teammate-message\s*([^>]*)>(.*?)</teammate-message>", re.S)
ATTR = re.compile(r'(\w+)="([^"]*)"')
TAG = re.compile(r"<[^>]+>")


def agent_messages(text):
    """As mensagens de agentes dentro de um prompt: [{"from", "color", "text", "idle"}], como o Claude Code mostra."""
    out = []
    for attrs, body in TEAMMATE.findall(text or ""):
        a = dict(ATTR.findall(attrs))
        body = " ".join(TAG.sub(" ", body).split())
        idle = None
        if body.startswith("{"):
            try:
                j = json.loads(body)
            except ValueError:
                j = {}
            if j.get("type") == "idle_notification":
                idle = "falhou" if j.get("idleReason") == "failed" else "ficou livre"
            body = j.get("summary") or j.get("text") or j.get("message") or body if not idle else ""
        out.append({"from": a.get("teammate_id") or "agente", "color": a.get("color") or "",
                    "text": idle or a.get("summary") or body, "idle": bool(idle)})
    return out


COLADO = re.compile(r"<pasted_content[^>]*>\s*(.*?)\s*</pasted_content[^>]*>", re.S)


def _prompt_text(entry):
    """O que foi digitado. A colagem fica marcada, do começo ao fim: quem lê precisa saber que aquilo você colou, não escreveu."""
    content = entry.get("message", {}).get("content")
    if not isinstance(content, str):
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return COLADO.sub(lambda c: f"{i18n.t('(pasted)')} «{c[1]}»", content).strip()


ARTIFACT_URL = re.compile(r"Published (\S+) at (https://claude\.ai/(?:code/)?artifact/[\w-]+)")
JARBAS_ARTIFACT = ("mcp__jarbas-artifacts__artifact_publish", "mcp__plugin_jarbas_artifacts__artifact_publish")  # MCP manual e o do plugin
JARBAS_LINK = re.compile(r"Link: \S*?(/a/[\w-]+)")


def _tool_text(block):
    c = block.get("content")
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def read_turn(path):
    """O turno atual (amplia a janela do fim enquanto não acha pedido, texto nem pergunta). Ver _read_turn."""
    tail = TAIL_BYTES
    while True:
        turn = _read_turn(path, tail)
        if turn["prompt"] or turn["text"] or turn["ask"] or tail >= TAIL_MAX or tail >= os.path.getsize(path):
            return turn
        tail *= 4


def _read_turn(path, tail):
    """O turno atual: o último prompt real, os textos do Claude depois dele e a AskUserQuestion sem resposta.

    "artifact" é o último protótipo publicado no turno: {"path": o HTML local, "url": o link do claude.ai ou /a/<id> do Jarbas}.
    "startedAt" é a hora do seu pedido; "tool", a última ferramenta chamada no turno ({name, input, at}).
    """
    prompt, work, last_text, last_at, asks, answered = "", [], "", None, {}, set()
    publishing, artifact, started, tool = {}, None, None, None
    api_error = None  # a última resposta do Claude foi um erro de API
    for e in _tail_entries(path, tail):
        if _is_real_prompt(e):
            prompt, work, last_text, last_at, asks = _prompt_text(e), [], "", e.get("timestamp"), {}
            api_error, artifact, started, tool = None, None, e.get("timestamp"), None
            continue
        if e.get("isSidechain"):
            continue
        content = e.get("message", {}).get("content")
        if not isinstance(content, list):
            continue
        if e.get("type") == "assistant":
            api_error = {"error": e.get("error") or ""} if e.get("isApiErrorMessage") else None
            texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            if any(t.strip() for t in texts):
                last_text, last_at = "\n".join(t for t in texts if t.strip()), e.get("timestamp")
                work.append(last_text)
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tool = {"name": b.get("name", ""), "input": b.get("input") or {}, "at": e.get("timestamp")}
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                    asks[b.get("id")] = {"questions": b.get("input", {}).get("questions", []), "at": e.get("timestamp")}
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Artifact", *JARBAS_ARTIFACT):
                    inp = b.get("input") or {}
                    publishing[b.get("id")] = (b.get("name"), inp.get("path") or inp.get("file_path"))  # file_path: o MCP do Jarbas também aceita
        elif e.get("type") == "user":
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    answered.add(b.get("tool_use_id"))
                    name, src = publishing.get(b.get("tool_use_id"), (None, None))
                    if name == "Artifact" and (m := ARTIFACT_URL.search(_tool_text(b))):
                        artifact = {"path": m.group(1), "url": m.group(2)}
                    elif name and (m := JARBAS_LINK.search(_tool_text(b))):
                        artifact = {"path": src, "url": m.group(1)}  # relativo: abre no Mac e pelo Tailscale
    open_asks = [v for k, v in asks.items() if k not in answered]
    return {"text": last_text, "at": last_at, "ask": open_asks[-1] if open_asks else None,
            "prompt": prompt, "work": work[:-1] if work and work[-1] == last_text else work, "apiError": api_error,
            "artifact": artifact, "startedAt": started, "tool": tool}


def digitado(e):
    """O que você digitou nesta entrada da conversa, ou "" (aviso, agente, resultado de ferramenta)."""
    a = e.get("attachment") or {}
    if _is_real_prompt(e):
        text = _prompt_text(e)
    elif a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind") == "human" and not e.get("isSidechain"):
        text = _prompt_text({"message": {"content": a.get("prompt") or ""}})
    else:
        return ""
    return "" if not text or NAO_DIGITADO.match(text) or text.startswith("[Request interrupted") or from_agent(text) else text


def prompts_since(session_id, since):
    """Tudo o que foi digitado na sessão depois de `since`, em ordem: [(quando, texto)]. Inclui o que ela recebeu no meio de um turno,
    que o Claude Code grava como anexo e não como mensagem."""
    path = transcript_path(session_id)
    if not path:
        return []
    tail = TAIL_BYTES
    while True:
        entries = [e for e in _tail_entries(path, tail) if e.get("timestamp")]
        if (entries and entries[0]["timestamp"] <= since) or tail >= PROMPTS_MAX or tail >= os.path.getsize(path):
            break
        tail *= 4
    return [(e["timestamp"], text) for e in entries if e["timestamp"] > since and (text := digitado(e))]


def turn_since(turn):
    """O marco da pergunta: o horário do diálogo aberto, senão o da última mensagem do turno."""
    return ((turn or {}).get("ask") or {}).get("at") or (turn or {}).get("at")
