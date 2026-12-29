"""Instruções suas para o Jarbas (Ajustes → Instruções e a aba Objetivo da sessão), em ~/.jarbas/regras.json.

Cada uma tem Quando (a situação) e Faça (o texto que o Jarbas manda), e vale para todas as sessões, um projeto
(o repositório principal: os worktrees entram juntos) ou uma sessão. Começa em sombra. Quem decide se ela vale
numa parada é o Haiku; quem confere que ela existe, está ligada e vale para aquela sessão é este código.
"""
import json
import os
import re
import secrets
import subprocess
import threading
import time
from datetime import datetime, timezone

from . import i18n
from . import scope as scope_mod
from . import skills as skills_mod
from .classify import HOME, call_haiku

FILE = HOME / "regras.json"
MAX_TEXT = 600
MAX_WHEN = 200
MAX_DO = 400
MAX_TITLE = 40
MAX_LESSONS = 5  # lições do bot: as respostas suas em que ele errou, guardadas no prompt
MAX_LESSON = 300
MAX_PURPOSE = 400
MAX_CASES = 8
WHERE = ("todas", "projeto", "sessao")
LIFE = ("usos", "iguais", "diferentes")  # contagens guardadas na própria instrução (sobrevivem ao log zerado)
KEEP_COUNTED = 300  # chaves de decisões já contadas, por instrução (não conta duas vezes)
KEEP_VERSIONS = 10
MAX_PER_SESSION = 12  # teto no prompt do Haiku: suas primeiro, depois as do Jarbas
MODELS = ("haiku", "sonnet", "opus")
CAN = ("arquivos", "comandos", "editar", "navegador")  # o que um bot com agente pode usar além de ler a sessão
NAME = re.compile(r"^[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9_]{1,23}$")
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


def _read():
    """(instruções, bots) como estão no arquivo."""
    try:
        data = json.loads(FILE.read_text())
    except (OSError, ValueError):
        return [], []
    if not isinstance(data, dict):
        return [], []
    ok = lambda xs: [x for x in xs if isinstance(x, dict) and x.get("id")] if isinstance(xs, list) else []
    return ok(data.get("regras")), ok(data.get("bots"))


def _load():
    return _read()[0]


def _save(rules, bots=None):
    """bots None: ficam os que estão no arquivo (quem só mexe em instrução não precisa ler os bots)."""
    if bots is None:
        bots = _read()[1]
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"regras": rules, "bots": bots} if bots else {"regras": rules}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)


BOT_FIELDS = ("nome", "titulo", "proposito", "agente", "skills", "licoes")


def _view(r, by_bot):
    """O caso com o que é do bot: persona, agente, skills, lições e onde. Liga só se os dois ligam; sombra se um dos dois."""
    b = by_bot.get(r.get("bot"))
    if not b:
        return r
    out = {k: v for k, v in r.items() if k not in BOT_FIELDS}
    out.update({k: b[k] for k in BOT_FIELDS if b.get(k)})
    out.update(onde=b["onde"], ligada=bool(b.get("ligada") and r.get("ligada")), sombra=bool(b.get("sombra") or r.get("sombra")))
    return out


def _bot_view(b, rules):
    """O bot chamado pelo nome (@Nome no Falar com o Jarbas), sem caso: a tarefa é o propósito, com os casos de contexto."""
    cases = [r for r in rules if r.get("bot") == b["id"] and not r.get("arquivada")]
    if b.get("agente"):
        lines = "".join(f"\n- Quando {r['quando']}: {r['faca']}" for r in cases)
        do = (b.get("proposito") or "Faça o que o usuário pedir.") + (f"\nSeus casos:{lines}" if lines else "")
    else:
        do = cases[0]["faca"] if cases else (b.get("proposito") or "")
    return {**{k: b[k] for k in BOT_FIELDS if b.get(k)}, "id": b["id"], "bot": b["id"], "onde": b["onde"],
            "ligada": bool(b.get("ligada")), "sombra": bool(b.get("sombra")),
            "quando": "o usuário chamou você pelo nome", "faca": do}


def load():
    """As instruções, cada caso de bot já com os campos do bot."""
    with _lock:
        rules, bots_ = _read()
    by_bot = {b["id"]: b for b in bots_}
    return [_view(r, by_bot) for r in rules]


def bots():
    """Os bots como estão guardados, cada um com os ids dos casos."""
    with _lock:
        rules, bots_ = _read()
    return [{**b, "casos": [r["id"] for r in rules if r.get("bot") == b["id"]]} for b in bots_]


