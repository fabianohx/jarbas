"""Ask Jarbas: você escreve um pedido, o Haiku devolve um plano de ações e só depois de você aprovar elas rodam.

Só existem três ações, validadas aqui (o modelo propõe, este código decide):
- send: texto digitado em uma ou mais sessões do escopo, pelo mesmo caminho do /api/nudge (que tem as travas);
- rule: instrução nova (Quando → Faça) em todas / no projeto / na sessão, sempre em sombra;
- bot: um bot seu, ligado, roda agora numa sessão só (por "@Nome" ou porque o pedido é o trabalho dele), no modo dele.
Nada de comando de shell, nada além dessas três, no máximo MAX_ACTIONS por pedido.
"""
import os
import re

from . import answer, bots, i18n, regras, sessions
from . import scope as scope_mod
from .classify import call_haiku

MAX_TEXT = 2000
MAX_ACTIONS = 5
TYPES = ("send", "rule", "bot")
MENTION = re.compile(r"^@([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9_]{1,23})\b[\s,:]*(.*)$", re.S)
_WHERE = ("todas", "projeto", "sessao")

SYSTEM = """You turn a request from the user into a short plan for Jarbas, the assistant that watches the user's Claude Code sessions.
You may propose ONLY these two kinds of action:
send: text to type into one or more of the listed sessions, written exactly as the user would write it to Claude Code, short and direct. Fields: type="send", sessionIds (ids from the list), text.
rule: a permanent instruction for requests like "from now on", "always", "never". Fields: type="rule", onde ("todas" = every session, "projeto" = the project of one listed session, "sessao" = that one session), sessionId (required when onde is projeto or sessao: an id from the list), quando (only the situation in which it applies, seen from a stopped session, up to 140 characters; do not start it with "When" or "Quando"), faca (the exact text Jarbas will send to the session when that happens, in the user's voice, up to 300 characters).
A one-off request ("when it finishes, do X", "now do X") is a send: Claude Code queues the text and delivers it when the session stops. Use rule ONLY when the user asks for something permanent ("from now on", "always", "never", "every time").
Rules: use only session ids from the list. Never invent commands, never run shell, never authorize commit, push, deploy, merge, delete or production unless the request says so. Add nothing the user did not ask for; at most 5 actions. One request may produce both a send and a rule.
If the request is neither of these (a question, something else), return an empty actions list and a short note saying why.
If part of the request is meant for one specific session but the listed sessions do not make clear which one, leave that part out and say in the note which part and that the user should pick the session."""
SCHEMA = {
    "type": "object",
    "properties": {
        "actions": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": list(TYPES)},
                "sessionIds": {"type": "array", "items": {"type": "string"}},
                "text": {"type": "string"},
                "onde": {"type": "string", "enum": list(_WHERE)},
                "sessionId": {"type": "string"},
                "quando": {"type": "string"},
                "faca": {"type": "string"},
                "nome": {"type": "string"},
            },
            "required": ["type"],
        }},
        "note": {"type": "string"},
    },
    "required": ["actions"],
}
# só entra no prompt quando há bot seu ligado; sem isso o modelo não vê o tipo bot
BOT_SYSTEM = """
You may also propose a third kind of action:
bot: hand the request to one of the user's BOTS (listed below the sessions, each with what it is for and its cases) when the request is clearly the work that bot is for. Fields: type="bot", nome (a bot name from the list), sessionIds (exactly one id from the list), text (what the user asked, for the bot, in the user's words). If the match with a bot is not clear, use send instead. Never invent a bot."""


def _flat(s):
    return " ".join(str(s or "").split())


def _label(agent):
    return agent.get("name") or str(agent.get("sessionId", ""))[:8]


