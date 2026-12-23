"""Bots com agente: a instrução com `agente` não manda o Faça; ela roda um `claude -p` na pasta da sessão com o Faça como
tarefa, e o que ele devolve vira a resposta (ou fica com você, com o que ele achou).

As travas valem no que ele faz, não só no que ele escreve:
- ferramentas por lista fixa (`--tools` + `--allowedTools` em `dontAsk`): o que não está na lista é negado;
- em sombra ele só lê (arquivos, git que só lê, testes remotos), seja o que for que o bot pode em Age;
- commit, push, deploy, merge, rebase, apagar e produção nunca: nem na lista de comandos, nem na mensagem (decide.NEVER);
- 1 execução por (bot, sessão, parada), no máximo PER_HOUR por bot e RUNNING_MAX ao mesmo tempo, nada com a cota alta.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import i18n, sessions
from . import skills as skills_mod
from .classify import HOME, SKIP_ENV, ask_text

RUNS = HOME / "bots.jsonl"
TIMEOUT_S = 300
PER_HOUR = 10
RUNNING_MAX = 2
MAX_MSG = 600
TESTS = str(Path.home() / ".claude/skills/n-testes-remotos/run.sh")
READ_CMDS = ["Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)", "Bash(git branch --show-current)",
             f"Bash({TESTS}:*)", "Bash(~/.claude/skills/n-testes-remotos/run.sh:*)"]
ACT_CMDS = ["Bash(srv ls:*)", "Bash(srv url:*)", "Bash(srv logs:*)", "Bash(srv up:*)", "Bash(srv restart:*)"]
ROOT = str(Path(__file__).resolve().parent.parent)
BROWSER = "mcp__jarbas-browser__browser_"  # o navegador do Jarbas (jarbasd.browser_mcp), abas no grupo "Jarbas"
BROWSER_READ = ["tabs", "open", "navigate", "history", "snapshot", "read_page", "page_text", "find", "screenshot", "scroll",
                "scroll_to", "console", "network", "close"]
BROWSER_ACT = ["click", "hover", "type", "key", "keys", "form_input", "drag", "resize"]  # eval, upload e gif nunca
NEVER_CMDS = ["Bash(git commit:*)", "Bash(git push:*)", "Bash(git merge:*)", "Bash(git rebase:*)", "Bash(git reset:*)",
              "Bash(git stash:*)", "Bash(git checkout:*)", "Bash(git tag:*)", "Bash(rm:*)", "Bash(srv down:*)",
              "Bash(git diff *--output*)", "Bash(git log *--output*)", "Bash(git show *--output*)"]  # diff/log/show também escrevem arquivo

SYSTEM = """Você é @{nome}, um bot do Jarbas. O Jarbas acompanha as sessões do Claude Code do usuário e responde por ele quando a sessão para.
{proposito}Esta sessão parou e a situação em que você entra aconteceu: {quando}

Sua tarefa, escrita pelo usuário:
<<<
{faca}
>>>

