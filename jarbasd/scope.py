"""Quanto o Jarbas faz em cada sessão: Fora, Avisa ou Age, mais as pastas ignoradas.

Fora = não lê nem avisa. Avisa = card em "Precisa de você", explicação do Haiku, aviso no celular, sombra e responder
pelo app. Age = Avisa + responde e segue sozinho nas decisões simples (commit, push, deploy e apagar continuam com você).
Sessão sem nível escolhido usa o "default" (sessão nova entra em). Pasta ignorada vence tudo.
"""
import json
import os
import threading
import time

from . import i18n
from .classify import HOME

FILE = HOME / "escopo.json"
LEVELS = ("fora", "avisa", "age")
_lock = threading.Lock()


def _empty():
    return {"default": "fora", "levels": [], "ignored": [], "retry": True, "paused": False}


def real(path):
    return os.path.realpath(os.path.expanduser(path or "")).rstrip("/") or "/"


def _entries(raw):
    return [a for a in raw or [] if isinstance(a, dict) and a.get("sessionId")]


def _migrate(cfg):
    """Escopo antigo (mode, attached, detached, auto) → níveis, com o mesmo efeito em cada sessão."""
    todas = cfg.get("mode") == "todas"
    levels = [{**e, "level": "avisa"} for e in _entries(cfg.get("attached"))]
    levels += [{**e, "level": "fora"} for e in _entries(cfg.get("detached"))]
    for e in _entries(cfg.get("auto")):
        acting = any(_match(e, x) for x in levels if x["level"] == "avisa") or (
            todas and not any(_match(e, x) for x in levels if x["level"] == "fora"))
        if acting:
            levels = [x for x in levels if not _match(e, x)] + [{**e, "level": "age"}]
    return {"default": "avisa" if todas else "fora", "levels": levels}


def load():
    try:
        cfg = json.loads(FILE.read_text())
    except (OSError, ValueError):
        cfg = {}
    out = _empty()
    if "levels" not in cfg and any(k in cfg for k in ("mode", "attached", "detached", "auto")):
        cfg = {**cfg, **_migrate(cfg)}
    out["default"] = cfg.get("default") if cfg.get("default") in LEVELS else "fora"
    out["levels"] = [e for e in _entries(cfg.get("levels")) if e.get("level") in LEVELS]
    out["ignored"] = [p for p in cfg.get("ignored") or [] if isinstance(p, str) and p.startswith("/")]
    out["retry"] = cfg.get("retry") is not False  # ligado por padrão: só o "desligar" explícito vale
    out["paused"] = cfg.get("paused") is True
    return out


def _save(cfg):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FILE)


def ignored_by(cwd, cfg):
    """A pasta ignorada que cobre esse cwd (a própria ou uma acima), ou None."""
    c = real(cwd)
    for ig in cfg["ignored"]:
        if c == ig or c.startswith(ig.rstrip("/") + "/"):
            return ig
    return None


def _match(agent, entry):
    # o id sobrevive a retomar a sessão; o processo na mesma pasta sobrevive a /clear (que troca o id)
    if agent.get("sessionId") == entry.get("sessionId"):
        return True
    return bool(agent.get("pid")) and agent.get("pid") == entry.get("pid") and real(agent.get("cwd")) == entry.get("cwd")


def chosen(agent, cfg):
    """O nível que você escolheu: "ignorada", "fora", "avisa" ou "age" (sem nível próprio, o de sessão nova)."""
    if ignored_by(agent.get("cwd"), cfg):
        return "ignorada"
    hit = next((e for e in reversed(cfg["levels"]) if _match(agent, e)), None)
    return hit["level"] if hit else cfg["default"]


def level(agent, cfg):
    """O nível que vale agora: o escolhido, ou "fora" com o Jarbas desligado."""
    lv = chosen(agent, cfg)
    return "fora" if cfg.get("paused") and lv != "ignorada" else lv


def status(agent, cfg):
    """"ignorada", "atua" ou "fora": Avisa e Age atuam."""
    lv = level(agent, cfg)
    return "atua" if lv in ("avisa", "age") else lv


