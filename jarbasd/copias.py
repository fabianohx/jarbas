"""Cópia do que você escreveu para o Jarbas (instruções, níveis, ajustes, push, objetivos, sugestões).

Uma pasta por dia em ~/.jarbas/copias/AAAA-MM-DD/, guardada por 30 dias; antes de restaurar ou de uma reescrita
automática, uma pasta com etiqueta (AAAA-MM-DD-<etiqueta>). Restaurar: scripts/restaurar.py <pasta>.
"""
import os
import re
import shutil
from datetime import datetime, timedelta

from .classify import HOME

DIR = HOME / "copias"
FILES = ("regras.json", "escopo.json", "ajustes.json", "push.json", "objetivos.json", "sugestoes.json")
KEEP_DAYS = 30
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})(-[\w-]+)?$")


def snapshot(tag=None, now=None):
    """Copia os arquivos que existem. Sem etiqueta, a cópia do dia (a última do dia vale). Devolve a pasta ou None."""
    now = now or datetime.now()
    name = now.strftime("%Y-%m-%d") + (f"-{re.sub(r'[^\w-]', '', tag)}" if tag else "")
    have = [f for f in FILES if (HOME / f).is_file()]
    if not have:
        return None
    dest = DIR / name
    tmp = DIR / f".{name}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, mode=0o700)
    for f in have:
        shutil.copy2(HOME / f, tmp / f)
        os.chmod(tmp / f, 0o600)  # push.json e regras.json são 0600
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)
    prune(now)
    return dest


def prune(now=None):
    """Apaga só pastas de cópia com mais de 30 dias (pelo nome)."""
    limit = ((now or datetime.now()) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for p in listing():
        if _NAME.match(p.name).group(1) < limit:
            shutil.rmtree(p, ignore_errors=True)


def listing():
    if not DIR.is_dir():
        return []
    return sorted((p for p in DIR.iterdir() if p.is_dir() and _NAME.match(p.name)), key=lambda p: p.name)


def restore(name, now=None):
    """Volta os arquivos da cópia. Antes, guarda o estado de agora em <hoje>-antes-restaurar. Devolve os nomes."""
    src = DIR / name
    if not _NAME.match(name or "") or not src.is_dir():
        raise ValueError(f"cópia não encontrada: {name}")
    snapshot("antes-restaurar", now)
    back = []
    for f in FILES:
        if (src / f).is_file():
            tmp = HOME / f".{f}.restaurar"
            shutil.copy2(src / f, tmp)
            os.chmod(tmp, 0o600)
            os.replace(tmp, HOME / f)
            back.append(f)
    return back