def get(rule_id):
    """O caso (com o bot) ou, se o id é de um bot, o bot chamado pelo nome."""
    with _lock:
        rules, bots_ = _read()
    by_bot = {b["id"]: b for b in bots_}
    r = next((x for x in rules if x["id"] == rule_id), None)
    if r:
        return _view(r, by_bot)
    b = by_bot.get(rule_id)
    return _bot_view(b, rules) if b else None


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


def _name(raw, bots_, own_id=None):
    """A persona do bot (@Sensato): sem o @, única entre os bots (sem diferença de maiúscula). "" = sem nome."""
    name = str(raw or "").strip().lstrip("@").strip()
    if not name:
        return ""
    if not NAME.match(name):
        raise ValueError(i18n.t("The bot name goes from 2 to 24 letters, digits or _, starting with a letter."))
    if any(b["id"] != own_id and (b.get("nome") or "").lower() == name.lower() for b in bots_):
        raise ValueError(i18n.t("There is already a bot named @{name}.", name=name))
    return name


def _agent(raw):
    """O agente do bot: {modelo, pode}. None = o Faça é o texto mandado (sem Claude)."""
    if not raw:
        return None
    if not isinstance(raw, dict) or raw.get("modelo") not in MODELS:
        raise ValueError(i18n.t("Choose the bot's model."))
    pode = raw.get("pode") or []
    if not isinstance(pode, list) or any(x not in CAN for x in pode):
        raise ValueError(i18n.t("Unknown tool for the bot."))
    return {"modelo": raw["modelo"], "pode": [x for x in CAN if x in pode]}


def _title(raw):
    """A tarefa do bot em poucas palavras ("Revisor antes do commit"): o que aparece ao lado do @nome. Corta na palavra."""
    text = " ".join(str(raw or "").split())
    return text if len(text) <= MAX_TITLE else text[:MAX_TITLE + 1].rsplit(" ", 1)[0][:MAX_TITLE]


def by_name(name):
    """O bot chamado pelo nome, como o get de um id de bot."""
    name = str(name or "").lstrip("@").lower()
    b = next((x for x in bots() if name and (x.get("nome") or "").lower() == name), None)
    return get(b["id"]) if b else None


def _set(d, key, value):
    if value:
        d[key] = value
    else:
        d.pop(key, None)


def _bot_fields(b, body, bots_):
    """Aplica no bot o que veio (nome, titulo, proposito, agente, skills, licao, licoes). True se mudou modelo ou ferramentas."""
    if "nome" in body:
        _set(b, "nome", _name(body["nome"], bots_, b["id"]))
    if "titulo" in body:
        _set(b, "titulo", _title(body["titulo"]))
    if "proposito" in body:
        text = " ".join(str(body.get("proposito") or "").split())
        if len(text) > MAX_PURPOSE:
            raise ValueError(i18n.t("What the bot is for goes up to {max} characters.", max=MAX_PURPOSE))
        _set(b, "proposito", text)
    if "skills" in body:
        try:
            _set(b, "skills", skills_mod.clean(body["skills"]))
        except ValueError:
            raise ValueError(i18n.t("That skill is not installed.")) from None
    if lesson := " ".join(str(body.get("licao") or "").split())[:MAX_LESSON]:
        b["licoes"] = [x for x in b.get("licoes", []) if x != lesson][-(MAX_LESSONS - 1):] + [lesson]
    if isinstance(body.get("licoes"), list):  # tirar lição: a lista que fica
        keep = [str(x) for x in body["licoes"]]
        _set(b, "licoes", [x for x in b.get("licoes", []) if x in keep])
    if "agente" in body:
        agent = _agent(body["agente"])
        if agent != b.get("agente"):  # outro modelo ou outras ferramentas: a prova recomeça
            _set(b, "agente", agent)
            return True
    return False


def _new_bot(body, bots_, onde, sombra, now=None):
    b = {"id": "b" + secrets.token_hex(4), "onde": onde, "ligada": True, "sombra": sombra,
         "criada": (now or datetime.now(timezone.utc)).isoformat()}
    if sombra:
        b["sombraEm"] = b["criada"]
    _bot_fields(b, body, bots_)
    return b


