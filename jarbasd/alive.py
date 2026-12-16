"""Batimento do Jarbas: quando ele cai sem ser desligado e volta, avisa por quanto tempo ficou fora.

O laço grava a hora a cada volta; desligar de propósito (srv down/restart, Ctrl-C) marca "clean".
Ao subir, um batimento antigo sem "clean" quer dizer que ele morreu no meio: vai um aviso no celular.
"""
import json
import os
import time

from .classify import HOME

FILE = HOME / "vivo.json"
DOWN_MIN_S = 90  # menos que isso é reinício rápido, não queda


def _write(data):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, FILE)


def beat(now=None):
    _write({"at": now or time.time(), "clean": False})


def clean(now=None):
    _write({"at": now or time.time(), "clean": True})


def on_start(now=None):
    """O texto do aviso se o Jarbas caiu e ficou fora mais que DOWN_MIN_S; senão None."""
    now = now or time.time()
    try:
        last = json.loads(FILE.read_text())
    except (OSError, ValueError):
        return None
    at = float(last.get("at") or 0)
    if last.get("clean") or not at or now - at < DOWN_MIN_S:
        return None
    clock = lambda t: time.strftime("%H:%M", time.localtime(t))
    mins = round((now - at) / 60)
    return f"Caí às {clock(at)} e voltei às {clock(now)} ({mins} min fora). Nesse tempo não li nem respondi nada."
