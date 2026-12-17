"""Lista ou restaura as cópias do que você escreveu para o Jarbas (~/.jarbas/copias).

    python3 scripts/restaurar.py            # lista as cópias
    python3 scripts/restaurar.py 2026-12-16 # restaura (antes guarda o estado de agora)
Depois de restaurar: srv restart jarbas.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd import copias  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) < 2:
        for p in copias.listing():
            print(p.name, " ".join(sorted(f.name for f in p.iterdir())))
    else:
        print("restaurado:", ", ".join(copias.restore(sys.argv[1])) or "nada")
