"""Sinais lidos do fim do transcript: andando em círculos (o mesmo erro várias vezes) e contexto cheio."""
import os
import re

from . import ajustes, i18n, sessions

_cache = {}             # path -> (tamanho, resultado)
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
EDITED_KEPT = 30        # os últimos arquivos editados: é onde a sessão trabalha de fato (pode ser outra worktree)
NUM = re.compile(r"\d+")


def _window(model):
    """Janela de contexto do modelo: a família 5 do Claude tem 1M; as anteriores, 200k."""
    return 1_000_000 if re.search(r"claude-[a-z]+-5(-|$)", model or "") or "[1m]" in (model or "") else 200_000


def _first_line(content):
    if isinstance(content, list):
        content = " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    lines = [l.strip() for l in str(content or "").replace("<tool_use_error>", "").replace("<error>", "").splitlines() if l.strip()]
    lines = [l for l in lines if not l.lower().startswith("exit code")]
    return (lines[0] if lines else "erro")[:120]


def _signature(tool):
    name, i = tool.get("name", ""), tool.get("input") or {}
    what = i.get("command") or i.get("file_path") or i.get("pattern") or i.get("url") or ""
    return name, " ".join(str(what).split())[:160]


def read(path):
    """{"circles": {"what", "error", "times"} | None, "context": {"tokens", "pct"} | None, "edited": [arquivos]}."""
    if not path:
        return {"circles": None, "context": None, "edited": []}
    try:
        size = os.path.getsize(path)
    except OSError:
        return {"circles": None, "context": None, "edited": []}
    size = (size, ajustes.get("circulo"))  # mudou o ajuste: lê de novo
    hit = _cache.get(str(path))
    if hit and hit[0] == size:
        return hit[1]
    tools, fails, usage, model, edited = {}, {}, None, "", {}
    for e in sessions._tail_entries(path):
        if e.get("isSidechain"):
            continue
        if e.get("type") == "system" and e.get("subtype") == "compact_boundary":
            usage = None  # compactou: o contexto de antes não vale mais
            continue
        if sessions._is_real_prompt(e):  # turno novo: as falhas contam de novo
            tools, fails = {}, {}
            continue
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "assistant":
            if (e.get("message") or {}).get("usage"):
                usage, model = e["message"]["usage"], e["message"].get("model", "")
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tools[b.get("id")] = b
                    f = (b.get("input") or {}).get("file_path") or (b.get("input") or {}).get("notebook_path")
                    if b.get("name") in EDITS and f:
                        edited.pop(f, None)
                        edited[f] = True  # mais recente por último
        elif isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error") and b.get("tool_use_id") in tools:
                    name, what = _signature(tools[b["tool_use_id"]])
                    err = _first_line(b.get("content"))
                    key = (name, what, NUM.sub("#", err))
                    f = fails.setdefault(key, {"what": what or name, "error": err, "times": 0})
                    f["times"] += 1
    worst = max(fails.values(), key=lambda f: f["times"], default=None)
    circles = worst if worst and worst["times"] >= size[1] else None
    context = None
    if usage:
        tokens = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        context = {"tokens": tokens, "pct": round(tokens * 100 / _window(model))}
    out = {"circles": circles, "context": context, "edited": list(edited)[-EDITED_KEPT:]}
    _cache[str(path)] = (size, out)
    return out


def full(context):
    return bool(context) and context["pct"] >= ajustes.get("compact")


def circle_text(c):
    return i18n.t("You ran “{what}” {times} times and got the same error ({error}). Stop trying the same way: "
                  "go back a step, explain the probable cause and propose another approach before trying again.",
                  what=c["what"][:80], times=c["times"], error=c["error"][:80])


def compact_text(goal):
    """O /compact com o que manter, a partir do objetivo e do que falta."""
    keep = []
    if goal and goal.get("text"):
        keep.append(i18n.t("goal: {goal}", goal=goal["text"]))
        left = [l["item"] for l in goal.get("left") or []][:4]
        if left:
            keep.append(i18n.t("left: ") + "; ".join(left))
    keep.append(i18n.t("files touched, decisions made and the next step"))
    return i18n.t("/compact keeps {keep}", keep=" | ".join(keep))[:400]
