"""Pedido de correção na tela: os pontos que você apontou (cada um com a sua nota e o print, riscado ou não), os erros da
página e o "deveria ficar assim", numa linha para a sessão dona.

A sessão só recebe texto digitado, então os prints vão para ~/.jarbas/pedidos/ e a mensagem leva o caminho deles
(o Claude abre com Read). Cada pedido fica registrado em pedidos.jsonl. Depois de entregue, o pedido é acompanhado
(pedidos-acomp.json): quando a sessão termina o turno, o Jarbas tira o print "depois" e você confere.
"""
import base64
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone

from . import i18n
from .classify import HOME

DIR = HOME / "pedidos"
LOG = HOME / "pedidos.jsonl"
MAX_SHOT = 6 * 1024 * 1024
LIMIT = 2000  # o mesmo teto do answer.clean
MAGIC = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg"}


def _one(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _decode(data):
    data = str(data or "")
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError(i18n.t("Invalid screenshot."))
    if len(raw) > MAX_SHOT:
        raise ValueError(i18n.t("Screenshot too large."))
    ext = next((e for m, e in MAGIC.items() if raw.startswith(m)), None)
    if not ext:
        raise ValueError("O print precisa ser PNG ou JPEG.")
    return raw, ext


KIND = re.compile(r"(ponto(-\d{1,2})?|tela|ref|depois-\d{1,2}|tela-depois)")
NAME = re.compile(r"[\w-]{1,80}\.(png|jpg)")


def stamp():
    return time.strftime("%Y-%m-%d-%H%M%S") + "-" + secrets.token_hex(4)


def _write(name, raw):
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / name
    with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as f:  # 0600 desde o início
        f.write(raw)
    return str(p)


def save_shots(shots, at=None):
    """{"ponto": b64, "ponto-2": b64, "tela": b64, "ref": b64, ...} → {tipo: caminho} (os que vieram)."""
    at = at or stamp()
    out = {}
    for kind, data in (shots or {}).items():
        if not data or not KIND.fullmatch(str(kind)):
            continue
        raw, ext = _decode(data)
        out[kind] = _write(f"{at}-{kind}{ext}", raw)
    return out


def print_file(name):
    """O arquivo de um print pelo nome (para o app e o painel mostrarem); nunca sai da pasta dos pedidos."""
    if not NAME.fullmatch(name or ""):
        return None
    p = DIR / name
    return p if p.is_file() and not p.is_symlink() else None


def _rect(el):
    r, v = el.get("rect") or {}, el.get("viewport") or {}
    try:
        pos = f"x {round(r['x'])}, y {round(r['y'])} · {round(r['w'])}×{round(r['h'])} px"
    except (KeyError, TypeError, ValueError):
        return ""
    if v.get("w") and v.get("h"):
        pos += i18n.t(" · window {w}×{h}", w=round(v["w"]), h=round(v["h"]))
    return pos


def _element(el, sel_n=200):
    """Seletor, componente e iframe de um elemento, como pedaços da mensagem."""
    out = []
    sel = _one(el.get("selector"), sel_n)
    if sel:
        label = _one(el.get("text"), 60)
        out.append(i18n.t("Element: {sel}", sel=sel) + (f" “{label}”" if label else ""))
    if el.get("vue"):
        out.append(i18n.t("Component: {name}", name=_one(el["vue"], 200)))
    elif el.get("component"):
        out.append(i18n.t("Component: {name}", name=f"<{_one(el['component'], 80)}>"))
    if el.get("frame"):
        out.append(i18n.t("Inside the iframe: {name}", name=_one(el["frame"], 200)))
    return out


def clean_errors(errors):
    """Os erros da página que você deixou no pedido: no máximo 5 linhas curtas."""
    out = []
    for e in errors or []:
        e = _one(e, 200)
        if e and e not in out:
            out.append(e)
    return out[:5]


def _extras(paths, errors, ref):
    out = []
    if paths.get("tela"):
        out.append(i18n.t("Screen screenshot: {path}", path=paths["tela"]))
    errs = clean_errors(errors)
    if errs:
        out.append(i18n.t("Page errors: {errors}", errors=" ; ".join(errs)))
    if ref and ref.get("path"):
        title = _one(ref.get("title"), 80)
        out.append(i18n.t("Should look like this: the mockup “{title}” at {path}", title=title, path=ref["path"]) if title
                   else i18n.t("Should look like this (reference screenshot): {path}", path=ref["path"]))
    return out


DONE = "Open the screenshots with Read (the orange mark shows the problem), fix it and check the screen before saying you are done."
DONE_MANY = "Open the screenshots with Read (the orange mark shows the problem), fix each point and check the screen before saying you are done."


def compose(text, url, el, paths, errors=None, ref=None):
    """A mensagem de uma linha que vai para a sessão. O pedido e a tela sempre cabem; o HTML e o caminho encolhem."""
    el = el or {}
    pedido = _one(text, 900)
    if not pedido:
        raise ValueError(i18n.t("Write what to fix."))
    head = [i18n.t("Fix request on screen, via Jarbas: {request}", request=pedido), i18n.t("Screen: {url}", url=_one(url, 300)), *_element(el)]
    pos = _rect(el)
    if pos:
        head.append(i18n.t("Position: {pos}", pos=pos))
    tail = []
    if paths.get("ponto"):
        tail.append(i18n.t("Element screenshot: {path}", path=paths["ponto"]))
    tail += _extras(paths, errors, ref)
    tail.append(i18n.t(DONE))
    extra = [(i18n.t("Path"), el.get("path"), 300), ("HTML", el.get("html"), 400)]
    msg = " | ".join(head + tail)
    for label, val, n in extra:  # entram enquanto couber
        piece = f"{label}: {_one(val, n)}"
        if val and len(msg) + len(piece) + 3 <= LIMIT:
            head.append(piece)
            msg = " | ".join(head + tail)
    return re.sub(r"^[!/#]+", "", msg)[:LIMIT]


def compose_many(points, url, paths, errors=None, ref=None):
    """Vários pontos numa mensagem só: 1) nota — elemento · componente · print | 2) … Cada nota é obrigatória."""
    if not points:
        raise ValueError(i18n.t("Point at least one spot."))
    if len(points) > 12:
        raise ValueError(i18n.t("At most 12 points per request."))
    each = max(120, (LIMIT - 700) // len(points))
    parts = [i18n.t("Fix request on screen, via Jarbas: {n} points", n=len(points)), i18n.t("Screen: {url}", url=_one(url, 300))]
    for i, p in enumerate(points, 1):
        note = _one(p.get("text"), each // 2)
        if not note:
            raise ValueError(i18n.t("Write what to fix in point {i}.", i=i))
        bits = _element(p.get("element") or {}, 120)
        shot = paths.get(f"ponto-{i}")
        if shot:
            bits.append(i18n.t("Screenshot: {path}", path=shot))
        parts.append(_one(f"{i}) {note}" + (" — " + " · ".join(bits) if bits else ""), each))
    parts += _extras(paths, errors, ref)
    parts.append(i18n.t(DONE_MANY))
    return re.sub(r"^[!/#]+", "", " | ".join(parts))[:LIMIT]


def compose_again(e, text):
    """"Não ficou": o que ainda falta, com o pedido anterior e os prints de agora."""
    falta = _one(text, 700)
    if not falta:
        raise ValueError(i18n.t("Write what is still missing."))
    parts = [i18n.t("Still not right, via Jarbas: {missing}", missing=falta), i18n.t("Previous request: {request}", request=_one(e.get("pedido"), 300)),
             i18n.t("Screen: {url}", url=_one(e.get("url"), 300))]
    for i, p in enumerate(e.get("points") or [], 1):
        bits = [i18n.t("Element: {sel}", sel=_one(p["selector"], 120))] if p.get("selector") else []
        if p.get("depois"):
            bits.append(i18n.t("Screenshot now: {path}", path=p["depois"]) + (i18n.t(" (the element was not found; this is the whole screen)") if p.get("moved") else ""))
        if bits:
            parts.append(f"{i}) {_one(p.get('text'), 120)} — " + " · ".join(bits))
    if e.get("telaDepois"):
        parts.append(i18n.t("Screen screenshot now: {path}", path=e["telaDepois"]))
    parts.append(i18n.t(DONE))
    return re.sub(r"^[!/#]+", "", " | ".join(parts))[:LIMIT]


def page_errors(console, requests, now_ms, window_ms=120_000):
    """Os erros da aba para o pedido: console (erro e exceção) dos últimos 2 min e requisições que falharam; no máximo 5."""
    out = []
    for m in console or []:
        if m.get("type") in {"error", "exception", "assert"} and now_ms - (m.get("at") or 0) <= window_ms:
            first = str(m.get("text") or "").strip().splitlines()
            if first:
                out.append(_one(first[0], 200))
    for r in requests or []:
        if r.get("at") and now_ms - r["at"] > window_ms:  # sem "at" (extensão antiga): entra
            continue
        bad = r.get("failed") or ((r.get("status") or 0) >= 400 and r.get("status"))
        if bad:
            u = str(r.get("url") or "")
            u = re.sub(r"^https?://[^/]+", "", u) or u
            out.append(_one(f"{r.get('method') or 'GET'} {u} → {bad}", 200))
    return clean_errors(out[-5:] if len(out) > 5 else out)


def log(entry):
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **entry}, ensure_ascii=False) + "\n")