def _scoped(scope, agents):
    """As sessões do escopo: {kind:'all'} = todas as abertas; {kind:'sessions'} = as listadas, que precisam estar abertas."""
    kind = (scope or {}).get("kind") if isinstance(scope, dict) else None
    open_ = [a for a in agents if a.get("sessionId")]
    if kind == "all":
        return open_
    if kind == "sessions":
        ids = scope.get("sessionIds")
        if not isinstance(ids, list) or not ids:
            raise ValueError(i18n.t("Choose at least one session."))
        picked = [a for a in open_ if a["sessionId"] in ids]
        if len(picked) != len(set(ids)):
            raise ValueError(i18n.t("One of the chosen sessions is no longer open."))
        return picked
    raise ValueError(i18n.t("Say which sessions this is about."))


def _resolve(raw, by_id):
    """Id completo ou o id curto que o modelo viu (prefixo único); None se não está no escopo."""
    raw = str(raw or "").strip()
    if raw in by_id:
        return raw
    hits = [i for i in by_id if raw and i.startswith(raw)]
    return hits[0] if len(hits) == 1 else None


def _project_root(agent):
    return regras.project_of(agent.get("cwd")) or scope_mod.real(agent.get("cwd"))


def _where_label(tipo, agent):
    if tipo == "todas":
        return i18n.t("all sessions")
    if tipo == "projeto":
        return i18n.t("project {name}", name=os.path.basename(_project_root(agent)) or _label(agent))
    return i18n.t("session {name}", name=_label(agent))


