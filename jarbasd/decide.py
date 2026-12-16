"""Jarbas decide, por enquanto só em sombra: registra o que responderia e depois compara com o que você respondeu."""
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from . import ajustes, answer, deperto, login, quota, regras, scope, sessions
from .classify import HOME

LOG = HOME / "decisions.jsonl"
RETRY_ERRORS = {"server_error"}  # conexão caiu; limite de uso e login não melhoram com "continua"
# trava extra além do julgamento do Haiku: isso nunca é decidido pelo Jarbas
NEVER = re.compile(r"commit|push|deploy|merge|rebase|apag|delet|remov|drop|produ[çc]|\bprod\b|force|publica|"
                   r"envi[ao] |e-?mail|whatsapp|mensage|\bpag(ar|amento)|cobr|senha|login|logar|token|migra", re.I)
# "sigo sem commit" não autoriza commit: tira as menções negadas antes da trava
NEGATED = re.compile(r"\b(sem|n[ãa]o|nada de|nada (?:é|ser[áa]|vai ser|foi)|nenhum|antes de qualquer)\s+(\w+\s+){0,2}?"
                     r"(commit|push|deploy|merge|apag|produ[çc])\w*", re.I)
RETRY_TEXT = "continua"
RETRY_ASK = "A resposta do Claude caiu no meio (erro de conexão)."
RETRY_RULE = "erro de conexão → continua"
RETRY_SPAN_S = 1800            # as tentativas contam nesta janela; passou do teto, avisa você
CLOSE_RETRIES = 10             # de perto: retoma na hora, até 10 vezes em 30 min
CLOSE_PER_HOUR = 20            # de perto: teto de próximos passos por hora (o normal é empurroHora)
CLOSE_RULE = "de perto → manda a sua instrução e o próximo passo"
CLOSE_ASK_RULE = "de perto: pediu confirmação → segue o recomendado pelo Claude"
CLOSE_END_RULE = "de perto: só falta o que é seu → manda os pedidos do fim"
CLOSE_LOOP_RULE = "de perto: o loop acabou cedo → insiste em mais uma rodada"
CLOSE_PART_RULE = "de perto: a pergunta junta decisões e algo seu → responde as decisões e deixa o resto com você"
PART_TAIL = " O resto (o que toca em commit, push, apagar, produção ou mensagem) fica comigo: não faça agora, siga com o que der e me pergunte no fim."
REC = re.compile(r"\s*\((recomendad[oa]|recommended)\)", re.I)
YES = {"sim", "s", "vai", "pode", "segue", "seguir", "continua", "continue", "ok", "faz", "bora", "manda", "isso", "yes"}
_lock = threading.Lock()
_logged = None
_auto = None  # erros que o Jarbas já tentou retomar de verdade (a sombra não conta: ligar a chave retoma o que está aberto)
_outcomes = None  # veredito já julgado, guardado em disco: a resposta some da janela lida em sessão grande
VERDICTS = HOME / "vereditos.json"
AUTO_RULE = "decisão simples: segura e igual à recomendada pelo Claude"
NUDGE_RULE = "parou antes do objetivo → manda o próximo passo seguro"
NUDGE_GUARD = " Se esbarrar em commit, push ou algo que dependa de mim, para e me pergunta."
_scheduled = {}  # (sessão, since) -> {"due", "answer", "cancelled"}


# resposta que não responde: pergunta que pede algo que só você sabe nunca vai para o Age
NON_ANSWER = re.compile(r"\b(ainda )?n[ãa]o sei\b|\bdepois (eu )?(vejo|digo|confiro)\b|\bvou ver\b|\bpreciso (ver|conferir)\b|^outr[ao]s?\b", re.I)
# ampliar teto, limite ou orçamento que você fixou: o Jarbas amplia no máximo uma vez por sessão
CAP_RAISE = re.compile(r"\b(ampli|aument|estend|sub[oi]|elev)\w*\b.{0,60}?\b(teto|limite|m[áa]ximo|ciclos|tentativas|rodadas|or[çc]amento|budget)", re.I | re.S)


def gate(question, choice, claude, session_id=None):
    """A trava fixa antes de o Jarbas responder sozinho (vale para a sombra, o Age e o replay).
    "" = pode; senão o motivo. claude = a opção recomendada pelo Claude ({"label", "effect"})."""
    if not claude or _norm(choice) != _norm(claude.get("label")):
        return "o Jarbas não escolheu o que o Claude recomendou"
    if NEVER.search(NEGATED.sub(" ", " ".join([question or "", choice or "", claude.get("effect") or ""]))):
        return "toca em algo que é seu"
    if NON_ANSWER.search(choice or ""):
        return "a pergunta pede algo que só você sabe"
    if session_id and CAP_RAISE.search(question or "") and _raised_cap(session_id):
        return "o Jarbas já ampliou um limite nesta sessão; a próxima ampliação é sua"
    return ""


def partial_answer(p):
    """De perto, pergunta que mistura decisões com algo seu: a resposta só das decisões, com o aviso do que fica com você.
    "" se não há parte segura (a mesma trava fixa vale para o texto que o Haiku escreveu)."""
    part = (p.get("partial") or "").strip()
    if not part or not p.get("deperto") or NEVER.search(NEGATED.sub(" ", part)) or NON_ANSWER.search(part):
        return ""
    return part + PART_TAIL


