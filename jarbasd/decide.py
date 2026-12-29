"""Jarbas decide, por enquanto só em sombra: registra o que responderia e depois compara com o que você respondeu."""
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from . import ajustes, answer, deperto, goals, i18n, login, pedidos, quota, regras, scope, servers, sessions
from .classify import HOME
from .locales import pt_BR

LOG = HOME / "decisions.jsonl"
RETRY_ERRORS = {"server_error"}  # conexão caiu; limite de uso e login não melhoram com "continua"
# trava extra além do julgamento do Haiku: isso nunca é decidido pelo Jarbas
NEVER = re.compile(r"commit|push|deploy|merge|rebase|apag|delet|remov|drop|produ[çc]|\bprod\b|force|publica|\btags?\b|"
                   r"envi(?:[ao]|ar|ou|ando)\b|e-?mail|whatsapp|mensage|\bpag(ar|amento)|cobr|senha|login|logar|logu|reconect|token|migra|"
                   r"\bsend|\bpublish|\bmessag|\bpay\b|payment|\bbilling|\bcharg|password|sign[- ]?in", re.I)
# "sigo sem commit" não autoriza commit: tira as menções negadas antes da trava
NEGATED = re.compile(r"\b(sem|n[ãa]o|nada de|nada (?:é|ser[áa]|vai ser|foi)|nenhum|antes de qualquer|"
                     r"without|no|not|never|nothing|none|don'?t|doesn'?t|won'?t|before any)\s+(\w+\s+){0,2}?"
                     r"(commit|push|deploy|merge|apag|delet|produ[çc])\w*", re.I)
# o que o app marca e pede segundo clique: apagar, ir para produção, sair desta máquina (commit local não entra)
RISKS = (("apaga", re.compile(r"apag|delet|remov|\bdrop\b|force|exclu", re.I)),
         ("producao", re.compile(r"deploy|produ[çc]|\bprod\b|migra", re.I)),
         ("remoto", re.compile(r"push|merge|publica|publish|envi(?:[ao]|ar|ou|ando)\b|\bsend|e-?mail|whatsapp|mensage|messag", re.I)))


_RISK_VERB = r"(?:commit|push|deploy|merge|apag|delet|produ[çc]|publi|envi|send|remov|drop)\w*"
# "nothing is committed or pushed", "não commita nem dá push": a negação vale para a lista inteira
_RISK_NEG = re.compile(rf"\b(?:sem|n[ãa]o|nada(?: (?:é|ser[áa]|vai ser|foi))?|nenhum|nunca|nem|without|not|never|nothing(?: is| was| will be| gets)?|"
                       rf"none|don'?t|doesn'?t|won'?t|cannot|can'?t)\s+(?:\w+\s+){{0,2}}?{_RISK_VERB}"
                       rf"(?:\s*,?\s*(?:or|nor|nem|ou|e|and)\s+(?:\w+\s+){{0,2}}?{_RISK_VERB})*", re.I)


def risk_of(text):
    """'apaga' | 'producao' | 'remoto' | '' para o texto de uma resposta, sem contar o que vem negado ("sem push")."""
    t = _RISK_NEG.sub(" ", text or "")
    return next((k for k, rx in RISKS if rx.search(t)), "")


RETRY_TEXT = "continue"
RETRY_ASK = "Claude's reply dropped midway (connection error)."
_RETRY_RULE = "connection error → continue"
RETRY_SPAN_S = 1800            # as tentativas contam nesta janela; passou do teto, avisa você
CLOSE_RETRIES = 10             # de perto: retoma na hora, até 10 vezes em 30 min
CLOSE_PER_HOUR = 20            # de perto: teto de próximos passos por hora (o normal é empurroHora)
_CLOSE_RULE = "watching closely → sends your instruction and the next step"
_CLOSE_ASK_RULE = "watching closely: asked for confirmation → follows what Claude recommended"
_CLOSE_END_RULE = "watching closely: only your part is left → sends the end-of-goal requests"
_CLOSE_LOOP_RULE = "watching closely: the loop ended early → pushes for one more round"
_CLOSE_PART_RULE = "watching closely: the question mixes decisions and something of yours → answers the decisions and leaves the rest with you"
_PART_TAIL = " The rest (whatever touches commit, push, delete, production or messages) stays with me: do not do it now, carry on with what you can and ask me at the end."
REC = re.compile(r"\s*\((recomendad[oa]|recommended)\)", re.I)
YES = {"sim", "s", "vai", "pode", "segue", "seguir", "continua", "continue", "ok", "faz", "bora", "manda", "isso", "yes",
       "y", "yep", "sure", "go", "proceed", "okay"}
_lock = threading.Lock()
_logged = None
_auto = None  # erros que o Jarbas já tentou retomar de verdade (a sombra não conta: ligar a chave retoma o que está aberto)
_outcomes = None  # veredito já julgado, guardado em disco: a resposta some da janela lida em sessão grande
ERRADAS = HOME / "contestadas.json"  # as respostas automáticas que você marcou como erradas no Feito
VERDICTS = HOME / "vereditos.json"
_AUTO_RULE = "simple decision: safe and same as Claude's recommendation"
_NUDGE_RULE = "stopped before the goal → sends the safe next step"
_NUDGE_GUARD = " If you run into commit, push or anything that depends on me, stop and ask me."
_STUCK_RULE = "the goal stopped moving → tells the session and stops sending next steps"
_STUCK_TEXT = ("You got {n} next steps and the goal did not move. Stop here and tell me in up to 3 sentences what is blocking it "
               "and what you need from me.")
REDO_TRIES = 3     # ação que não pegou por motivo passageiro: até 3 vezes
REDO_WAIT_S = 120  # uma a cada 2 min
_cancelou = set()  # (sessionId, since) que você cancelou com o envio já no terminal: se não entrar, não tenta de novo
_redo_tried = {}   # (sessionId, since) → hora da última tentativa nesta execução
_scheduled = {}  # (sessão, since) -> {"due", "answer", "cancelled"}


def __getattr__(name):  # o texto no idioma de agora, para quem lê a constante de fora (testes)
    if name == "RETRY_RULE":
        return i18n.t(_RETRY_RULE)
    if name in {"CLOSE_RULE", "CLOSE_ASK_RULE", "CLOSE_END_RULE", "CLOSE_LOOP_RULE", "CLOSE_PART_RULE", "AUTO_RULE", "NUDGE_RULE", "LOGIN_RULE", "LOGIN_TELL_RULE"}:
        return i18n.t(globals()["_" + name])
    if name == "PART_TAIL":
        return i18n.t(_PART_TAIL)
    if name == "NUDGE_GUARD":
        return i18n.t(_NUDGE_GUARD)
    raise AttributeError(name)


def _is_retry_rule(rule):
    """O "continua" gravado no log vale em qualquer idioma em que foi escrito."""
    return rule in {_RETRY_RULE, pt_BR.TEXTS.get(_RETRY_RULE, _RETRY_RULE), i18n.t(_RETRY_RULE)}


