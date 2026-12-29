"""Monta as três listas do app: precisa de você, Jarbas decidiu, sessões."""
import json
import os
import subprocess
import time
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import ajustes as ajustes_mod
from . import i18n
from . import aprender as aprender_mod
from . import revisao as revisao_mod
from . import scope as scope_mod
from . import decide as decide_mod
from . import deperto as deperto_mod
from . import classify as classify_mod
from . import sessions as sessions_mod
from . import terminal as terminal_mod
from . import goals as goals_mod
from . import login as login_mod
from . import watch as watch_mod
from . import quota as quota_mod
from . import uso as uso_mod
from . import regras as regras_mod
from . import bots as bots_mod
from . import missao as missao_mod
from . import permissao as permissao_mod
from . import browser as browser_mod
from . import preview as preview_mod
from . import sessionview as sessionview_mod

RECOMMENDED = re.compile(r"\s*\((recomendad[oa]|recommended)\)", re.I)


def _one_line(text, limit=90):
    lines = [l.strip(" #*-•>`") for l in (text or "").splitlines() if l.strip(" #*-•>`")]
    line = re.sub(r"\*\*|__|`", "", lines[-1]).strip() if lines else ""  # negrito e código do markdown no meio da frase
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _progress(turn):
    """Onde a sessão está sem perguntar a ela: quando o seu pedido começou e a última ação do turno."""
    out = {"startedAt": turn.get("startedAt"), "say": _one_line(turn.get("text"), 240)}
    t = turn.get("tool")
    if t:
        out["lastAction"] = {"at": t["at"], "kind": sessionview_mod._kind(t["name"]),
                             "text": sessionview_mod._short(sessionview_mod._describe(t["name"], t["input"]), 90)}
    return out


def _key(label):
    return RECOMMENDED.sub("", label or "").strip().lower()


def _explain(r):
    """A explicação do Jarbas que vai para a barra lateral."""
    j = r.get("jarbas") or {}
    return {"read": bool(r), "done": r.get("feito", ""), "others": [o for o in r.get("outras") or [] if isinstance(o, str) and o.strip()][:5],
            "jarbas": {"choice": j.get("escolha", ""), "why": j.get("porque", ""), "safe": bool(r.get("pode_seguir_sozinho"))}}


def _ask_options(q, effects):
    """As opções de uma pergunta do diálogo; index e raw: a posição e o rótulo no terminal, para escolher a certa."""
    opts = [o for o in q.get("options", []) if o.get("label")]
    rec = [o for o in opts if RECOMMENDED.search(o["label"])]
    return [{"label": RECOMMENDED.sub("", o["label"]).strip(), "recommended": o in rec,
             "effect": effects.get(_key(o["label"])) or o.get("description", ""),
             "index": i + 1, "raw": o["label"]} for i, o in enumerate(opts)]


def _from_ask(ask, r):
    """Pendência de uma AskUserQuestion: os rótulos vêm do diálogo; o efeito de cada um, do modelo."""
    effects = {_key(o.get("label")): o.get("efeito", "") for o in (r or {}).get("opcoes", [])}
    qs = [{"question": q.get("question", ""), "header": q.get("header", ""), "multi": bool(q.get("multiSelect")),
           "options": _ask_options(q, effects)} for q in ask.get("questions") or [{}]]
    first = qs[0]
    # a de cima: a recomendada primeiro (o cartão de uma pergunta só de escolha única usa esta lista)
    options = sorted(first["options"], key=lambda o: not o["recommended"])
    if len([o for o in options if o["recommended"]]) > 1 and not first["multi"]:
        for o in options[1:]:
            o["recommended"] = False
    item = {
        "question": first["question"],
        "why": (r or {}).get("porque_seu") or i18n.t("open question"),
        "options": options,
        "context": (r or {}).get("contexto", ""),
        "source": "ask",
        # o terminal escolhe pelo número: até 9 por pergunta (a resposta escrita usa o número seguinte)
        "answerable": all(0 < len(q["options"]) <= 9 for q in qs),
    }
    if len(qs) > 1 or first["multi"]:
        item["questions"] = qs
    return {**item, **_explain(r or {})}