def _raised_cap(session_id):
    for raw in LOG.read_text().splitlines() if LOG.exists() else []:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("sessionId") == session_id and d.get("mode") == "auto" and CAP_RAISE.search(d.get("ask") or ""):
            return True
    return False


def _norm(text):
    return " ".join(re.sub(r"[^\w\s]", " ", REC.sub("", text or "").lower()).split())


def proposals(state, retry=False):
    """O que o Jarbas responderia agora, pelas duas regras. Com retry ligado, o erro de conexão é feito de verdade, não em sombra."""
    out = []
    for s in state.get("sessions", []):
        if not retry and s.get("apiError") in RETRY_ERRORS and s.get("since"):
            out.append({"sessionId": s["sessionId"], "session": s["name"], "since": s["since"],
                        "ask": RETRY_ASK, "answer": RETRY_TEXT, "rule": RETRY_RULE})
    for p in state.get("pending", []):
        if p.get("rule"):  # instrução sua: ela decide, com as próprias travas em rule_check()
            r = p["rule"]
            out.append({"sessionId": p["sessionId"], "session": p["name"], "since": p["since"], "ask": p["question"],
                        "answer": r["answer"], "source": p["source"], "rule": f"instrução sua: {r['quando']}", "ruleId": r["id"]})
            if not r.get("sombra"):
                continue  # em sombra ela só registra o que faria: a resposta segura de sempre continua valendo
        j = p.get("jarbas") or {}
        choice = j.get("choice")
        claude = next((o for o in p.get("options", []) if o.get("recommended")), None)
        # de perto: você delegou "seguir sem perguntar", então o "é seu" do Haiku não segura; a trava fixa (gate) continua
        close = p.get("deperto") and not j.get("safe")
        if not (p.get("answerable") and (j.get("safe") or close)):
            continue
        # de perto e a pergunta junta decisões com algo seu: responde as decisões e avisa o resto (why_not segue a mesma regra)
        part = partial_answer(p)
        if not part and gate(p.get("question"), choice, claude, p["sessionId"]):
            continue
        out.append({"sessionId": p["sessionId"], "session": p["name"], "since": p["since"], "ask": p["question"],
                    "answer": part or claude["label"], "source": p["source"], **({"close": "parcial"} if part else {}),
                    "rule": CLOSE_PART_RULE if part else CLOSE_ASK_RULE if close else "seguro e igual ao recomendado pelo Claude"})
    return out


SKIPS = HOME / "recusas.jsonl"  # por que o Jarbas não respondeu sozinho (fora do decisions.jsonl: lá cada linha conta como decisão)
_skipped = None
ATTENTION = {"circulo": "andando em círculos", "contexto": "contexto cheio", "fechamento": "objetivo atingido"}


def why_not(p, on=(), hold=None):
    """Por que o Jarbas não responde esta pendência sozinho. "" = responderia, ou é um caso com caminho próprio."""
    if p.get("source") in {"proximo", "login", "regra"} or p.get("rule"):
        return ""  # empurrão, login e instrução sua têm as próprias travas e o próprio registro
    if p.get("login"):
        return "pede login: vai pelo login automático"
    if not p.get("answerable"):
        return "só dá para responder no terminal"
    if p.get("source") in ATTENTION:
        return f"{ATTENTION[p['source']]}: esse aviso é sempre seu"
    j = p.get("jarbas") or {}
    if not p.get("read", True):
        return ""  # o Haiku ainda não leu: o motivo vem na próxima volta
    if not j.get("safe") and not p.get("deperto"):
        return "o Haiku julgou que é seu" + (f" ({p['why']})" if p.get("why") else "")
    claude = next((o for o in p.get("options", []) if o.get("recommended")), None)
    if not claude:
        return "o Claude não marcou uma opção recomendada"
    reason = gate(p.get("question"), j.get("choice"), claude, p["sessionId"])
    if reason and not partial_answer(p):
        return reason
    if p["sessionId"] not in on:
        return f"sessão em {p.get('level') or 'Avisa'}, não em Age"
    if hold:
        return "cota alta: nada sozinho"
    return ""


def record_skips(state, now=None):
    """Grava uma vez, por pergunta e motivo, por que o Jarbas deixou a pendência com você. Devolve as linhas novas."""
    global _skipped
    on = {s["sessionId"] for s in state.get("sessions", []) if s.get("auto")}
    hold = quota.held(state.get("quota"))
    new = []
    with _lock:
        if _skipped is None:
            _skipped = set()
            for raw in SKIPS.read_text().splitlines() if SKIPS.exists() else []:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                _skipped.add((d.get("sessionId"), d.get("since"), d.get("reason")))
        for p in state.get("pending", []):
            reason = why_not(p, on, quota.held(state.get("quota"), close=True) if p.get("deperto") else hold)
            key = (p["sessionId"], p.get("since"), reason)
            if not reason or key in _skipped:
                continue
            _skipped.add(key)
            new.append({"at": (now or datetime.now(timezone.utc)).isoformat(), "sessionId": p["sessionId"],
                        "session": p.get("name"), "since": p.get("since"), "level": p.get("level"),
                        "source": p.get("source"), "ask": p.get("question"), "choice": (p.get("jarbas") or {}).get("choice"),
                        "reason": reason})
        if new:
            HOME.mkdir(parents=True, exist_ok=True)
            with open(SKIPS, "a") as f:
                f.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in new)
    return new


