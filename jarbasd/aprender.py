"""Aprender com você (Ajustes → Instruções): lê o que você respondeu às sessões nos últimos N dias e sugere instruções.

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
    if _job and _job.is_alive():
        out["lendo"] = True
        out["lendoDias"] = getattr(_job, "dias", None)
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


def check(found, rows, projects, existing, dismissed):
    """Só passa o que o código confirma: ids reais, ≥3, projeto bate, sem risco e sem repetir o que já existe."""
    out, seen = [], set(existing) | set(dismissed)
    for s in found:
        quando, faca = _clean(s.get("quando"), regras_mod.MAX_WHEN), _clean(s.get("faca"), regras_mod.MAX_DO)
        ids = sorted({i for i in s.get("ids") or [] if isinstance(i, int) and 1 <= i <= len(rows)})
        if not quando or not faca or NEVER.search(faca) or _key(faca) in seen:
            continue
        hits = [rows[i - 1] for i in ids]
        roots = [projects[i - 1] for i in ids]
        onde = {"tipo": "todas"}
        if s.get("onde") == "projeto":
            want = str(s.get("projeto") or "").strip().lower()
            root = next((r for r in roots if r and os.path.basename(r).lower() == want), None)
            if root is None:
                continue
            hits = [h for h, r in zip(hits, roots) if r == root]
            onde = {"tipo": "projeto", "raiz": root, "nome": os.path.basename(root)}
        if len(hits) < MIN_HITS:
            continue
        names = sorted({os.path.basename(r or h.get("cwd") or "?") for h, r in zip(hits, roots)})
        last = sorted(hits, key=lambda h: h["_at"], reverse=True)
        sid = "s" + hashlib.sha1(_key(faca).encode()).hexdigest()[:8]
        seen.add(_key(faca))
        out.append({"id": sid, "quando": quando, "faca": faca, "onde": onde, "vezes": len(hits), "projetos": names,
                    "sessoes": len({h.get("sessionId") or id(h) for h in hits}),
                    "exemplos": [{"projeto": os.path.basename(h.get("cwd") or "?"), "at": h["_at"].isoformat(),
                                  "resposta": _clean(h["reply"], 200)} for h in last[:3]]})
    return sorted(out, key=lambda s: -s["vezes"])[:MAX_SUGS]


def learn(days, caller=call_haiku, now=None, mine=True):
    now = now or datetime.now(timezone.utc)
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
    found = caller(prompt_of(rows, names), system=SYSTEM + language_note(), schema=SCHEMA, model=MODEL, timeout=300).get("sugestoes", []) if rows else []
    existing = [_key(r.get("faca")) for r in regras_mod.load()]
    with _lock:  # relê aqui: o que você descartou enquanto eu lia não volta
        data = _load()
        sugs = check(found, rows, projects, existing, data.get("descartadas", []))
        data.update(at=now.isoformat(), dias=days, lidas=read, curtas=short, sugestoes=sugs)
        data.pop("erro", None)
        _save(data)
    return data


def start(days, on_done=None):
    """Roda em segundo plano; o app vê "lendo" no estado e as sugestões quando acabar."""
    global _job
    if days not in DAYS:
        raise ValueError(i18n.t("Choose 7, 14 or 30 days."))
    if _job and _job.is_alive():
        raise ValueError(i18n.t("I am already reading. Wait for it to finish."))

    def run():
        try:
            learn(days)
        except Exception as exc:  # o Sonnet ou a mineração falharam: fica o aviso, as sugestões antigas continuam
            with _lock:
                data = _load()
                data["erro"] = i18n.t("I could not read right now ({reason}). Try again.", reason=_clean(exc, 140))
                _save(data)
        if on_done:
            on_done()

    _job = threading.Thread(target=run, daemon=True)
    _job.dias = days
    _job.start()


def has(sug_id):
    return any(s.get("id") == sug_id for s in _load().get("sugestoes", []))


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
        sugs = data.get("sugestoes", [])
        hit = next((s for s in sugs if s.get("id") == sug_id), None)
        if hit is None:
            return False
        data["sugestoes"] = [s for s in sugs if s is not hit]
        if dismiss:
            data["descartadas"] = sorted(set(data.get("descartadas", [])) | {_key(hit["faca"])})
        _save(data)
        return True