# resposta que não responde: pergunta que pede algo que só você sabe nunca vai para o Age
NON_ANSWER = re.compile(r"\b(ainda )?n[ãa]o sei\b|\bdepois (eu )?(vejo|digo|confiro)\b|\bvou ver\b|\bpreciso (ver|conferir)\b|^outr[ao]s?\b|"
                        r"\b(still )?(don'?t|do not) know\b|\bnot sure\b|\b(i'?ll|let me|i will) (see|check|tell)\b|"
                        r"\bneed to (see|check)\b|^(other|another)\b", re.I)
# ampliar teto, limite ou orçamento que você fixou: o Jarbas amplia no máximo uma vez por sessão
CAP_RAISE = re.compile(r"\b(ampli|aument|estend|sub[oi]|elev)\w*\b.{0,60}?\b(teto|limite|m[áa]ximo|ciclos|tentativas|rodadas|or[çc]amento|budget)|"
                       r"\b(rais|increas|extend|expand|bump|lift)\w*\b.{0,60}?\b(cap|limit|max|maximum|cycles|attempts|rounds|budget)", re.I | re.S)


def gate(question, choice, claude, session_id=None):
    """A trava fixa antes de o Jarbas responder sozinho (vale para a sombra, o Age e o replay).
    "" = pode; senão o motivo. claude = a opção recomendada pelo Claude ({"label", "effect"})."""
    if not claude or _norm(choice) != _norm(claude.get("label")):
        return i18n.t("Jarbas did not pick what Claude recommended")
    if NEVER.search(NEGATED.sub(" ", " ".join([question or "", choice or "", claude.get("effect") or ""]))):
        return i18n.t("touches something that is yours")
    if NON_ANSWER.search(choice or ""):
        return i18n.t("the question asks for something only you know")
    if session_id and CAP_RAISE.search(question or "") and _raised_cap(session_id):
        return i18n.t("Jarbas already raised a limit in this session; the next raise is yours")
    return ""


def dialog_pick(p):
    """Diálogo de várias respostas: as recomendadas pelo Claude, se o Jarbas concorda e todas passam pela trava.
    ([{labels, text}], "") ou (None, motivo). Várias perguntas ficam com você: o Haiku dá uma escolha só por diálogo,
    então não dá para saber se ele concorda com cada uma."""
    if len(p["questions"]) > 1:
        return None, i18n.t("several questions in one dialog: they are yours")
    q, choice = p["questions"][0], (p.get("jarbas") or {}).get("choice")
    recs = [o for o in q["options"] if o.get("recommended")][: None if q.get("multi") else 1]
    if not recs:
        return None, i18n.t("Claude did not mark a recommended option")
    if not any(_norm(choice) == _norm(o["label"]) for o in recs):
        return None, i18n.t("Jarbas did not pick what Claude recommended")
    for o in recs:
        why = gate(q["question"], o["label"], o, p["sessionId"])
        if why:
            return None, why
    return [{"labels": [o["label"] for o in recs], "text": ""}], ""


def partial_answer(p):
    """De perto, pergunta que mistura decisões com algo seu: a resposta só das decisões, com o aviso do que fica com você.
    "" se não há parte segura (a mesma trava fixa vale para o texto que o Haiku escreveu)."""
    part = (p.get("partial") or "").strip()
    if not part or not p.get("deperto") or NEVER.search(NEGATED.sub(" ", part)) or NON_ANSWER.search(part):
        return ""
    return part + i18n.t(_PART_TAIL)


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
                        "ask": i18n.t(RETRY_ASK), "answer": i18n.t(RETRY_TEXT), "rule": i18n.t(_RETRY_RULE)})
    for p in state.get("pending", []):
        if p.get("rule"):  # instrução sua: ela decide, com as próprias travas em rule_check()
            r = p["rule"]
            if r.get("agente") and not r.get("answer"):
                continue  # bot rodando, esperando vaga, com erro ou deixou com você: nada sai desta parada
            out.append({"sessionId": p["sessionId"], "session": p["name"], "since": p["since"], "ask": p["question"],
                        "answer": r["answer"], "source": p["source"], "rule": i18n.t("your instruction: {when}", when=r["quando"]), "ruleId": r["id"]})
            if not r.get("sombra"):
                continue  # em sombra ela só registra o que faria: a resposta segura de sempre continua valendo
        j = p.get("jarbas") or {}
        choice = j.get("choice")
        claude = next((o for o in p.get("options", []) if o.get("recommended")), None)
        # de perto: você delegou "seguir sem perguntar", então o "é seu" do Haiku não segura; a trava fixa (gate) continua
        close = p.get("deperto") and not j.get("safe")
        if not (p.get("answerable") and (j.get("safe") or close)):
            continue
        if p.get("questions"):  # várias perguntas ou várias respostas: as recomendadas de cada uma, todas pela trava
            picks, _ = dialog_pick(p)
            if picks:
                out.append({"sessionId": p["sessionId"], "session": p["name"], "since": p["since"], "ask": p["question"],
                            "answer": "; ".join(", ".join(a["labels"]) for a in picks), "answers": picks, "source": p["source"],
                            "rule": i18n.t(_CLOSE_ASK_RULE if close else "safe and same as Claude's recommendation")})
            continue
        # de perto e a pergunta junta decisões com algo seu: responde as decisões e avisa o resto (why_not segue a mesma regra)
        part = partial_answer(p)
        if not part and gate(p.get("question"), choice, claude, p["sessionId"]):
            continue
        out.append({"sessionId": p["sessionId"], "session": p["name"], "since": p["since"], "ask": p["question"],
                    "answer": part or claude["label"], "source": p["source"], **({"close": "parcial"} if part else {}),
                    "rule": i18n.t(_CLOSE_PART_RULE if part else _CLOSE_ASK_RULE if close else "safe and same as Claude's recommendation")})
    erradas = contestadas()
    return [d for d in out if d.get("ruleId") or not _errada(d["ask"], d["answer"], erradas)] if erradas else out  # a instrução já voltou para a sombra, e lá ela se prova de novo


def contestadas():
    """{"sessão|at": {ask, answer, ruleId?, antes?}}"""
    try:
        lidas = json.loads(ERRADAS.read_text())
    except (OSError, ValueError):
        return {}
    return {k: e for k, e in lidas.items() if isinstance(e, dict)} if isinstance(lidas, dict) else {}


def _errada(ask, texto, erradas=None):
    """Você já marcou como errada esta mesma resposta para uma pergunta parecida (metade das palavras ou mais em comum)."""
    palavras = lambda s: {w for w in _norm(s).split() if len(w) > 2}
    q = palavras(ask)
    for e in (contestadas() if erradas is None else erradas).values():
        o = palavras(e.get("ask"))
        if _norm(e.get("answer")) == _norm(texto) and (o == q or len(o & q) * 2 >= len(o | q) > 0):
            return True
    return False


