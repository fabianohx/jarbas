"""Uma volta do loop de aprendizado (só leitura): mineração incremental + sombra nova + regra de parada.

Guarda o histórico das voltas em ~/.jarbas/aprendizado/voltas.json e imprime uma linha para o diário.
    python3 scripts/volta.py --excluir <sessionId>
"""
import contextlib
import io
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd import decide  # noqa: E402
from jarbasd.classify import HOME  # noqa: E402
import minerar  # noqa: E402

DIR = HOME / "aprendizado"
MAX_VOLTAS = 12
MIN_SOMBRA = 10
DRIFT_PTS = 3


def main(exclude):
    with contextlib.redirect_stdout(io.StringIO()):
        minerar.main(exclude)
    resumo = json.loads((DIR / "resumo.json").read_text())
    total = sum(resumo["kinds"].values()) or 1
    pct = {k: round(100 * v / total, 1) for k, v in resumo["kinds"].items()}

    f = DIR / "voltas.json"
    hist = json.loads(f.read_text()) if f.exists() else {"inicio": datetime.now(timezone.utc).isoformat(timespec="seconds"), "voltas": []}
    inicio = hist["inicio"]
    rows = []
    for line in decide.LOG.read_text().splitlines() if decide.LOG.exists() else []:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("mode") == "sombra" and d.get("rule") != decide.RETRY_RULE and (d.get("at") or "") >= inicio:
            rows.append({**d, **decide.outcome(d)})
    judged = [d for d in rows if d["verdict"] in ("igual", "diferente")]
    autos = [d for d in rows if d["verdict"] == "auto"]
    same = sum(d["verdict"] == "igual" for d in judged)

    # avaliação do Age: o que ele fez sozinho e o que você disse depois na mesma sessão
    paradas = [json.loads(l) for l in open(DIR / "paradas.jsonl")]
    acts = []
    for line in decide.LOG.read_text().splitlines() if decide.LOG.exists() else []:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if (d.get("mode") == "auto" and d.get("rule") != decide.RETRY_RULE and (d.get("at") or "") >= inicio
                and "descartavel" not in (d.get("session") or "")):
            nxt = next((p for p in paradas if p["sessionId"] == d.get("sessionId") and not p["jarbas"]
                        and _utc(p["at"]) > d["at"]), None)
            acts.append({"sessao": d.get("session"), "fez": (d.get("answer") or "")[:80], "ok": d.get("ok"),
                         "depois": nxt and nxt["kind"], "voce": nxt and nxt["reply"][:80]})

    prev = hist["voltas"][-1]["pct"] if hist["voltas"] else None
    drift = max((abs(pct.get(k, 0) - prev.get(k, 0)) for k in set(pct) | set(prev)), default=0) if prev else None
    volta = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "paradas": resumo["stops"], "pct": pct,
             "drift": drift, "sombra": len(judged), "sombraIgual": same, "age": acts,
             "diferentes": [{"sessao": d.get("session"), "jarbas": d.get("answer"), "voce": d.get("reply")}
                            for d in judged if d["verdict"] == "diferente"][-5:]}
    hist["voltas"].append(volta)
    f.write_text(json.dumps(hist, ensure_ascii=False, indent=1))

    stable = len(hist["voltas"]) >= 3 and all(v["drift"] is not None and v["drift"] < DRIFT_PTS for v in hist["voltas"][-2:])
    stop = (stable and len(judged) >= MIN_SOMBRA) or len(hist["voltas"]) >= MAX_VOLTAS
    print(f"volta {len(hist['voltas'])}/{MAX_VOLTAS} · paradas {resumo['stops']} · variação {drift} pts · "
          f"sombra nova {same}/{len(judged)} iguais (pendentes {len(rows) - len(judged) - len(autos)}, Age respondeu {len(autos)}) · "
          f"{'PARAR → proposta' if stop else 'seguir'}")
    for a in acts:
        print(f"  Age em {a['sessao']}: «{a['fez']}» → depois você: {a['depois'] or 'nada ainda'}"
              + (f" «{a['voce']}»" if a["voce"] else ""))
    for d in volta["diferentes"]:
        print(f"  diferente em {d['sessao']}: Jarbas «{d['jarbas']}» · você «{(d['voce'] or '')[:80]}»")


def _utc(at):
    """Timestamp do transcript (Z) no formato do decisions.jsonl (+00:00), para comparar como texto."""
    return (at or "").replace("Z", "+00:00")


if __name__ == "__main__":
    argv = sys.argv[1:]
    main(set(argv[argv.index("--excluir") + 1:]) if "--excluir" in argv else set())