def _last_login(sid):
    """O último host local em que o Jarbas entrou por esta sessão (a sessão pede login de novo sem repetir a URL)."""
    host = None
    try:
        with open(classify_mod.HOME / "decisions.jsonl") as f:
            for line in f:
                if sid in line and '"login"' in line:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("what") == "login" and d.get("sessionId") == sid and d.get("host"):
                        host = d["host"]
    except OSError:
        return None
    return f"http://{host}" if host else None


def _login(r, sid=None):
    """A tela em que a sessão pede para você entrar, se for local: {"url", "origin", "host", "ready", "via"}."""
    if r.get("kind") == "concluida":
        return None
    url = r.get("login")
    if (url or "").strip() == "?":
        url = _last_login(sid) if sid else None
    t = login_mod.target(url)
    if not t:
        return None
    return {**t, "ready": browser_mod.connected(), "via": "env" if login_mod.credentials_for(t["host"]) else "chrome"}


CLOSE_TEXT = ("It looks like the goal has been reached. Check the done criteria (run the tests and show the output) and list "
              "what is left to close: commit, push, ticket. Do not do any of them; just tell me.")


def _attention(r, goal, w):
    """Sessão parada sem pergunta: o que o Jarbas puxa, nesta ordem. Círculos, contexto cheio, próximo passo, fechamento."""
    reached = bool(goal and (goal.get("reached") or r.get("atingido")))
    if w.get("circles") and r["kind"] != "concluida":
        c = w["circles"]
        return {"question": i18n.t("Going in circles: “{what}” failed {times} times", what=c["what"][:60], times=c["times"]),
                "why": i18n.t("stuck"),
                "context": c["error"], "source": "circulo", "answerable": True, "proposal": watch_mod.circle_text(c),
                "options": [], **_explain(r)}
    if watch_mod.full(w.get("context")) and not reached:
        return {"question": i18n.t("Context at {pct}%: compact before continuing?", pct=w["context"]["pct"]), "why": i18n.t("context full"),
                "context": i18n.t("With the context full the session forgets and makes more mistakes. /compact keeps the essentials."),
                "source": "contexto", "answerable": True, "proposal": watch_mod.compact_text(goal), "options": [], **_explain(r)}
    if r["kind"] == "parada" and (step := _next_step(r, goal)):
        return step
    if reached and goal and not goal.get("closeHidden"):
        return {"question": i18n.t("Goal reached: {goal}", goal=goal["text"]), "why": i18n.t("close the loop"), "context": r.get("resumo", ""),
                "source": "fechamento", "answerable": True, "proposal": i18n.t(CLOSE_TEXT), "options": [], **_explain(r)}
    return None


def _next_step(r, goal):
    """Parou sem pergunta, antes do objetivo: o card com o próximo passo que o Jarbas mandaria."""
    prop = (r.get("proposta") or "").strip()
    if not prop or not goal or goal.get("reached") or r.get("atingido"):
        return None
    nxt = (r.get("proximo") or "").strip() or prop[:90]
    first = next((x for x in r.get("falta") or [] if isinstance(x, dict) and x.get("item")), None)
    if first and first.get("de_quem") == "voce":  # a sessão espera algo seu: o Jarbas não empurra
        return {"question": i18n.t("Waiting for you: {item}", item=first["item"]), "why": i18n.t("something of yours"), "context": r.get("contexto", ""),
                "source": "proximo", "yours": True, "answerable": True, "proposal": prop[:300], "options": [], **_explain(r)}
    return {"question": i18n.t("Shall I go on with the next step: {step}?", step=nxt), "why": i18n.t("next step"), "context": r.get("contexto", ""),
            "source": "proximo", "answerable": True, "proposal": prop[:300], "options": [], **_explain(r)}