def _load():
    global _logged
    if _logged is None:
        _logged = set()
        try:
            for raw in LOG.read_text().splitlines():
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                _logged.add((d.get("sessionId"), d.get("since")))
        except OSError:
            pass
    return _logged


def record(state, now=None, retry=False):
    """Grava cada proposta nova uma vez por pergunta, em modo sombra. Devolve as novas."""
    new = []
    with _lock:
        logged = _load()
        for d in proposals(state, retry):
            key = (d["sessionId"], d["since"])
            if key in logged:
                continue
            logged.add(key)
            d = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "sombra", **d}
            HOME.mkdir(parents=True, exist_ok=True)
            with open(LOG, "a") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
            new.append(d)
    return new


def _load_auto():
    global _auto
    if _auto is None:
        _auto = set()
        try:
            for raw in LOG.read_text().splitlines():
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("mode") == "auto":
                    _auto.add((d.get("sessionId"), d.get("since")))
        except OSError:
            pass
    return _auto


def _ts(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _recent_retries(sid, now, only_retry=False):
    """Quantas vezes o Jarbas já tentou retomar essa sessão na última meia hora (only_retry: só os "continua")."""
    try:
        rows = LOG.read_text().splitlines()
    except OSError:
        return 0
    n = 0
    for raw in rows:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        at = _ts(d.get("at"))
        if d.get("mode") == "auto" and d.get("what") != "answer" and d.get("sessionId") == sid and not d.get("gaveUp") and at and (now - at).total_seconds() <= RETRY_SPAN_S:
            n += not only_retry or d.get("rule") == RETRY_RULE
    return n


def retry_now(s, retry, now=None):
    """Reavaliar pediu: se essa sessão está parada por erro de conexão, retoma já, sem a espera (o teto vale)."""
    now = now or datetime.now(timezone.utc)
    if not retry or s.get("apiError") not in RETRY_ERRORS or s.get("scope") != "atua" or not s.get("since"):
        return None
    waits = ajustes.get("retryEsperas")
    if _recent_retries(s["sessionId"], now) >= len(waits):
        return {"ok": False, "error": f"Já tentei {len(waits)} vezes em 30 min. Retome você."}
    return retry(s, now=now)


def retry_due(state, retry, now=None):
    """(retomar agora, desistir e avisar): sessões paradas por erro de conexão onde o Jarbas atua.
    De perto: retoma mesmo com a chave desligada, sem a espera escalonada, até CLOSE_RETRIES em 30 min."""
    if not retry and not any(s.get("deperto") for s in state.get("sessions", [])):
        return [], []
    now = now or datetime.now(timezone.utc)
    due, give_up = [], []
    waits, window = ajustes.get("retryEsperas"), ajustes.get("retryJanela") * 60
    with _lock:
        done = set(_load_auto())
    for s in state.get("sessions", []):
        since = _ts(s.get("since"))
        if s.get("apiError") not in RETRY_ERRORS or not since or s.get("scope") != "atua":
            continue
        if not retry and not s.get("deperto"):
            continue
        if (s["sessionId"], s["since"]) in done:  # esse erro já foi tratado
            continue
        age = (now - since).total_seconds()
        if s.get("deperto"):
            if _recent_retries(s["sessionId"], now, only_retry=True) >= CLOSE_RETRIES:
                give_up.append(s)
            else:
                due.append(s)
            continue
        if age > window:
            continue
        n = _recent_retries(s["sessionId"], now)
        if n >= len(waits):
            give_up.append(s)
        elif age >= waits[n]:
            due.append(s)
    return due, give_up


def _claim(s, row, again=False):
    """Reserva o erro (uma vez só, mesmo com duas rodadas ao mesmo tempo) e grava a linha. False se já era.

    again: nova tentativa de um login que falhou (logins() já conferiu que só houve falhas)."""
    key = (s["sessionId"], s["since"])
    with _lock:
        done = _load_auto()
        if key in done and not again:
            return False
        done.add(key)
        _load().add(key)
        HOME.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return True


def retry(s, list_fn=None, send_fn=None, now=None):
    """Digita "continua" na sessão pelo mesmo caminho de responder pelo app. Devolve a linha gravada, ou None."""
    list_fn = list_fn or sessions.list_sessions
    send_fn = send_fn or answer.send
    with _lock:
        if (s["sessionId"], s["since"]) in _load_auto():
            return None
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "sessionId": s["sessionId"],
           "session": s["name"], "since": s["since"], "ask": RETRY_ASK, "answer": RETRY_TEXT, "rule": RETRY_RULE}
    agent = next((a for a in list_fn() if a.get("sessionId") == s["sessionId"]), None)
    item = {"sessionId": s["sessionId"], "name": s["name"], "since": s["since"], "answerable": True, "source": "texto", "options": []}
    try:
        send_fn(item, agent, text=RETRY_TEXT, auto=True)
        row["ok"] = True
    except answer.Refused as exc:
        row.update(ok=False, error=str(exc))
    if row["ok"] and s.get("deperto"):
        deperto.note(s["sessionId"], "Erro de conexão → continua, na hora", kind="retomada", now=now)
    # grava depois de tentar: o envio já recusa repetir o mesmo erro (answers.jsonl), então a corrida não digita duas vezes
    return row if _claim(s, row) else None