def errado(session_id, at, desfazer=False):
    """"Errado" no Feito: esta resposta automática não devia ter saído. desfazer: foi engano seu."""
    key = f"{session_id}|{at}"
    with _lock:
        todas = contestadas()
        if desfazer == (key not in todas):
            return  # segundo toque
        if desfazer:
            e = todas.pop(key)
            outra = next((x for x in todas.values() if e.get("antes") and x.get("ruleId") == e["ruleId"]), None)
            if outra:  # a instrução ainda tem outra resposta errada: segue na sombra até você desfazer a última
                outra["antes"] = e["antes"]
            elif e.get("antes"):
                regras.desfaz_errou(e["ruleId"], e["antes"])
        else:
            d = next((d for d in _auto_rows(session_id) if d.get("at") == at), None)
            if not d or not d.get("ok") or not d.get("answer") or d.get("what") not in {"answer", "nudge", "regra"}:  # retomada de queda e login não são opinião
                raise ValueError(i18n.t("That answer is no longer in the log."))
            antes = regras.errou(d["ruleId"], {"sessionId": session_id, "answer": d["answer"][:300]}) if d.get("ruleId") else None
            todas[key] = {"ask": d.get("ask") or "", "answer": d["answer"], **({"ruleId": d["ruleId"]} if d.get("ruleId") else {}), **({"antes": antes} if antes else {})}
        tmp = ERRADAS.with_suffix(".tmp")
        tmp.write_text(json.dumps(todas, ensure_ascii=False))
        tmp.replace(ERRADAS)
        _shadow_cache["key"] = _rule_cache["key"] = None  # a conta velha promoveria a instrução de novo


SKIPS = HOME / "recusas.jsonl"  # por que o Jarbas não respondeu sozinho (fora do decisions.jsonl: lá cada linha conta como decisão)
_skipped = None
ATTENTION = {"circulo": "going in circles", "contexto": "context full", "fechamento": "goal reached"}


def why_not(p, on=(), hold=None):
    """Por que o Jarbas não responde esta pendência sozinho. "" = responderia, ou é um caso com caminho próprio."""
    if p.get("source") in {"proximo", "login", "regra"} or p.get("rule"):
        return ""  # empurrão, login e instrução sua têm as próprias travas e o próprio registro
    if p.get("login"):
        return i18n.t("asks for login: goes through automatic login")
    if not p.get("answerable"):
        return i18n.t("can only be answered in the terminal")
    if p.get("source") in ATTENTION:
        return i18n.t("{what}: this notice is always yours", what=i18n.t(ATTENTION[p["source"]]))
    j = p.get("jarbas") or {}
    if not p.get("read", True):
        return ""  # o Haiku ainda não leu: o motivo vem na próxima volta
    if not j.get("safe") and not p.get("deperto"):
        return i18n.t("the Haiku judged it is yours") + (f" ({p['why']})" if p.get("why") else "")
    claude = next((o for o in p.get("options", []) if o.get("recommended")), None)
    if p.get("questions"):
        reason = dialog_pick(p)[1]
    elif not claude:
        return i18n.t("Claude did not mark a recommended option")
    else:
        reason = gate(p.get("question"), j.get("choice"), claude, p["sessionId"])
    if reason and not partial_answer(p):
        return reason
    if claude and _errada(p.get("question"), claude["label"]):
        return i18n.t("you marked this answer as wrong before")
    if p["sessionId"] not in on:
        return i18n.t("session on {level}, not on Age", level=p.get("level") or "Avisa")
    if hold:
        return i18n.t("high quota: nothing on its own")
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
            n += _is_retry_rule(d.get("rule")) or not (only_retry or d.get("what"))  # com "what" é próximo passo, instrução ou login: não é queda
    return n


def retry_now(s, on, now=None):
    """Reavaliar pediu: se essa sessão está parada por erro de conexão, retoma já, sem a espera (o teto vale).
    on: a chave "Retomar depois de erro de conexão"."""
    now = now or datetime.now(timezone.utc)
    if not on or s.get("apiError") not in RETRY_ERRORS or s.get("scope") != "atua" or not s.get("since"):
        return None
    waits = ajustes.get("retryEsperas")
    if _recent_retries(s["sessionId"], now) >= len(waits):
        return {"ok": False, "error": i18n.t("I already tried {n} times in 30 min. Resume it yourself.", n=len(waits))}
    return retry(s, now=now)


def retry_due(state, retry, now=None):
    """(retomar agora, desistir e avisar): sessões paradas por erro de conexão onde o Jarbas atua.
    De perto: retoma mesmo com a chave desligada, sem a espera escalonada, até CLOSE_RETRIES em 30 min."""
    if not retry and not any(s.get("deperto") for s in state.get("sessions", [])):
        return [], []
    now = now or datetime.now(timezone.utc)
    due, give_up = [], []
    waits = ajustes.get("retryEsperas")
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
           "session": s["name"], "since": s["since"], "ask": i18n.t(RETRY_ASK), "answer": i18n.t(RETRY_TEXT), "rule": i18n.t(_RETRY_RULE)}
    agent = next((a for a in list_fn() if a.get("sessionId") == s["sessionId"]), None)
    item = {"sessionId": s["sessionId"], "name": s["name"], "since": s["since"], "answerable": True, "source": "texto", "options": [],
            "vale": lambda: bool(scope.load().get("retry") or deperto.get(s["sessionId"]))}
    try:
        send_fn(item, agent, text=i18n.t(RETRY_TEXT), auto=True)
        row["ok"] = True
    except answer.Refused as exc:
        if getattr(exc, "code", "") == "mudou":  # você desligou a retomada enquanto ela esperava a vez
            return None
        row.update(ok=False, error=str(exc))
    if row["ok"] and s.get("deperto"):
        deperto.note(s["sessionId"], i18n.t("Connection error → continue, right away"), kind="retomada", now=now)
    # grava depois de tentar: o envio já recusa repetir o mesmo erro (answers.jsonl), então a corrida não digita duas vezes
    return row if _claim(s, row) else None


def give_up(s, now=None):
    """Passou do teto: grava uma vez e devolve a linha para o servidor avisar no celular."""
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "sessionId": s["sessionId"],
           "session": s["name"], "since": s["since"], "ask": i18n.t(RETRY_ASK), "answer": "", "rule": i18n.t(_RETRY_RULE),
           "ok": False, "gaveUp": True,
           "error": i18n.t("It dropped {n} times in 30 min. Resume it yourself.", n=CLOSE_RETRIES if s.get("deperto") else len(ajustes.get("retryEsperas")))}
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
        if re.match(rf"^((op[çc][ãa]o|option)\s+)?{r}\b(?!\s+\w)", a) or re.match(rf"^{r}\s", a) or re.search(rf"\b(op[çc][ãa]o|option)\s+{r}\b", a):
            return "igual"
        line = next((l for l in (claude_text or "").splitlines()
                     if re.match(rf"^\s*[*_]*\(?{r}[.):\-]", l, re.I)), "")
        words = [w for w in a.split() if len(w) >= 3]
        return "igual" if line and words and all(w in _norm(line) for w in words) else "diferente"
    if r and len(r) <= 40 and a.split()[:1] and r.split()[0] in YES:
        if a.split()[0] in YES:
            return "igual"
        q = _norm(ask)
        if all(w in YES for w in r.split()) and q and " ou " not in f" {q} " and " or " not in f" {q} " and not re.match(r"(n[ãa]o|nao|ainda|espera|para|pare|no|not|don'?t|wait|stop|hold|still|yet)\b", a):
            return "igual"  # sim/não sem alternativa e o Jarbas não segurou: os dois mandam seguir
    return "diferente"


