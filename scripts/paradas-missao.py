#!/usr/bin/env python3
"""Por que as missões pararam ou te chamaram: resumo por missão e por motivo. Só leitura.

Uso: python3 scripts/paradas-missao.py  (lê $JARBAS_HOME, padrão ~/.jarbas)
"""
import json
import os
from collections import Counter
from pathlib import Path


def main():
    home = Path(os.environ.get("JARBAS_HOME") or Path.home() / ".jarbas")
    total, sem = Counter(), 0
    for arquivo in sorted(home.glob("missoes/*/missao.json")):
        try:
            m = json.loads(arquivo.read_text())
        except (OSError, ValueError):
            continue
        paradas = Counter(p.get("motivo", "?") for p in m.get("paradas") or [])
        if not paradas:
            sem += 1
            continue
        total.update(paradas)
        print(f"{m.get('id', arquivo.parent.name)}  {m.get('nome', '')}  [{m.get('estado', '')}]  chamadas={m.get('chamadas', 0)}")
        for motivo, n in paradas.most_common():
            print(f"    {n:3}  {motivo}")
    print("\nTotal por motivo:" if total else "Nenhuma parada registrada.")
    for motivo, n in total.most_common():
        print(f"    {n:3}  {motivo}")
    if sem:
        print(f"\n{sem} missão(ões) sem registro de motivo (anteriores a ele, ou que ainda não pararam).")


if __name__ == "__main__":
    main()
