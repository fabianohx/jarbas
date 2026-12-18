"""Instruções suas para o Jarbas (Ajustes → Instruções e a aba Objetivo da sessão), em ~/.jarbas/regras.json.

Cada uma tem Quando (a situação) e Faça (o texto que o Jarbas manda), e vale para todas as sessões, um projeto
(o repositório principal: os worktrees entram juntos) ou uma sessão. Começa em sombra. Quem decide se ela vale
numa parada é o Haiku; quem confere que ela existe, está ligada e vale para aquela sessão é este código.
"""
import json
import os
import secrets
import subprocess
import threading
import time
from datetime import datetime, timezone

from . import i18n
from . import scope as scope_mod
from .classify import HOME, call_haiku

FILE = HOME / "regras.json"
MAX_TEXT = 600
MAX_WHEN = 200
MAX_DO = 400
WHERE = ("todas", "projeto", "sessao")
LIFE = ("usos", "iguais", "diferentes")  # contagens guardadas na própria instrução (sobrevivem ao log zerado)
KEEP_COUNTED = 300  # chaves de decisões já contadas, por instrução (não conta duas vezes)
KEEP_VERSIONS = 10
MAX_PER_SESSION = 8  # teto no prompt do Haiku: suas primeiro, depois as do Jarbas
_lock = threading.Lock()
_projects = {}  # cwd -> (quando, raiz ou None)

DRAFT_SYSTEM = """Você ajuda o usuário a escrever uma instrução para o Jarbas, o assistente que acompanha as sessões do Claude Code dele e responde por ele quando a sessão para.
O usuário escreveu a instrução do jeito dele. Separe em:
quando: a situação em que ela vale, do ponto de vista da sessão parada (até 140 caracteres; ex.: "a sessão parar com uma seção “Achados” na resposta").
faca: o texto exato que o Jarbas vai mandar para a sessão quando isso acontecer, na voz do usuário, em português do Brasil, direto (até 300 caracteres; ex.: "Analisa os achados: se forem erros que dá para resolver, corrige e testa; se não, me diz por que deixou.").
Não acrescente nada que o usuário não pediu. Nunca autorize commit, push, deploy, merge, apagar ou produção se ele não pediu."""
DRAFT_SCHEMA = {"type": "object", "properties": {"quando": {"type": "string"}, "faca": {"type": "string"}},
                "required": ["quando", "faca"]}


def _language_note():
    return (f"\nIdioma: escreva quando em {i18n.name()}, em vez do idioma indicado acima. "
            f"Escreva faca no idioma em que o usuário escreveu a instrução.")


def project_of(cwd, now=None):
    """A raiz do repositório principal da pasta (o worktree aponta para o mesmo), guardada por 5 min; None fora do git."""
    if not cwd:
        return None
    now = now or time.monotonic()
    hit = _projects.get(cwd)
    if hit and now - hit[0] < 300:
        return hit[1]
    root = None
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=5)
        common = out.stdout.strip()
        if out.returncode == 0 and common:
            root = scope_mod.real(os.path.dirname(common) if os.path.basename(common) == ".git" else common)
    except (OSError, subprocess.SubprocessError):
        pass
    _projects[cwd] = (now, root)
    return root


def _load():
    try:
        data = json.loads(FILE.read_text())
        return [r for r in data.get("regras", []) if isinstance(r, dict) and r.get("id")] if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []


def _save(rules):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"regras": rules}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)


def load():
    with _lock:
        return _load()


def get(rule_id):
    return next((r for r in load() if r["id"] == rule_id), None)


def applies(rule, agent, project=None):
    """A regra vale para essa sessão? project: a raiz já calculada (evita chamar o git de novo)."""
    w = rule.get("onde") or {}
    if w.get("tipo") == "todas":
        return True
    if w.get("tipo") == "projeto":
        root = project if project is not None else project_of(agent.get("cwd"))
        return bool(root) and root == w.get("raiz")
    if w.get("tipo") == "sessao":
        return scope_mod._match(agent, w)
    return False