def _case(when, do, onde, origem, now, **extra):
    return {"id": "r" + secrets.token_hex(4), "quando": when, "faca": do, "onde": onde, "ligada": True, "origem": origem,
            "criada": (now or datetime.now(timezone.utc)).isoformat(), **extra}


def add(body, agents, now=None, origem="voce"):
    """Uma instrução. {bot: id}: um caso novo desse bot (começa em sombra). Com nome ou agente: um bot de um caso.
    origem: "voce" (o app) ou "jarbas" (a revisão diária); nunca vem do corpo do pedido."""
    when, do = _texts(body)
    with _lock:
        rules, bots_ = _read()
        b = None
        if body.get("bot"):
            b = next((x for x in bots_ if x["id"] == str(body["bot"])), None)
            if b is None:
                raise ValueError(i18n.t("That bot no longer exists."))
            rule = _case(when, do, b["onde"], origem, now, sombra=body.get("sombra") is not False, bot=b["id"])
        else:
            rule = _case(when, do, _where(body.get("onde"), agents), origem, now, sombra=body.get("sombra") is not False,
                         texto=" ".join(str(body.get("texto") or "").split())[:MAX_TEXT])
            if body.get("nome") or body.get("agente"):  # o bot leva o modo; o caso nasce provado
                b = _new_bot(body, bots_, rule["onde"], rule["sombra"], now)
                bots_.append(b)
                rule.update(bot=b["id"], sombra=False)
        if any((r.get("quando"), r.get("faca"), r.get("onde"), r.get("bot")) == (when, do, rule["onde"], rule.get("bot")) for r in rules):
            raise ValueError(i18n.t("That instruction already exists."))
        rules.append(rule)
        _save(rules, bots_)
        return _view(rule, {x["id"]: x for x in bots_})


def add_bot(body, agents, now=None):
    """{bot: {nome, titulo, proposito, agente, skills, onde, sombra}, casos: [{quando, faca}], assumir: [ids de instruções suas]}:
    o bot e os casos numa gravação só. As assumidas voltam a ser instruções soltas se o bot for apagado."""
    raw = body.get("bot") if isinstance(body.get("bot"), dict) else {}
    cases = body.get("casos") if isinstance(body.get("casos"), list) else []
    take = [str(x) for x in body.get("assumir") or [] if isinstance(body.get("assumir"), list)]
    if len(cases) > MAX_CASES:
        raise ValueError(i18n.t("A bot has up to {max} cases.", max=MAX_CASES))
    with _lock:
        rules, bots_ = _read()
        b = _new_bot(raw, bots_, _where(raw.get("onde") or {"tipo": "todas"}, agents), raw.get("sombra") is not False, now)
        if not b.get("nome"):
            raise ValueError(i18n.t("Give the bot a name."))
        new = [_case(*_texts(c if isinstance(c, dict) else {}), b["onde"], "voce", now, sombra=False, bot=b["id"]) for c in cases]
        taken = [r for r in rules if r["id"] in take and not r.get("bot")]
        if not new and not taken:
            raise ValueError(i18n.t("The bot needs at least one case."))
        for r in taken:
            r.update(bot=b["id"], assumida=True)
        bots_.append(b)
        _save(rules + new, bots_)
        return {**b, "casos": [r["id"] for r in taken + new]}