def recent(limit=20):
    """Os últimos pedidos (mais novo primeiro), para o painel mostrar o que já foi."""
    try:
        with open(LOG, "rb") as f:  # só o fim: o registro só cresce
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - 256_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    if size > 256_000:
        lines = lines[1:]  # a primeira linha veio cortada
    lines = lines[-200:]
    out = []
    for raw in reversed(lines):
        try:
            out.append(json.loads(raw))
        except ValueError:
            continue
        if len(out) >= limit:
            break
    return out


# ---- fila: a sessão estava trabalhando; o Jarbas digita quando ela parar ----
QUEUE = HOME / "pedidos-fila.json"
QUEUE_TTL = 3 * 3600
AVISA_ESPERA = 6 * 60  # parada com texto seu na caixa: você pode estar escrevendo agora; depois disto, avisa


_lock = threading.RLock()  # a fila e o acompanhamento são gravados por mais de uma thread


def _read_queue():
    try:
        q = json.loads(QUEUE.read_text())
    except (OSError, ValueError):
        return []
    return [e for e in q if isinstance(e, dict) and e.get("id") and e.get("sessionId") and e.get("text")]


def _write_queue(q):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = QUEUE.with_suffix(".tmp")
    tmp.write_text(json.dumps(q, ensure_ascii=False, indent=1))
    tmp.replace(QUEUE)


