"""Aprender com você (Ajustes → Instruções): lê o que você respondeu às sessões nos últimos N dias e sugere instruções.
"Sugerir bot" (Bots) lê as mesmas paradas atrás de tarefas que você pede sempre (rodar testes, olhar o diff, validar
na tela) e sugere bots: @Nome, o prompt, o modelo e o que ele pode usar. Ficam em sugestoes.json, chave "bots".

As paradas vêm de scripts/minerar.py (~/.jarbas/aprendizado/paradas.jsonl). O Sonnet só aponta padrões pelos números
das paradas; quem conta as ocorrências, confere o projeto e barra commit/push/deploy/apagar é este código.
As sugestões ficam em ~/.jarbas/sugestoes.json até você adicionar ou descartar.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import i18n
from . import regras as regras_mod
from .classify import HOME, call_haiku
from .decide import NEVER

FILE = HOME / "sugestoes.json"
STOPS = HOME / "aprendizado" / "paradas.jsonl"
ROOT = Path(__file__).resolve().parent.parent
DAYS = (7, 14, 30)
MODEL = "sonnet"
MAX_ROWS = 300
MIN_HITS = 3
MAX_SUGS = 8
SHORT = 12  # "continua", "sim", "1", "a": o Age já cuida
KINDS = {"instrucao", "correcao", "erro_continua", "aprovacao", "opcao"}
_lock = threading.Lock()
_job = None

SYSTEM = """Você ajuda o usuário a ensinar o Jarbas, o assistente que responde pelas sessões do Claude Code dele quando elas param.
Abaixo estão paradas reais: o fim do que a sessão disse e o que o usuário respondeu, com um número [n] e o projeto.
Ache respostas que o usuário dá de novo e de novo, na mesma situação, e que poderiam virar uma instrução fixa.
Para cada padrão:
- quando: a situação, do ponto de vista da sessão parada (até 140 caracteres; ex.: "a sessão trouxer uma lista de “Achados”").
- faca: o texto que o Jarbas mandaria, na voz do usuário, em português do Brasil, direto (até 300 caracteres).
- onde: "todas" se aparece em projetos diferentes; "projeto" se só faz sentido num projeto (diga qual em projeto).
- ids: os números [n] das paradas em que o usuário respondeu isso. Só ids que existem. Pelo menos 3.
O Quando é sempre algo que a sessão faz ou diz ao parar, nunca algo que o usuário começa (o Jarbas só age quando a sessão para).
Ignore respostas que dependem do assunto do momento (uma tela específica, um bug específico), perguntas do usuário e pedidos de status.
Nunca sugira nada que envolva commit, push, deploy, merge, apagar ou produção.
No máximo 8 padrões, os mais repetidos primeiro. Se não houver padrão, devolva lista vazia."""
SCHEMA = {"type": "object", "properties": {"sugestoes": {"type": "array", "items": {"type": "object", "properties": {
    "quando": {"type": "string"}, "faca": {"type": "string"}, "onde": {"type": "string", "enum": ["todas", "projeto"]},
    "projeto": {"type": "string"}, "ids": {"type": "array", "items": {"type": "integer"}}},
    "required": ["quando", "faca", "onde", "ids"]}}}, "required": ["sugestoes"]}


BOT_SYSTEM = """Você ajuda o usuário a criar bots no Jarbas, o assistente que acompanha as sessões do Claude Code dele.
Um bot é uma persona com um propósito e vários casos. Cada caso é uma situação em que a sessão para (Quando) e o que o bot faz (Faça):
ele roda um Claude na pasta da sessão, investiga e responde por ele.
Abaixo estão paradas reais (o fim do que a sessão disse e o que o usuário respondeu, com um número [n] e o projeto) e as instruções soltas que ele já tem.
Ache trabalhos que o usuário pede de novo e de novo e que um bot faria sozinho antes de responder: rodar os testes, ler o diff,
conferir o servidor, validar a tela no navegador, comparar com o mockup, revisar o que a sessão fez.
Junte no MESMO bot os trabalhos do mesmo tipo (ex.: validar entrega, subir e conferir o servidor, conferir antes do próximo ciclo
são casos de um @Validador). Prefira poucos bots com vários casos a muitos bots de um caso só.
Não sugira bot para resposta fixa (ex.: "continua", "sim", "opção 2"): isso já é instrução simples.
Para cada bot:
- nome: a persona, uma palavra em português, de 3 a 20 letras, sem espaço nem acento (ex.: Revisor, Validador, Designer).
- titulo: o que ele faz em poucas palavras (até 40 caracteres).
- proposito: para que ele serve, na voz do usuário, em 1 ou 2 frases (até 300 caracteres).
- casos: de 1 a 4. quando: a situação, do ponto de vista da sessão parada (até 140 caracteres; ex.: "a sessão disser que terminou uma tela").
  faca: o que o bot confere e o que responde à sessão, no imperativo (até 380 caracteres). ids: os números [n] das paradas em que o usuário pediu isso (só ids que existem).