ESCOLHA = re.compile(r"\b(?:ou|or)\b(?!\s+(?:n[ãa]o|not|algo|something|mais|more)\b)|^\W*(?:qual|quais|which)\b", re.I)


def _alternativas(ask):
    """A última pergunta do texto oferece alternativas? "10 ou 12 testes. Posso seguir?" e "Sigo ou não?" são sim ou não."""
    perguntas = re.findall(r"[^.!?\n]*\?", ask or "")
    return bool(perguntas and ESCOLHA.search(perguntas[-1]))


def _sua(d, res):
    """Escolha entre alternativas ("A ou B?", "Qual proposta?") é sua: acertar ou errar nela não ensina nada, fica fora da conta."""
    if res and res.get("verdict") in ("igual", "diferente") and d.get("source") != "ask" and _alternativas(d.get("ask") or d.get("question")):
        return {**res, "verdict": "escolha"}
    return res


def known_outcome(d):
    """O veredito já guardado dessa parada, sem ler transcript nem chamar o Haiku (para listas na tela)."""
    outcome_cache = _outcomes if _outcomes is not None else (json.loads(VERDICTS.read_text()) if VERDICTS.exists() else {})
    return _sua(d, outcome_cache.get(f"{d.get('sessionId')}|{d.get('since')}"))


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
        return _sua(d, _outcomes[key])
    typed = _typed_by_jarbas(d.get("sessionId"), d.get("since"))
    if typed is not None:  # o Age respondeu essa parada: não há resposta sua para comparar
        return {"reply": typed[:200], "verdict": "auto"}
    path = sessions.transcript_path(d.get("sessionId"))
    reply, before = _reply_after(path, d.get("since") or "", d.get("source")) if path else (None, "")
    if reply is None:
        return {"reply": None, "verdict": "pendente"}
    verdict = judge(d.get("answer"), reply, before, d.get("ask") or "")
    if d.get("ruleId") and _norm(d.get("answer")) != _norm(reply) and (d.get("source") == "proximo" or d.get("source") == "regra" and verdict == "igual"):
        verdict = "neutro"  # o seu "pode seguir" foi para o que a sessão disse, não para a instrução: não a prova (o "Mandar" envia o texto dela)
    res = {"reply": reply[:200], "verdict": verdict}
    with _lock:
        _outcomes[key] = res
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = VERDICTS.with_suffix(".tmp")
        tmp.write_text(json.dumps(_outcomes, ensure_ascii=False))
        tmp.replace(VERDICTS)
    return _sua(d, res)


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
    rows, erradas = [], contestadas()
    for raw in LOG.read_text().splitlines()[-SHADOW_SCAN:]:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        errada = f"{d.get('sessionId')}|{d.get('at')}" in erradas
        if errada or d.get("mode") == "sombra" and not _is_retry_rule(d.get("rule")):
            rows.append({**d, "errada": errada})
    seen = {}
    for d in rows:
        o = {"verdict": "diferente"} if d["errada"] else outcome(d)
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


def rule_check(p, now=None, tentativa=False):
    """Pode mandar a instrução sua sozinho? "" se pode; senão o motivo. As travas do empurrão valem aqui também."""
    now = now or datetime.now(timezone.utc)
    r = p["rule"]
    if NEVER.search(NEGATED.sub(" ", " ".join([p.get("question") or "", r.get("answer") or ""]))):
        return i18n.t("the instruction touches something that is yours")
    rows = [d for d in _auto_rows(p["sessionId"]) if not (tentativa and d.get("since") == p.get("since"))]
    if rows and rows[-1].get("ruleId") == r["id"]:
        return i18n.t("the instruction was already used at the previous stop; this one is yours")
    per_hour = ajustes.get("empurroHora")
    recent = [d for d in rows if d.get("what") in {"nudge", "regra"} and d.get("ok") and _ts(d.get("at"))
              and (now - _ts(d["at"])).total_seconds() < 3600]
    if len(recent) >= per_hour:
        return i18n.t("I already sent {n} messages on my own in the last hour", n=per_hour)
    return ""


_rule_cache = {"key": None, "at": 0.0, "out": {}}


def rule_stats(now=None):
    """Por instrução: {"usos", "iguais", "diferentes", "ultimo", "casou"}. Usos = mandada de verdade; iguais = em sombra,
    você fez igual. O log só alimenta: a conta fica guardada na instrução (regras.fold) e não some se o log zerar."""
    now = now or time.time()
    try:
        size = LOG.stat().st_size
    except OSError:
        size = -1
    c = _rule_cache
    if c["key"] == size and now - c["at"] < 60:
        return c["out"]
    events = []
    for raw in (LOG.read_text().splitlines() if size >= 0 else []):
        if '"ruleId"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        key, kind = f"{d.get('mode')}|{d.get('sessionId')}|{d.get('since') or d.get('at')}", None
        if d.get("mode") == "auto" and d.get("ok"):
            kind = "usos"
        elif d.get("mode") == "sombra":
            kind = {"igual": "iguais", "diferente": "diferentes"}.get(outcome(d)["verdict"])
        events.append((d["ruleId"], key, kind, d.get("at")))
    out = regras.fold(events)
    c.update(key=size, at=now, out=out)
    return out


RULE_PROMOTE = 3


def promote_rules():
    """As instruções em sombra que você confirmou 3 vezes passam a valer. Devolve os ids promovidos.
    As que o Jarbas criou ficam esperando 1 toque seu (Ligar), mesmo com as 3 iguais."""
    stats = rule_stats()
    return [r["id"] for r in regras.load()
            if r.get("sombra") and r.get("origem") != "jarbas" and not r.get("agente")  # bot com agente: só pelo "Passar a agir"
            and stats.get(r["id"], {}).get("iguais", 0) >= RULE_PROMOTE and regras.promote(r["id"])]


def nudge_check(p, now=None):
    """Pode mandar o próximo passo sozinho? "" se pode; senão o motivo. Marca p["stuck"] se o objetivo parou de andar."""
    now = now or datetime.now(timezone.utc)
    if p.get("yours") or NEVER.search(NEGATED.sub(" ", p.get("proposal", ""))):
        return i18n.t("the next step depends on you")
    if any(_errada(p.get("question"), x) for x in (p.get("proposal"), p.get("deperto") and deperto.step_text(p["deperto"], p.get("proposal"))) if x):
        return i18n.t("you marked this answer as wrong before")
    rows = _nudges(p["sessionId"])
    recent = [d for d in rows if _ts(d.get("at")) and (now - _ts(d["at"])).total_seconds() < 3600]
    stall, per_hour = ajustes.get("empurroParada"), ajustes.get("empurroHora")
    if p.get("deperto"):  # de perto insiste mais, mas ainda tem teto
        stall, per_hour = max(stall, 5), CLOSE_PER_HOUR
    last = rows[-stall:]
    if len(last) == stall and all(d.get("progress") == _progress(p) for d in last):
        p["stuck"] = True
        return i18n.t("I sent {n} next steps and the goal did not move", n=stall)
    if len(recent) >= per_hour:
        return i18n.t("I already sent {n} next steps in the last hour", n=per_hour)
    return ""


