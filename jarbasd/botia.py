"""A IA que ajuda a montar bots: o rascunho a partir de "O que ele tem que fazer?" e as skills que combinam com ele.

O modelo propõe, este código confere: nome válido e livre, ferramentas da lista (editar nunca vem sugerido), skills instaladas,
instruções assumidas que existem e estão soltas, nada de commit/push/deploy. Nada é gravado aqui: o app mostra e você cria.
A busca online vai ao skills.sh só com palavras-chave genéricas e devolve o comando de instalar para você copiar;
o Jarbas não baixa nem instala skill.
"""
import json
import re
import ssl
import urllib.parse
import urllib.request

from . import i18n, regras
from . import skills as skills_mod
from .classify import call_haiku
from .decide import NEVER

MODEL = "sonnet"
MAX_TEXT = 1200
CAN = ("arquivos", "comandos", "navegador")
SEARCH = "https://skills.sh/api/search?q="
SOURCE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")  # dono/repositório do GitHub; domínios soltos ficam de fora
MAX_ONLINE = 5

DRAFT_SYSTEM = """Você ajuda o usuário a criar um bot no Jarbas, o assistente que acompanha as sessões do Claude Code dele e responde por ele quando a sessão para.
Um bot é uma persona com um propósito e vários casos. Cada caso é uma situação em que a sessão para (Quando) e o que o bot faz (Faça).
Quando um caso acontece, o bot roda um Claude na pasta da sessão, investiga com as ferramentas dele e responde à sessão.
Do parágrafo do usuário, monte:
- nome: a persona, uma palavra em português, de 3 a 20 letras, sem espaço nem acento (ex.: Revisor, Designer, Vigia).
- titulo: o que ele faz em poucas palavras (até 40 caracteres).
- proposito: para que ele serve, na voz do usuário, em 1 ou 2 frases (até 300 caracteres). O Jarbas lê isto para escolher o bot.
- casos: de 1 a 4. quando: a situação, do ponto de vista da sessão parada (até 140 caracteres; ex.: "a sessão disser que terminou uma tela"), sem começar com "Quando". faca: o que o bot confere e o que responde à sessão, no imperativo (até 380 caracteres).
- modelo: "haiku" para conferência simples, "sonnet" para revisão de código ou tela, "opus" só para análise difícil.
- pode: entre "arquivos" (ler o projeto), "comandos" (git que só lê, testes, srv) e "navegador" (abrir e ler páginas). Só o que ele precisa.
- skills: das SKILLS INSTALADAS, só as que ensinam o que este bot faz (no máximo 3; pode ser nenhuma).
- assumir: das INSTRUÇÕES SOLTAS, os ids das que este bot passa a cuidar porque são o mesmo trabalho (pode ser nenhuma).
Não acrescente nada que o usuário não pediu. Nunca inclua commit, push, deploy, merge, apagar ou produção."""
DRAFT_SCHEMA = {"type": "object", "properties": {
    "nome": {"type": "string"}, "titulo": {"type": "string"}, "proposito": {"type": "string"},
    "casos": {"type": "array", "items": {"type": "object", "properties": {"quando": {"type": "string"}, "faca": {"type": "string"}},
                                         "required": ["quando", "faca"]}},
    "modelo": {"type": "string", "enum": ["haiku", "sonnet", "opus"]},
    "pode": {"type": "array", "items": {"type": "string", "enum": list(CAN)}},
    "skills": {"type": "array", "items": {"type": "string"}}, "assumir": {"type": "array", "items": {"type": "string"}}},
    "required": ["nome", "titulo", "proposito", "casos", "modelo", "pode", "skills", "assumir"]}

SKILLS_SYSTEM = """Você escolhe skills do Claude Code para um bot do Jarbas. Uma skill é um guia de como fazer um trabalho.
instaladas: das SKILLS INSTALADAS, as que ensinam o que este bot faz (no máximo 3, as mais úteis primeiro; pode ser nenhuma).
busca: 2 a 4 palavras-chave em inglês para procurar skills novas para este trabalho (ex.: "browser visual testing"). Só o tipo de trabalho: nunca nome de projeto, empresa, pessoa, cliente ou caminho."""
SKILLS_SCHEMA = {"type": "object", "properties": {"instaladas": {"type": "array", "items": {"type": "string"}}, "busca": {"type": "string"}},
                 "required": ["instaladas", "busca"]}


def _clean(text, n):
    return " ".join(str(text or "").split())[:n]


def _installed_text():
    return "\n".join(f"- {s['nome']}: {s['descricao'][:160]}" for s in skills_mod.describe()) or "(nenhuma)"


def _loose(rules):
    return [r for r in rules if not r.get("bot") and not r.get("arquivada")]