def update(rule_id, body, agents):
    """Num caso ou instrução: {ligada} | {sombra} | {quando, faca, texto?, onde?} (mudar o texto volta o caso para a sombra).
    Num bot (ou num caso, para o bot dele): {nome, titulo, proposito, agente, skills, licao, licoes, onde}; num bot, {ligada, sombra} é o modo."""
    with _lock:
        rules, bots_ = _read()
        b = next((x for x in bots_ if x["id"] == rule_id), None)
        r = None if b else next((x for x in rules if x["id"] == rule_id), None)
        if r is None and b is None:
            raise ValueError(i18n.t("That instruction no longer exists."))
        if r is not None:
            b = next((x for x in bots_ if x["id"] == r.get("bot")), None)
            if b is None and (body.get("nome") or body.get("agente")):  # instrução solta que vira bot
                b = _new_bot({}, bots_, r["onde"], bool(r.get("sombra")), None)
                bots_.append(b)
                r.update(bot=b["id"], sombra=False)
        mode = r if r is not None else b
        was = b is not None and b.get("sombra")
        if b is not None and _bot_fields(b, body, bots_):
            b["sombra"] = True
        if r is not None and ("quando" in body or "faca" in body):
            when, do = _texts({**r, **body})
            if (when, do) != (r["quando"], r["faca"]):
                _new_version(r)
                r.update(quando=when, faca=do, sombra=True)
            if "texto" in body:
                r["texto"] = " ".join(str(body.get("texto") or "").split())[:MAX_TEXT]
        if "onde" in body:
            (b if b is not None else r)["onde"] = _where(body["onde"], agents)
        if "ligada" in body:
            mode["ligada"] = body["ligada"] is True
        if body.get("sombra") is False:  # depois do texto: "Ligar direto" ao editar vale
            mode["sombra"] = False
        elif body.get("sombra") is True:
            mode["sombra"] = True
        if b is not None and b.get("sombra") and not was:  # a prova da sombra do bot recomeça
            b["sombraEm"] = datetime.now(timezone.utc).isoformat()
            b.pop("adiado", None)
        if b is not None and r is None and isinstance(body.get("adiado"), int) and body["adiado"] >= 0:  # "Ainda não" na faixa
            b["adiado"] = body["adiado"]
        if b is not None and r is None and ("voltou" in body or not b.get("sombra")):  # "Entendi" ou voltou a agir: o aviso sai
            b.pop("voltou", None)
        _save(rules, bots_)
        by_bot = {x["id"]: x for x in bots_}
        return _view(r, by_bot) if r is not None else {**b, "casos": [x["id"] for x in rules if x.get("bot") == b["id"]]}


def remove(rule_id):
    """Apaga a instrução, ou o bot com os casos dele (as instruções que ele assumiu voltam a ser soltas, em sombra)."""
    with _lock:
        rules, bots_ = _read()
        if any(b["id"] == rule_id for b in bots_):
            for r in rules:
                if r.get("bot") == rule_id and r.get("assumida"):
                    del r["bot"], r["assumida"]
                    r["sombra"] = True
            _save([r for r in rules if r.get("bot") != rule_id], [b for b in bots_ if b["id"] != rule_id])
            return
        left = [r for r in rules if r["id"] != rule_id]
        if len(left) == len(rules):
            raise ValueError(i18n.t("That instruction no longer exists."))
        _save(left, bots_)


def demote(bot_id, info):
    """O bot agia e você cancelou a resposta dele: volta para a sombra (a prova recomeça) e avisa no "Para você"."""
    with _lock:
        rules, bots_ = _read()
        b = next((x for x in bots_ if x["id"] == bot_id), None)
        if b is None or b.get("sombra"):
            return False
        now = datetime.now(timezone.utc).isoformat()
        b.update(sombra=True, sombraEm=now, voltou={"at": now, **info})
        b.pop("adiado", None)
        _save(rules, bots_)
        return True


def errou(rule_id, info):
    """Você marcou como errada uma resposta que esta instrução deu: ela (ou o bot dela) volta para a sombra e a prova recomeça.
    Devolve o que desfaz_errou precisa, ou None se já estava na sombra ou não existe mais."""
    with _lock:
        rules, bots_ = _read()
        r = next((x for x in rules if x["id"] == rule_id), None)
        b = next((x for x in bots_ if r and x["id"] == r.get("bot")), None)
        bot = bool(b and b.get("agente"))
        if r is None or r.get("sombra") or b and b.get("sombra"):
            return None
    if bot:
        return {"bot": b["id"]} if demote(b["id"], info) else None
    with _lock:
        rules = _load()
        r = next((x for x in rules if x["id"] == rule_id), None)
        if r is None or r.get("sombra"):
            return None
        v = r.setdefault("vida", {})
        antes = {k: v.get(k, 0) for k in ("iguais", "diferentes")}
        v.update(iguais=0, diferentes=1)
        r["sombra"] = True
        _save(rules)
        return antes


def desfaz_errou(rule_id, antes):
    """O "Errado" foi engano: volta a agir, com a prova que tinha. Se você já mexeu nela, não toca."""
    with _lock:
        rules, bots_ = _read()
        if antes.get("bot"):
            b = next((x for x in bots_ if x["id"] == antes["bot"]), None)
            if b and b.get("sombra") and b.get("voltou"):
                b["sombra"] = False
                b.pop("voltou"), b.pop("sombraEm", None)
                _save(rules, bots_)
            return
        r = next((x for x in rules if x["id"] == rule_id), None)
        if r and r.get("sombra"):
            r["sombra"] = False
            r.setdefault("vida", {}).update(antes)
            _save(rules, bots_)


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