def _marca(key, novo, opcao=False):
    """A resposta agendada desta parada. A instrução ou o objetivo mudou no minuto do aviso: vale a de agora, com aviso novo.
    opcao: a escolha de uma opção fica a do aviso que você viu, mesmo que uma releitura prefira outra (Reavaliar solta)."""
    job = _scheduled.get(key)
    if job and not job["cancelled"] and not job.get("indo") and (job.get("mudou") or any(job.get(k) != novo.get(k) for k in (("ruleId", "close") if opcao else ("answer", "ruleId", "close")))):
        novo = {**novo, "trocou": True}  # o celular ainda diz o texto de antes
        _scheduled.pop(key)
    return _scheduled.setdefault(key, novo)


def trocadas(state):
    """As paradas cujo "vou responder X" mudou depois do aviso e ainda esperam o minuto: pedem aviso novo, uma vez."""
    with _lock:
        return [p for p in state.get("pending", []) if p.get("autoAt")
                and _scheduled.get((p["sessionId"], p.get("since")), {}).pop("trocou", None) and not p.get("deperto")]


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
                for k in [k for k, job in _scheduled.items() if not job["cancelled"]]:
                    _scheduled.pop(k)
            return []
        on &= close_ids
    due, live = [], set()
    vivas = set(pending) | {(s["sessionId"], s.get("since")) for s in state.get("sessions", [])}  # a leitura pode falhar numa volta: a parada continua a mesma
    if fila := {e["sessionId"]: (e.get("espera") or {}).get("erro") for e in reversed(pedidos.queued())}:  # o seu pedido entra primeiro; um diálogo aberto seguraria a fila, então esse segue
        for p in state.get("pending", []):
            if p["sessionId"] in fila and p.get("source") != "ask":
                p["autoHeld"] = (fila[p["sessionId"]] or "").rstrip(".") or i18n.t("your fix request goes in first")
        state = {**state, "pending": [p for p in state.get("pending", []) if p["sessionId"] not in fila or p.get("source") == "ask"]}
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
                job = _marca(key, {"due": now + (timedelta(0) if p.get("deperto") else wait), "answer": d["answer"],
                                                  "cancelled": False, "ruleId": d["ruleId"]})
                if job["cancelled"]:
                    continue
                p["autoAt"], p["autoAnswer"] = job["due"].isoformat(), job["answer"]
                if now >= job["due"]:
                    due.append(p)
                continue
            if _is_retry_rule(d.get("rule")) or d["sessionId"] not in on or key in done or key not in pending or pending[key].get("login"):
                continue
            live.add(key)
            job = _marca(key, {"due": now + (timedelta(0) if pending[key].get("deperto") else wait),
                                              "answer": d["answer"], "cancelled": False, "close": d.get("close"),
                                              **({"answers": d["answers"]} if d.get("answers") else {})}, opcao=True)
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
                deperto.note(p["sessionId"], i18n.t("Loop accepted: {summary}" if ok else "Loop still with adjustments after 3 extra rounds; it stays with you: {summary}",
                                                   summary=lc["resumo"]), kind="loopok" if ok else "loopdesiste", now=now)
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
                if why and not (p.get("stuck") and not _told(p["sessionId"])):
                    p["autoHeld"] = why
                    continue
                if why:  # parou de andar: devolve para a sessão uma vez e para de empurrar ("travou" só depois dela)
                    p.pop("stuck", None)
                    text, kind = i18n.t(_STUCK_TEXT, n=max(ajustes.get("empurroParada"), 5) if close else ajustes.get("empurroParada")), "devolutiva"
                else:
                    text, kind = (deperto.step_text(close, p["proposal"]), "passo") if close else (p["proposal"], None)
            else:
                continue
            live.add(key)
            job = _marca(key, {"due": now + (timedelta(0) if close else wait), "answer": text, "cancelled": False, "close": kind,
                                              "visto": (lc or {}).get("visto", 0)})
            if job["cancelled"]:
                continue
            p["autoAt"], p["autoAnswer"] = job["due"].isoformat(), job["answer"]
            if now >= job["due"]:
                due.append(p)
        for key in [k for k in _scheduled if k not in live and not (_scheduled[k]["cancelled"] and k in vivas)]:
            _scheduled.pop(key)  # cancelada fica marcada enquanto a pergunta existir: sair e voltar à vez não a reagenda
    return due


def _told(sid):
    """Depois do último próximo passo, o Jarbas já devolveu "o objetivo não andou" para essa sessão?"""
    told = False
    for d in _auto_rows(sid):
        if d.get("what") == "nudge" and d.get("ok"):
            told = False
        elif d.get("what") == "devolutiva" and d.get("ok"):
            told = True
    return told


def _close_end(p):
    """De perto: a sessão parou e só falta o que é seu, ou o objetivo foi atingido."""
    return p.get("source") == "fechamento" or (p.get("source") == "proximo" and p.get("yours"))


def forget_scheduled(session_id):
    """Reavaliar: a resposta agendada com a leitura velha sai; a próxima volta agenda a da leitura nova. Cancelada continua cancelada."""
    with _lock:
        for key in [k for k, job in _scheduled.items() if k[0] == session_id and not job["cancelled"]]:
            if not _scheduled[key].get("digitando"):  # já no terminal: fica, para o cancelar dizer "tarde demais"
                _scheduled.pop(key)


def cancel(session_id, since, assumiu=False):
    """Você cancelou no app: essa pergunta fica com você. assumiu: só começou a responder no lugar, o bot não errou."""
    with _lock:
        job = _scheduled.get((session_id, since))
        if not job:
            return False
        if job.get("digitando"):
            _cancelou.add((session_id, since))
            return None
        job["cancelled"] = True
        rule = regras.get(job["ruleId"]) if job.get("ruleId") else None
    if rule and rule.get("bot") and rule.get("agente") and not assumiu:  # bot agindo e você cancelou: errou, volta para a sombra
        regras.demote(rule["bot"], {"sessionId": session_id, "answer": job["answer"][:300]})
    return True


