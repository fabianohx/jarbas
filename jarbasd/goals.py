"""O objetivo de cada sessão: o que você editou, o /goal ativo ou o que o Jarbas deduziu, com o que foi feito e o que falta.

Precedência: editado por você > /goal ativo (não atingido) > deduzido. O deduzido se atualiza sozinho;
o editado nunca muda sozinho, só ganha a sugestão "parece que mudou para X".
"""
import json
import os
import threading
import time

from . import scope as scope_mod
from .classify import HOME

FILE = HOME / "objetivos.json"
PROMPTS_KEPT = 6
PROMPT_CHARS = 300
_lock = threading.Lock()
_scan = {}  # path -> {"offset", "goal", "recap", "prompts"}: leitura incremental do transcript inteiro


def _is_prompt(e):
    from .sessions import _is_real_prompt
    return _is_real_prompt(e)


def _prompt_text(e):
    from .sessions import _prompt_text as pt
    text = " ".join(pt(e).split())
    if text.startswith("Another Claude session sent a message"):
        return ""
    return text[:PROMPT_CHARS]


def _apply(st, e):
    att = e.get("attachment") if isinstance(e.get("attachment"), dict) else {}
    if att.get("type") == "goal_status" and att.get("condition"):
        st["goal"] = {"text": att["condition"], "met": bool(att.get("met"))}
    elif e.get("type") == "system" and e.get("subtype") == "local_command":
        content = str(e.get("content") or "")
        if "Goal cleared" in content:
            st["goal"] = None
        elif "Goal set: " in content:
            st["goal"] = {"text": content.split("Goal set: ", 1)[1].split("<", 1)[0].strip(), "met": False}
    elif e.get("type") == "system" and e.get("subtype") == "away_summary" and e.get("content"):
        st["recap"] = str(e["content"])[:600]
    elif _is_prompt(e):
        text = _prompt_text(e)
        if text:
            st["prompts"] = (st["prompts"] + [text])[-PROMPTS_KEPT:]


def signals(path):
    """O /goal, o último recap e os últimos pedidos, lendo só o que o transcript ganhou desde a última vez."""
    if not path:
        return {"goal": None, "recap": "", "prompts": []}
    key = str(path)
    st = _scan.get(key) or {"offset": 0, "goal": None, "recap": "", "prompts": []}
    try:
        size = os.path.getsize(path)
    except OSError:
        return {"goal": None, "recap": "", "prompts": []}
    if size < st["offset"]:  # arquivo trocado: lê de novo
        st = {"offset": 0, "goal": None, "recap": "", "prompts": []}
    if size > st["offset"]:
        with open(path, "rb") as f:
            f.seek(st["offset"])
            data = f.read(size - st["offset"])
        end = data.rfind(b"\n")
        if end >= 0:  # só linhas completas; o resto fica para a próxima leitura
            for raw in data[: end + 1].split(b"\n"):
                if not raw.strip():
                    continue
                if not any(k in raw for k in (b"goal", b"Goal", b"away_summary", b'"user"')):
                    continue
                try:
                    _apply(st, json.loads(raw))
                except ValueError:
                    continue
            st["offset"] += end + 1
    _scan[key] = st
    return {"goal": st["goal"], "recap": st["recap"], "prompts": list(st["prompts"])}


def _load():
    try:
        data = json.loads(FILE.read_text())
        return data if isinstance(data, dict) and isinstance(data.get("sessions"), list) else {"sessions": []}
    except (OSError, ValueError):
        return {"sessions": []}


def _save(data):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(FILE)


def _find(data, agent):
    """A entrada desta sessão; depois de um /clear o id muda e o processo na mesma pasta continua."""
    hits = [e for e in data["sessions"] if scope_mod._match(agent, e)]
    exact = [e for e in hits if e.get("sessionId") == agent.get("sessionId")]
    return (exact or hits or [None])[0]


