"""Ajustes globais do Jarbas (a página Ajustes do app), em ~/.jarbas/ajustes.json.

Só guarda o que difere do padrão; valor fora da faixa volta ao padrão. Commit, push, deploy e apagar não têm ajuste.
"""
import json
import os
import threading

from .classify import HOME

FILE = HOME / "ajustes.json"

# chave: (padrão, mínimo, máximo). Bool não tem faixa; lista vale item a item.
SPEC = {
    "cota": (80, 50, 100),            # % da cota semanal a partir do qual nada é feito sozinho
    "avisoAntes": (60, 0, 600),       # s de "vou responder X" antes de digitar
    "esperaTecla": (90, 0, 600),      # s depois da sua última tecla na sessão
    "empurra": (True, None, None),    # manda o próximo passo quando a sessão para antes do objetivo
    "empurroHora": (5, 0, 30),        # empurrões por sessão, por hora
    "empurroParada": (2, 1, 10),      # empurrões seguidos sem o objetivo andar → chama você
    "retryEsperas": ([30, 120, 300], 5, 3600),  # s antes da 1ª, 2ª e 3ª tentativa de "continua"
    "login": (True, None, None),      # entra sozinho em telas locais
    "loginTentativas": (3, 1, 10),
    "loginIntervalo": (10, 1, 240),   # min entre as tentativas
    "compact": (50, 10, 95),          # % do contexto a partir do qual propõe /compact
    "circulo": (3, 2, 20),            # mesmo erro N vezes no turno = andando em círculos
    "resumoHora": (18, 0, 23),        # hora do resumo do dia
    "artefatos": (False, None, None), # mockups das sessões vão para o Jarbas (/a/<id>); desligado, para o Claude Artifacts
    "missaoSkills": ({"funcionalidade": ["brainstorming"], "correcao": ["diagnosing-bugs"], "tela": [], "pesquisa": [], "outro": []}, 5, None),  # skills que a missão usa, por tipo de tarefa (até 5)
    "missaoLivre": ({}, ("srv", "npm", "docker", "commit"), None),  # licenças que você deu "sempre", por projeto (raiz do repositório): {projeto: [tipos]}
    "idioma": ("auto", ("auto", "en", "pt-BR"), None),  # auto: o idioma do navegador que abriu o app
}
DEFAULTS = {k: v[0] for k, v in SPEC.items()}
_lock = threading.Lock()
_cache = {"mtime": None, "data": {}}


def _valid(key, value):
    default, lo, hi = SPEC[key]
    if isinstance(default, bool):
        return value if isinstance(value, bool) else None
    if isinstance(default, str):
        return value if value in lo else None
    if key == "missaoLivre":
        ok = isinstance(value, dict) and all(isinstance(v, list) and set(map(str, v)) <= set(lo) for v in value.values())
        return {k: list(dict.fromkeys(v)) for k, v in value.items() if v} if ok else None
    if isinstance(default, dict):
        ok = isinstance(value, dict) and set(value) == set(default) and all(
            isinstance(v, list) and len(v) <= lo and all(isinstance(s, str) and 0 < len(s) <= 80 for s in v) for v in value.values())
        return value if ok else None
    if isinstance(default, list):
        if not isinstance(value, list) or len(value) != len(default):
            return None
        items = [_valid_num(v, lo, hi) for v in value]
        return None if None in items else items
    return _valid_num(value, lo, hi)


def _valid_num(value, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        return None
    return int(value) if lo <= value <= hi else None


def _read():
    try:
        mtime = FILE.stat().st_mtime
    except OSError:
        return {}
    if _cache["mtime"] != mtime:
        try:
            raw = json.loads(FILE.read_text())
        except (OSError, ValueError):
            raw = {}
        _cache["data"] = {k: v for k, v in (raw.items() if isinstance(raw, dict) else []) if k in SPEC and _valid(k, v) is not None}
        _cache["mtime"] = mtime
    return _cache["data"]


def load():
    """Todos os ajustes, com o padrão no que não foi mudado."""
    return {**DEFAULTS, **_read()}


def get(key):
    return load()[key]


def _save(data):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)
    _cache["mtime"] = None


def update(changes, da_tela=False):
    """Grava as mudanças ({chave: valor}); ValueError na primeira chave ou valor inválido, sem gravar nada.
    da_tela: Ajustes só TIRA licença "sempre" (quem dá é a missão): uma tela atrasada não devolve a que você já tirou."""
    from . import i18n  # tardio: i18n importa ajustes
    if not isinstance(changes, dict) or not changes:
        raise ValueError(i18n.t("No setting to change."))
    clean = {}
    for k, v in changes.items():
        if k not in SPEC:
            raise ValueError(i18n.t("Unknown setting: {key}.", key=k))
        ok = _valid(k, v)
        if ok is None:
            _, lo, hi = SPEC[k]
            raise ValueError(i18n.t("Value out of range for {key} ({lo} to {hi}).", key=k, lo=lo, hi=hi) if hi is not None
                             else i18n.t("Value out of range for {key}.", key=k))
        clean[k] = ok
    with _lock:
        atual = _read()
        if da_tela and "missaoLivre" in clean:
            tem = atual.get("missaoLivre") or {}
            clean["missaoLivre"] = {p: so for p, ts in clean["missaoLivre"].items() if (so := [t for t in ts if t in tem.get(p, [])])}
        data = {**atual, **clean}
        _save({k: v for k, v in data.items() if v != DEFAULTS[k]})
    return load()


def reset():
    with _lock:
        _save({})
    return load()