def _vale(p, agent, nudge=False, rule_id=None):
    """Conferido na hora de digitar (a vez pode demorar): a sessão ainda age sozinha, e o que manda isto não foi desligado nem trocado."""
    cfg, e = scope.load(), deperto.get(p["sessionId"])
    if cfg.get("paused") or not e and (p.get("deperto") or not scope.auto_on(agent, cfg)):
        return False
    if e and (lido := p.get("deperto")) and (e.get("instrucao", ""), e.get("fim") or {}) != (lido.get("instrucao", ""), lido.get("fim") or {}):
        return False
    from . import missao  # tardio: missao importa decide
    if p["sessionId"] in missao.sessoes():  # você entregou a sessão a uma missão: só o gerente dela escreve
        return False
    if rule_id:
        r, li = regras.get(rule_id), p.get("rule") or {}
        if not r or not r.get("ligada") or r.get("sombra") or not regras.applies(r, agent, regras.project_of(agent.get("cwd"))) or li.get("id") == rule_id and "faca" in li and (r["quando"], r["faca"]) != (li["quando"], li["faca"]):
            return False
    if nudge and (not e and not ajustes.get("empurra") or "metaSua" in p and p["metaSua"] != ((goals.get(agent).get("edited") or {}).get("text") or "")):
        return False
    return goals.hidden_cards().get(p["sessionId"]) != p.get("since")


def answer_auto(p, list_fn=None, send_fn=None, now=None):
    """Digita a resposta agendada pelo mesmo answer.send (que confere escopo, turno, tela e caixa). Devolve a linha."""
    key = (p["sessionId"], p.get("since"))
    with _lock:
        job = _scheduled.get(key)
        if not job or job["cancelled"] or key in _load_auto():
            return None
        job["indo"] = True
    close = job.get("close")
    nudge = p.get("source") == "proximo" and close not in {"fim", "loop", "devolutiva"}
    rule = (p.get("rule") or {}) if job.get("ruleId") else {}
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto",
           "what": "devolutiva" if close == "devolutiva" else "deperto-parcial" if close == "parcial" else "deperto-fim" if close == "fim" else "deperto-loop" if close == "loop" else "regra" if rule else "nudge" if nudge else "answer",
           "sessionId": p["sessionId"], "session": p.get("name"), "since": p.get("since"), "ask": p.get("question"),
           "answer": job["answer"],
           "rule": i18n.t("your instruction: {when}", when=rule["quando"]) if rule and close not in {"parcial", "fim", "loop"} else i18n.t(
               _STUCK_RULE if close == "devolutiva" else _CLOSE_PART_RULE if close == "parcial" else _CLOSE_END_RULE if close == "fim" else _CLOSE_LOOP_RULE if close == "loop"
               else _CLOSE_RULE if close else _NUDGE_RULE if nudge
               else _CLOSE_ASK_RULE if p.get("deperto") and not (p.get("jarbas") or {}).get("safe") else _AUTO_RULE)}
    if rule:
        row["ruleId"] = job["ruleId"]
    if nudge:
        row["progress"] = _progress(p)
    if p.get("deperto"):
        row["deperto"] = True
    try:
        agent = next((a for a in (list_fn or sessions.list_sessions)() if a.get("sessionId") == p["sessionId"]), None)
    except BaseException:
        job["indo"] = False  # senão a instrução ou o objetivo trocado agora não trocaria mais o texto
        raise
    if close in {"fim", "loop", "parcial", "devolutiva"} or (rule and not rule.get("label")):
        kw = {"text": job["answer"] + ("" if close == "parcial" else i18n.t(_NUDGE_GUARD))}
    elif nudge:
        kw = {"text": job["answer"] + i18n.t(_NUDGE_GUARD)}
    elif job.get("answers"):
        kw = {"answers": job["answers"]}
    else:
        kw = {"label": job["answer"]}

    def vale():  # daqui em diante cancelar já não segura: até aqui, segura
        if not _vale(p, agent, nudge or close in {"fim", "devolutiva"}, job.get("ruleId")):
            return False
        with _lock:
            if _scheduled.get(key) is not job or job["cancelled"]:
                return False
            job["digitando"] = True
        return True
    try:
        (send_fn or answer.send)({**p, "vale": vale}, agent, **kw, auto=True)
        row["ok"] = True
    except answer.Refused as exc:
        if getattr(exc, "code", "") == "mudou":  # você desligou ou trocou: não é falha, e a próxima volta decide com o que vale agora
            job.update(indo=False, mudou=True)  # o que valer agora ganha o minuto inteiro e aviso novo
            return None
        row.update(ok=False, error=str(exc))
        if getattr(exc, "code", "") in answer.AGAIN and key not in _cancelou:  # passageiro: redo_due() tenta de novo
            row["again"] = kw
            if close == "fim":
                row["fim"] = p["deperto"].get("fim")  # quais pedidos estão neste texto
    except BaseException:
        job["indo"] = job["digitando"] = False  # nada ficou gravado: a próxima volta tenta, e cancelar volta a valer
        job["cancelled"] = job.get("cancelled") or key in _cancelou
        raise
    if not _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row):
        return None
    if row["ok"] and p.get("deperto"):
        if close == "fim":
            deperto.note(p["sessionId"], i18n.t("Only your part is left → sent the end-of-goal requests"), kind="fim", now=now, fim=p["deperto"].get("fim"))
        elif close == "parcial":
            deperto.note(p["sessionId"], i18n.t("“{question}” → answered the other decisions; that part stayed with you",
                                                   question=str(p.get("question") or "")[:80]), kind="resposta", now=now)
        elif close == "devolutiva":
            deperto.note(p["sessionId"], i18n.t("The goal stopped moving → told the session and stopped sending next steps"), kind="resposta", now=now)
        elif close == "loop":
            deperto.note(p["sessionId"], i18n.t("Loop ended early → asked for one more round ({summary})",
                                                   summary=(p.get("loopCheck") or {}).get("resumo", "")),
                         kind="loop", now=now, visto=job.get("visto", 0))
        else:
            deperto.note(p["sessionId"], i18n.t("“{question}” → moved on toward the goal", question=str(p.get("question") or "")[:80]),
                         kind="resposta", now=now)
    return row


def redo_due(state, now=None):
    """(tentar de novo, desistir): resposta ou passo que não pegou por um motivo passageiro (você digitando, caixa com
    texto, terminal sumido). Tenta a cada REDO_WAIT_S, até REDO_TRIES; esgotou, fica com você (push): se não dá para
    digitar na sessão, a devolutiva também não chegaria nela. Marca no card quando é a próxima tentativa."""
    now = now or datetime.now(timezone.utc)
    on = {s["sessionId"] for s in state.get("sessions", []) if s.get("auto")}  # as mesmas travas do schedule(): Age e cota
    hold, close_hold = quota.held(state.get("quota")), quota.held(state.get("quota"), close=True)
    if close_hold:
        on = set()
    elif hold:
        on &= {s["sessionId"] for s in state.get("sessions", []) if s.get("deperto")}
    pending = {(p["sessionId"], p.get("since")): p for p in state.get("pending", []) if p["sessionId"] in on or p.get("login")}
    redo, give = [], []
    if not pending:
        return redo, give
    rows = {}
    try:
        lines = LOG.read_text().splitlines()
    except OSError:
        return redo, give
    for raw in lines:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        key = (d.get("sessionId"), d.get("since"))
        if d.get("mode") == "auto" and key in pending:
            rows.setdefault(key, []).append(d)
    with _lock:
        for key, rs in rows.items():
            last = rs[-1]
            if last.get("ok") or not last.get("again") or last.get("gaveUp"):
                continue
            if key[0] not in on and last.get("what") != "login":  # o login entra em qualquer nível que aja: o aviso dele também
                continue
            n = sum(1 for d in rs if d.get("again"))
            p = {**pending[key], "redoLast": last, "redoN": n}
            if n >= REDO_TRIES or key in _cancelou:  # cancelou e não entrou: não tenta de novo, mas avisa
                give.append(p)
                continue
            tried = max(t for t in (_ts(last.get("at")), _redo_tried.get(key)) if t)
            if (now - tried).total_seconds() < REDO_WAIT_S:
                pending[key].update(redoAt=(tried + timedelta(seconds=REDO_WAIT_S)).isoformat(), redoN=n, redoMax=REDO_TRIES)
                continue
            _redo_tried[key] = now
            redo.append(p)
    return redo, give