def give_up(s, now=None):
    """Passou do teto: grava uma vez e devolve a linha para o servidor avisar no celular."""
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "sessionId": s["sessionId"],
           "session": s["name"], "since": s["since"], "ask": RETRY_ASK, "answer": "", "rule": RETRY_RULE,
           "ok": False, "gaveUp": True,
           "error": f"Caiu {CLOSE_RETRIES if s.get('deperto') else len(ajustes.get('retryEsperas'))} vezes em 30 min. Retome você."}
    return row if _claim(s, row) else None


def _reply_after(path, since, source):
    """(o que você respondeu depois desse marco, a última mensagem do Claude antes dele)."""
    before, reached = "", False
    for e in sessions._tail_entries(path):
        if e.get("isSidechain"):
            continue
        content = e.get("message", {}).get("content")
        ts = e.get("timestamp") or ""
        if ts and ts <= since:
            reached = True
        elif ts and not reached:
            return None, before  # a janela lida começa depois da pergunta: a resposta de verdade ficou para trás
        if ts <= since:
            if e.get("type") == "assistant" and isinstance(content, list):
                t = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
                before = t if t.strip() else before
            continue
        if source == "ask" and e.get("type") == "user" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    text = b.get("content") if isinstance(b.get("content"), str) else json.dumps(b.get("content"))
                    m = re.search(r'="([^"]+)"', text or "")
                    return (m.group(1) if m else (text or "")[:200]), before
        if sessions._is_real_prompt(e) and not sessions.from_agent(sessions._prompt_text(e)):
            return sessions._prompt_text(e), before
    return None, before


def _typed_by_jarbas(session_id, since):
    """O texto que o próprio Jarbas digitou nessa parada (Age, retomada), ou None."""
    try:
        lines = answer.LOG.read_text().splitlines()
    except OSError:
        return None
    for raw in lines:
        try:
            a = json.loads(raw)
        except ValueError:
            continue
        if a.get("auto") and a.get("ok") and a.get("sessionId") == session_id and a.get("since") == since:
            return a.get("typed") or a.get("text") or ""
    return None


def judge(answer, reply, claude_text="", ask=""):
    """igual ou diferente: o mesmo texto, os dois um "sim" curto, "1"/"a" apontando para a opção do Jarbas, ou o seu "sim"
    a uma pergunta de sim/não que o Jarbas respondia mandando seguir (ex.: "Posso reiniciar o back?" → "Sobe o servidor…")."""
    a, r = _norm(answer), _norm(reply)
    if a == r:
        return "igual"
    if re.fullmatch(r"[1-9]|[a-d]", r):
        # o próprio rótulo diz a opção: "Opção 1", "A: migração tolerante", "Front só, opção 1"
        if re.match(rf"^(op[çc][ãa]o\s+)?{r}\b(?!\s+\w)", a) or re.match(rf"^{r}\s", a) or re.search(rf"\bop[çc][ãa]o\s+{r}\b", a):
            return "igual"
        line = next((l for l in (claude_text or "").splitlines()
                     if re.match(rf"^\s*[*_]*\(?{r}[.):\-]", l, re.I)), "")
        words = [w for w in a.split() if len(w) >= 3]
        return "igual" if line and words and all(w in _norm(line) for w in words) else "diferente"
    if r and len(r) <= 40 and a.split()[:1] and r.split()[0] in YES:
        if a.split()[0] in YES:
            return "igual"
        q = _norm(ask)
        if all(w in YES for w in r.split()) and q and " ou " not in f" {q} " and not re.match(r"(n[ãa]o|nao|ainda|espera|para|pare)\b", a):
            return "igual"  # sim/não sem alternativa e o Jarbas não segurou: os dois mandam seguir
    return "diferente"


def outcome(d):
    """{"reply", "verdict"} de uma decisão em sombra; verdict "pendente" enquanto você não respondeu."""
    global _outcomes
    if _outcomes is None:
        try:
            _outcomes = json.loads(VERDICTS.read_text())
        except (OSError, ValueError):
            _outcomes = {}
    key = f"{d.get('sessionId')}|{d.get('since')}"
    if key in _outcomes:
        return _outcomes[key]
    typed = _typed_by_jarbas(d.get("sessionId"), d.get("since"))
    if typed is not None:  # o Age respondeu essa parada: não há resposta sua para comparar
        return {"reply": typed[:200], "verdict": "auto"}
    path = sessions.transcript_path(d.get("sessionId"))
    reply, before = _reply_after(path, d.get("since") or "", d.get("source")) if path else (None, "")
    if reply is None:
        return {"reply": None, "verdict": "pendente"}
    res = {"reply": reply[:200], "verdict": judge(d.get("answer"), reply, before, d.get("ask") or "")}
    with _lock:
        _outcomes[key] = res
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = VERDICTS.with_suffix(".tmp")
        tmp.write_text(json.dumps(_outcomes, ensure_ascii=False))
        tmp.replace(VERDICTS)
    return res