def draft_bot(text, caller=call_haiku):
    """O rascunho do bot para você conferir. ValueError (mensagem para a tela) se o texto não vale."""
    text = _clean(text, MAX_TEXT + 1)
    if not text:
        raise ValueError(i18n.t("Write what the bot has to do."))
    if len(text) > MAX_TEXT:
        raise ValueError(i18n.t("Up to {max} characters.", max=MAX_TEXT))
    rules = regras.load()
    loose = _loose(rules)
    prompt = (f"O QUE ELE TEM QUE FAZER (do usuário):\n<<<\n{text}\n>>>\n\nSKILLS INSTALADAS:\n{_installed_text()}\n\n"
              "INSTRUÇÕES SOLTAS:\n" + ("\n".join(f"- [{r['id']}] Quando {r['quando']} → {r['faca'][:160]}" for r in loose) or "(nenhuma)"))
    out = caller(prompt, system=DRAFT_SYSTEM + f"\nEscreva titulo, proposito e quando em {i18n.name()}; faca no idioma do usuário.",
                 schema=DRAFT_SCHEMA, model=MODEL, timeout=180)
    return check_draft(out, rules, regras.bots())


def check_draft(out, rules, bots_):
    """Confere o que o modelo devolveu: o que não vale sai (e o nome vazio pede que você dê um)."""
    taken = {(b.get("nome") or "").lower() for b in bots_}
    nome = _clean(out.get("nome"), 24).lstrip("@")
    if not regras.NAME.match(nome) or nome.lower() in taken:
        nome = ""
    casos = []
    for c in out.get("casos") or []:
        when = re.sub(r"^(when|quando)\b[\s,:]*", "", _clean(c.get("quando"), regras.MAX_WHEN), flags=re.I)
        do = _clean(c.get("faca"), regras.MAX_DO)
        if when and do and not NEVER.search(do) and not NEVER.search(when):
            casos.append({"quando": when, "faca": do})
    have = skills_mod.installed()
    loose = {r["id"]: r for r in _loose(rules)}
    return {"nome": nome, "titulo": regras._title(out.get("titulo")), "proposito": _clean(out.get("proposito"), regras.MAX_PURPOSE),
            "agente": {"modelo": out.get("modelo") if out.get("modelo") in regras.MODELS else "sonnet",
                       "pode": [x for x in CAN if x in (out.get("pode") or [])]},
            "casos": casos[:regras.MAX_CASES],
            "skills": [s for s in dict.fromkeys(out.get("skills") or []) if s in have][:3],
            "assumir": [{"id": i, "quando": loose[i]["quando"], "faca": loose[i]["faca"]} for i in dict.fromkeys(out.get("assumir") or []) if i in loose]}


def _context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def search_online(query, opener=None):
    """Skills do skills.sh para as palavras-chave: [{nome, fonte, instalacoes, comando, url}]. Erro de rede → []."""
    query = _clean(query, 80)
    if not query:
        return []
    req = urllib.request.Request(SEARCH + urllib.parse.quote(query), headers={"User-Agent": "jarbas", "Accept": "application/json"})
    try:
        raw = (opener or (lambda r: urllib.request.urlopen(r, timeout=15, context=_context()).read(200_000)))(req)
        found = json.loads(raw).get("skills") or []
    except (OSError, ValueError, AttributeError):
        return []
    have, out = skills_mod.installed(), []
    for s in found:
        src, sid = str(s.get("source") or ""), str(s.get("skillId") or "")
        if not SOURCE.match(src) or not skills_mod.NAME.match(sid) or sid in have:
            continue
        out.append({"nome": sid, "fonte": src, "instalacoes": int(s.get("installs") or 0),
                    "comando": f"npx skills add {src}@{sid} -g -y", "url": f"https://skills.sh/{src}/{sid}"})
        if len(out) == MAX_ONLINE:
            break
    return out


def suggest_skills(bot, caller=call_haiku, opener=None):
    """{instaladas: [{nome, descricao, tokens}], online: [...]} para o bot (salvo ou rascunho): {titulo, proposito, casos, skills}."""
    casos = "\n".join(f"- Quando {_clean(c.get('quando'), 200)}: {_clean(c.get('faca'), 300)}" for c in bot.get("casos") or [] if isinstance(c, dict))
    about = f"{_clean(bot.get('titulo'), 60)}\n{_clean(bot.get('proposito'), 400)}\n{casos}".strip()
    if not about:
        raise ValueError(i18n.t("Say what the bot is for first."))
    desc = skills_mod.describe()
    out = caller(f"O BOT:\n<<<\n{about}\n>>>\n\nSKILLS INSTALADAS:\n{_installed_text()}", system=SKILLS_SYSTEM, schema=SKILLS_SCHEMA)
    chosen = set(bot.get("skills") or [])
    by = {s["nome"]: s for s in desc}
    inst = [by[n] for n in dict.fromkeys(out.get("instaladas") or []) if n in by and n not in chosen][:3]
    return {"instaladas": inst, "online": search_online(out.get("busca") or "", opener)}
