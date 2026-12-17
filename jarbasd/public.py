"""O link público dos artefatos: um servidor à parte, que o Tailscale Funnel publica na internet.

Só conhece artefatos marcados "qualquer um com o link" (relido do disco a cada pedido: desligou, saiu do ar na hora).
Quem vem pelo link vê e comenta com um nome; não resolve, não apaga e o comentário nunca vai para a sessão.
Nada do Jarbas passa por aqui: nem sessões, nem /api/state, nem a pasta ou a sessão de onde o mockup veio. O resto é 404.
"""
import json
import urllib.parse
import os
import re
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import artifacts, i18n

PORT = int(os.environ.get("JARBAS_PUBLIC_PORT", "4791"))
DIST = Path(__file__).resolve().parent.parent / "app" / "dist"
MAX_BODY = 8 * 1024
WINDOW, PER_WINDOW, TOTAL = 600, 20, 300  # por artefato: 20 comentários/respostas do link a cada 10 min, 300 no total
ICONS = {"/favicon.svg", "/icon.svg", "/icon-180.png", "/icon-192.png", "/icon-512.png", "/manifest.webmanifest"}
PAGE = re.compile(r"/a/([A-Za-z0-9_-]{8,24})/?")
API = re.compile(r"/api/artifacts/([A-Za-z0-9_-]{8,24})(?:/([1-9][0-9]{0,4}\.html))?")
BOARD = re.compile(r"/api/artifacts/([A-Za-z0-9_-]{8,24})/([1-9][0-9]{0,4})/([A-Za-z0-9_][A-Za-z0-9._/-]{0,300})")
ASSET = re.compile(r"/assets/[A-Za-z0-9._-]+")
LINK = "link:"  # prefixo do autor que veio pelo link: não colide com login do tailnet (e-mail)
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2",
         ".webmanifest": "application/manifest+json"}
RESERVED = {"dono", "você", "voce", "claude", "jarbas"}  # nome que se passaria pelo dono ou pela sessão

_recent = {}  # artefato → horários dos comentários do link (janela)
_rlock = threading.Lock()


def _shared(aid):
    meta = artifacts._meta(aid)  # do disco, a cada pedido
    return meta if meta and meta.get("shared") else None


def _name(author, owner):
    if owner:
        return "Dono"
    a = str(author or "")
    return a[len(LINK):] if a.startswith(LINK) else a.split("@")[0]  # login do tailnet sem o domínio


def view(meta, v=None):
    """O artefato como o visitante vê: lista fechada de campos, autores só pelo nome."""
    def reply(r):
        return {"author": _name(r.get("author"), r.get("owner")), "owner": bool(r.get("owner")), "body": r.get("body"), "at": r.get("at")}

    items = [{"cid": c["cid"], "n": c["n"], "version": c["version"], "board": c.get("board"), "selector": c.get("selector"), "text": c.get("text"),
              "fx": c.get("fx"), "fy": c.get("fy"), "body": c.get("body"), "at": c.get("at"), "resolved": bool(c.get("resolved")),
              "author": _name(c.get("author"), c.get("owner")), "owner": bool(c.get("owner")), "claude": False,
              "replies": [reply(r) for r in c.get("replies") or []]}
             for c in artifacts.comments(meta["id"]) or []]
    pub = artifacts.public(meta, v)
    return {"id": meta["id"], "title": meta.get("title") or "", "file": os.path.basename(meta.get("source") or ""),
            "updated": meta.get("updated"), "shared": True, "share": "", "kind": pub["kind"],
            "canvas": pub["canvas"], "canvasVersion": pub["canvasVersion"],
            "versions": [{"n": x["n"], "at": x["at"], "nBoards": x["nBoards"]} for x in pub["versions"]], "comments": items}


def _budget(aid):
    """None se o link ainda pode comentar neste artefato; senão o motivo."""
    mine = [c for c in artifacts.comments(aid) or [] if str(c.get("author", "")).startswith(LINK)]
    total = len(mine) + sum(1 for c in artifacts.comments(aid) or [] for r in c.get("replies") or [] if str(r.get("author", "")).startswith(LINK))
    if total >= TOTAL:
        return i18n.t("This mockup has already received the maximum number of comments through the link.")
    now = time.time()
    with _rlock:
        q = _recent.setdefault(aid, deque())
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= PER_WINDOW:
            return i18n.t("Too many comments in a short time. Try again in a few minutes.")
        q.append(now)
    return None