def redo(p, list_fn=None, send_fn=None, now=None):
    """Manda de novo o que não pegou, igual da 1ª vez. Pausado ou fora do escopo: não tenta (nem grava). Devolve a linha."""
    last = p["redoLast"]
    agent = next((a for a in (list_fn or sessions.list_sessions)() if a.get("sessionId") == p["sessionId"]), None)
    if scope.load().get("paused") or not agent or not scope.acts(agent):
        return None
    row = {k: v for k, v in last.items() if k not in {"at", "ok", "error", "again"}}
    row.update(at=(now or datetime.now(timezone.utc)).isoformat(), tentativa=p["redoN"] + 1)

    def larga(avisa=False):  # mudou entre a falha e agora: fecha a tentativa, sem mandar o texto velho. avisa: não foi você que mudou
        row.update(ok=False, largou=True, **({"avisa": True} if avisa else {}), error=i18n.t("Something changed before the next try, so I did not send it."))
        return row if _claim(p, row, again=True) else None
    e, what = deperto.get(p["sessionId"]), str(last.get("what") or "")
    if what in {"answer", "regra", "nudge", "deperto-parcial"} and p.get("read") is False:  # o Haiku ainda não releu: sem leitura não dá para saber se mudou
        return None
    if what == "answer" and "jarbas" in p:  # vale a leitura de agora: Reavaliar pode ter dito que é sua, ou outra opção
        d = next((d for d in proposals({"pending": [p]}) if not d.get("ruleId")), None)
        if not d:
            return larga(avisa=True)
        if d["answer"] != last["answer"]:
            last = {**last, "answer": d["answer"], "again": {"answers": d["answers"]} if d.get("answers") else {"text" if d.get("close") else "label": d["answer"]}}
            row["answer"] = d["answer"]
    if what == "regra":  # idem com a sua instrução: desligada não vai, editada vai com o texto de agora
        r, cur = regras.get(last.get("ruleId")), p.get("rule") or {}
        if not r or not r.get("ligada") or r.get("sombra"):
            return larga()
        if cur.get("id") != r["id"] or not cur.get("answer") or rule_check(p, now, tentativa=True):
            return larga(avisa=True)
        if cur["answer"] != last["answer"]:
            last = {**last, "answer": cur["answer"], "again": {"label": cur["answer"]} if cur.get("label") else {"text": cur["answer"] + i18n.t(_NUDGE_GUARD)}}
            row["answer"] = cur["answer"]
    if what == "nudge" and not e and not ajustes.get("empurra"):  # você desligou os próximos passos
        return larga()
    if what == "deperto-fim" and not _close_end(p) or what == "devolutiva" and (p.get("source") != "proximo" or p.get("yours")):
        return larga(avisa=True)
    if what == "deperto-loop" and (p.get("loopCheck") or {}).get("acao") != "insistir":
        return larga()
    if what == "nudge" and (p.get("source") != "proximo" or nudge_check(p, now)):  # a parada virou pergunta, ou o passo agora é seu (commit, push)
        return larga(avisa=True)
    if what == "deperto-parcial" and e:
        d = next((d for d in proposals({"pending": [p]}) if d.get("close") == "parcial"), None)
        if not d:
            return larga(avisa=True)
        if d["answer"] != last["answer"]:
            last = {**last, "answer": d["answer"], "again": {"text": d["answer"]}}
            row["answer"] = d["answer"]
    if what.startswith("deperto-") or what == "nudge" and last.get("deperto"):
        if not e:  # você desligou o De perto
            return larga()
        if what == "nudge" and p.get("source") == "proximo" and (texto := deperto.step_text(e, p.get("proposal"))) != last["answer"]:
            last = {**last, "answer": texto, "again": {"text": texto + i18n.t(_NUDGE_GUARD)}}
            row["answer"] = texto
        if what == "deperto-loop" and (texto := deperto.insist_text(e, p["loopCheck"])) != last["answer"]:
            last = {**last, "answer": texto, "again": {"text": texto + i18n.t(_NUDGE_GUARD)}}
            row["answer"] = texto
        if last["what"] == "deperto-fim" and last.get("fim") is not None and last["fim"] != (e.get("fim") or {}):  # e mudou os pedidos: vão os de agora
            texto = deperto.final_message(e.get("fim"))
            if not texto:
                return larga()
            last = {**last, "answer": texto, "fim": e["fim"], "again": {"text": texto + i18n.t(_NUDGE_GUARD)}}
            row.update(answer=texto, fim=e["fim"])
    if what == "nudge" and not last.get("deperto") and p.get("proposal") and p["proposal"] != last["answer"]:
        last = {**last, "answer": p["proposal"], "again": {"text": p["proposal"] + i18n.t(_NUDGE_GUARD)}}
        row["answer"] = p["proposal"]
    if what == "login":  # já entrou na tela: falta só contar para a sessão
        p = {**p, "answerable": True, "source": "texto", "options": []}
    lido = p
    if what != "login":
        p = {**p, "vale": lambda: _vale(lido, agent, what in {"nudge", "deperto-fim", "devolutiva"}, last.get("ruleId"))}
    try:
        (send_fn or answer.send)(p, agent, **last["again"], auto=True)
        row["ok"] = True
        if last.get("what") == "deperto-fim":  # senão os pedidos do fim iriam de novo na próxima parada
            deperto.note(p["sessionId"], i18n.t("Only your part is left → sent the end-of-goal requests"), kind="fim", now=now, fim=last.get("fim"))
        elif last.get("what") == "deperto-loop":  # idem: a rodada extra conta
            lc = p.get("loopCheck") or {}
            deperto.note(p["sessionId"], i18n.t("Loop ended early → asked for one more round ({summary})", summary=lc.get("resumo", "")),
                         kind="loop", now=now, visto=lc.get("visto", 0))
    except answer.Refused as exc:
        if getattr(exc, "code", "") == "mudou":  # a próxima tentativa decide com a leitura nova
            return None
        row.update(ok=False, error=str(exc))
        if getattr(exc, "code", "") in answer.AGAIN:
            row["again"] = last["again"]
    return row if _claim(p, row, again=True) else None