SHADOW_KEPT = 10  # por sessão: as últimas decisões em sombra que contam para o acerto
SHADOW_SCAN = 300  # quantas linhas do fim do registro olhar
_shadow_cache = {"key": None, "at": 0.0, "out": {}}


def shadow_stats(now=None):
    """Por sessão (nome): quantas vezes você fez igual ao que o Jarbas faria. {nome: {"same", "total", "miss", "last"}}.

    Só conta o que ele responderia de fato (não o "continua" de erro de conexão) e só depois que você respondeu.
    """
    now = now or time.time()
    try:
        size = LOG.stat().st_size
    except OSError:
        return {}
    c = _shadow_cache
    if c["key"] == size and now - c["at"] < 60:
        return c["out"]
    rows = []
    for raw in LOG.read_text().splitlines()[-SHADOW_SCAN:]:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("mode") == "sombra" and d.get("rule") != RETRY_RULE:
            rows.append(d)
    seen = {}
    for d in rows:
        o = outcome(d)
        if o["verdict"] in ("igual", "diferente"):
            seen.setdefault(d.get("session") or "", []).append((o["verdict"] == "igual", d.get("ask") or ""))
    out = {}
    for name, got in seen.items():
        got = got[-SHADOW_KEPT:]
        misses = [ask for ok, ask in got if not ok]
        out[name] = {"same": sum(ok for ok, _ in got), "total": len(got), "miss": misses[-1][:80] if misses else None,
                     "last": [ok for ok, _ in got]}
    c.update(key=size, at=now, out=out)
    return out


def report():
    rows = []
    try:
        rows = [json.loads(l) for l in LOG.read_text().splitlines() if l.strip()]
    except OSError:
        pass
    rows = [r for r in rows if r.get("mode") == "sombra"]
    res = [(r, outcome(r)) for r in rows]
    count = {v: sum(1 for _, o in res if o["verdict"] == v) for v in ("igual", "diferente", "pendente")}
    done = count["igual"] + count["diferente"]
    print(f"Decisões em sombra: {len(rows)} · igual {count['igual']} · diferente {count['diferente']} · sem resposta sua {count['pendente']}")
    if done:
        print(f"Concordância: {100 * count['igual'] // done}% de {done} (meta da F1: ≥ 90% em ≥ 50 casos)")
    for r, o in res:
        if o["verdict"] == "diferente":
            print(f"- {r['session']}: Jarbas “{r['answer']}”, você “{o['reply'][:80]}” · {r['ask'][:80]}")


def _progress(p):
    g = p.get("goal") or {}
    return f"{len(g.get('done') or [])}/{len(g.get('left') or [])}"


def _nudges(sid):
    rows = []
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return rows
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("sessionId") == sid and d.get("what") == "nudge" and d.get("ok"):
            rows.append(d)
    return rows


def _auto_rows(sid):
    rows = []
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return rows
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("sessionId") == sid and d.get("mode") == "auto":
            rows.append(d)
    return rows


def rule_check(p, now=None):
    """Pode mandar a instrução sua sozinho? "" se pode; senão o motivo. As travas do empurrão valem aqui também."""
    now = now or datetime.now(timezone.utc)
    r = p["rule"]
    if NEVER.search(NEGATED.sub(" ", " ".join([p.get("question") or "", r.get("answer") or ""]))):
        return "a instrução toca em algo que é seu"
    rows = _auto_rows(p["sessionId"])
    if rows and rows[-1].get("ruleId") == r["id"]:
        return "a instrução já foi usada na parada anterior; esta é sua"
    per_hour = ajustes.get("empurroHora")
    recent = [d for d in rows if d.get("what") in {"nudge", "regra"} and d.get("ok") and _ts(d.get("at"))
              and (now - _ts(d["at"])).total_seconds() < 3600]
    if len(recent) >= per_hour:
        return f"já mandei {per_hour} mensagens sozinho na última hora"
    return ""


_rule_cache = {"key": None, "at": 0.0, "out": {}}


def rule_stats(now=None):
    """Por instrução: {"usos", "ultimo", "iguais", "diferentes"}. Usos = mandada de verdade; iguais = em sombra, você fez igual."""
    now = now or time.time()
    try:
        size = LOG.stat().st_size
    except OSError:
        return {}
    c = _rule_cache
    if c["key"] == size and now - c["at"] < 60:
        return c["out"]
    out = {}
    for raw in LOG.read_text().splitlines():
        if '"ruleId"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        st = out.setdefault(d["ruleId"], {"usos": 0, "ultimo": None, "iguais": 0, "diferentes": 0})
        if d.get("mode") == "auto" and d.get("ok"):
            st["usos"] += 1
            st["ultimo"] = d.get("at")
        elif d.get("mode") == "sombra":
            v = outcome(d)["verdict"]
            if v == "igual":
                st["iguais"] += 1
            elif v == "diferente":
                st["diferentes"] += 1
    c.update(key=size, at=now, out=out)
    return out


RULE_PROMOTE = 3  # iguais a você em sombra para a instrução passar a valer


def promote_rules():
    """As instruções em sombra que você confirmou 3 vezes passam a valer. Devolve os ids promovidos."""
    stats = rule_stats()
    return [r["id"] for r in regras.load()
            if r.get("sombra") and stats.get(r["id"], {}).get("iguais", 0) >= RULE_PROMOTE and regras.promote(r["id"])]


