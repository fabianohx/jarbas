"""Resumo do dia no celular, às 18h, uma vez por dia: o que o Jarbas fez, o que espera você, o que travou e o que chegou ao objetivo."""
import json
from datetime import datetime

from . import ajustes, i18n
from .classify import HOME

FILE = HOME / "resumo.json"


def _names(items, n=4):
    names = list(dict.fromkeys(i["name"] for i in items))
    more = len(names) - n
    return ", ".join(names[:n]) + (i18n.t(" and {n} more", n=more) if more > 0 else "")


def text(state):
    acted = [d for d in state.get("decided", []) if d.get("mode") == "auto" and d.get("ok")]
    waiting = [p for p in state.get("pending", []) if p.get("source") not in {"proximo", "fechamento", "contexto"} or p.get("yours")]
    stuck = [p for p in state.get("pending", []) if p.get("stuck") or p.get("source") == "circulo"]
    reached = [s for s in state.get("sessions", []) if (s.get("goal") or {}).get("reached")]
    parts = [i18n.t("Jarbas acted on its own {n} time today." if len(acted) == 1 else "Jarbas acted on its own {n} times today.", n=len(acted))]
    if waiting:
        parts.append(i18n.t("Waiting for you: {names}.", names=_names(waiting)))
    if stuck:
        parts.append(i18n.t("Stuck: {names}.", names=_names(stuck)))
    if reached:
        parts.append(i18n.t("Goal reached: {names}.", names=_names(reached)))
    if not (waiting or stuck):
        parts.append(i18n.t("Nothing waiting for you."))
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
