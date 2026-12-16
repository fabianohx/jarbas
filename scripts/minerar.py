"""Minera as sessões do Claude Code (só leitura): cada vez que o Claude parou e você respondeu vira uma linha.

Saída em ~/.jarbas/aprendizado: paradas.jsonl (uma linha por parada), sessoes.jsonl (como abriu e fechou) e
resumo.json (contagens por tipo). Incremental: só relê o arquivo que mudou desde a última volta.
Fica de fora: subagentes, pasta ignorada, sessão em Fora, a descartável e as respostas que o próprio Jarbas digitou.

    python3 scripts/minerar.py [--excluir <sessionId>...]
"""
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarbasd import scope, sessions  # noqa: E402
from jarbasd.classify import HOME  # noqa: E402
from jarbasd.decide import NEGATED, NEVER, YES, _norm  # noqa: E402

PROJECTS = Path.home() / ".claude" / "projects"
OUT = HOME / "aprendizado"
TAIL = 600

INTERRUPT = re.compile(r"^\[Request interrupted")
COMMAND = re.compile(r"<command-name>/?([\w:-]+)</command-name>")
OPTION = re.compile(r"^(op[çc][ãa]o\s+)?[a-e1-9]([+e ,]+[a-e1-9])*(\s+e\s+[a-e1-9])?$")
CORRECTION = re.compile(r"^(n[ãa]o\b|nao\b|errado|est[áa] errado|ta errado|tá errado|ainda\b|de novo|continua com|"
                        r"n[ãa]o funcion|quebrou|sumiu|voltou|cad[êe]|por que|pq\b|porque\b|esqueceu|faltou|"
                        r"isso n[ãa]o|olha|veja|repara)", re.I)
STATUS = re.compile(r"^(e a[ií]|e ent[ãa]o|e agora|como (est[áa]|ta|tá)|status|terminou|acabou|finalizou|j[áa] (foi|terminou|est[áa])|"
                    r"conseguiu|qual o status|o que falta|onde paramos|(est[áa] |ta |tá )?rodando|ainda (est[áa] )?rodando)", re.I)
MANUAL = re.compile(r"^(logado|loguei|logou|feito|fiz|pronto|resolvido|liberei|instalei|reiniciei|rodei|autorizei|conectei)\b", re.I)
RISKY_ASK = re.compile(r"commit|push|deploy|merge|produ[çc]", re.I)
REC_MARK = re.compile(r"\((recomendad[oa]|recommended)\)", re.I)
APPROVAL = re.compile(r"^(sim|s|pode|vai|segue|seguir|continua|continue|ok|okay|faz|fa[çc]a|bora|manda|isso|yes|"
                      r"aprovado|perfeito|[óo]timo|beleza|blz|show|certo|exato|fechado|go)\b", re.I)