def nudge_check(p, now=None):
    """Pode mandar o próximo passo sozinho? "" se pode; senão o motivo. Marca p["stuck"] se o objetivo parou de andar."""
    now = now or datetime.now(timezone.utc)
    if p.get("yours") or NEVER.search(NEGATED.sub(" ", p.get("proposal", ""))):
        return "o próximo passo depende de você"
    rows = _nudges(p["sessionId"])
    recent = [d for d in rows if _ts(d.get("at")) and (now - _ts(d["at"])).total_seconds() < 3600]
    stall, per_hour = ajustes.get("empurroParada"), ajustes.get("empurroHora")
    if p.get("deperto"):  # de perto insiste mais, mas ainda tem teto
        stall, per_hour = max(stall, 5), CLOSE_PER_HOUR
    last = rows[-stall:]
    if len(last) == stall and all(d.get("progress") == _progress(p) for d in last):
        p["stuck"] = True
        return f"mandei {stall} próximos passos e o objetivo não andou"
    if len(recent) >= per_hour:
        return f"já mandei {per_hour} próximos passos na última hora"
    return ""


def schedule(state, now=None):
    """Responder sozinho: nas sessões com a chave ligada, marca no card "vou responder X às HH:MM" e devolve
    as pendências cujo prazo venceu. Só o que passou pelas duas travas de proposals() (seguro, igual ao Claude, sem NEVER)."""
    now = now or datetime.now(timezone.utc)
    pending = {(p["sessionId"], p.get("since")): p for p in state.get("pending", [])}
    on = {s["sessionId"] for s in state.get("sessions", []) if s.get("auto")}
    hold, close_hold = quota.held(state.get("quota")), quota.held(state.get("quota"), close=True)
    if hold:  # cota alta: nada sozinho, menos as de perto até o limite delas; os cards dizem por quê
        close_ids = {s["sessionId"] for s in state.get("sessions", []) if s.get("deperto")}
        for p in pending.values():
            if p["sessionId"] in on and (close_hold or p["sessionId"] not in close_ids):
                p["autoHeld"] = close_hold or hold
        if close_hold:
            with _lock:
                _scheduled.clear()
            return []
        on &= close_ids
    due, live = [], set()
    wait = timedelta(seconds=ajustes.get("avisoAntes"))
    with _lock:
        done = _load_auto()
        for d in proposals(state):
            key = (d["sessionId"], d["since"])
            if ((pending.get(key) or {}).get("loopCheck") or {}).get("acao") == "insistir":
                continue  # o relatório do loop vem antes de qualquer outra resposta: a insistência abaixo
            if d.get("ruleId"):  # instrução sua: só ligada, fora da sombra, em Age e passando pelas travas
                p = pending.get(key)
                rule = regras.get(d["ruleId"])
                if not p or not rule or not rule.get("ligada") or rule.get("sombra") or d["sessionId"] not in on or key in done:
                    continue
                why = rule_check(p, now)
                if why:
                    p["autoHeld"] = why
                    continue
                live.add(key)
                job = _scheduled.setdefault(key, {"due": now + (timedelta(0) if p.get("deperto") else wait), "answer": d["answer"],
                                                  "cancelled": False, "ruleId": d["ruleId"]})
                if job["cancelled"]:
                    continue
                p["autoAt"], p["autoAnswer"] = job["due"].isoformat(), job["answer"]
                if now >= job["due"]:
                    due.append(p)
                continue
            if d.get("rule") == RETRY_RULE or d["sessionId"] not in on or key in done or key not in pending or pending[key].get("login"):
                continue
            live.add(key)
            job = _scheduled.setdefault(key, {"due": now + (timedelta(0) if pending[key].get("deperto") else wait),
                                              "answer": d["answer"], "cancelled": False, "close": d.get("close")})
            if job["cancelled"]:
                continue
            p = pending[key]
            p["autoAt"], p["autoAnswer"] = job["due"].isoformat(), job["answer"]
            if now >= job["due"]:
                due.append(p)
        for p in state.get("pending", []):  # parou antes do objetivo: o próximo passo, com as mesmas travas e limites
            key = (p["sessionId"], p.get("since"))
            close = p.get("deperto")
            if p["sessionId"] not in on or key in done:
                continue
            lc = p.get("loopCheck") if close else None
            if lc and lc["acao"] != "insistir":  # aceitou (ou cansou de insistir): o resto segue com você
                ok = lc["acao"] == "aceitar"
                deperto.note(p["sessionId"], f"Loop {'aceito' if ok else 'ainda com ajuste depois de 3 rodadas extras; fica com você'}: "
                             f"{lc['resumo']}", kind="loopok" if ok else "loopdesiste", now=now)
                p.pop("loopCheck")
                lc = None
            if lc:
                text, kind = deperto.insist_text(close, lc), "loop"
            elif close and _close_end(p):  # de perto e só falta o que é seu: os pedidos do fim, uma vez
                if close.get("enviado") or not close.get("mensagemFim"):
                    continue
                text, kind = close["mensagemFim"], "fim"
            elif p.get("source") == "proximo" and (close or ajustes.get("empurra")):
                why = nudge_check(p, now)
                if why:
                    p["autoHeld"] = why
                    continue
                text, kind = (deperto.step_text(close, p["proposal"]), "passo") if close else (p["proposal"], None)
            else:
                continue
            live.add(key)
            job = _scheduled.setdefault(key, {"due": now + (timedelta(0) if close else wait), "answer": text, "cancelled": False, "close": kind,
                                              "visto": (lc or {}).get("visto", 0)})
            if job["cancelled"]:
                continue
            p["autoAt"], p["autoAnswer"] = job["due"].isoformat(), job["answer"]
            if now >= job["due"]:
                due.append(p)
        for key in [k for k in _scheduled if k not in live]:
            _scheduled.pop(key)
    return due