def _action(raw, by_id):
    """Uma ação validada e completada pelo servidor, ou None se não vale (tipo ou sessão fora do que vale)."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("type")
    if kind == "send":
        ids = []
        for r in raw.get("sessionIds") if isinstance(raw.get("sessionIds"), list) else []:
            sid = _resolve(r, by_id)
            if sid and sid not in ids:
                ids.append(sid)
        text = _flat(raw.get("text"))[:MAX_TEXT]
        if not ids or not text:
            return None
        return {"type": "send", "sessionIds": ids, "names": [_label(by_id[i]) for i in ids], "text": text}
    if kind == "bot":  # "@Nome pedido" ou o Haiku escolheu pelo propósito: o bot roda agora na sessão, no modo dele
        rule = regras.get(str(raw.get("ruleId") or "")) if raw.get("ruleId") else regras.by_name(raw.get("nome"))
        ids = list(dict.fromkeys(filter(None, (_resolve(i, by_id) for i in (raw.get("sessionIds") if isinstance(raw.get("sessionIds"), list) else [])))))
        if not rule or not rule.get("nome") or not rule.get("ligada") or len(ids) != 1:
            return None
        return {"type": "bot", "ruleId": rule["id"], "nome": rule["nome"], "sessionIds": ids, "names": [_label(by_id[ids[0]])],
                "text": _flat(raw.get("text"))[:MAX_TEXT], "modo": "sombra" if rule.get("sombra") else "age"}
    if kind == "rule":
        w = raw.get("where") if isinstance(raw.get("where"), dict) else {}
        tipo = raw.get("onde") or w.get("tipo")
        sid = _resolve(raw.get("sessionId") or w.get("sessionId"), by_id)
        when = re.sub(r"^(when|quando)\b[\s,:]*", "", _flat(raw.get("quando")), flags=re.I)[:regras.MAX_WHEN]
        do = _flat(raw.get("faca"))[:regras.MAX_DO]
        if tipo not in _WHERE or not when or not do or (tipo != "todas" and not sid):
            return None
        where = {"tipo": "todas"} if tipo == "todas" else {"tipo": tipo, "sessionId": sid}
        if tipo == "projeto":
            where["raiz"] = _project_root(by_id[sid])
        return {"type": "rule", "where": where, "whereLabel": _where_label(tipo, by_id.get(sid)),
                "quando": when, "faca": do}
    return None


def _normalize(items, by_id):
    out = []
    for raw in items if isinstance(items, list) else []:
        a = _action(raw, by_id)
        if a:
            out.append(a)
        if len(out) == MAX_ACTIONS:
            break
    return out


def _on_bots():
    """Seus bots ligados, com propósito e casos, para o Haiku escolher pelo trabalho."""
    rules = {r["id"]: r for r in regras.load()}
    return [(b, [rules[i]["quando"] for i in b.get("casos", []) if i in rules]) for b in regras.bots() if b.get("nome") and b.get("ligada")]


def _prompt(text, sessions, bots_=()):
    lines = "\n".join(f"- id {a['sessionId'][:8]} | name: {_label(a)} | folder: {a.get('cwd') or '?'}" for a in sessions)
    listed = "\n".join(f"- {b['nome']}: {_flat(b.get('proposito') or b.get('titulo'))[:200]} | cases: {'; '.join(c[:100] for c in cases[:4])}"
                       for b, cases in bots_)
    return (f"Request:\n{text}\n\nSessions in scope:\n{lines}\n\n" + (f"BOTS:\n{listed}\n\n" if listed else "") +
            f"Language: write whereLabel-like text and the note in {i18n.name()}; "
            f"write text, quando and faca in the language of the request.")


def plan(text, scope, agents, caller=call_haiku):
    """O plano para o pedido: {actions:[...], note?}. ValueError (mensagem para a tela) se o pedido ou o escopo não valem."""
    text = _flat(text)
    if not text:
        raise ValueError(i18n.t("Write what you want Jarbas to do."))
    if len(text) > MAX_TEXT:
        raise ValueError(i18n.t("The request is over {max} characters.", max=MAX_TEXT))
    sessions = _scoped(scope, agents)
    by_id = {a["sessionId"]: a for a in sessions}
    if not by_id:
        raise ValueError(i18n.t("There are no open sessions."))
    if m := MENTION.match(text):
        return _mention(m.group(1), m.group(2), sessions, by_id)
    on = _on_bots()
    out = caller(_prompt(text, sessions, on), system=SYSTEM + (BOT_SYSTEM if on else "") + f"\nWrite the note in {i18n.name()}.", schema=SCHEMA)
    actions = _normalize(out.get("actions"), by_id)
    result = {"actions": actions}
    note = _flat(out.get("note"))[:300]
    if note and not actions:
        result["note"] = note
    elif not actions:
        result["note"] = i18n.t("I could not turn that into something to send or an instruction.")
    return result


def _mention(name, rest, sessions, by_id):
    """@Nome no começo do pedido: um bot, numa sessão só, sem passar pelo Haiku."""
    rule = regras.by_name(name)
    if not rule:
        raise ValueError(i18n.t("There is no bot named @{name}.", name=name))
    if not rule.get("ligada"):
        raise ValueError(i18n.t("@{name} is off. Turn it on in Bots.", name=rule["nome"]))
    if len(sessions) != 1:
        raise ValueError(i18n.t("Pick one session for @{name}.", name=rule["nome"]))
    return {"actions": [_action({"type": "bot", "ruleId": rule["id"], "sessionIds": [sessions[0]["sessionId"]], "text": rest}, by_id)]}


def _bot(a, agent, deliver, read_turn, runner):
    """Roda o bot já, na sessão. Em sombra, ou quando a decisão é sua, só mostra; em Age manda pelo caminho do /api/nudge."""
    rule = regras.get(a["ruleId"])
    label = i18n.t("@{name} in {session}", name=a["nome"], session=a["names"][0])
    if not rule.get("agente"):  # bot sem Claude: o Faça é o texto
        out = {"mensagem": rule["faca"], "motivo": "", "fica_comigo": False}
    else:
        turn = read_turn(agent["sessionId"]) or {}
        leu = sessions.turn_since(turn)
        doc = bots.document(agent, turn) + (f"\n\nPEDIDO DO USUÁRIO AGORA, PARA VOCÊ:\n<<<\n{a['text']}\n>>>" if a["text"] else "")
        try:
            out = (runner or bots.run_claude)(rule, agent.get("cwd"), doc, bool(rule.get("sombra")))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "label": label, "error": str(exc)[:300]}
    msg, why = out.get("mensagem") or "", out.get("motivo") or ""
    mine = out.get("fica_comigo") or not msg or answer_never(msg)
    if rule.get("sombra") or mine:
        return {"ok": True, "label": label, "bot": {"mensagem": msg, "motivo": why, "enviada": False,
                                                    "porque": "fica" if mine else "sombra"}}
    try:
        if rule.get("agente") and sessions.turn_since(read_turn(agent["sessionId"]) or {}) != leu:  # ele leva minutos: o "pode" dele era para outra pergunta
            raise answer.Refused(i18n.t("The session moved on while the bot was thinking, so I did not send it."))
        agora = regras.get(a["ruleId"])
        if not agora or not agora.get("ligada", True) or agora.get("sombra"):
            raise answer.Refused(i18n.t("You turned the bot off while it was thinking, so I did not send it."))
        deliver(agent, msg)
    except Exception as exc:  # noqa: BLE001 — o que já foi nas outras ações não some da tela
        return {"ok": False, "label": label, "error": str(exc), "bot": {"mensagem": msg, "motivo": why, "enviada": False}}
    return {"ok": True, "label": label, "bot": {"mensagem": msg, "motivo": why, "enviada": True}}


def answer_never(msg):
    from .decide import NEGATED, NEVER
    return bool(NEVER.search(NEGATED.sub(" ", msg)))


def run(actions, agents, deliver, read_turn=None, runner=None):
    """Roda as ações aprovadas (revalidadas como no plan, porque o app pode ter editado). deliver(agent, text) é o do /api/nudge."""
    by_id = {a["sessionId"]: a for a in agents if a.get("sessionId")}
    if not isinstance(actions, list) or not actions:
        raise ValueError(i18n.t("Nothing to do."))
    if len(actions) > MAX_ACTIONS:
        raise ValueError(i18n.t("At most {max} actions at a time.", max=MAX_ACTIONS))
    results = []  # um por sessão; "acao" diz de qual ação da lista ele é
    for n, raw in enumerate(actions):
        for r in results:
            r.setdefault("acao", n - 1)
        a = _action(raw, by_id)
        if not a:
            results.append({"ok": False, "label": i18n.t("Action discarded"),
                            "error": i18n.t("That action is not valid or the session is no longer open.")})
        elif a["type"] == "bot":
            try:
                results.append(_bot(a, by_id[a["sessionIds"][0]], deliver, read_turn or (lambda sid: None), runner))
            except Exception as exc:  # noqa: BLE001
                results.append({"ok": False, "label": i18n.t("@{name} in {session}", name=a["nome"], session=a["names"][0]), "error": str(exc)[:300]})
        elif a["type"] == "send":
            for sid, name in zip(a["sessionIds"], a["names"]):
                label = i18n.t("Sent to {name}", name=name)
                try:
                    deliver(by_id[sid], a["text"])
                    results.append({"ok": True, "label": label, "nome": name})
                except Exception as exc:  # noqa: BLE001 — uma que falha não esconde as que já foram
                    results.append({"ok": False, "label": label, "nome": name, "error": str(exc)[:300]})
            nomes = raw.get("names") if isinstance(raw.get("names"), list) else []
            for k, sid in enumerate(raw["sessionIds"]):
                if not _resolve(sid, by_id):  # fechou entre o plano e o seu OK
                    results.append({"ok": False, "label": i18n.t("Action discarded"), "nome": str(nomes[k])[:80] if k < len(nomes) else "",
                                    "error": i18n.t("That action is not valid or the session is no longer open.")})
        else:
            label = i18n.t("Instruction in {where} (shadow)", where=a["whereLabel"])
            try:
                regras.add({"texto": "", "quando": a["quando"], "faca": a["faca"], "onde": a["where"], "sombra": True}, agents)
                results.append({"ok": True, "label": label})
            except Exception as exc:  # noqa: BLE001
                results.append({"ok": False, "label": label, "error": str(exc)[:300]})
    for r in results:
        r.setdefault("acao", len(actions) - 1)
    return {"results": results}