def _text_blocks(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def kind(reply, ask, api_error, source="texto"):
    """O tipo da sua resposta a uma parada."""
    r = _norm(reply)
    words = r.split()
    asked = [l for l in re.split(r"(?<=[.!?])\s+|\n", ask) if l.strip().endswith("?")]
    risky = bool(asked) and bool(NEVER.search(NEGATED.sub(" ", asked[-1])))
    if reply.startswith("/"):
        return "comando"
    if source == "ask":
        picks = [x for x in reply.split(" | ") if x.strip()]
        return "ask_recomendado" if picks and all(REC_MARK.search(x) for x in picks) else "ask_outra"
    if api_error and r in ("continua", "continue", "continuar", "segue"):
        return "erro_continua"
    if r and OPTION.match(r) and len(words) <= 6:
        return "risco_aprovado" if risky else "opcao"
    if words and len(words) <= 6 and (APPROVAL.match(r) or words[0] in YES):
        return "risco_aprovado" if risky else "aprovacao"
    if MANUAL.match(r) and len(words) <= 6:
        return "acao_manual"
    if RISKY_ASK.search(r) and len(words) <= 15:
        return "risco_pedido"
    if STATUS.match(r):
        return "status"
    if CORRECTION.match(r) and not re.match(r"^(por que|pq|porque)\b", r):
        return "correcao"
    if reply.rstrip().endswith("?"):
        return "pergunta"
    return "instrucao"


def mine_file(args):
    path, typed = args
    sid = Path(path).stem
    stops, title, cwd, first, last_text, last_at = [], "", "", None, "", None
    api_error, asks, had_turn = False, {}, False
    with open(path, "rb") as f:
        for raw in f:
            if b'"customTitle"' in raw[:200] or b'"agentName"' in raw[:200]:
                try:
                    e = json.loads(raw)
                    title = e.get("customTitle") or e.get("agentName") or title
                except ValueError:
                    pass
                continue
            is_user = b'"type":"user"' in raw
            if not is_user and b'"type":"assistant"' not in raw:
                continue
            if is_user and b'"tool_result"' in raw and not asks:
                continue
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if e.get("isSidechain"):
                continue
            cwd = e.get("cwd") or cwd
            content = e.get("message", {}).get("content")
            at = e.get("timestamp")
            if e.get("type") == "assistant" and isinstance(content, list):
                api_error = bool(e.get("isApiErrorMessage"))
                t = _text_blocks(content)
                if t.strip():
                    last_text, last_at = t, at
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                        qs = b.get("input", {}).get("questions", [])
                        asks[b.get("id")] = " | ".join(q.get("question", "") for q in qs)
                        last_at = at
                had_turn = True
                continue
            if e.get("type") != "user" or e.get("isMeta") or e.get("isCompactSummary"):
                continue
            # resposta a uma AskUserQuestion
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                for b in content:
                    if isinstance(b, dict) and b.get("tool_use_id") in asks:
                        q = asks.pop(b["tool_use_id"])
                        res = sessions._tool_text(b)
                        m = re.findall(r'"[^"]+"="([^"]+)"', res)
                        reply = " | ".join(m) if m else res[:200]
                        stops.append(_stop(sid, title, cwd, q, reply, "ask", last_at, at, api_error, typed))
                continue
            text = _text_blocks(content).strip()
            cmd = COMMAND.search(text[:400])
            if cmd:
                text = "/" + cmd.group(1)
            elif not sessions._is_real_prompt(e) or INTERRUPT.match(text) or sessions.from_agent(text) or text.startswith("This session is being continued"):
                continue
            if first is None:
                first = {"at": at, "text": text[:TAIL]}
            elif had_turn:
                stops.append(_stop(sid, title, cwd, last_text[-TAIL:], text, "texto", last_at, at, api_error, typed))
            had_turn, api_error = False, False
    if first is None:
        return None
    return {"sessionId": sid, "title": title, "cwd": cwd, "open": first,
            "close": {"at": last_at, "text": last_text[-TAIL:]}, "stops": stops}


def _stop(sid, title, cwd, ask, reply, source, asked_at, at, api_error, typed):
    wait = None
    try:
        wait = round((datetime.fromisoformat(at.replace("Z", "+00:00"))
                      - datetime.fromisoformat(asked_at.replace("Z", "+00:00"))).total_seconds())
    except (AttributeError, TypeError, ValueError):
        pass
    return {"sessionId": sid, "title": title, "cwd": cwd, "source": source, "askedAt": asked_at, "at": at,
            "waitS": wait, "ask": ask, "reply": reply[:TAIL], "kind": kind(reply, ask, api_error, source),
            "jarbas": (sid, _norm(reply), _minute(at)) in typed}


def _minute(at):
    """O minuto em UTC, no formato do answers.jsonl, para casar a resposta que o Jarbas digitou."""
    try:
        return datetime.fromisoformat(at.replace("Z", "+00:00")).isoformat()[:16]
    except (AttributeError, ValueError):
        return ""


def main(exclude):
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = scope.load()
    fora = {e["sessionId"] for e in cfg["levels"] if e["level"] == "fora"}
    typed = set()
    for line in (HOME / "answers.jsonl").read_text().splitlines() if (HOME / "answers.jsonl").exists() else []:
        try:
            a = json.loads(line)
            typed.add((a.get("sessionId"), _norm(a.get("typed") or a.get("text") or ""), (a.get("at") or "")[:16]))
        except ValueError:
            pass
    state_f = OUT / "estado.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {"files": {}, "sessions": {}}
    todo = []
    for p in sorted(PROJECTS.glob("*/*.jsonl")):
        if p.stem in exclude or p.stem in fora:
            continue
        st = p.stat()
        sig = f"{st.st_size}:{st.st_mtime_ns}"
        if state["files"].get(str(p)) != sig:
            todo.append((str(p), sig))
    with ProcessPoolExecutor() as ex:
        for (p, sig), res in zip(todo, ex.map(mine_file, [(p, typed) for p, _ in todo], chunksize=1)):
            state["files"][p] = sig
            if res:
                state["sessions"][res["sessionId"]] = res
    drop = lambda s: (scope.ignored_by(s.get("cwd"), cfg) or "descartavel" in (s.get("title") or "")
                      or s["sessionId"] in exclude or s["sessionId"] in fora)
    kept = [s for s in state["sessions"].values() if not drop(s)]
    stops = sorted((x for s in kept for x in s["stops"]), key=lambda x: x["at"] or "")
    with open(OUT / "paradas.jsonl", "w") as f:
        for x in stops:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(OUT / "sessoes.jsonl", "w") as f:
        for s in sorted(kept, key=lambda s: s["open"]["at"] or ""):
            f.write(json.dumps({k: v for k, v in s.items() if k != "stops"} | {"nStops": len(s["stops"])},
                               ensure_ascii=False) + "\n")
    human = [x for x in stops if not x["jarbas"]]
    waits = sorted(x["waitS"] for x in human if isinstance(x["waitS"], (int, float)) and x["waitS"] >= 0)
    summary = {"sessions": len(kept), "stops": len(stops), "byJarbas": len(stops) - len(human),
               "kinds": dict(Counter(x["kind"] for x in human).most_common()),
               "waitMedianS": waits[len(waits) // 2] if waits else None,
               "waitP75S": waits[int(len(waits) * .75)] if waits else None,
               "projects": dict(Counter(os.path.basename(x["cwd"] or "?") for x in human).most_common(15))}
    (OUT / "resumo.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    state_f.write_text(json.dumps(state, ensure_ascii=False))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"relidos: {len(todo)} arquivos")


if __name__ == "__main__":
    argv = sys.argv[1:]
    main(set(argv[argv.index("--excluir") + 1:]) if "--excluir" in argv else set())