def enqueue(entry):
    with _lock:
        q = _read_queue()
        q.append({**entry, "id": entry.get("id") or secrets.token_hex(4), "queuedAt": time.time()})
        _write_queue(q)
    return q[-1]


on_expire = None  # quem avisa você quando um pedido vence na fila (o servidor põe a função dele)


def queued(now=None):
    """Os pedidos na fila que ainda valem; os vencidos saem e vão para o registro como não enviados."""
    now = now or time.time()
    with _lock:
        q = _read_queue()
        keep = [e for e in q if now - e.get("queuedAt", 0) <= QUEUE_TTL]
        if len(keep) != len(q):
            _write_queue(keep)
    for e in q:
        if e not in keep:
            erro = (e.get("espera") or {}).get("erro") or i18n.t("The session did not stop within 3 hours; the request was not sent.")
            log({**{k: v for k, v in e.items() if k not in ("queuedAt", "espera", "tentou")}, "ok": False, "error": erro})
            if on_expire:
                on_expire(e, erro)
    return keep


def esperando(pid, erro, now=None):
    """A sessão parou, mas o pedido ainda não pode entrar: guarda o motivo. True uma vez só, quando a espera passa de AVISA_ESPERA."""
    now = now or time.time()
    with _lock:
        q = _read_queue()
        e = next((x for x in q if x["id"] == pid), None)
        if not e:
            return False
        antes = e.get("espera") or {}
        if not erro:  # a sessão voltou a trabalhar: a próxima parada começa do zero
            if e.pop("espera", None):
                _write_queue(q)
            return False
        igual = antes.get("erro") == erro
        e["espera"] = {"erro": erro, "desde": antes["desde"] if igual else now, "avisado": igual and antes["avisado"]}
        avisa = not e["espera"]["avisado"] and now - e["espera"]["desde"] >= AVISA_ESPERA
        e["espera"]["avisado"] = e["espera"]["avisado"] or avisa
        if e["espera"] != antes:
            _write_queue(q)
        return avisa