def redo_give_up(p, now=None):
    """Esgotou as tentativas: grava uma vez e devolve a linha para o servidor avisar você."""
    last = p["redoLast"]
    row = {k: v for k, v in last.items() if k not in {"at", "again"}}
    row.update(at=(now or datetime.now(timezone.utc)).isoformat(), ok=False, gaveUp=True,
               error=i18n.t("You canceled and it did not go in: {error}" if (p["sessionId"], p.get("since")) in _cancelou else "I tried {n} times and could not type: {error}",
                            n=p["redoN"], error=last.get("error", "")))
    return row if _claim(p, row, again=True) else None


_LOGIN_RULE = "stopped asking for login on a local screen → signs in through the extension, with the login from ~/.jarbas/.env or the password saved in Chrome"
_login_doing = {}  # sessionId → o que o login automático está fazendo agora (aparece no card)
_login_tried = {}  # (sessionId, since) → hora da última tentativa nesta execução


_LOGIN_TELL_RULE = "the login failed → tells the session the error so it investigates and fixes it"


def login_tell_text(host, error):
    """De perto: a sessão não fica parada esperando um login que não entra; recebe o erro e vai atrás da causa."""
    err = " ".join(str(error or "").split())[:300]
    return i18n.t("I tried to sign in at {host} with the login from ~/.jarbas/.env and it did not work: {error} Do not wait for me: "
                  "the broken login is a defect to investigate. Check the backend log (srv logs), find the cause, fix it and make sure "
                  "the login works; then carry on with the goal.", host=host, error=err)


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
        if d.get("what") != "login" or d.get("ok") or d.get("entrou"):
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
        if d.get("what") != "login" or d.get("ok") or d.get("entrou"):  # entrou: o que falta é o aviso, com redo_due()
            return None
        fails.append(_ts(d.get("at")))
    return [f for f in fails if f]


def logins(state, now=None):
    """As sessões paradas pedindo login num host local, com a extensão ligada.

    Uma tentativa por parada; se falhar, tenta de novo (o defeito pode ter sido corrigido, o .env criado) até o
    total de "loginTentativas", com "loginIntervalo" minutos entre elas; esgotadas, conta o erro para a sessão.
    Desligado nos ajustes: nenhuma."""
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
            down = servers.fallen(p["login"]["url"], p["sessionId"])
            if down:  # o servidor da tela (ou o backend dela) caiu: sobe e tenta de novo, mesmo que o login já tenha falhado
                _login_tried[key] = now
                out.append({**p, "loginRetry": True, "loginRaise": down})
                continue
            last = [_login_tried[key]] if key in _login_tried else []
            if key in done:
                fails = _login_fails(key)
                err = (login_failures(key) or [{}])[-1].get("error", "") if fails else ""
                if fails and (p.get("deperto") or login.said_in(err) or len(fails) >= tries):
                    # o app respondeu com erro, de perto, ou acabaram as tentativas (pode ser o backend):
                    # em vez de esperar você, conta o erro para a sessão (uma vez)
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
               "answer": login_tell_text(lg["host"], p["loginTell"]), "rule": i18n.t(_LOGIN_TELL_RULE)}
        from . import missao  # tardio: missao importa decide
        item = {"sessionId": p["sessionId"], "name": p.get("name"), "since": p.get("since"), "answerable": True,
                "source": "texto", "options": [], "vale": lambda: bool(ajustes.get("login") and (deperto.get(p["sessionId"]) or not p.get("deperto"))
                                                                      and p["sessionId"] not in missao.sessoes() and goals.hidden_cards().get(p["sessionId"]) != p.get("since"))}
        try:
            (send_fn or answer.send)(item, agent, text=row["answer"] + i18n.t(_NUDGE_GUARD), auto=True)
            row["ok"] = True
        except answer.Refused as exc:
            if getattr(exc, "code", "") == "mudou":
                return None
            row.update(ok=False, error=str(exc))
        if not _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row, again=True):
            return None
        if row["ok"]:
            deperto.note(p["sessionId"], i18n.t("Login at {host} failed → told the session the error to fix", host=lg["host"]), kind="resposta", now=now)
        return row
    if scope.load().get("paused") or not agent or not scope.acts(agent) or not ajustes.get("login"):
        return None
    row = {"at": (now or datetime.now(timezone.utc)).isoformat(), "mode": "auto", "what": "login", "host": lg["host"],
           "sessionId": p["sessionId"], "session": p.get("name"), "since": p.get("since"), "ask": p.get("question"),
           "rule": i18n.t(_LOGIN_RULE)}
    try:
        for name in p.get("loginRaise") or []:
            _login_doing[p["sessionId"]] = i18n.t("{server} is down: bringing it back up to sign in at {host}", server=name, host=lg["host"])
            try:
                servers.raise_again(name, p["sessionId"])
            except servers.RaiseFailed as exc:
                raise login.Failed(i18n.t("{server} had gone down and did not come back up: {error}", server=name, error=exc))
        if p.get("loginRaise"):
            row["raised"] = p["loginRaise"]
        how = (sign_fn or login.sign_in)(lg)
        row["answer"] = (i18n.t("{server} had gone down; I brought it back up.", server=", ".join(row["raised"])) + " " if row.get("raised") else "") + (i18n.t("I signed in to {host} in Chrome.", host=lg["host"]) if how == "logou"
                         else i18n.t("{host} is already signed in in Chrome.", host=lg["host"])) + \
            i18n.t(" If your tab still shows the login, reload the page and go ahead.")
        item = {"sessionId": p["sessionId"], "name": p.get("name"), "since": p.get("since"), "answerable": True,
                "source": "texto", "options": []}
        try:
            # havia outra pergunta junto (ex.: "posso commitar?"): "pode seguir" não pode valer como o sim dela
            guard = "" if p.get("source", "login") == "login" else i18n.t(" This is only about the login: it does not answer your other question, which is still with me.") + i18n.t(_NUDGE_GUARD)
            (send_fn or answer.send)(item, agent, text=row["answer"] + guard, auto=True)
            row["ok"] = True
        except Exception as exc:  # qualquer erro: já entrou, e a linha tem de existir para não ficar calado
            row.update(ok=False, entrou=True, error=i18n.t("I signed in, but could not tell the session: {error}", error=exc))
            if getattr(exc, "code", "") in answer.AGAIN:
                row["again"] = {"text": row["answer"] + guard}
    except login.Failed as exc:
        row.update(ok=False, answer="", error=str(exc))
    finally:
        _login_doing.pop(p["sessionId"], None)
    return row if _claim({"sessionId": p["sessionId"], "since": p.get("since")}, row, again=bool(p.get("loginRetry"))) else None


_quota_warned = {"held": False}


def quota_crossed(q):
    """True uma vez, quando a cota passa do limite (para avisar no celular); volta a valer quando ela cai."""
    held = bool(quota.held(q))
    crossed = held and not _quota_warned["held"]
    _quota_warned["held"] = held
    return crossed