def _rule_hit(r, rules, agent, project):
    """A instrução que o Haiku apontou, conferida aqui: existe, está ligada e vale para esta sessão."""
    rid = ((r or {}).get("regra") or {}).get("id")
    rule = next((x for x in rules if rid and x["id"] == rid), None)
    return rule if rule and rule.get("ligada") and regras_mod.applies(rule, agent, project) else None


def _apply_rule(r, rule, item, sozinho=False):
    """Põe a instrução na pendência. Diálogo: só uma opção que existe. Texto, próximo passo ou nada pendente: o Faça.
    Devolve a pendência (nova ou a mesma) ou None se a instrução não serve aqui.
    sozinho: a sessão está em Age ou De perto."""
    info = {"id": rule["id"], "quando": rule["quando"], "faca": rule["faca"], "sombra": bool(rule.get("sombra")),
            "onde": (rule.get("onde") or {}).get("nome") or "todas"}
    if sozinho and item and item.get("source") == "proximo" and info["sombra"]:  # em sombra só anota o que faria: o próximo passo sai
        return {**item, "rule": {**info, "answer": rule["faca"]}}
    if item is None or item.get("source") == "proximo":
        return {"question": i18n.t("Send your instruction?"), "why": i18n.t("your instruction"), "context": r.get("resumo", ""),
                "source": "regra", "answerable": True, "proposal": rule["faca"], "options": [], **_explain(r),
                "rule": {**info, "answer": rule["faca"]}}
    if item.get("login") or not item.get("answerable"):
        return None
    if item.get("source") == "ask":
        want = _key(((r.get("regra") or {}).get("opcao")))
        opt = next((o for o in item.get("options", []) if want and _key(o["label"]) == want), None)
        return {**item, "rule": {**info, "answer": opt["label"], "label": True}} if opt else None
    if item.get("source") == "texto":
        return {**item, "proposal": rule["faca"], "rule": {**info, "answer": rule["faca"]}}
    return None


def _from_text(r):
    return {"question": r["pergunta"], "why": r["porque_seu"], "context": r["contexto"], "source": "texto",
            "answerable": True, "proposal": (r.get("proposta") or "").strip()[:300],
            "partial": " ".join(str(r.get("parcial") or "").split())[:300],
            "options": [{"label": o["label"], "recommended": o["recomendada"], "effect": o.get("efeito", "")}
                        for o in r["opcoes"]],
            **_explain(r)}