class PublicHandler(BaseHTTPRequestHandler):
    server_version = "jarbas-link"
    sys_version = ""

    def _send(self, code, data, ctype, extra=()):
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, body):
        self._send(code, json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _missing(self):
        self._json(404, {"error": i18n.t("Not found.")})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/whoami":
            return self._json(200, {"via": "public", "login": None, "canAnswer": False})
        m = BOARD.fullmatch(path)
        if m:
            if not _shared(m.group(1)):
                return self._missing()
            query = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            status, data, ctype, extra = artifacts.board_response(m.group(1), m.group(2), m.group(3), query)
            if data is None:
                return self._json(status, {"error": ctype})
            return self._send(status, data, ctype, (("Content-Security-Policy", artifacts.CSP), *extra))
        m = API.fullmatch(path)
        if m:
            meta = _shared(m.group(1))
            if not meta:
                return self._missing()
            if not m.group(2):
                v = (urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "").get("v") or [""])[0]
                return self._json(200, view(meta, int(v) if v.isdigit() else None))
            data = artifacts.served(meta["id"], m.group(2))
            if data is None:
                return self._missing()
            return self._send(200, data, "text/html; charset=utf-8", (("Content-Security-Policy", artifacts.CSP),))
        m = PAGE.fullmatch(path)
        if m:
            # privado ou apagado: a mesma página, com 404 (ela mesma mostra "não existe ou não é mais público")
            return self._file(DIST / "index.html", (("X-Frame-Options", "DENY"),), 200 if _shared(m.group(1)) else 404)
        if ASSET.fullmatch(path) or path in ICONS:
            return self._file(DIST / path.lstrip("/"))
        return self._missing()

    def _file(self, target, extra=(), code=200):
        target = target.resolve()
        if not target.is_relative_to(DIST) or not target.is_file():
            return self._missing()
        ctype = "text/html; charset=utf-8" if target.suffix == ".html" else TYPES.get(target.suffix, "application/octet-stream")
        self._send(code, target.read_bytes(), ctype, extra)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/artifacts/comment":
            return self._missing()
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 < size <= MAX_BODY:
            return self._json(413, {"error": i18n.t("Request too large.")})
        host = self.headers.get("Host") or ""
        if (self.headers.get("Origin") or "") not in {f"https://{host}", f"http://{host}"}:
            return self._json(403, {"error": i18n.t("Refused: different origin.")})
        if self.headers.get("X-Jarbas") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(403, {"error": i18n.t("Refused: request without the app headers.")})
        try:
            body = json.loads(self.rfile.read(size))
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        if not isinstance(body, dict) or body.get("op") not in {"add", "reply"}:  # o link só comenta e responde
            return self._json(403, {"error": i18n.t("Through the link you can comment and reply.")})
        meta = _shared(str(body.get("id") or ""))
        if not meta:
            return self._missing()
        name = artifacts._line(body.get("name"), 40).replace(LINK, "")
        if not name:
            return self._json(400, {"error": i18n.t("Say your name to comment.")})
        if name.lower() in RESERVED:
            return self._json(400, {"error": i18n.t("Use your own name.")})
        why = _budget(meta["id"])
        if why:
            return self._json(429, {"error": why})
        clean = {k: body.get(k) for k in ("op", "cid", "version", "selector", "text", "fx", "fy", "body")}
        try:
            artifacts.comment(meta["id"], {**clean, "claude": False}, LINK + name, False)  # do link nunca vai para a sessão
        except LookupError:
            return self._missing()
        except (ValueError, PermissionError) as exc:
            return self._json(400, {"error": str(exc)})
        return self._json(200, {"items": view(_shared(meta["id"]) or meta)["comments"]})

    def log_message(self, fmt, *args):
        pass


def start(port=PORT):
    """Sobe em segundo plano no 127.0.0.1 (o Funnel faz a ponte). Porta ocupada: avisa e segue sem o link público."""
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), PublicHandler)
    except OSError as exc:
        print(f"jarbasd: link público fora do ar (porta {port}: {exc})", file=sys.stderr, flush=True)
        return None
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f"jarbasd: link público em http://127.0.0.1:{port}", flush=True)
    return httpd