def _entry(data, agent):
    e = _find(data, agent)
    if e is None:
        e = {"sessionId": agent["sessionId"]}
        data["sessions"].append(e)
    e.update({"sessionId": agent["sessionId"], "pid": agent.get("pid"), "cwd": scope_mod.real(agent.get("cwd")),
              "name": agent.get("name", "")})
    return e


def get(agent):
    with _lock:
        return dict(_find(_load(), agent) or {})


def anchor(agent, sig):
    """O objetivo que o modelo recebe como fixo: o editado ou o /goal ativo. ("texto", "voce"|"goal") ou (None, None)."""
    e = get(agent)
    if (e.get("edited") or {}).get("text"):
        return e["edited"]["text"], "voce"
    g = (sig or {}).get("goal")
    if g and not g.get("met") and g.get("text"):
        return g["text"], "goal"
    return None, None


def save_reading(agent, r):
    """Guarda o que a leitura do modelo diz sobre o objetivo (só quando mudou)."""
    if not r or not (r.get("objetivo") or "").strip():
        return
    left = [{"item": str(x.get("item", ""))[:120], "who": "voce" if x.get("de_quem") == "voce" else "sessao"}
            for x in r.get("falta") or [] if isinstance(x, dict) and x.get("item")][:6]
    reading = {"text": r["objetivo"].strip()[:200], "same": r.get("mesmo_objetivo") is not False,
               "done": [str(x)[:120] for x in r.get("progresso") or [] if str(x).strip()][:6], "left": left,
               "reached": bool(r.get("atingido")), "next": (r.get("proximo") or "").strip()[:140]}
    with _lock:
        data = _load()
        e = _entry(data, agent)
        if {k: v for k, v in (e.get("reading") or {}).items() if k != "at"} == reading:
            return
        e["reading"] = {**reading, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _save(data)


def edit(agent, text):
    """Você define o objetivo; texto vazio volta para o /goal ou para o deduzido."""
    text = " ".join((text or "").split())[:200]
    with _lock:
        data = _load()
        e = _entry(data, agent)
        e["edited"] = {"text": text, "at": time.strftime("%Y-%m-%dT%H:%M:%S")} if text else None
        e.pop("dismissed", None)
        _save(data)


def dismiss(agent, text):
    """"Manter o atual": a sugestão com esse texto não volta."""
    with _lock:
        data = _load()
        _entry(data, agent)["dismissed"] = (text or "")[:200]
        _save(data)


def hide_close(agent, text):
    """"Dispensar" no card de objetivo atingido: some enquanto o objetivo for esse."""
    with _lock:
        data = _load()
        _entry(data, agent)["closeHidden"] = (text or "")[:200]
        _save(data)


def hide_card(agent, since):
    """"Dispensar" em qualquer card: some até a sessão parar de novo (o since muda a cada turno)."""
    with _lock:
        data = _load()
        _entry(data, agent)["cardHidden"] = str(since or "")[:64]
        _save(data)


def hidden_cards():
    """{sessionId: since} dos cards dispensados."""
    with _lock:
        return {e["sessionId"]: e["cardHidden"] for e in _load().get("sessions", []) if e.get("cardHidden")}


def view(agent, sig):
    """O que o app mostra: objetivo, de onde veio, feito, falta, próximo passo e a sugestão de troca."""
    e = get(agent)
    reading = e.get("reading") or {}
    text, source = anchor(agent, sig)
    if not text and reading.get("text"):
        text, source = reading["text"], "inferido"
    if not text:
        return None
    out = {"text": text, "source": source, "done": reading.get("done", []), "left": reading.get("left", []),
           "reached": reading.get("reached", False), "next": reading.get("next", "")}
    g = (sig or {}).get("goal")
    if source == "goal" or (g and g.get("text") == text):
        out["reached"] = bool(g and g.get("met"))
    if e.get("closeHidden") and e["closeHidden"] == text:
        out["closeHidden"] = True
    if source == "voce" and reading.get("text") and reading.get("same") is False and reading["text"] != e.get("dismissed"):
        out["suggest"] = reading["text"]
    return out