def acts(agent, cfg=None):
    """Atua nesta sessão: Avisa ou Age, ou "de perto" ligado (enquanto o Jarbas não está desligado)."""
    if agent is None:
        return False
    cfg = cfg or load()
    st = status(agent, cfg)
    if st == "fora" and not cfg.get("paused"):
        from . import deperto  # tardio: deperto não depende de scope, mas evita ciclo no import do pacote
        return deperto.get(agent.get("sessionId")) is not None
    return st == "atua"


def follow(agents, cfg):
    """Depois de um /clear o id muda e o processo fica: atualiza o id guardado. Devolve cfg."""
    changed = False
    open_ids = {a.get("sessionId") for a in agents}
    for e in cfg["levels"]:
        if e["sessionId"] in open_ids:  # a sessão original segue aberta: nada a seguir
            continue
        moved = [a for a in agents if _match(a, e)]
        if len(moved) == 1:
            e["sessionId"] = moved[0]["sessionId"]
            changed = True
    if changed:
        with _lock:
            _save(cfg)
    return cfg


def _pin(cfg, agent, lv):
    cfg["levels"] = [e for e in cfg["levels"] if not _match(agent, e)]
    cfg["levels"].append({"sessionId": agent["sessionId"], "pid": agent.get("pid"), "cwd": real(agent.get("cwd")),
                          "name": agent.get("name", ""), "level": lv, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})


def set_default(lv, open_agents):
    """Sessão nova entra em: Fora, Avisa ou Age. As já abertas guardam o nível que têm agora."""
    if lv not in LEVELS:
        raise ValueError(i18n.t("invalid level"))
    with _lock:
        cfg = load()
        for a in open_agents:
            if not ignored_by(a.get("cwd"), cfg) and not any(_match(a, e) for e in cfg["levels"]):
                _pin(cfg, a, cfg["default"])
        cfg["default"] = lv
        _save(cfg)
    return cfg


def set_paused(on):
    """Chave geral: desligado, o Jarbas não lê com o Haiku, não avisa, não registra sombra e não digita em nada."""
    with _lock:
        cfg = load()
        cfg["paused"] = bool(on)
        _save(cfg)
    return cfg


def set_retry(on):
    """Retomar sozinho ("continua") quando a resposta do Claude cai no meio por erro de conexão."""
    with _lock:
        cfg = load()
        cfg["retry"] = bool(on)
        _save(cfg)
    return cfg


def auto_on(agent, cfg):
    """Age: responde e segue sozinho nas decisões simples."""
    return level(agent, cfg) == "age"


def set_level(agent, lv):
    if lv not in LEVELS:
        raise ValueError(i18n.t("invalid level"))
    with _lock:
        cfg = load()
        _pin(cfg, agent, lv)
        _save(cfg)
    return cfg


def set_auto(agent, on):
    """A chave antiga "seguir sozinho": liga = Age; desliga = Avisa."""
    return set_level(agent, "age" if on else "avisa")


def ignore(path, on):
    p = real(path)
    if on:
        if not (path or "").strip().startswith(("/", "~")):
            raise ValueError(i18n.t("Use the full folder path, starting with / or ~."))
        if not os.path.isdir(p):
            raise ValueError(i18n.t("That folder does not exist."))
        if p == real("~") or p == "/":
            raise ValueError(i18n.t("Ignoring the whole folder would leave Jarbas with no session at all."))
    with _lock:
        cfg = load()
        cfg["ignored"] = [x for x in cfg["ignored"] if x != p] + ([p] if on else [])
        _save(cfg)
    return cfg


def public(cfg):
    """O que o app mostra: nível de sessão nova, chaves e pastas ignoradas com ~."""
    home = real("~")
    pretty = lambda p: "~" + p[len(home):] if p == home or p.startswith(home + "/") else p
    return {"default": cfg["default"], "retry": cfg.get("retry", True), "paused": cfg.get("paused", False), "home": home, "ignored": [{"path": p, "label": pretty(p)} for p in cfg["ignored"]]}
