"""Lê ~/.jarbas/aprendizado (saída do minerar.py) e responde: onde o Jarbas teria ajudado e quanto.

Grava analise.json ao lado e imprime o resumo.
    python3 scripts/analisar.py
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd.classify import HOME  # noqa: E402

DIR = HOME / "aprendizado"
# o Claude disse qual opção pegaria
PICK = re.compile(r"(?:eu (?:pegaria|iria|faria|escolheria|ficaria)(?: com| na| no| pela| pelo)?|recomendo|minha escolha[:é ]+|"
                  r"recomendação[:é ]+|eu começaria (?:pela|pelo))\s*(?:a |o |op[çc][ãa]o )?\**\(?([a-e1-9])\b", re.I)
TRIVIAL = {"aprovacao", "opcao", "erro_continua", "ask_recomendado"}


def mins(xs):
    xs = sorted(x for x in xs if isinstance(x, (int, float)) and x >= 0)
    return {"n": len(xs), "medianaMin": round(xs[len(xs) // 2] / 60, 1) if xs else None,
            "somaHoras": round(sum(min(x, 4 * 3600) for x in xs) / 3600, 1)}


def main():
    rows = [json.loads(l) for l in open(DIR / "paradas.jsonl")]
    sess = [json.loads(l) for l in open(DIR / "sessoes.jsonl")]
    human = [r for r in rows if not r["jarbas"]]
    out = {"paradas": len(human), "sessoes": len(sess)}

    by = defaultdict(list)
    for r in human:
        by[r["kind"]].append(r["waitS"])
    out["espera"] = {k: mins(v) for k, v in sorted(by.items(), key=lambda kv: -len(kv[1]))}

    # escolha de opção: você foi na que o Claude recomendou?
    agree = Counter()
    for r in human:
        if r["kind"] != "opcao":
            continue
        m = PICK.findall(r["ask"])
        if not m:
            agree["sem_recomendacao"] += 1
            continue
        mine = re.findall(r"[a-e1-9]", r["reply"].lower())
        agree["igual" if mine and mine[0] == m[-1].lower() else "diferente"] += 1
    for r in human:
        if r["kind"] in ("ask_recomendado", "ask_outra"):
            agree["ask_" + ("igual" if r["kind"] == "ask_recomendado" else "diferente")] += 1
    out["opcaoVsRecomendacao"] = dict(agree)

    triv = [r for r in human if r["kind"] in TRIVIAL]
    out["triviais"] = {"n": len(triv), "pct": round(100 * len(triv) / max(len(human), 1), 1), **mins(r["waitS"] for r in triv)}
    out["comandos"] = dict(Counter(r["reply"].split()[0] for r in human if r["kind"] == "comando").most_common(12))
    out["status"] = [r["reply"][:60] for r in human if r["kind"] == "status"][-15:]
    out["acaoManual"] = dict(Counter(r["reply"].split()[0].lower() for r in human if r["kind"] == "acao_manual").most_common(8))
    out["riscoPedido"] = [r["reply"][:70] for r in human if r["kind"] == "risco_pedido"][-12:]

    # como as sessões abrem
    opens = [s["open"]["text"] for s in sess]
    feats = {"url_ticket": r"youtrack|myjetbrains|/issue/", "mockup": r"mockup|frontend-design|prot[óo]tipo",
             "loop_validacao": r"loop|valida", "bug": r"bug|erro|quebr|n[ãa]o (funciona|carrega|abre)",
             "imagem": r"\[Image", "comando": r"^/"}
    out["abertura"] = {k: sum(bool(re.search(v, t, re.I)) for t in opens) for k, v in feats.items()}
    out["aberturaLen"] = {"curta(<15 palavras)": sum(len(t.split()) < 15 for t in opens), "total": len(opens)}
    out["paradasPorSessao"] = sorted(s["nStops"] for s in sess)[len(sess) // 2] if sess else 0

    # por hora do dia (UTC-3) e quanto tempo o Claude fica parado esperando
    hours = Counter((int(r["at"][11:13]) - 3) % 24 for r in human if r.get("at"))
    out["porHora"] = dict(sorted(hours.items()))
    (DIR / "analise.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
