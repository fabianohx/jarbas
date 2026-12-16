"""python3 -m jarbasd state | serve | sombra"""
import json
import sys

from .server import serve
from .state import build_state


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "state":
        print(json.dumps(build_state(), ensure_ascii=False, indent=1))
    elif cmd == "serve":
        serve()
    elif cmd == "sombra":
        from .decide import report
        report()
    else:
        print("uso: python3 -m jarbasd [state|serve|sombra]", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
