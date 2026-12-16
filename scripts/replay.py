"""Repete a decisão do Jarbas em paradas antigas e compara com o que você respondeu de verdade.

Não grava no cache.json nem no decisions.jsonl: chama o Haiku direto e escreve só em ~/.jarbas/aprendizado/replay.jsonl.
    python3 scripts/replay.py [N]   # N paradas sorteadas (padrão 60)
"""
import json
import random
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd import classify, decide, sessions  # noqa: E402

DIR = classify.HOME / "aprendizado"
PROJECTS = Path.home() / ".claude" / "projects"
SECRET = re.compile(r"senha|password|token|api[_ -]?key|secret|cpf|cart[ãa]o", re.I)
KINDS = {"aprovacao": 15, "opcao": 15, "risco_aprovado": 6, "pergunta": 8, "instrucao": 10, "correcao": 6}


def turn_at(path, at):
    """O turno como o Jarbas o via no instante da parada (o arquivo cortado antes da sua resposta)."""
    keep = []
    with open(path, "rb") as f:
        for raw in f:
            m = re.search(rb'"timestamp":"([^"]+)"', raw)
            if m and m.group(1).decode() >= at:
                break
            keep.append(raw)
    with tempfile.NamedTemporaryFile("wb", suffix=".jsonl") as tmp:
        tmp.writelines(keep[-3000:])
        tmp.flush()
        return sessions.read_turn(tmp.name)


def one(stop):
    path = next(PROJECTS.glob(f"*/{stop['sessionId']}.jsonl"), None)
    turn = turn_at(path, stop["at"])
    if SECRET.search((turn.get("text") or "") + (turn.get("prompt") or "")):
        return {**_base(stop), "skip": "texto sensível"}
    r = classify.call_haiku(classify.compose(stop.get("title") or "sessão", turn))
    r = classify.guard(r, turn.get("text") or "")
    rec = next((o for o in r.get("opcoes", []) if o.get("recomendada")), None)
    choice = (r.get("jarbas") or {}).get("escolha", "")
    fires = (r.get("kind") == "pergunta" and r.get("pode_seguir_sozinho")
             and not decide.gate(r.get("pergunta"), choice, rec and {"label": rec["label"], "effect": rec.get("efeito", "")}))
    answer = rec["label"] if rec else choice
    return {**_base(stop), "haikuKind": r.get("kind"), "pergunta": r.get("pergunta"), "jarbas": choice,
            "recomendada": rec and rec["label"], "seguro": r.get("pode_seguir_sozinho"), "responderia": bool(fires),
            "veredito": decide.judge(answer, stop["reply"], turn.get("text") or "") if answer else "sem_resposta"}


def _base(s):
    return {k: s[k] for k in ("sessionId", "title", "at", "kind", "reply")}


def main(n, same=False):
    if same:  # as mesmas paradas da rodada anterior, para comparar regra antiga e nova
        pick = [json.loads(l) for l in open(DIR / "replay-antes.jsonl")]
        return _run(pick)
    rows = [json.loads(l) for l in open(DIR / "paradas.jsonl")]
    pool = [r for r in rows if r["source"] == "texto" and not r["jarbas"]]
    random.seed(7)
    pick = []
    for k, q in KINDS.items():
        cand = [r for r in pool if r["kind"] == k]
        pick += random.sample(cand, min(len(cand), round(q * n / 60)))
    return _run(pick)


def _run(pick):
    with ThreadPoolExecutor(4) as ex:
        out = list(ex.map(lambda s: _safe(one, s), pick))
    with open(DIR / "replay.jsonl", "w") as f:
        for o in out:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    done = [o for o in out if "veredito" in o]
    fired = [o for o in done if o["responderia"]]
    print(f"rodadas {len(done)} de {len(pick)} · o Jarbas responderia {len(fired)} · "
          f"iguais {sum(o['veredito'] == 'igual' for o in fired)} de {len(fired)}")
    for o in fired:
        print(f"  [{o['veredito']}] {o['kind']}: Jarbas «{o['recomendada']}» · você «{o['reply'][:70]}»")


def _safe(fn, s):
    try:
        return fn(s)
    except Exception as e:  # noqa: BLE001 — uma parada ruim não derruba a amostra
        return {**_base(s), "erro": str(e)[:200]}


if __name__ == "__main__":
    nums = [a for a in sys.argv[1:] if a.isdigit()]
    main(int(nums[0]) if nums else 60, same="--mesmas" in sys.argv)