- assumir: os ids das INSTRUÇÕES SOLTAS que são o mesmo trabalho deste bot (pode ser nenhuma).
- modelo: "haiku" para conferência simples, "sonnet" para revisão de código ou tela, "opus" só para análise difícil.
- pode: o que ele precisa, entre "arquivos" (ler o projeto), "comandos" (git que só lê, testes, srv) e "navegador" (abrir e ler páginas).
- onde: "todas" se aparece em projetos diferentes; "projeto" se só faz sentido num projeto (diga qual em projeto).
O Quando é sempre algo que a sessão faz ou diz ao parar. Nunca sugira nada que envolva commit, push, deploy, merge, apagar ou produção.
No máximo 5 bots, os mais repetidos primeiro. Se não houver padrão, devolva lista vazia."""
BOT_SCHEMA = {"type": "object", "properties": {"bots": {"type": "array", "items": {"type": "object", "properties": {
    "nome": {"type": "string"}, "titulo": {"type": "string"}, "proposito": {"type": "string"},
    "casos": {"type": "array", "items": {"type": "object", "properties": {
        "quando": {"type": "string"}, "faca": {"type": "string"}, "ids": {"type": "array", "items": {"type": "integer"}}},
        "required": ["quando", "faca", "ids"]}},
    "assumir": {"type": "array", "items": {"type": "string"}},
    "modelo": {"type": "string", "enum": ["haiku", "sonnet", "opus"]},
    "pode": {"type": "array", "items": {"type": "string", "enum": ["arquivos", "comandos", "navegador"]}},
    "onde": {"type": "string", "enum": ["todas", "projeto"]}, "projeto": {"type": "string"}},
    "required": ["nome", "titulo", "proposito", "casos", "assumir", "modelo", "pode", "onde"]}}}, "required": ["bots"]}
MIN_CASE_HITS = 2  # um caso do bot agrupado precisa de 2 paradas; o bot, de MIN_HITS no total (ou de 2 instruções assumidas)
MAX_BOTS = 5


def language_note():
    return (f"\nIdioma: escreva quando em {i18n.name()}, em vez do idioma indicado acima. "
            f"Escreva faca no idioma em que o usuário respondeu nas paradas.")


def _clean(text, n):
    return " ".join(str(text or "").split())[:n]


def _key(text):
    return re.sub(r"[^\w]+", " ", (text or "").lower()).strip()


def _load():
    try:
        data = json.loads(FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, FILE)


def status():
    """O que vai no estado do app: as sugestões e se está lendo agora."""
    data = _load()
    out = {k: data.get(k) for k in ("at", "dias", "lidas", "curtas", "erro") if data.get(k) is not None}
    out["sugestoes"] = data.get("sugestoes", [])
    bots = dict(data.get("bots") or {})
    bots.setdefault("sugestoes", [])
    if _job and _job.is_alive():
        if getattr(_job, "bots", False):
            bots["lendo"] = True
        else:
            out["lendo"] = True
            out["lendoDias"] = getattr(_job, "dias", None)
    out["bots"] = bots
    return out


def remine():
    """Atualiza paradas.jsonl (só relê o transcript que mudou)."""
    subprocess.run([sys.executable, str(ROOT / "scripts" / "minerar.py")], cwd=str(ROOT), capture_output=True,
                   text=True, timeout=300, check=True)


def pick(stops, days, now):
    """As paradas que valem ler: suas (não do Jarbas), do período, com resposta que ensina algo."""
    since = now - timedelta(days=days)
    rows, short = [], 0
    for x in stops:
        try:
            at = datetime.fromisoformat(str(x.get("at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if at < since or x.get("jarbas") or x.get("kind") not in KINDS:
            continue
        reply = _clean(x.get("reply"), 400)
        if len(reply) < SHORT:
            short += 1
            continue
        if NEVER.search(reply):
            continue
        rows.append({**x, "_at": at, "reply": reply})
    return rows, short


def prompt_of(rows, names):
    lines = []
    for i, x in enumerate(rows, 1):
        ask = _clean(x.get("ask"), 400)[-180:]
        lines.append(f"[{i}] {names[i - 1]} · sessão: …{ask}\n    você: {_clean(x['reply'], 220)}")
    return "PARADAS:\n" + "\n".join(lines)


def _evidence(s, rows, projects, faca, prefix="s", need=None):
    """Os ids que o modelo apontou, conferidos: None se não fecha (projeto errado ou menos de MIN_HITS)."""
    ids = sorted({i for i in s.get("ids") or [] if isinstance(i, int) and 1 <= i <= len(rows)})
    hits = [rows[i - 1] for i in ids]
    roots = [projects[i - 1] for i in ids]
    onde = {"tipo": "todas"}
    if s.get("onde") == "projeto":
        want = str(s.get("projeto") or "").strip().lower()
        root = next((r for r in roots if r and os.path.basename(r).lower() == want), None)
        if root is None:
            return None
        hits = [h for h, r in zip(hits, roots) if r == root]
        onde = {"tipo": "projeto", "raiz": root, "nome": os.path.basename(root)}
    if len(hits) < (need or MIN_HITS):
        return None
    names = sorted({os.path.basename(r or h.get("cwd") or "?") for h, r in zip(hits, roots)})
    last = sorted(hits, key=lambda h: h["_at"], reverse=True)
    return {"id": prefix + hashlib.sha1(_key(faca).encode()).hexdigest()[:8], "onde": onde, "vezes": len(hits), "projetos": names,
            "sessoes": len({h.get("sessionId") or id(h) for h in hits}),
            "exemplos": [{"projeto": os.path.basename(h.get("cwd") or "?"), "at": h["_at"].isoformat(),
                          "resposta": _clean(h["reply"], 200)} for h in last[:3]]}


def check(found, rows, projects, existing, dismissed):
    """Só passa o que o código confirma: ids reais, ≥3, projeto bate, sem risco e sem repetir o que já existe."""
    out, seen = [], set(existing) | set(dismissed)
    for s in found:
        quando, faca = _clean(s.get("quando"), regras_mod.MAX_WHEN), _clean(s.get("faca"), regras_mod.MAX_DO)
        if not quando or not faca or NEVER.search(faca) or _key(faca) in seen:
            continue
        ev = _evidence(s, rows, projects, faca)
        if ev is None:
            continue
        seen.add(_key(faca))
        out.append({**ev, "quando": quando, "faca": faca})
    return sorted(out, key=lambda s: -s["vezes"])[:MAX_SUGS]


def check_bots(found, rows, projects, rules, dismissed, bots_=()):
    """Como check, por caso: cada caso com MIN_CASE_HITS paradas reais e o bot com MIN_HITS no total (ou 2 instruções soltas
    assumidas). Nome válido e livre (entre os bots e as outras sugestões), modelo e ferramentas da lista, editar nunca."""
    out, seen = [], {_key(r.get("faca")) for r in rules} | set(dismissed)
    taken = {(b.get("nome") or "").lower() for b in bots_}
    loose = {r["id"]: r for r in rules if not r.get("bot") and not r.get("arquivada")}
    for s in found:
        nome = str(s.get("nome") or "").strip().lstrip("@")
        if not regras_mod.NAME.match(nome) or nome.lower() in taken:
            continue
        casos, hits = [], []
        for c in s.get("casos") or []:
            quando, faca = _clean(c.get("quando"), regras_mod.MAX_WHEN), _clean(c.get("faca"), regras_mod.MAX_DO)
            if not quando or not faca or NEVER.search(faca) or NEVER.search(quando) or _key(faca) in seen:
                continue
            ev = _evidence({**s, "ids": c.get("ids")}, rows, projects, faca, prefix="b", need=MIN_CASE_HITS)
            if ev is None:
                continue
            casos.append({"quando": quando, "faca": faca, "vezes": ev["vezes"], "exemplos": ev["exemplos"][:2], "_ev": ev})
            hits.append(ev)
        took = [{"id": i, "quando": loose[i]["quando"], "faca": loose[i]["faca"]} for i in dict.fromkeys(s.get("assumir") or []) if i in loose]
        total = sum(e["vezes"] for e in hits)
        if not casos and not took or (total < MIN_HITS and len(took) < 2):
            continue
        sid = "b" + hashlib.sha1((nome.lower() + "|" + "|".join(sorted(_key(c["faca"]) for c in casos) + [t["id"] for t in took])).encode()).hexdigest()[:8]
        if sid in seen:
            continue
        taken.add(nome.lower())
        seen.update(_key(c["faca"]) for c in casos)
        onde = hits[0]["onde"] if hits else {"tipo": "todas"}
        pode = [x for x in ("arquivos", "comandos", "navegador") if x in (s.get("pode") or [])]
        modelo = s.get("modelo") if s.get("modelo") in ("haiku", "sonnet", "opus") else "sonnet"
        out.append({"id": sid, "nome": nome, "titulo": regras_mod._title(s.get("titulo")),
                    "proposito": _clean(s.get("proposito"), regras_mod.MAX_PURPOSE), "agente": {"modelo": modelo, "pode": pode},
                    "onde": onde, "vezes": total, "projetos": sorted({p for e in hits for p in e["projetos"]}),
                    "sessoes": sum(e["sessoes"] for e in hits), "assumir": took,
                    "casos": [{k: v for k, v in c.items() if k != "_ev"} for c in casos]})
    return sorted(out, key=lambda s: -(s["vezes"] + 3 * len(s["assumir"])))[:MAX_BOTS]


def _rows(days, now, mine):
    if mine:
        remine()
    stops = []
    if STOPS.exists():
        for line in STOPS.read_text().splitlines():
            try:
                stops.append(json.loads(line))
            except ValueError:
                pass
    rows, short = pick(stops, days, now)
    read = len(rows)
    rows = sorted(rows, key=lambda x: x["_at"])[-MAX_ROWS:]
    projects = [regras_mod.project_of(x.get("cwd")) for x in rows]
    names = [os.path.basename(p or x.get("cwd") or "?") for p, x in zip(projects, rows)]
    return rows, short, read, projects, names


def learn_bots(days, caller=call_haiku, now=None, mine=True):
    now = now or datetime.now(timezone.utc)
    rows, _short, read, projects, names = _rows(days, now, mine)
    rules = regras_mod.load()
    loose = [r for r in rules if not r.get("bot") and not r.get("arquivada")]
    extra = "\n\nINSTRUÇÕES SOLTAS:\n" + ("\n".join(f"- [{r['id']}] Quando {r['quando']} → {r['faca'][:160]}" for r in loose) or "(nenhuma)")
    found = caller(prompt_of(rows, names) + extra, system=BOT_SYSTEM + language_note(), schema=BOT_SCHEMA, model=MODEL,
                   timeout=300).get("bots", []) if rows or loose else []
    with _lock:
        data = _load()
        sugs = check_bots(found, rows, projects, rules, data.get("descartadas", []), regras_mod.bots())
        data["bots"] = {"at": now.isoformat(), "dias": days, "lidas": read, "sugestoes": sugs}
        _save(data)
    return data["bots"]


def learn(days, caller=call_haiku, now=None, mine=True):
    now = now or datetime.now(timezone.utc)
    rows, short, read, projects, names = _rows(days, now, mine)
    found = caller(prompt_of(rows, names), system=SYSTEM + language_note(), schema=SCHEMA, model=MODEL, timeout=300).get("sugestoes", []) if rows else []
    existing = [_key(r.get("faca")) for r in regras_mod.load()]
    with _lock:  # relê aqui: o que você descartou enquanto eu lia não volta
        data = _load()
        sugs = check(found, rows, projects, existing, data.get("descartadas", []))
        data.update(at=now.isoformat(), dias=days, lidas=read, curtas=short, sugestoes=sugs)
        data.pop("erro", None)
        _save(data)
    return data


def start(days, on_done=None, bots=False):
    """Roda em segundo plano; o app vê "lendo" no estado e as sugestões quando acabar."""
    global _job
    if days not in DAYS:
        raise ValueError(i18n.t("Choose 7, 14 or 30 days."))
    if _job and _job.is_alive():
        raise ValueError(i18n.t("I am already reading. Wait for it to finish."))

    def run():
        try:
            learn_bots(days) if bots else learn(days)
        except Exception as exc:  # o Sonnet ou a mineração falharam: fica o aviso, as sugestões antigas continuam
            with _lock:
                data = _load()
                err = i18n.t("I could not read right now ({reason}). Try again.", reason=_clean(exc, 140))
                if bots:
                    data["bots"] = {**(data.get("bots") or {}), "erro": err}
                else:
                    data["erro"] = err
                _save(data)
        if on_done:
            on_done()

    _job = threading.Thread(target=run, daemon=True)
    _job.dias = days
    _job.bots = bots
    _job.start()


def _lists(data):
    """As duas listas de sugestões (instruções e bots), para has/drop valerem nas duas."""
    return [data.setdefault("sugestoes", []), (data.get("bots") or {}).get("sugestoes", [])]


def has(sug_id):
    return any(s.get("id") == sug_id for lst in _lists(_load()) for s in lst)


def dismiss_text(faca):
    """O texto não volta nas próximas leituras (Desfazer de uma instrução que o Jarbas criou)."""
    with _lock:
        data = _load()
        data["descartadas"] = sorted(set(data.get("descartadas", [])) | {_key(faca)})
        _save(data)


def drop(sug_id, dismiss=True):
    """Tira a sugestão da lista; descartada não volta nas próximas leituras."""
    with _lock:
        data = _load()
        hit = next((s for lst in _lists(data) for s in lst if s.get("id") == sug_id), None)
        if hit is None:
            return False
        for lst in _lists(data):
            if hit in lst:
                lst.remove(hit)
        if dismiss:
            gone = {_key(c["faca"]) for c in hit["casos"]} | {hit["id"]} if "casos" in hit else {_key(hit["faca"])}  # bot: os casos e o id
            data["descartadas"] = sorted(set(data.get("descartadas", [])) | gone)
        _save(data)
        return True
