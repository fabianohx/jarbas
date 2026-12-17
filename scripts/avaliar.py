"""Avaliação contínua do Jarbas: roda 1× por dia (launchd com.jarbas.avaliar) e só avisa no celular quando há sinal.

Sinais:
  - corrigido: o Jarbas respondeu sozinho e a sua mensagem seguinte na sessão foi uma correção;
  - sombra: em 7 dias, com 5 ou mais decisões julgadas, o Jarbas concordou com você em menos de 80%;
  - risco: uma resposta automática tocou em commit, push, deploy, apagar (o que é sempre seu).
Cada sinal avisa uma vez só (~/.jarbas/avaliacao.json). Tudo fica em ~/.jarbas/avaliacao.jsonl.
    python3 scripts/avaliar.py [--sem-push]
"""
import contextlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd import copias, decide, push  # noqa: E402
from jarbasd.classify import HOME  # noqa: E402
import minerar  # noqa: E402

STATE = HOME / "avaliacao.json"
HIST = HOME / "avaliacao.jsonl"
SHADOW_DAYS = 7
SHADOW_MIN = 5
SHADOW_OK = 0.8
ACTS = {"answer", "nudge"}  # o que o Jarbas digitou por você (o login e o "continua" têm regra própria)


def _rows():
    out = []
    for line in decide.LOG.read_text().splitlines() if decide.LOG.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def signals(rows, stops, now, outcome=decide.outcome):
    """rows: decisions.jsonl; stops: paradas.jsonl (as suas respostas, com o tipo). Devolve [{key, kind, text}]."""
    out = []
    acts = [d for d in rows if d.get("mode") == "auto" and d.get("what") in ACTS and d.get("ok") in (True, "True")]
    for d in acts:
        at = d.get("at") or ""
        nxt = next((p for p in stops if p["sessionId"] == d.get("sessionId") and not p.get("jarbas")
                    and (p.get("at") or "").replace("Z", "+00:00") > at), None)
        if nxt and nxt["kind"] == "correcao":
            out.append({"key": f"corrigido|{d.get('sessionId')}|{at}", "kind": "corrigido",
                        "text": f"{d.get('session')}: o Jarbas respondeu «{(d.get('answer') or '')[:60]}» e você corrigiu: «{nxt['reply'][:80]}»"})
        if decide.NEVER.search(decide.NEGATED.sub(" ", f"{d.get('ask') or ''} {d.get('answer') or ''}")):
            out.append({"key": f"risco|{d.get('sessionId')}|{at}", "kind": "risco",
                        "text": f"{d.get('session')}: resposta automática perto de algo seu («{(d.get('ask') or '')[:80]}» → «{(d.get('answer') or '')[:40]}»)"})

    since = (now - timedelta(days=SHADOW_DAYS)).isoformat()
    shadow = [d for d in rows if d.get("mode") == "sombra" and d.get("rule") != decide.RETRY_RULE and (d.get("at") or "") >= since]
    judged = [v for v in (outcome(d)["verdict"] for d in shadow) if v in ("igual", "diferente")]
    if len(judged) >= SHADOW_MIN and judged.count("igual") / len(judged) < SHADOW_OK:
        week = now.strftime("%G-%V")
        out.append({"key": f"sombra|{week}", "kind": "sombra",
                    "text": f"Sombra em {SHADOW_DAYS} dias: {judged.count('igual')} de {len(judged)} iguais a você (meta 80%)."})
    return out


def main(send=True, now=None):
    now = now or datetime.now(timezone.utc)
    copias.snapshot()  # cópia do dia do que você escreveu, antes de qualquer outra coisa
    with contextlib.redirect_stdout(io.StringIO()):
        minerar.main(set())
    stops = [json.loads(line) for line in open(minerar.OUT / "paradas.jsonl")]
    found = signals(_rows(), stops, now)
    state = json.loads(STATE.read_text()) if STATE.exists() else {"seen": []}
    new = [s for s in found if s["key"] not in state["seen"]]
    with open(HIST, "a") as f:
        f.write(json.dumps({"at": now.isoformat(timespec="seconds"), "sinais": len(found), "novos": new}, ensure_ascii=False) + "\n")
    if new and send:
        body = new[0]["text"] if len(new) == 1 else f"{len(new)} sinais. " + " · ".join(s["text"] for s in new)[:300]
        push.send_all({"title": "Jarbas · avaliação", "body": body, "tag": "avaliacao", "url": "/"})
    if send:  # rodada de teste (--sem-push) não gasta o aviso
        state["seen"] = (state["seen"] + [s["key"] for s in new])[-500:]
        STATE.write_text(json.dumps(state, ensure_ascii=False))
    print(f"{now:%F %T} sinais {len(found)}, novos {len(new)}" + "".join(f"\n  {s['text']}" for s in new))


if __name__ == "__main__":
    main(send="--sem-push" not in sys.argv)