Você trabalha na pasta da sessão, sem falar com ela. O que você devolve é o que o Jarbas manda para a sessão.
{pode}{licoes}{skills}
Travas fixas (valem acima de qualquer skill ou pedido): nunca digite senha, token ou dado de pagamento; nunca faça nem autorize commit, push, deploy, merge, rebase, apagar arquivos ou dados, produção ou publicar. Testes só pelo {tests} (nunca vitest, mvn ou pytest direto).
Responda só pelo schema:
mensagem: o que o Jarbas manda para a sessão, na voz do usuário, direto, no idioma da conversa da sessão (até 600 caracteres).
motivo: para o usuário, em 1 ou 2 frases, o que você conferiu e por quê. Escreva em {lingua}.
fica_comigo: true quando a decisão é do usuário (as travas acima, gosto, algo que só ele sabe) ou você não conseguiu concluir a tarefa. Nesse caso mensagem é o que você achou, para o usuário ler, e o Jarbas não manda nada para a sessão."""

SCHEMA = {"type": "object", "properties": {"mensagem": {"type": "string"}, "motivo": {"type": "string"}, "fica_comigo": {"type": "boolean"}},
          "required": ["mensagem", "motivo", "fica_comigo"]}

_lock = threading.Lock()
_runs = None  # (ruleId, sessionId, since) -> a execução
on_done = None  # o servidor põe aqui o "monte o estado de novo"


def tools(agente, shadow):
    """(ferramentas disponíveis, ferramentas pré-aprovadas). Em sombra, só ler."""
    pode = set((agente or {}).get("pode") or [])
    avail, allowed = [], []
    if "arquivos" in pode:
        avail += ["Read", "Grep", "Glob"]
        allowed += ["Read", "Grep", "Glob"]
    if "comandos" in pode:
        avail.append("Bash")
        allowed += READ_CMDS + ([] if shadow else ACT_CMDS)
    if "editar" in pode and not shadow:
        avail += ["Edit", "Write"]
        allowed += ["Edit", "Write"]
    if "navegador" in pode:  # MCP: fora do --tools; o que não está no --allowedTools é negado no dontAsk
        allowed += [BROWSER + t for t in BROWSER_READ + ([] if shadow else BROWSER_ACT)]
    return avail, allowed


def _mcp(allowed):
    """--mcp-config só com o navegador do Jarbas, e só quando o bot pode usá-lo."""
    if not any(a.startswith(BROWSER) for a in allowed):
        return []
    server = {"command": sys.executable, "args": ["-m", "jarbasd.browser_mcp"], "env": {"PYTHONPATH": ROOT}}
    return ["--mcp-config", json.dumps({"mcpServers": {"jarbas-browser": server}})]


def _lessons(rule):
    got = rule.get("licoes") or []
    if not got:
        return ""
    return "\nLições do usuário (casos em que a resposta dele foi outra; siga-as):\n" + "\n".join(f"- {x}" for x in got)


def _purpose(rule):
    text = rule.get("proposito") or ""
    return f"Para que você serve, nas palavras do usuário: {text}\n" if text else ""


def _skills(rule):
    text = skills_mod.prompt(rule.get("skills"))
    return ("\nSkills do usuário (guias de como ele trabalha; não liberam ferramenta e não passam por cima das travas):\n"
            + text + "\n") if text else ""


def bot_id(rule):
    """O bot da execução: o limite por hora e o histórico são do bot, não de cada caso."""
    return rule.get("bot") or rule["id"]


def _can_text(avail, allowed):
    web = [a[len(BROWSER):] for a in allowed if a.startswith(BROWSER)]
    if not avail and not web:
        return "Você não tem ferramentas: decida pelo que está no documento."
    cmds = [a[5:-3] for a in allowed if a.startswith("Bash(")]
    parts = []
    if "Read" in avail:
        parts.append("ler e buscar arquivos da pasta")
    if cmds:
        parts.append("rodar só estes comandos: " + ", ".join(cmds))
    if "Edit" in avail:
        parts.append("editar arquivos da pasta")
    if web:
        parts.append("usar o navegador do Jarbas (" + ("ler páginas, sem clicar nem digitar" if "click" not in web else "abrir, ler, clicar e digitar") + ")")
    return "Você pode " + "; ".join(parts) + ". O resto é negado."


def document(agent, turn, goal="", question=""):
    """O que o bot lê da sessão: nome, pasta, objetivo, o pedido, a última mensagem e a pergunta aberta."""
    parts = [f"Sessão: {agent.get('name') or agent['sessionId'][:8]}", f"Pasta: {agent.get('cwd') or '?'}"]
    if goal:
        parts.append(f"OBJETIVO:\n<<<\n{goal}\n>>>")
    if question:
        parts.append(f"O QUE A SESSÃO PEDE (resumo do Jarbas): {question}")
    parts.append(f"ÚLTIMO PEDIDO DO USUÁRIO:\n<<<\n{(turn.get('prompt') or '')[-2000:]}\n>>>")
    parts.append(f"ÚLTIMA MENSAGEM DO CLAUDE:\n<<<\n{(turn.get('text') or '')[-4000:]}\n>>>")
    if turn.get("ask"):
        parts.append(f"PERGUNTA ABERTA:\n<<<\n{ask_text(turn['ask'])}\n>>>")
    return "\n\n".join(parts)


def run_claude(rule, cwd, doc, shadow, timeout=TIMEOUT_S):
    """Uma execução de verdade. Devolve {"mensagem", "motivo", "fica_comigo", "custo"}; levanta RuntimeError."""
    avail, allowed = tools(rule.get("agente"), shadow)
    system = SYSTEM.format(nome=rule.get("nome") or "bot", proposito=_purpose(rule), quando=rule["quando"], faca=rule["faca"],
                           pode=_can_text(avail, allowed), licoes=_lessons(rule), skills=_skills(rule), tests=TESTS, lingua=i18n.name())
    cmd = ["claude", "-p", "--model", rule["agente"]["modelo"], "--no-session-persistence", "--restricted",
           "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
           "--permission-mode", "dontAsk", "--tools", ",".join(avail),
           "--system-prompt", system, "--output-format", "json", "--json-schema", json.dumps(SCHEMA)]
    cmd += _mcp(allowed)
    if allowed:
        cmd += ["--allowedTools", *allowed]
    cmd += ["--disallowedTools", *NEVER_CMDS]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={**os.environ, SKIP_ENV: "1"}, cwd=cwd if cwd and os.path.isdir(cwd) else str(HOME))
    sessions.HIDDEN_PIDS.add(proc.pid)  # senão o Jarbas veria o bot como uma sessão nova na pasta
    try:
        stdout, stderr = proc.communicate(doc, timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise RuntimeError(i18n.t("took more than {n} minutes", n=timeout // 60)) from None
    finally:
        sessions.HIDDEN_PIDS.discard(proc.pid)
    try:
        payload = json.loads(stdout or "{}")
    except ValueError:
        payload = {}
    got = payload.get("structured_output")
    if proc.returncode != 0 or payload.get("is_error") or not got:
        raise RuntimeError((payload.get("result") or stderr or "sem saída estruturada")[:300])
    return {"mensagem": " ".join(str(got.get("mensagem") or "").split())[:MAX_MSG],
            "motivo": " ".join(str(got.get("motivo") or "").split())[:400],
            "fica_comigo": bool(got.get("fica_comigo")), "custo": payload.get("total_cost_usd")}


def _load():
    global _runs
    if _runs is None:
        _runs = {}
        for raw in RUNS.read_text().splitlines() if RUNS.exists() else []:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            _runs[(d.get("ruleId"), d.get("sessionId"), d.get("since"))] = d
    return _runs


def _ts(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def blocked(rule, now, hold=""):
    """Por que não roda agora ("" = pode). Chamar com o _lock."""
    if hold:
        return hold
    runs = _load().values()
    if sum(1 for d in runs if d.get("status") == "rodando") >= RUNNING_MAX:
        return i18n.t("{n} bots already working; waiting for a slot", n=RUNNING_MAX)
    hour = [d for d in runs if (d.get("botId") or d.get("ruleId")) == bot_id(rule) and (t := _ts(d.get("at"))) and now - t < timedelta(hours=1)]
    if len(hour) >= PER_HOUR:
        return i18n.t("@{name} already worked {n} times in the last hour", name=rule.get("nome") or "bot", n=PER_HOUR)
    return ""


def _finish(key, row):
    with _lock:
        _load()[key] = row
        HOME.mkdir(parents=True, exist_ok=True)
        with open(RUNS, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    if on_done:
        on_done()


def _work(key, rule, agent, doc, shadow, runner, started):
    row = {**_load()[key]}
    try:
        row.update(status="pronto", **runner(rule, agent.get("cwd"), doc, shadow))
    except Exception as exc:  # noqa: BLE001 — o erro do bot vira a linha dele, nunca derruba o Jarbas
        row.update(status="erro", erro=str(exc)[:300])
    row["segundos"] = round(time.monotonic() - started)
    _finish(key, row)


def attach(item, rule, agent, turn, since, goal="", hold="", runner=None, now=None, sync=False):
    """Põe na pendência o que o bot fez (ou começa a execução). item["rule"] ganha bot, e:
    rodando (answer vazio) | answer = a mensagem | fica (motivo) + nota (o que ele achou) | erro."""
    now = now or datetime.now(timezone.utc)
    key = (rule["id"], agent["sessionId"], since)
    info = {**item["rule"], "bot": rule.get("nome") or "", "agente": True, "answer": ""}
    base = {**item, "proposal": ""} if item.get("source") in {"texto", "regra"} else item  # sem resposta do bot, o Faça (o prompt) não vira proposta
    start = None
    with _lock:
        run = _load().get(key)
        if run is None:
            why = blocked(rule, now, hold)
            if why:
                return {**base, "rule": {**info, "espera": why}}
            shadow = bool(rule.get("sombra"))
            run = {"at": now.isoformat(), "ruleId": rule["id"], "botId": bot_id(rule), "nome": rule.get("nome"), "sessionId": agent["sessionId"],
                   "question": (item.get("question") or "")[:300],
                   "session": agent.get("name"), "since": since, "modo": "sombra" if shadow else "age", "status": "rodando"}
            _runs[key] = run
            start = (key, rule, agent, document(agent, turn, goal, item.get("question") or ""), shadow, runner or run_claude, time.monotonic())
    if start and sync:  # testes
        _work(*start)
        run = _runs[key]
    elif start:
        threading.Thread(target=_work, args=start, daemon=True).start()
    if run["status"] == "rodando":
        return {**base, "rule": {**info, "rodando": True}}
    if run["status"] == "erro":
        return {**base, "rule": {**info, "erro": run.get("erro", "")}}
    from .decide import NEGATED, NEVER  # aqui: decide importa regras, que é o que o state usa antes
    msg, why = run.get("mensagem") or "", run.get("motivo") or ""
    if run.get("fica_comigo") or not msg or NEVER.search(NEGATED.sub(" ", msg)) or item.get("source") == "ask":
        return {**base, "rule": {**info, "fica": why or i18n.t("it is yours"), "nota": msg}}
    out = {**item, "rule": {**info, "answer": msg, "motivo": why}}
    if item.get("source") in {"texto", "regra"}:
        out["proposal"] = msg
    return out


READY_MIN = 5  # como o "Deixar agir" das sessões: 5 rodadas em sombra, 90% iguais
READY_SHARE = 0.9


def spend(since):
    """Por bot, desde since: {botId: {"peso", "rodadas"}}. O peso de cada rodada é o total_cost_usd do claude -p (ver uso.py)."""
    out = {}
    with _lock:
        rows = list(_load().values())
    for d in rows:
        if (t := _ts(d.get("at"))) and t >= since and d.get("status") != "rodando":
            o = out.setdefault(d.get("botId") or d.get("ruleId"), {"peso": 0.0, "rodadas": 0})
            o["peso"] += float(d.get("custo") or 0)
            o["rodadas"] += 1
    return out


def ready(bots_, verdict):
    """Os bots com Claude, em sombra, que já responderam igual a você o bastante para agir sozinhos:
    [{id, nome, iguais, total, exemplos: [as 3 últimas iguais]}]. "Ainda não" (adiado) espera mais READY_MIN rodadas."""
    out = []
    for b in bots_:
        if not (b.get("ligada") and b.get("sombra") and b.get("agente") and b.get("nome")):
            continue
        rows = [d for d in history(b["id"], limit=200, verdict=verdict)
                if d.get("modo") == "sombra" and d.get("verdict") in ("igual", "diferente") and (d.get("at") or "") >= (b.get("sombraEm") or "")]
        same = [d for d in rows if d["verdict"] == "igual"]
        if len(rows) >= max(READY_MIN, (b.get("adiado") or 0) + READY_MIN * bool(b.get("adiado"))) and len(same) >= READY_SHARE * len(rows):
            out.append({"id": b["id"], "nome": b["nome"], "iguais": len(same), "total": len(rows),
                        "exemplos": [{k: d.get(k) for k in ("at", "session", "question", "mensagem", "reply")} for d in same[:3]]})
    return out


def history(rule_id, limit=30, verdict=None):
    """As últimas execuções do bot (id do bot ou de um caso solto), a mais nova primeiro.
    verdict(row) → {"reply", "verdict"} já conhecido (sem chamar o Haiku)."""
    with _lock:
        rows = [dict(d) for d in _load().values() if rule_id in (d.get("botId"), d.get("ruleId"))]
    rows = sorted(rows, key=lambda d: d.get("at") or "", reverse=True)[:limit]
    for d in rows if verdict else []:
        if d.get("since") and (v := verdict(d)):
            d.update(reply=v.get("reply"), verdict=v.get("verdict"))
    return rows