def tentou(pid, duvida):
    """Marca na fila que este pedido começou a ser digitado. duvida: ainda não se sabe se entrou (também se o Jarbas cair no meio)."""
    with _lock:
        q = _read_queue()
        for e in q:
            if e["id"] == pid:
                e["tentou"] = {"at": (e.get("tentou") or {}).get("at", time.time()), "duvida": duvida}
        _write_queue(q)


def unqueue(pid):
    with _lock:
        _write_queue([e for e in _read_queue() if e.get("id") != pid])


# ---- acompanhamento: entregue → a sessão termina o turno → print "depois" → você confere ----
ACOMP = HOME / "pedidos-acomp.json"
ACOMP_KEEP = 40


def acomp():
    try:
        a = json.loads(ACOMP.read_text())
    except (OSError, ValueError):
        return []
    return [e for e in a if isinstance(e, dict) and e.get("id") and e.get("sessionId")]


def _write_acomp(a):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = ACOMP.with_suffix(".tmp")
    tmp.write_text(json.dumps(a[-ACOMP_KEEP:], ensure_ascii=False, indent=1))
    tmp.replace(ACOMP)


def track(t, quando=None):
    """Começa (ou recomeça, no "não ficou") a acompanhar um pedido que acabou de entrar na sessão. quando = antes do Enter: a sessão pode demorar a registrar."""
    e = {**t, "id": t.get("id") or secrets.token_hex(4), "status": "trabalhando", "sentAt": quando or time.time()}
    with _lock:
        _write_acomp([x for x in acomp() if x["id"] != e["id"]] + [e])
    return e


def acomp_get(aid):
    return next((e for e in acomp() if e["id"] == aid), None)


def acomp_set(aid, **kw):
    with _lock:
        a = acomp()
        for e in a:
            if e["id"] == aid:
                e.update(kw)
        _write_acomp(a)


def retomar():
    """O servidor reiniciou no meio do print "depois": o pedido volta a ser acompanhado."""
    for e in acomp():
        if e.get("status") == "conferindo":
            acomp_set(e["id"], status="trabalhando")


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def finished(e, agent, turn):
    """O pedido acompanhado já pode ser conferido? "conferir" quando a sessão parou num turno que começou depois do envio
    e não deixou pergunta aberta; "fechou" se a sessão saiu; None enquanto trabalha (ou parou perguntando algo)."""
    if not agent:
        return "fechou"
    if agent.get("status") != "idle" or agent.get("shells") or not turn or turn.get("ask"):
        return None
    started = _ts(turn.get("startedAt"))
    return "conferir" if started and started >= e.get("sentAt", 0) - 2 else None


def again(e):
    """O acompanhamento da próxima rodada ("não ficou"): o depois de agora vira o antes."""
    pts = [{**p, "antes": p.get("depois") or p.get("antes"), "depois": None, "moved": False} for p in e.get("points") or []]
    keep = {k: v for k, v in e.items() if k not in {"status", "sentAt", "doneAt", "reply", "telaDepois", "error", "naoFoi", "falta"}}
    return {**keep, "points": pts, "tela": e.get("telaDepois") or e.get("tela"), "round": (e.get("round") or 1) + 1}