def _decided_today(path, today):
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    out = []
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        try:  # "hoje" no horário local; o log grava em UTC
            day = datetime.fromisoformat(str(d.get("at", "")).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
        except ValueError:
            continue
        if day == today:
            out.append(d)
    return sorted(out, key=lambda d: d.get("at", ""), reverse=True)


def _falhas(path, now):
    """A última coisa que o Jarbas fez sozinho em cada sessão nos últimos 7 dias, só onde ela falhou: passa da meia-noite."""
    desde, last = (now - timedelta(days=7)).isoformat(), {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    for raw in lines:
        if '"auto"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("mode") == "auto" and str(d.get("at") or "") >= desde:
            last[d.get("sessionId")] = d
    return [d for d in last.values() if d.get("gaveUp") or not d.get("ok")]


def _request(prompt):
    """O último pedido do usuário na sessão, curto; mensagens de outras sessões não contam."""
    text = " ".join((prompt or "").split())
    if not text or text.startswith("Another Claude session sent a message"):
        return ""
    return text if len(text) <= 160 else text[:159].rstrip() + "…"


def _read(session_id):
    path = sessions_mod.transcript_path(session_id)
    return sessions_mod.read_turn(path) if path else None


STALL_S = 60  # ocupada e sem escrever no transcript há mais que isso: olha a tela


def _api_wait(agent, now):
    """Sessão ocupada mas parada esperando a API (o Claude Code tenta de novo sozinho): "2m 7s" ou None."""
    try:
        path = sessions_mod.transcript_path(agent["sessionId"])
        if not agent.get("pid") or not path or now.timestamp() - path.stat().st_mtime < STALL_S:
            return None
        target = terminal_mod.find(agent["pid"])
        return terminal_mod.api_wait(terminal_mod.screen(target)) if target else None
    except Exception:
        return None


def _signals(agent):
    return goals_mod.signals(sessions_mod.transcript_path(agent["sessionId"]))


def _watch(a):
    return watch_mod.read(sessions_mod.transcript_path(a["sessionId"]))


_repos = {}  # cwd -> (quando, (pasta do repositório, branch))


def _repo(cwd, now=None):
    """(raiz do git, branch) da pasta, guardado por 60 s; None fora de um repositório."""
    now = now or time.monotonic()
    hit = _repos.get(cwd)
    if hit and now - hit[0] < 60:
        return hit[1]
    val = None
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel", "--abbrev-ref", "HEAD"],
                             capture_output=True, text=True, timeout=5)
        lines = out.stdout.split()
        if out.returncode == 0 and len(lines) == 2:
            val = (lines[0], lines[1])
    except (OSError, subprocess.SubprocessError):
        pass
    _repos[cwd] = (now, val)
    return val


def _roots(edited, repo_fn):
    """(repositório, branch) onde a sessão editou arquivos; é onde ela trabalha, mesmo que tenha aberto em outra pasta."""
    dirs = list(dict.fromkeys(os.path.dirname(f) for f in edited or []))[-10:]
    return {k for k in (repo_fn(d) for d in dirs) if k}


def _conflicts(rows, roots):
    """Duas sessões editando no mesmo repositório e branch: cada uma ganha "conflict" com o nome das outras."""
    groups, names = {}, {}
    for r in rows:
        names[r["sessionId"]] = r["name"]
        for key in roots.get(r["sessionId"], ()):
            groups.setdefault(key, set()).add(r["sessionId"])
    for r in rows:
        for (top, branch) in roots.get(r["sessionId"], ()):
            others = sorted(names[sid] for sid in groups[(top, branch)] if sid != r["sessionId"])
            if others:
                r["conflict"] = {"branch": branch, "with": others}
                break


def build_state(list_fn=None, read_fn=None, classify_fn=None, now=None, scope=None, wait_fn=None, signals_fn=None, watch_fn=None,
                quota_fn=None, repo_fn=None, shadow_fn=None, preview_fn=None, bot_fn=None, perm_fn=None):
    list_fn = list_fn or sessions_mod.list_sessions
    watch_fn = watch_fn or _watch
    quota_fn = quota_fn or quota_mod.read
    repo_fn = repo_fn or _repo
    read_fn = read_fn or _read
    classify_fn = classify_fn or classify_mod.classify
    wait_fn = wait_fn or _api_wait
    signals_fn = signals_fn or _signals
    now = now or datetime.now(timezone.utc)

    agents = list_fn()
    quota_now = quota_fn(agents)
    rules = regras_mod.load()
    projects = {a["sessionId"]: regras_mod.project_of(a.get("cwd")) for a in agents}
    shadow = (shadow_fn or decide_mod.shadow_stats)()
    preview_fn = preview_fn or preview_mod.get
    cfg = scope_mod.follow(agents, scope or scope_mod.load())
    where = {a["sessionId"]: scope_mod.status(a, cfg) for a in agents}
    close = {a["sessionId"]: e for a in agents if (e := deperto_mod.get(a["sessionId"], now))}
    for sid in close:  # de perto vale como Age enquanto dura; pasta ignorada e Jarbas desligado continuam vencendo
        if where[sid] == "fora" and not cfg.get("paused"):
            where[sid] = "atua"
    mission = missao_mod.sessoes()
    for sid in mission & set(where):  # sessão de missão só tem um dono: o gerente dela (missao.py)
        where[sid] = "fora"
    turns = {a["sessionId"]: read_fn(a["sessionId"]) or {} for a in agents}
    sigs = {a["sessionId"]: signals_fn(a) for a in agents if where[a["sessionId"]] == "atua"}

    suas = {}  # o objetivo que você escreveu, como foi para a leitura

    def context(a):  # o objetivo fixo (editado ou /goal), o recap e os últimos pedidos
        sig = sigs.get(a["sessionId"]) or {}
        text, source = goals_mod.anchor(a, sig)
        suas[a["sessionId"]] = text if source == "voce" else ""
        mine = regras_mod.for_agent(a, projects[a["sessionId"]], rules)
        return {"goal": text, "source": source, "recap": sig.get("recap", ""), "prompts": sig.get("prompts", []),
                "rules": [{"id": x["id"], "quando": x["quando"], "faca": x["faca"], **({"nome": x.get("nome"), "agente": True, "proposito": (x.get("proposito") or "")[:160]} if x.get("agente") else {})}
                          for x in mine]}

    def wants_model(a):  # fora do escopo nem vai para o Haiku
        t = turns[a["sessionId"]]
        return where[a["sessionId"]] == "atua" and (bool(t.get("ask")) or (a.get("status") == "idle" and bool(t.get("text"))))

    results, errors = {}, []

    def run(a):
        try:
            return a["sessionId"], classify_fn(a["sessionId"], a.get("name", ""), turns[a["sessionId"]], context(a)), None
        except Exception as exc:  # um erro numa sessão não derruba as outras
            return a["sessionId"], None, str(exc)[:200]

    with ThreadPoolExecutor(max_workers=4) as pool:
        for sid, res, err in pool.map(run, [a for a in agents if wants_model(a)]):
            if res:
                results[sid] = res
            else:
                errors.append({"sessionId": sid, "error": err})

    for a in agents:
        if results.get(a["sessionId"]):
            goals_mod.save_reading(a, results[a["sessionId"]])

    pending, listed, roots = [], [], {}
    for a in agents:
        sid, turn = a["sessionId"], turns[a["sessionId"]]
        base = {"sessionId": sid, "name": a.get("name") or sid[:8], "cwd": a.get("cwd"), "since": sessions_mod.turn_since(turn),
                "level": scope_mod.chosen(a, cfg)}  # o escolhido; o efeito (desligado = fora) vem em "scope"
        if projects[sid]:
            base["project"] = {"root": projects[sid], "name": os.path.basename(projects[sid])}
        if a.get("cwd") and (rb := repo_fn(a["cwd"])):
            base["branch"] = rb[1]
        base["rules"] = [x["id"] for x in rules if regras_mod.applies(x, a, projects[sid])]
        if base["level"] == "age":
            base["levelAt"] = next((e.get("at") for e in cfg["levels"] if scope_mod._match(a, e)), None)
        if deperto_mod.ciclo_limpo(turn.get("text")):
            base["cicloLimpo"] = True  # as abas que ele usou já podem fechar (browser.faxina)
        if shadow.get(base["name"]):
            base["shadow"] = shadow[base["name"]]
        status = a.get("status") or a.get("state")
        r = results.get(sid)
        # só comandos em segundo plano: se a última mensagem não pede nada a você, a sessão segue sozinha quando eles acabarem
        if a.get("shells") and not (turn.get("ask") or turn.get("apiError") or (r and (r["kind"] == "pergunta" or _login(r, sid)))):
            status = "busy"
        if where[sid] != "atua":  # só uma linha em Sessões, sem card, aviso, sombra ou resposta
            waiting = status == "waiting" or (turn.get("ask") and status == "idle")
            ask_q = ((turn.get("ask") or {}).get("questions") or [{}])[0].get("question")
            line = (ask_q or i18n.t("asks for permission")) if waiting else _one_line(turn.get("text"))
            state = "espera" if waiting else "trabalhando" if status in {"busy", "running"} else "parada"
            listed.append({**base, "scope": where[sid], "state": state, "line": line})
            continue
        base["scope"] = "atua"
        n0 = len(pending)
        base["auto"] = scope_mod.auto_on(a, cfg) or (sid in close and not cfg.get("paused"))
        if sid in close:
            base["deperto"] = deperto_mod.public(close[sid], now)
            if status == "idle" and (lc := deperto_mod.loop_check(close[sid], turn.get("text"))):
                base["loopCheck"] = lc  # o relatório do loop chegou: insiste ou aceita (decide.schedule)
        base.update(_progress(turn))
        goal = goals_mod.view(a, sigs.get(sid))
        if goal:
            base["goal"] = goal
        w = watch_fn(a)
        roots[sid] = _roots(w.get("edited"), repo_fn)
        if w.get("circles"):
            base["circles"] = w["circles"]
        if watch_mod.full(w.get("context")):
            base["ctx"] = w["context"]  # "context" já é o texto de contexto dos cards
        if status in {"waiting", "idle"}:
            base["request"] = _request(turn.get("prompt"))
            if turn.get("artifact"):
                base["preview"] = preview_fn(turn["artifact"])  # protótipo para aprovar: print e link
        if status == "idle" and turn.get("apiError"):
            base["apiError"] = turn["apiError"].get("error", "")
        if turn.get("ask") and status in {"waiting", "idle"}:
            pending.append({**base, **_from_ask(turn["ask"], r)})
            listed.append({**base, "state": "espera", "line": pending[-1]["question"]})
        elif status == "waiting":
            pending.append({**base, "question": i18n.t("Asks for your permission to continue."), "why": i18n.t("permission"),
                            "options": [], "context": _one_line(turn.get("text"), 140), "source": "permissao", "answerable": False,
                            "done": "", "jarbas": {"choice": "", "why": ""}})
            listed.append({**base, "state": "espera", "line": i18n.t("asks for permission")})
        elif status in {"busy", "running"}:
            wait = wait_fn(a, now)
            if wait:
                listed.append({**base, "state": "trabalhando", "apiWait": wait,
                               "line": i18n.t("Waiting for the API; Claude retries in {wait}", wait=wait)})
            else:
                listed.append({**base, "state": "trabalhando", "line": _one_line(turn.get("text"))})
        elif r and (lg := _login(r, sid)):
            item = _from_text(r) if r["kind"] == "pergunta" else {
                "question": i18n.t("Stopped waiting for you to sign in at {host}.", host=lg["host"]), "why": i18n.t("login"), "context": r.get("contexto", ""),
                "source": "login", "answerable": False, "options": [], **_explain(r)}
            fails = decide_mod.login_failures((sid, base["since"]))
            if fails:  # o Jarbas já tentou: o card diz o que deu, não só "esperando você"
                item = {**item, "question": i18n.t("I tried to sign in at {host} {n} time and it did not work." if len(fails) == 1
                                                   else "I tried to sign in at {host} {n} times and it did not work.", host=lg["host"], n=len(fails)),
                        "context": fails[-1]["error"][:300], "loginFail": {"vezes": len(fails), "erro": fails[-1]["error"][:300]}}
            if doing := decide_mod._login_doing.get(sid):
                lg = {**lg, "doing": doing}
            pending.append({**base, **item, "login": lg})
            listed.append({**base, "state": "espera", "line": i18n.t("waiting for login at {host}", host=lg["host"])})
        elif r and r["kind"] == "pergunta":
            pending.append({**base, **_from_text(r)})
            listed.append({**base, "state": "espera", "line": r["pergunta"]})
        elif r and (step := _attention(r, goal, w)):
            pending.append({**base, **step})
            listed.append({**base, "state": "parada", "line": r["resumo"]})
        elif r:
            listed.append({**base, "state": r["kind"], "line": r["resumo"]})
        else:
            listed.append({**base, "state": "parada", "line": _one_line(turn.get("text"))})
        if (base.get("loopCheck") or {}).get("acao") == "insistir" and len(pending) == n0:  # parou sem pergunta: o card da insistência
            pending.append({**base, "question": i18n.t("Loop ended: {summary}", summary=base["loopCheck"]["resumo"]), "why": i18n.t("push the loop"),
                            "context": "", "source": "fechamento", "answerable": True,
                            "proposal": deperto_mod.insist_text(close[sid], base["loopCheck"]), "options": [], **_explain(r or {})})
        if r and status in {"idle", "waiting"} and (rule := _rule_hit(r, rules, a, projects[sid])):
            mine = pending[n0] if len(pending) > n0 else None
            item = _apply_rule(r, rule, mine, base["auto"])
            if item and rule.get("agente"):  # bot com agente: a resposta é o que ele devolve, não o Faça
                item = bots_mod.attach(item, rule, a, turn, base["since"], goal=(goal or {}).get("text") or "",
                                       hold=quota_mod.held(quota_now), runner=bot_fn)
            if item and mine:
                pending[n0] = item if item.get("source") != "regra" else {**base, **item}
            elif item:
                pending.append({**base, **item})

    _conflicts(listed + pending, roots)
    order = {"espera": 0, "trabalhando": 1, "parada": 2, "concluida": 3}
    listed.sort(key=lambda s: (order.get(s["state"], 9), s["name"].lower()))
    hidden = goals_mod.hidden_cards()  # "Dispensar": o card some até a sessão parar de novo
    pending = [p for p in pending if not p.get("since") or hidden.get(p["sessionId"]) != p["since"]]
    for p in pending:  # o app só liga os botões onde o envio vai passar
        if p["sessionId"] in suas:
            p["metaSua"] = suas[p["sessionId"]]  # trocou depois da leitura: o passo é velho (decide._vale)
        p["canSend"] = bool(p.get("answerable"))  # só sessões no escopo chegam aqui
        for o in p.get("options") or []:  # o app pede segundo clique nas arriscadas
            o["risk"] = decide_mod.risk_of(f"{o.get('label', '')} {o.get('effect', '')}")
        p["risk"] = decide_mod.risk_of(p.get("proposal", "")) if not p.get("options") else ""
    pending.sort(key=lambda p: p.get("since") or "")
    decided = _decided_today(classify_mod.HOME / "decisions.jsonl", now.astimezone().strftime("%Y-%m-%d"))
    real = {(d.get("sessionId"), d.get("since")) for d in decided if d.get("mode") == "auto"}  # retomou de verdade: some a sombra do mesmo erro
    decided = [d for d in decided if d.get("mode") != "sombra" or (d.get("sessionId"), d.get("since")) not in real]
    decided = [{**d, **decide_mod.outcome(d)} if d.get("mode") == "sombra" else d for d in decided]
    erradas = decide_mod.contestadas()
    decided = [{**d, "contested": True} if f"{d.get('sessionId')}|{d.get('at')}" in erradas else d for d in decided]
    stats = decide_mod.rule_stats()
    return {"generatedAt": now.isoformat(), "pending": pending, "decided": decided, "falhas": _falhas(classify_mod.HOME / "decisions.jsonl", now), "sessions": listed, "errors": errors,
            "scope": scope_mod.public(cfg), "quota": quota_now,
            "regras": [{**{k: v for k, v in x.items() if k != "vida"}, **stats.get(x["id"], {})}
                       for x in rules],  # as chaves já contadas ficam no servidor
            "missoes": [missao_mod.public(m) for m in missao_mod.todas()[:20]],
            "permissoes": permissao_mod.lidas(agents, turns, perm_fn, cfg, mission),
            "bots": (bots_ := regras_mod.bots()),
            "prontos": bots_mod.ready(bots_, decide_mod.known_outcome),
            "uso": uso_mod.share(quota_now, [b["id"] for b in bots_]),
            "voltaram": [{"id": b["id"], "nome": b.get("nome"), **b["voltou"]} for b in bots_ if b.get("voltou")],
            "aprender": aprender_mod.status(),
            "memoria": {"diario": revisao_mod.diary(), "revisao": revisao_mod._state()},
            "ajustes": {**ajustes_mod.load(), "loginEnv": login_mod.credentials() is not None}}  # só se o .env tem os dois, nunca o valor