def for_agent(agent, project=None, rules=None):
    """As instruções ligadas que valem para essa sessão, na ordem: sessão, projeto, todas."""
    rank = {"sessao": 0, "projeto": 1, "todas": 2}
    hits = [r for r in (rules if rules is not None else load())
            if r.get("ligada") and not r.get("arquivada") and applies(r, agent, project)]
    hits.sort(key=lambda r: (rank.get((r.get("onde") or {}).get("tipo"), 9), r.get("origem") == "jarbas"))
    return hits[:MAX_PER_SESSION]


def check(rule_id, agent, project=None):
    """A regra que o Haiku apontou, só se existe, está ligada e vale para a sessão; senão None."""
    r = get(rule_id) if rule_id else None
    return r if r and r.get("ligada") and not r.get("arquivada") and applies(r, agent, project) else None


def draft(text, caller=call_haiku):
    """Quando e Faça a partir do texto livre, para você conferir antes de guardar."""
    text = " ".join((text or "").split())
    if not text:
        raise ValueError(i18n.t("Write the instruction."))
    if len(text) > MAX_TEXT:
        raise ValueError(i18n.t("The instruction is over {max} characters.", max=MAX_TEXT))
    out = caller(text, system=DRAFT_SYSTEM + _language_note(), schema=DRAFT_SCHEMA)
    return {"quando": " ".join(str(out.get("quando") or "").split())[:MAX_WHEN],
            "faca": " ".join(str(out.get("faca") or "").split())[:MAX_DO]}


def _where(onde, agents):
    """Valida o escopo vindo do app. Sessão guarda id, processo e pasta (sobrevive a /clear, como o nível)."""
    tipo = (onde or {}).get("tipo")
    if tipo == "todas":
        return {"tipo": "todas"}
    if tipo == "projeto":
        root = scope_mod.real(str(onde.get("raiz") or ""))
        if not root or root == "/":
            raise ValueError(i18n.t("Choose the project."))
        return {"tipo": "projeto", "raiz": root, "nome": os.path.basename(root)}
    if tipo == "sessao":
        agent = next((a for a in agents if a.get("sessionId") == onde.get("sessionId")), None)
        if not agent:
            raise ValueError(i18n.t("That session is no longer open."))
        return {"tipo": "sessao", "sessionId": agent["sessionId"], "pid": agent.get("pid"),
                "cwd": scope_mod.real(agent.get("cwd")), "nome": agent.get("name") or agent["sessionId"][:8]}
    raise ValueError(i18n.t("Say where the instruction applies."))


def _texts(body):
    when = " ".join(str(body.get("quando") or "").split())
    do = " ".join(str(body.get("faca") or "").split())
    if not when or not do:
        raise ValueError(i18n.t("The instruction needs When and Do."))
    if len(when) > MAX_WHEN or len(do) > MAX_DO:
        raise ValueError(i18n.t("When goes up to {when} characters and Do up to {do}.", when=MAX_WHEN, do=MAX_DO))
    return when, do


def add(body, agents, now=None, origem="voce"):
    """origem: \"voce\" (o app) ou \"jarbas\" (a revisão diária); nunca vem do corpo do pedido."""
    when, do = _texts(body)
    rule = {"id": "r" + secrets.token_hex(4), "texto": " ".join(str(body.get("texto") or "").split())[:MAX_TEXT],
            "quando": when, "faca": do, "onde": _where(body.get("onde"), agents), "ligada": True,
            "sombra": body.get("sombra") is not False, "origem": origem,
            "criada": (now or datetime.now(timezone.utc)).isoformat()}
    with _lock:
        rules = _load()
        if any((r.get("quando"), r.get("faca"), r.get("onde")) == (when, do, rule["onde"]) for r in rules):
            raise ValueError(i18n.t("That instruction already exists."))
        rules.append(rule)
        _save(rules)
    return rule


