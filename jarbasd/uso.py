"""Quanto da semana cada bot gasta (estimativa). A assinatura não diz quanto cada chamada consumiu: o Jarbas reparte a % da
barra ("Week 45%") pelo peso de cada um. Peso = tokens × preço de lista do modelo (o mesmo total_cost_usd que o claude -p
devolve nos bots). Só serve de proporção: nunca aparece em dólar.

As sessões vêm dos transcripts, lidos só no que cresceu desde a última volta; os totais por hora ficam em ~/.jarbas/uso.json."""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from . import bots, sessions
from .classify import HOME

FILE = HOME / "uso.json"
EVERY_S = 600
KEEP = timedelta(days=8)
RECENT = 40  # ids por arquivo: cada resposta sai em várias linhas com o mesmo uso
# entrada e leitura de cache por milhão (platform.claude.com/docs/en/about-claude/pricing, 22/12/2026); saída = 5× a entrada,
# gravar cache = 1,25× (5 min) ou 2× (1 h). O prefixo mais longo vence.
PRICES = {"claude-fable-5-2": (8, .2), "claude-fable-5-1": (10, .25), "claude-fable-5": (10, 1), "claude-opus-5-6": (4, .2), "claude-opus-5-5": (4, .2),
          "claude-opus": (5, .5), "claude-sonnet-5-6": (2, .1), "claude-sonnet-5-5": (2, .1), "claude-sonnet-5": (2, .2), "claude-sonnet": (3, .3),
          "claude-haiku-4": (1, .1), "claude-haiku": (.1, .01)}
_lock = threading.Lock()
_data = None
_last = 0.0


def weight(model, u):
    key = max((k for k in PRICES if (model or "").startswith(k)), key=len, default="claude-opus")
    price, read = PRICES[key]
    n = lambda k: int(u.get(k) or 0)
    wrote, hour = n("cache_creation_input_tokens"), int((u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    if key == "claude-haiku" and n("input_tokens") + wrote + n("cache_read_input_tokens") > 100_000:
        price, read = price * 5, read * 5
    total = price * (n("input_tokens") + 5 * n("output_tokens") + 1.25 * (wrote - hour) + 2 * hour) + read * n("cache_read_input_tokens")
    return total / 1e6 * (2 if u.get("speed") == "fast" else 1)


def _load():
    global _data
    if _data is None:
        try:
            _data = json.loads(FILE.read_text())
        except (OSError, ValueError):
            _data = {"arquivos": {}, "horas": {}}
    return _data


def _read_file(path, start, ids, cut, hours):
    """Soma em hours o que o arquivo ganhou depois de start. Devolve até onde leu (só linhas inteiras)."""
    with open(path, "rb") as f:
        f.seek(start)
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            start += len(raw)
            if b'"usage"' not in raw or b'"assistant"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            m = d.get("message") if d.get("type") == "assistant" else None
            hour = str(d.get("timestamp") or "")[:13]  # sempre em UTC
            if not isinstance(m, dict) or not m.get("usage") or m.get("id") in ids or hour < cut:
                continue
            ids.append(m.get("id"))
            del ids[:-RECENT]
            hours[hour] = hours.get(hour, 0) + weight(m.get("model"), m["usage"])
    return start


_sess = {}  # transcript de uma sessão -> [até onde leu, ids, {hora: peso}]


def peso(sid):
    """O peso de uma sessão inteira, com os subagentes dela. Lê só o que cresceu desde a última chamada."""
    total = 0
    for path in [*sessions.PROJECTS_DIR.glob(f"*/{sid}.jsonl"), *sessions.PROJECTS_DIR.glob(f"*/{sid}/**/*.jsonl")]:
        got = _sess.setdefault(str(path), [0, [], {}])
        try:
            got[0] = _read_file(path, got[0], got[1], "", got[2])
        except OSError:
            continue
        total += sum(got[2].values())
    return total


def scan(now=None):
    now = now or datetime.now(timezone.utc)
    cut = now - KEEP
    old = _load()
    files, hours = {}, {h: v for h, v in old["horas"].items() if h >= cut.isoformat()[:13]}
    for path in sessions.PROJECTS_DIR.rglob("*.jsonl"):  # inclui os subagentes
        try:
            st = path.stat()
            if st.st_mtime < cut.timestamp():
                continue
            start, ids = old["arquivos"].get(str(path), (0, []))
            ids = list(ids)
            if st.st_size > start:
                start = _read_file(path, start, ids, cut.isoformat()[:13], hours)
            files[str(path)] = [start, ids]
        except OSError:
            if str(path) in old["arquivos"]:
                files[str(path)] = old["arquivos"][str(path)]
    global _data
    _data = {"arquivos": files, "horas": hours, "at": now.isoformat()}
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_data))
    os.replace(tmp, FILE)


def refresh(on_done=None):
    """A cada 10 min, numa linha de fundo. A primeira leitura leva ~30 s; as outras, só o que cresceu."""
    global _last
    if _last and time.monotonic() - _last < EVERY_S or not _lock.acquire(blocking=False):
        return
    _last = time.monotonic()

    def run():
        try:
            scan()
            if on_done:
                on_done()
        finally:
            _lock.release()
    threading.Thread(target=run, daemon=True).start()


def share(quota, bot_ids, now=None):
    """{"semana", "renova" (min), "sessoes", "fator" (% por unidade de peso), "bots": {id: {"pct", "rodadas"}}}; None sem barra ou sem leitura."""
    data, week = _load(), (quota or {}).get("weekly")
    if week is None or not data.get("at"):
        return None
    now = now or datetime.now(timezone.utc)
    left = quota.get("renova")
    since = now - timedelta(days=7) + timedelta(minutes=left or 0)
    spent = bots.spend(since)
    total = sum(v for h, v in data["horas"].items() if h >= since.isoformat()[:13]) + sum(b["peso"] for b in spent.values())
    if not total:
        return None
    k = week / total
    per = {i: {"pct": round(spent[i]["peso"] * k, 5), "rodadas": spent[i]["rodadas"]} for i in bot_ids if i in spent}
    return {"semana": week, "renova": left, "fator": round(k, 5), "bots": per, "sessoes": round(week - sum(b["pct"] for b in per.values()), 1)}
