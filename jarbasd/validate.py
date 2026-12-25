"""Valida no navegador: uma sessão claude -p (Sonnet), só com o navegador do Jarbas, abre o app da sessão (srv url),
confere o objetivo na tela e devolve o veredito com um print. Você clica; o resultado aparece na tela da sessão."""
import base64
import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import browser, i18n
from .classify import HOME, SKIP_ENV

ROOT = Path(__file__).resolve().parent.parent
DIR = HOME / "validacao"
MODEL = "sonnet"
TIMEOUT_S = 600
SCHEMA = {
    "type": "object",
    "properties": {
        "veredito": {"type": "string", "enum": ["ok", "problemas", "nao_deu"]},
        "resumo": {"type": "string", "description": "2 frases, para o dono: o que você conferiu e o resultado"},
        "problemas": {"type": "array", "items": {"type": "object", "properties": {
            "o_que": {"type": "string"}, "onde": {"type": "string"}}, "required": ["o_que", "onde"]}},
        "aba": {"type": "integer", "description": "id da aba que ficou aberta na tela mais relevante, para o print"},
    },
    "required": ["veredito", "resumo", "problemas", "aba"],
}
SYSTEM = """Você é o QA do Jarbas. Confere no navegador se o objetivo de uma sessão de desenvolvimento está atendido na tela.
- Use só as ferramentas browser_* (navegador do Jarbas). Comece com browser_open na URL do app; depois browser_snapshot, browser_click, browser_type.
- Aja como um usuário: navegue até as telas do objetivo e confira o que dá para ver. Olhe também browser_console (erros) no fim.
- Não apague nada, não envie formulário que grave dado de verdade e nunca digite senha. Se cair numa tela de login, veredito "nao_deu" e diga que precisa de login.
- Seja breve: no máximo uns 25 passos. Deixe aberta a aba da tela mais relevante e devolva o id dela em "aba".
- "problemas": só o que você viu de errado na tela (o que e onde), sem palpite de código."""
_lock = threading.Lock()
_running = set()


def _file(sid, ext):
    return DIR / f"{''.join(c for c in sid if c.isalnum() or c == '-')}.{ext}"


def app_url(cwd):
    try:
        out = subprocess.run(["srv", "url"], cwd=cwd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    url = (out.stdout or "").strip().splitlines()[-1:] or [""]
    return url[0] if out.returncode == 0 and url[0].startswith("http") else ""


def mcp_config():
    return json.dumps({"mcpServers": {"jarbas-browser": {
        "command": sys.executable, "args": ["-m", "jarbasd.browser_mcp"],
        "env": {"PYTHONPATH": str(ROOT), "JARBAS_HOME": str(HOME)}}}})


def prompt(goal, url):
    lines = [f"App da sessão: {url}"]
    if goal and goal.get("text"):
        lines.append(f"Objetivo: {goal['text']}")
        done = [str(d) for d in goal.get("done") or []][:8]
        left = [l["item"] for l in goal.get("left") or []][:8]
        if done:
            lines.append("Já feito, segundo a sessão: " + "; ".join(done))
        if left:
            lines.append("Ainda falta, segundo a sessão: " + "; ".join(left))
    else:
        lines.append("Sem objetivo definido: confira se o app abre sem erro e se as telas principais funcionam.")
    return "\n".join(lines) + f"\n\nConfira no navegador e responda no formato pedido. Escreva \"resumo\" e os textos de \"problemas\" em {i18n.name()}."


def _save(sid, data):
    DIR.mkdir(parents=True, exist_ok=True)
    path = _file(sid, "json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(path)  # de uma vez: a tela lê enquanto a validação grava


def view(sid):
    antes = sid in _running
    try:
        v = json.loads(_file(sid, "json").read_text())
    except (OSError, ValueError):
        return None
    if v.get("status") == "rodando" and not antes and sid not in _running:  # o Jarbas reiniciou no meio: ninguém mais vai terminar esta
        v.update(status="falhou", error=i18n.t("Jarbas restarted in the middle. Validate again."))
    return v


def shot(sid):
    try:
        return base64.b64encode(_file(sid, "jpg").read_bytes()).decode()
    except OSError:
        return None


def start(agent, goal, run=subprocess.run, call=None):
    """Começa a validar em segundo plano. Devolve o motivo de não começar, ou ""."""
    sid = agent["sessionId"]
    if not browser.connected():
        return browser.OFF
    url = app_url(agent.get("cwd"))
    if not url:
        return i18n.t("This session has no app running via srv (run srv up in its folder).")
    with _lock:
        if sid in _running:
            return i18n.t("I am already validating this session.")
        _running.add(sid)
    now = datetime.now(timezone.utc).isoformat()
    _save(sid, {"status": "rodando", "at": now, "url": url})
    threading.Thread(target=_work, args=(sid, goal, url, now, run, call or browser.call), daemon=True).start()
    return ""


def _work(sid, goal, url, at, run, call):
    out = {"status": "falhou", "at": at, "url": url, "shot": False}
    try:
        res = run(["claude", "-p", "--model", MODEL, "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config",
                   "--mcp-config", mcp_config(), "--tools", "", "--allowedTools", "mcp__jarbas-browser", "--disable-slash-commands",
                   "--system-prompt", SYSTEM, "--output-format", "json", "--json-schema", json.dumps(SCHEMA), "--max-turns", "40"],
                  input=prompt(goal, url), capture_output=True, text=True, timeout=TIMEOUT_S,
                  env={**os.environ, SKIP_ENV: "1"}, cwd=str(HOME))
        payload = json.loads(res.stdout or "{}")
        v = payload.get("structured_output")
        if res.returncode != 0 or payload.get("is_error") or not v:
            out["error"] = (payload.get("result") or res.stderr or i18n.t("the validation returned no result"))[:300]
        else:
            out.update(status=v["veredito"], resumo=v["resumo"][:600], problemas=v["problemas"][:10])
            if v.get("aba"):
                try:
                    img = call("screenshot", {"tab": v["aba"]})["image"]
                    DIR.mkdir(parents=True, exist_ok=True)
                    fd = os.open(_file(sid, "jpg"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as f:
                        f.write(base64.b64decode(img))
                    out["shot"] = True
                    call("close", {"tab": v["aba"]})
                except (browser.Failed, KeyError, TypeError, ValueError):
                    pass
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        out["error"] = str(exc)[:300]
    finally:
        out["doneAt"] = datetime.now(timezone.utc).isoformat()
        _save(sid, out)
        with _lock:
            _running.discard(sid)


def problems_text(v):
    """O texto que vai para a sessão, a partir do que a validação viu."""
    items = "; ".join(f"{p['o_que']} ({p['onde']})" for p in v.get("problemas") or [])
    return (i18n.t("I validated in the browser ({url}): {summary} Problems: {items}. ", url=v.get("url"), summary=v.get("resumo", ""), items=items)
            + i18n.t("Fix this and tell me when it is ready to validate again."))[:1900]