def update(rule_id, body, agents):
    """{ligada} | {sombra: false} | {quando, faca, texto?, onde?}. Mudar o texto volta para a sombra."""
    with _lock:
        rules = _load()
        r = next((x for x in rules if x["id"] == rule_id), None)
        if r is None:
            raise ValueError(i18n.t("That instruction no longer exists."))
        if "ligada" in body:
            r["ligada"] = body["ligada"] is True
        if "quando" in body or "faca" in body:
            when, do = _texts({**r, **body})
            if (when, do) != (r["quando"], r["faca"]):
                _new_version(r)
                r.update(quando=when, faca=do, sombra=True)
            if "texto" in body:
                r["texto"] = " ".join(str(body.get("texto") or "").split())[:MAX_TEXT]
        if "onde" in body:
            r["onde"] = _where(body["onde"], agents)
        if body.get("sombra") is False:  # depois do texto: "Ligar direto" ao editar vale
            r["sombra"] = False
        _save(rules)
        return r


def remove(rule_id):
    with _lock:
        rules = _load()
        left = [r for r in rules if r["id"] != rule_id]
        if len(left) == len(rules):
            raise ValueError(i18n.t("That instruction no longer exists."))
        _save(left)


def promote(rule_id):
    """3 iguais a você: sai da sombra."""
    with _lock:
        rules = _load()
        for r in rules:
            if r["id"] == rule_id and r.get("sombra"):
                r["sombra"] = False
                r["promovida"] = datetime.now(timezone.utc).isoformat()
                _save(rules)
                return True
    return False


def _new_version(r, now=None):
    """Texto novo: guarda o anterior (até 10) e a prova da sombra recomeça; as decisões já contadas não voltam."""
    v = r.setdefault("vida", {})
    old = {"quando": r["quando"], "faca": r["faca"], "ate": (now or datetime.now(timezone.utc)).isoformat(),
           **{k: v.get(k, 0) for k in LIFE}}
    r["versoes"] = (r.get("versoes") or [])[-(KEEP_VERSIONS - 1):] + [old]
    v["iguais"] = v["diferentes"] = 0


def life(r):
    """A vida pública da instrução: {"usos", "iguais", "diferentes", "ultimo", "casou"}."""
    v = r.get("vida") or {}
    return {**{k: v.get(k, 0) for k in LIFE}, "ultimo": v.get("ultimo"), "casou": v.get("casou")}


def fold(events):
    """Soma na instrução o que ainda não foi contado. events: [(ruleId, chave, tipo, at)], tipo em LIFE ou None
    (só casou, ainda sem veredito). Grava só se mudou. Devolve {id: life}."""
    with _lock:
        rules = _load()
        by = {r["id"]: r for r in rules}
        changed = False
        for rid, key, kind, at in events:
            r = by.get(rid)
            if r is None:
                continue
            v = r.setdefault("vida", {})
            if at and at > (v.get("casou") or ""):
                v["casou"] = at
                changed = True
            if kind not in LIFE or key in (v.get("contadas") or []):
                continue
            v[kind] = v.get(kind, 0) + 1
            v["contadas"] = (v.get("contadas") or [])[-(KEEP_COUNTED - 1):] + [key]
            if kind == "usos" and at and at > (v.get("ultimo") or ""):
                v["ultimo"] = at
            changed = True
        if changed:
            _save(rules)
        return {r["id"]: life(r) for r in rules}


def archive(rule_id, why, now=None):
    """Arquiva (desliga e sai do prompt), guardando o motivo. Nunca apaga. False se não existe ou já está arquivada."""
    with _lock:
        rules = _load()
        r = next((x for x in rules if x["id"] == rule_id), None)
        if r is None or r.get("arquivada"):
            return False
        r["arquivada"] = {"em": (now or datetime.now(timezone.utc)).isoformat(), "motivo": why, "ligada": r.get("ligada", True)}
        r["ligada"] = False
        _save(rules)
        return True


def unarchive(rule_id):
    with _lock:
        rules = _load()
        r = next((x for x in rules if x["id"] == rule_id), None)
        if r is None or not r.get("arquivada"):
            return False
        r["ligada"] = r.pop("arquivada").get("ligada", True)
        _save(rules)
        return True