def _close_end(p):
    """De perto: a sessão parou e só falta o que é seu, ou o objetivo foi atingido."""
    return p.get("source") == "fechamento" or (p.get("source") == "proximo" and p.get("yours"))


def forget_scheduled(session_id):
    """Reavaliar: a resposta agendada com a leitura velha sai; a próxima volta agenda a da leitura nova. Cancelada continua cancelada."""
    with _lock:
        for key in [k for k, job in _scheduled.items() if k[0] == session_id and not job["cancelled"]]:
            _scheduled.pop(key)


def cancel(session_id, since):
    """Você cancelou no app: essa pergunta fica com você."""
    with _lock:
        job = _scheduled.get((session_id, since))
        if not job:
            return False
        job["cancelled"] = True
        return True


def answer_auto(p, list_fn=None, send_fn=None, now=None):
    """Digita a resposta agendada pelo mesmo answer.send (que confere escopo, turno, tela e caixa). Devolve a linha."""
    key = (p["sessionId"], p.get("since"))
    with _lock:
        job = _scheduled.get(key)
        if not job or job["cancelled"] or key in _load_auto():
            return None
    close = job.get("close")
    nudge = p.get("source") == "proximo" and close not in {"fim", "loop"}
    rule = (p.get("rule") or {}) if job.get("ruleId") else {}
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto",
           "what": "deperto-parcial" if close == "parcial" else "deperto-fim" if close == "fim" else "deperto-loop" if close == "loop" else "regra" if rule else "nudge" if nudge else "answer",
           "sessionId": p["sessionId"], "session": p.get("name"), "since": p.get("since"), "ask": p.get("question"),
           "answer": job["answer"], "rule": CLOSE_PART_RULE if close == "parcial" else CLOSE_END_RULE if close == "fim" else CLOSE_LOOP_RULE if close == "loop" else f"instrução sua: {rule['quando']}" if rule
           else CLOSE_RULE if close else NUDGE_RULE if nudge
           else CLOSE_ASK_RULE if p.get("deperto") and not (p.get("jarbas") or {}).get("safe") else AUTO_RULE}
    if rule:
        row["ruleId"] = job["ruleId"]
    if nudge:
        row["progress"] = _progress(p)
    agent = next((a for a in (list_fn or sessions.list_sessions)() if a.get("sessionId") == p["sessionId"]), None)
    try:
        if close in {"fim", "loop", "parcial"} or (rule and not rule.get("label")):
            (send_fn or answer.send)(p, agent, text=job["answer"] + ("" if close == "parcial" else NUDGE_GUARD), auto=True)
        elif nudge:
            (send_fn or answer.send)(p, agent, text=job["answer"] + NUDGE_GUARD, auto=True)
        else:
            (send_fn or answer.send)(p, agent, label=job["answer"], auto=True)
        row["ok"] = True
    except answer.Refused as exc:
        row.update(ok=False, error=str(exc))
    if not _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row):
        return None
    if row["ok"] and p.get("deperto"):
        if close == "fim":
            deperto.note(p["sessionId"], "Só falta o que é seu → mandou os pedidos do fim", kind="fim", now=now)
        elif close == "parcial":
            deperto.note(p["sessionId"], f"“{str(p.get('question') or '')[:80]}” → respondeu as outras decisões; isso ficou com você",
                         kind="resposta", now=now)
        elif close == "loop":
            deperto.note(p["sessionId"], f"Loop acabou cedo → pediu mais uma rodada ({(p.get('loopCheck') or {}).get('resumo', '')})",
                         kind="loop", now=now, visto=job.get("visto", 0))
        else:
            deperto.note(p["sessionId"], f"“{str(p.get('question') or '')[:80]}” → seguiu rumo ao objetivo", kind="resposta", now=now)
    return row


LOGIN_RULE = "parou pedindo login numa tela local → entra pela extensão, com o login do ~/.jarbas/.env ou a senha salva no Chrome"
_login_tried = {}  # (sessionId, since) → hora da última tentativa nesta execução


LOGIN_TELL_RULE = "de perto: o login falhou → conta o erro para a sessão investigar e corrigir"


def login_tell_text(host, error):
    """De perto: a sessão não fica parada esperando um login que não entra; recebe o erro e vai atrás da causa."""
    err = " ".join(str(error or "").split())[:300]
    return (f"Tentei entrar em {host} com o login do ~/.jarbas/.env e não deu: {err} Não espere por mim: o login "
            f"quebrado é um defeito a investigar. Veja o log do backend (srv logs), ache a causa, corrija e confira que o login "
            f"entra; depois siga com o objetivo.")


