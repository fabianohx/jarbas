"""Ask Jarbas: você escreve um pedido, o Haiku devolve um plano de ações e só depois de você aprovar elas rodam.

Só existem duas ações, validadas aqui (o modelo propõe, este código decide):
- send: texto digitado em uma ou mais sessões do escopo, pelo mesmo caminho do /api/nudge (que tem as travas);
- rule: instrução nova (Quando → Faça) em todas / no projeto / na sessão, sempre em sombra.
Nada de comando de shell, nada além dessas duas, no máximo MAX_ACTIONS por pedido.
"""
import os
import re

from . import answer, i18n, regras
from . import scope as scope_mod
from .classify import call_haiku

MAX_TEXT = 2000
MAX_ACTIONS = 5
TYPES = ("send", "rule")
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
            },
            "required": ["type"],
        }},
        "note": {"type": "string"},
    },
    "required": ["actions"],
}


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


def _prompt(text, sessions):
    lines = "\n".join(f"- id {a['sessionId'][:8]} | name: {_label(a)} | folder: {a.get('cwd') or '?'}" for a in sessions)
    return (f"Request:\n{text}\n\nSessions in scope:\n{lines}\n\n"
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
    out = caller(_prompt(text, sessions), system=SYSTEM + f"\nWrite the note in {i18n.name()}.", schema=SCHEMA)
    actions = _normalize(out.get("actions"), by_id)
    result = {"actions": actions}
    note = _flat(out.get("note"))[:300]
    if note and not actions:
        result["note"] = note
    elif not actions:
        result["note"] = i18n.t("I could not turn that into something to send or an instruction.")
    return result


def run(actions, agents, deliver):
    """Roda as ações aprovadas (revalidadas como no plan, porque o app pode ter editado). deliver(agent, text) é o do /api/nudge."""
    by_id = {a["sessionId"]: a for a in agents if a.get("sessionId")}
    if not isinstance(actions, list) or not actions:
        raise ValueError(i18n.t("Nothing to do."))
    if len(actions) > MAX_ACTIONS:
        raise ValueError(i18n.t("At most {max} actions at a time.", max=MAX_ACTIONS))
    results = []
    for raw in actions:
        a = _action(raw, by_id)
        if not a:
            results.append({"ok": False, "label": i18n.t("Action discarded"),
                            "error": i18n.t("That action is not valid or the session is no longer open.")})
        elif a["type"] == "send":
            for sid, name in zip(a["sessionIds"], a["names"]):
                label = i18n.t("Sent to {name}", name=name)
                try:
                    deliver(by_id[sid], a["text"])
                    results.append({"ok": True, "label": label})
                except answer.Refused as exc:
                    results.append({"ok": False, "label": label, "error": str(exc)})
        else:
            label = i18n.t("Instruction in {where} (shadow)", where=a["whereLabel"])
            try:
                regras.add({"texto": "", "quando": a["quando"], "faca": a["faca"], "onde": a["where"], "sombra": True}, agents)
                results.append({"ok": True, "label": label})
            except ValueError as exc:
                results.append({"ok": False, "label": label, "error": str(exc)})
    return {"results": results}
