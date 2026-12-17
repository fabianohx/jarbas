"""Português do servidor: chave = texto em inglês usado no código, valor = tradução.

Um módulo por área (pt_BR_<area>.py, cada um com TEXTS); aqui eles se juntam num dicionário só.
"""
import importlib
import pkgutil
from pathlib import Path

TEXTS = {}
for _m in sorted(m.name for m in pkgutil.iter_modules([str(Path(__file__).parent)]) if m.name.startswith("pt_BR_")):
    TEXTS.update(importlib.import_module(f"{__package__}.{_m}").TEXTS)