def login_failures(key):
    """As tentativas de login que falharam nessa parada ([{"at", "error"}]); [] se não houve ou se já foi tratada."""
    out = []
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return out
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("mode") != "auto" or (d.get("sessionId"), d.get("since")) != key:
            continue
        if d.get("what") != "login" or d.get("ok"):
            return []
        out.append({"at": d.get("at"), "error": d.get("error") or ""})
    return out


def _login_fails(key):
    """Horas das tentativas de login que falharam nessa parada; None se ela já foi tratada de outro jeito."""
    fails = []
    for raw in LOG.read_text().splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("mode") != "auto" or (d.get("sessionId"), d.get("since")) != key:
            continue
        if d.get("what") != "login" or d.get("ok"):
            return None
        fails.append(_ts(d.get("at")))
    return [f for f in fails if f]


def logins(state, now=None):
    """As sessões paradas pedindo login num host local, com a extensão ligada.

    Uma tentativa por parada; se falhar, tenta de novo (o defeito pode ter sido corrigido, o .env criado) até o
    total de "loginTentativas", com "loginIntervalo" minutos entre elas. Desligado nos ajustes: nenhuma."""
    now = now or datetime.now(timezone.utc)
    out = []
    if not ajustes.get("login"):
        return out
    tries, wait_s = ajustes.get("loginTentativas"), ajustes.get("loginIntervalo") * 60
    with _lock:
        done = _load_auto()
        for p in state.get("pending", []):
            if not (p.get("login") or {}).get("ready"):
                continue
            key = (p["sessionId"], p.get("since"))
            last = [_login_tried[key]] if key in _login_tried else []
            if key in done:
                fails = _login_fails(key)
                err = (login_failures(key) or [{}])[-1].get("error", "") if fails else ""
                if fails and (p.get("deperto") or login.SCREEN_SAID in err):
                    # o app respondeu com erro (ou de perto): em vez de esperar você, conta o erro para a sessão (uma vez)
                    out.append({**p, "loginTell": err})
                    continue
                if not fails or len(fails) >= tries:
                    continue
                last += fails
                p = {**p, "loginRetry": True}
            elif last:  # já tentada nesta execução (ou ainda em curso)
                continue
            if last and (now - max(last)).total_seconds() < wait_s:
                continue
            _login_tried[key] = now
            out.append(p)
    return out


def login_now(p, list_fn=None, sign_fn=None, send_fn=None, now=None):
    """Entra na tela pelo Chrome e avisa a sessão ("Loguei em X. Pode seguir."). Devolve a linha gravada (sem senha), ou None."""
    lg = p["login"]
    agent = next((a for a in (list_fn or sessions.list_sessions)() if a.get("sessionId") == p["sessionId"]), None)
    if p.get("loginTell") is not None:  # de perto: em vez de esperar você, conta o erro para a sessão
        if not scope.acts(agent):
            return None
        row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "what": "login-aviso", "host": lg["host"],
               "sessionId": p["sessionId"], "session": p.get("name"), "since": p.get("since"), "ask": p.get("question"),
               "answer": login_tell_text(lg["host"], p["loginTell"]), "rule": LOGIN_TELL_RULE}
        item = {"sessionId": p["sessionId"], "name": p.get("name"), "since": p.get("since"), "answerable": True,
                "source": "texto", "options": []}
        try:
            (send_fn or answer.send)(item, agent, text=row["answer"] + NUDGE_GUARD, auto=True)
            row["ok"] = True
        except answer.Refused as exc:
            row.update(ok=False, error=str(exc))
        if not _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row, again=True):
            return None
        if row["ok"]:
            deperto.note(p["sessionId"], f"Login em {lg['host']} falhou → contou o erro para a sessão corrigir", kind="resposta", now=now)
        return row
    if scope.load().get("paused") or not agent or not scope.acts(agent):
        return None
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "what": "login", "host": lg["host"],
           "sessionId": p["sessionId"], "session": p.get("name"), "since": p.get("since"), "ask": p.get("question"),
           "rule": LOGIN_RULE}
    try:
        how = (sign_fn or login.sign_in)(lg)
        row["answer"] = (f"Loguei em {lg['host']} no Chrome." if how == "logou" else f"{lg['host']} já está logado no Chrome.") + \
            " Se a sua aba ainda mostra o login, recarregue a página e pode seguir."
        item = {"sessionId": p["sessionId"], "name": p.get("name"), "since": p.get("since"), "answerable": True,
                "source": "texto", "options": []}
        try:
            (send_fn or answer.send)(item, agent, text=row["answer"], auto=True)
            row["ok"] = True
        except answer.Refused as exc:
            row.update(ok=False, error=f"Loguei, mas não consegui avisar a sessão: {exc}")
    except login.Failed as exc:
        row.update(ok=False, answer="", error=str(exc))
    return row if _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row, again=bool(p.get("loginRetry"))) else None


_quota_warned = {"held": False}


def quota_crossed(q):
    """True uma vez, quando a cota passa do limite (para avisar no celular); volta a valer quando ela cai."""
    held = bool(quota.held(q))
    crossed = held and not _quota_warned["held"]
    _quota_warned["held"] = held
    return crossed
