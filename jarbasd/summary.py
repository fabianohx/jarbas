"""Resumo do dia no celular, às 18h, uma vez por dia: o que o Jarbas fez, o que espera você, o que travou e o que chegou ao objetivo."""
import json
from datetime import datetime

from . import ajustes
from .classify import HOME

FILE = HOME / "resumo.json"


def _names(items, n=4):
    names = list(dict.fromkeys(i["name"] for i in items))
    more = len(names) - n
    return ", ".join(names[:n]) + (f" e mais {more}" if more > 0 else "")


def text(state):
    acted = [d for d in state.get("decided", []) if d.get("mode") == "auto" and d.get("ok")]
    waiting = [p for p in state.get("pending", []) if p.get("source") not in {"proximo", "fechamento", "contexto"} or p.get("yours")]
    stuck = [p for p in state.get("pending", []) if p.get("stuck") or p.get("source") == "circulo"]
    reached = [s for s in state.get("sessions", []) if (s.get("goal") or {}).get("reached")]
    parts = [f"O Jarbas agiu sozinho {len(acted)} {'vez' if len(acted) == 1 else 'vezes'} hoje."]
    if waiting:
        parts.append(f"Esperam você: {_names(waiting)}.")
    if stuck:
        parts.append(f"Travadas: {_names(stuck)}.")
    if reached:
        parts.append(f"Objetivo atingido: {_names(reached)}.")
    if not (waiting or stuck):
        parts.append("Nada esperando você.")
    return " ".join(parts)[:240]


def due(now=None):
    now = now or datetime.now().astimezone()
    if now.hour < ajustes.get("resumoHora"):
        return False
    try:
        return json.loads(FILE.read_text()).get("date") != now.strftime("%Y-%m-%d")
    except (OSError, ValueError):
        return True


def mark(now=None):
    now = now or datetime.now().astimezone()
    HOME.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"date": now.strftime("%Y-%m-%d")}))
