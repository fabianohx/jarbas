"""Revisão diária da memória (caminho B), uma vez por dia depois das 9h, dentro do servidor (que é quem grava regras.json).

Antes de tudo, uma cópia. Depois:
- cria em sombra o que você mandou 3 vezes ou mais em 2 sessões ou mais (lido pelo Aprender de 14 dias);
- arquiva as instruções do Jarbas que morreram (30 dias sem casar, ou 2 diferentes e nenhum igual);
- junta as do Jarbas repetidas (mesmo texto e mesmo lugar);
- escreve tudo no diário, cada linha com Desfazer, e manda 1 push só se alguma instrução dele espera o seu toque.
Nunca mexe no que você escreveu, e nada dele passa a valer sem você (decide.promote_rules).
"""
import json
import secrets
from datetime import datetime, timedelta, timezone

from . import aprender, copias, i18n, regras
from .classify import HOME
from .decide import NEVER, _ts

FILE = HOME / "revisao.json"  # {"date", "at", "erro"?}
DIARY = HOME / "diario.jsonl"
HOUR = 9
DAYS = 14
STALE_DAYS = 30
MIN_SESSIONS = 2
PROMOTE = 3


def _state():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def due(now=None):
    now = now or datetime.now().astimezone()
    return now.hour >= HOUR and _state().get("date") != now.strftime("%Y-%m-%d")


def mark(now=None, **extra):
    now = now or datetime.now().astimezone()
    HOME.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"date": now.strftime("%Y-%m-%d"), "at": now.isoformat(), **extra}, ensure_ascii=False))


def _write(rows):
    if rows:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(DIARY, "a") as f:
            f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def _entry(acao, r, now, **extra):
    return {"id": "d" + secrets.token_hex(4), "at": now.isoformat(), "acao": acao, "ruleId": r["id"],
            "quando": r["quando"], "faca": r["faca"], **extra}


def diary(limit=60):
    """As linhas do diário, mais novas primeiro, com "desfeita": true quando você desfez."""
    try:
        linhas = DIARY.read_text(errors="replace").splitlines()
    except OSError:
        return []
    rows = []
    for x in linhas:
        try:
            rows.append(json.loads(x))
        except ValueError:  # linha cortada: só ela se perde
            pass
    undone = {r["desfaz"] for r in rows if r.get("desfaz")}
    out = [{**r, "desfeita": r["id"] in undone} for r in rows if r.get("acao")]
    return out[::-1][:limit]


def waiting(rules, stats):
    """As do Jarbas que já bateram 3 vezes com você e esperam o seu toque em Ligar."""
    return [r for r in rules if r.get("origem") == "jarbas" and r.get("sombra") and r.get("ligada")
            and not r.get("arquivada") and stats.get(r["id"], {}).get("iguais", 0) >= PROMOTE]


def _age(at, now):
    at = _ts(at)
    return (now - at).days if at else 0


def run(now=None, learn_fn=None, stats_fn=None, push_fn=None):
    """Uma revisão. Devolve as linhas novas do diário."""
    now = now or datetime.now(timezone.utc)
    copias.snapshot("antes-revisao")
    rows = []

    data = (learn_fn or (lambda d: aprender.learn(d)))(DAYS)
    for s in data.get("sugestoes", []):
        if s.get("vezes", 0) < aprender.MIN_HITS or s.get("sessoes", 0) < MIN_SESSIONS:
            continue
        try:
            r = regras.add({"quando": s["quando"], "faca": s["faca"], "onde": s["onde"], "sombra": True}, [], now, origem="jarbas")
        except ValueError:  # já existe (ou o projeto sumiu)
            continue
        aprender.drop(s["id"], dismiss=False)
        rows.append(_entry("criou", r, now, vezes=s.get("vezes"), sessoes=s.get("sessoes")))

    stats = stats_fn() if stats_fn else {}
    mine = [r for r in regras.load() if r.get("origem") == "jarbas" and not r.get("arquivada")]
    seen = {}
    for r in sorted(mine, key=lambda x: x.get("criada") or ""):
        k = (aprender._key(r["faca"]), json.dumps(r.get("onde"), sort_keys=True))
        if k in seen:
            if regras.archive(r["id"], "juntada", now):
                rows.append(_entry("juntou", r, now, com=seen[k]))
            continue
        seen[k] = r["id"]
        st = stats.get(r["id"], {})
        if NEVER.search(r["faca"]):  # a trava ficou mais rígida depois que ela nasceu
            why = "trava"
        elif st.get("diferentes", 0) >= 2 and not st.get("iguais"):
            why = "diferente"
        elif _age(st.get("casou") or r.get("criada"), now) > STALE_DAYS:
            why = "parada"
        else:
            continue
        if regras.archive(r["id"], why, now):
            rows.append(_entry("arquivou", r, now, motivo=why))

    _write(rows)
    wait = waiting(regras.load(), stats)
    if wait and push_fn:
        push_fn({"title": i18n.t("Jarbas · memory"), "tag": "memoria", "url": "/#/memoria",
                 "body": i18n.t("{n} of my rules matched you 3 times. Turn them on?", n=len(wait))})
    return rows


def undo(entry_id):
    """Desfaz uma linha do diário: criou → arquiva e o texto não volta; arquivou/juntou → volta a valer como estava."""
    hit = next((r for r in diary(10_000) if r["id"] == entry_id), None)
    if hit is None or hit["desfeita"]:
        raise ValueError(i18n.t("That diary line no longer exists."))
    if hit["acao"] == "criou":
        regras.archive(hit["ruleId"], "desfeita")
        aprender.dismiss_text(hit["faca"])
    else:
        regras.unarchive(hit["ruleId"])
    _write([{"desfaz": entry_id, "at": datetime.now(timezone.utc).isoformat()}])
