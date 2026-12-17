"""Artefatos no Jarbas: mockups HTML que as sessões publicam, com versões, para ver no app (/a/<id>).

Cada artefato mora em ~/.jarbas/artifacts/<id>/: meta.json (título, origem, versões) e o conteúdo de cada versão.
- Um .html só (o formato de antes): v<N>.html; o app mostra esse arquivo em Desktop e em Mobile.
- Uma pasta (como o Claude Design): canvas.json + um .html por quadro. A versão guarda {caminho: sha} e o canvas
  já conferido; os arquivos ficam em blobs/<sha><ext>, sem repetir o que não mudou.
Publicar a mesma origem de novo cria a próxima versão; conteúdo igual ao da última não cria versão.
O HTML é de sessão, então não é confiável: o servidor só o entrega com CSP `sandbox` (origem opaca) e sem rede.
"""
import base64
import unicodedata
import hashlib
import html
import json
import os
import posixpath
import re
import secrets
import stat
import time
from collections import OrderedDict

from . import ajustes, canvas as canvas_mod, i18n
from .classify import HOME
from .preview import _allowed

DIR = HOME / "artifacts"
MAX_BYTES = 5 * 1024 * 1024
ID = re.compile(r"[A-Za-z0-9_-]{8,24}")
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)

# O mesmo que o Claude Artifacts deixa um mockup carregar: scripts dos CDNs conhecidos e fontes do Google. Nada de rede.
CSP = "; ".join([
    "sandbox allow-scripts allow-forms",
    "default-src 'none'",
    "script-src 'unsafe-inline' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net/npm/ https://unpkg.com https://cdn.tailwindcss.com https://code.jquery.com",
    "style-src 'unsafe-inline' https://fonts.googleapis.com",
    "font-src https://fonts.gstatic.com data:",
    "img-src data: blob:",
    "media-src data: blob:",
    "worker-src blob:",
    "connect-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
    "frame-src 'none'",
    "frame-ancestors 'self'",
])


class Off(Exception):
    """Interruptor "Artefatos no Jarbas" desligado em Ajustes."""


_tailnet = {"at": 0.0, "url": ""}


def tailnet_base():
    """https://<mac>.<tailnet>.ts.net, para abrir no iPhone e compartilhar no tailnet; "" sem Tailscale. Guarda 10 min."""
    import subprocess
    if time.time() - _tailnet["at"] > 600:
        try:
            st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=5).stdout)
            name = st["Self"]["DNSName"].rstrip(".")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            name = ""
        _tailnet.update(at=time.time(), url=f"https://{name}" if name else "")
    return _tailnet["url"]


def enabled():
    return bool(ajustes.get("artefatos"))


def _write(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _meta(aid):
    if not ID.fullmatch(aid or ""):
        return None
    try:
        return json.loads((DIR / aid / "meta.json").read_text())
    except (OSError, ValueError):
        return None


def _all():
    try:
        names = os.listdir(DIR)
    except OSError:
        return []
    return [m for m in (_meta(n) for n in names) if m]


def _title(raw, path):
    m = TITLE.search(raw[:8192].decode("utf-8", "replace"))
    t = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
    return (t or os.path.splitext(os.path.basename(path))[0])[:120]


@__import__("contextlib").contextmanager
def _locked():
    """Trava entre processos (o servidor e o MCP) para quem regrava o meta.json."""
    import fcntl
    DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(DIR / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish(path, title=None, session=None, cwd=None):
    """Publica o .html (nova versão se o arquivo já foi publicado). Off se desligado; ValueError se o arquivo não serve."""
    with _locked():
        return _publish(path, title, session, cwd)


FUNNEL_PORT = int(os.environ.get("JARBAS_FUNNEL_PORT", "8443"))


def set_shared(aid, on):
    """Privado (você e o seu tailnet) ou qualquer um com o link (Tailscale Funnel). LookupError se não existe."""
    with _locked():  # o sync regrava o meta a cada versão: sem a trava, a chave podia voltar ao valor antigo
        meta = _meta(aid)
        if not meta:
            raise LookupError(i18n.t("Artifact not found."))
        meta["shared"] = bool(on)
        meta["sharedAt"] = time.time() if on else None
        _write(DIR / aid / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())
    return public(meta)


def public_url(aid):
    """O link de quem não está no seu tailnet. JARBAS_PUBLIC_URL (o servidor que publica a porta do link) ou o Funnel; "" sem nenhum."""
    base = os.environ.get("JARBAS_PUBLIC_URL", "").rstrip("/")
    if not base:
        ts = tailnet_base()
        base = f"{ts}:{FUNNEL_PORT}" if ts else ""
    return f"{base}/a/{aid}" if base else ""


def _publish(path, title, session, cwd):
    if not enabled():
        raise Off(i18n.t("Artifacts in Jarbas is turned off in Settings."))
    if path and os.path.isdir(path):
        return _publish_dir(path, title, session, cwd)
    if not _allowed(path):
        raise ValueError(i18n.t("I only publish an .html, or a folder with canvas.json and one .html per board, "
                                 "that exists in your home folder or in the sessions scratchpad."))
    src = os.path.realpath(path)
    if os.path.getsize(src) > MAX_BYTES:
        raise ValueError("O arquivo passa de 5 MB.")
    with open(src, "rb") as f:
        raw = f.read()
    digest = hashlib.sha256(raw).hexdigest()
    now = time.time()
    meta = next((m for m in _all() if m.get("source") == src), None)
    if meta and meta["versions"] and meta["versions"][-1]["sha"] == digest:
        if title and title != meta["title"]:
            meta["title"] = title[:120]
            _write(DIR / meta["id"] / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())
        return {**public(meta), "new": False}
    if not meta:
        aid = secrets.token_urlsafe(9)
        (DIR / aid).mkdir(parents=True, exist_ok=True, mode=0o700)
        meta = {"id": aid, "source": src, "created": now, "versions": []}
    n = (meta["versions"][-1]["n"] if meta["versions"] else 0) + 1
    _write(DIR / meta["id"] / f"v{n}.html", raw)
    meta["versions"].append({"n": n, "at": now, "sha": digest, "bytes": len(raw)})
    meta["title"] = (title or "").strip()[:120] or meta.get("title") or _title(raw, src)  # título dado antes vale até mudarem
    meta["updated"] = now
    if session:
        meta["session"] = str(session)[:80]
    if cwd:
        meta["cwd"] = str(cwd)[:500]
    _write(DIR / meta["id"] / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())
    return {**public(meta), "new": True}


# ---- Pasta com vários quadros (como o Claude Design) ----
BOARD_EXT = (".html", ".htm")
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}
INLINE = {".css": "text/css", ".js": "text/javascript", ".json": "application/json"}
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
MAX_FILES, MAX_TOTAL, MAX_ASSET, MAX_PAGE = 64, 20 * 1024 * 1024, int(1.5 * 1024 * 1024), 8 * 1024 * 1024
SKIP_DIRS = {"node_modules", "__pycache__"}


def _roots():
    return (os.path.realpath(os.path.expanduser("~")), os.path.realpath(f"/tmp/claude-{os.getuid()}"))


def _allowed_dir(path):
    """A pasta fica dentro da pasta pessoal ou do rascunho das sessões, sem ser a raiz nem pasta escondida ou sensível."""
    p = os.path.realpath(path or "")
    home = _roots()[0]
    root = next((r for r in _roots() if p.startswith(r + "/")), None)
    if not root or not os.path.isdir(p):
        return None
    rel = p[len(root) + 1:].split("/")
    if any(part.startswith(".") for part in rel) or (root == home and rel[0].lower() == "library"):  # APFS: ~/library é ~/Library
        return None  # ~/.ssh, ~/.jarbas, ~/.claude, .git…, ~/Library
    return p


def _read_nofollow(full):
    fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        return f.read(MAX_BYTES + 1)


def _scan(src):
    """Os arquivos que vão na versão ({caminho: bytes}), o canvas.json lido (ou None) e o que ficou de fora (com o motivo)."""
    files, ignored, total, raw_canvas = {}, [], 0, None
    seen_lower = set()

    def walk(folder, prefix, depth):
        nonlocal total, raw_canvas
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            rel = prefix + e.name
            if e.name.startswith(".") or e.name in SKIP_DIRS:
                continue
            if e.is_symlink():
                ignored.append({"path": rel, "why": i18n.t("symbolic link")})
                continue
            if e.is_dir(follow_symlinks=False):
                if depth < 3 and NAME.fullmatch(e.name):
                    walk(e.path, rel + "/", depth + 1)
                continue
            st = e.stat(follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                ignored.append({"path": rel, "why": i18n.t("not a regular file")})
                continue
            low = e.name.lower()
            if low.endswith(".dc.html"):
                raise ValueError(i18n.t("{path} is in the Claude editor format (.dc.html), which Jarbas does not run. "
                                         "Publish each board as a plain .html.", path=rel))
            if rel == "canvas.json":
                if st.st_size <= 1024 * 1024:
                    try:
                        raw_canvas = json.loads(_read_nofollow(e.path).decode("utf-8"))
                    except (OSError, ValueError) as exc:
                        raise ValueError(i18n.t("Invalid canvas.json: {error}", error=exc))
                continue
            ext = os.path.splitext(low)[1]
            if ext not in BOARD_EXT and ext not in MEDIA and ext not in INLINE:
                ignored.append({"path": rel, "why": i18n.t("file type the board does not use")})
                continue
            if not NAME.fullmatch(e.name) or rel.lower() in seen_lower:
                ignored.append({"path": rel, "why": i18n.t("name with a character outside [A-Za-z0-9._-] or repeated")})
                continue
            if st.st_size > MAX_BYTES:
                ignored.append({"path": rel, "why": i18n.t("over 5 MB")})
                continue
            if len(files) >= MAX_FILES:
                raise ValueError(i18n.t("The folder has more than {n} files.", n=MAX_FILES))
            data = _read_nofollow(e.path)
            total += len(data)
            if total > MAX_TOTAL:
                raise ValueError(i18n.t("The folder is over 20 MB."))
            files[rel] = data
            seen_lower.add(rel.lower())

    walk(src, "", 0)
    return files, raw_canvas, ignored


def _blob(aid, sha, ext):
    return DIR / aid / "blobs" / f"{sha}{ext}"


def _publish_dir(path, title, session, cwd):
    src = _allowed_dir(path)
    if not src:
        raise ValueError(i18n.t("I only publish a folder inside your home folder or the sessions scratchpad (not hidden, not ~/Library)."))
    files, raw_canvas, ignored = _scan(src)
    titles = {f: _title(b, f) for f, b in files.items() if f.lower().endswith(BOARD_EXT)}
    cv = canvas_mod.normalize(raw_canvas, set(files), titles)
    if not cv["boards"]:
        raise ValueError(i18n.t("The folder has no .html to turn into a board."))
    shas = {f: hashlib.sha256(b).hexdigest() for f, b in files.items()}
    digest = hashlib.sha256(json.dumps({"files": shas, "canvas": cv}, sort_keys=True).encode()).hexdigest()
    now = time.time()
    meta = next((m for m in _all() if m.get("source") == src), None)
    name = (title or "").strip()[:120] or cv["title"]
    if meta and meta["versions"] and meta["versions"][-1]["sha"] == digest:
        if name and name != meta["title"]:
            meta["title"] = name
            _write(DIR / meta["id"] / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())
        return {**public(meta), "new": False, "ignored": ignored, "warnings": _warnings(cv, files)}
    if not meta:
        aid = secrets.token_urlsafe(9)
        (DIR / aid).mkdir(parents=True, exist_ok=True, mode=0o700)
        meta = {"id": aid, "source": src, "kind": "dir", "created": now, "versions": []}
    (DIR / meta["id"] / "blobs").mkdir(parents=True, exist_ok=True, mode=0o700)
    for f, b in files.items():
        blob = _blob(meta["id"], shas[f], os.path.splitext(f.lower())[1])
        if not blob.exists():
            _write(blob, b)
    n = (meta["versions"][-1]["n"] if meta["versions"] else 0) + 1
    meta["versions"].append({"n": n, "at": now, "sha": digest, "bytes": sum(len(b) for b in files.values()), "files": shas, "canvas": cv})
    _retain(meta)
    main = canvas_mod.main_file(cv)
    meta["title"] = name or meta.get("title") or titles.get(main) or os.path.basename(src)
    meta["updated"] = now
    if session:
        meta["session"] = str(session)[:80]
    if cwd:
        meta["cwd"] = str(cwd)[:500]
    _write(DIR / meta["id"] / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())
    return {**public(meta), "new": True, "ignored": ignored, "warnings": _warnings(cv, files)}


KEEP_VERSIONS = 30


def _retain(meta):
    """Fica com as últimas 30 versões de pasta e apaga os blobs que nenhuma delas usa. O número das versões não muda."""
    dirs = [v for v in meta["versions"] if v.get("files")]
    if len(dirs) <= KEEP_VERSIONS:
        return
    drop = {v["n"] for v in dirs[:-KEEP_VERSIONS]}
    meta["versions"] = [v for v in meta["versions"] if v["n"] not in drop]
    used = {sha for v in meta["versions"] for sha in (v.get("files") or {}).values()}
    for blob in (DIR / meta["id"] / "blobs").iterdir():
        if blob.name.split(".", 1)[0] not in used:
            blob.unlink(missing_ok=True)


def _warnings(cv, files):
    out = []
    if len(cv["boards"]) > 12:
        out.append(i18n.t("{n} boards: above 12 the page gets heavy on the phone.", n=len(cv["boards"])))
    for b in cv["boards"]:
        head = files.get(b["file"], b"")[:4096].decode("utf-8", "replace").lower()
        if re.search(r"<meta[^>]+viewport[^>]+width\s*=\s*\d", head):
            out.append(i18n.t("{file}: <meta viewport> with a fixed width; the board already has its own width ({w} px).", file=b["file"], w=int(b["w"])))
    total = _disk()
    if total > WARN_DISK:
        out.append(i18n.t("Jarbas artifacts take up {mb} MB in {dir}: delete the ones you no longer use.", mb=total // 2**20, dir=DIR))
    return out


WARN_DISK = 500 * 2**20


def _disk():
    total = 0
    for root, _dirs, names in os.walk(DIR):
        for name in names:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def version_canvas(meta, n=None):
    """O canvas da versão n (a última se None). A de um .html só vira Desktop + Mobile sobre o mesmo arquivo."""
    vs = meta.get("versions") or []
    v = next((v for v in vs if v["n"] == n), None) if n else (vs[-1] if vs else None)
    if not v:
        return None
    return v["canvas"] if v.get("files") else canvas_mod.legacy()


def main_path(src):
    """O .html que representa uma origem (arquivo ou pasta): para o print do card e para o "deveria ficar assim"."""
    if not src or not os.path.isdir(src):
        return src
    d = _allowed_dir(src)
    if not d:
        return None
    try:
        files, raw_canvas, _ = _scan(d)
    except ValueError:
        return None
    f = canvas_mod.main_file(canvas_mod.normalize(raw_canvas, set(files)))
    return os.path.join(d, f) if f else None


def _mtime(src):
    """A hora da última mudança na origem: o arquivo, ou a pasta e tudo que vai nela."""
    if not os.path.isdir(src):
        return os.stat(src).st_mtime
    mt = os.stat(src).st_mtime
    for folder, dirs, names in os.walk(src):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
        for nm in names:
            if not nm.startswith("."):
                try:
                    mt = max(mt, os.lstat(os.path.join(folder, nm)).st_mtime)
                except OSError:
                    pass
    return mt


_seen = {}  # arquivo de origem → mtime já conferido


def sync(settle=2.0):
    """O Claude mexeu no .html de um artefato sem republicar: vira a próxima versão sozinho, quando o arquivo fica parado
    `settle` s (não pega o meio de uma escrita). Mesmo conteúdo não cria versão. Devolve os ids que ganharam versão."""
    if not enabled():
        return []
    out, now = [], time.time()
    for m in _all():
        src = m.get("source")
        try:
            mt = _mtime(src)
        except (OSError, TypeError):
            continue
        if _seen.get(src) == mt or now - mt < settle:
            continue
        _seen[src] = mt
        if m["versions"] and mt <= m["versions"][-1]["at"]:
            continue
        try:
            if publish(src).get("new"):
                out.append(m["id"])
        except (Off, ValueError, OSError):
            continue
    return out


def public(meta, v=None, with_canvas=True):
    """O que o app vê: sem hash, com o nome da origem em vez do caminho inteiro, e o canvas da versão v (a última)."""
    out = {"id": meta["id"], "title": meta.get("title") or "", "file": os.path.basename(meta.get("source") or ""),
           "kind": meta.get("kind") or "file",
           "cwd": meta.get("cwd"), "session": meta.get("session"), "updated": meta.get("updated"), "shared": bool(meta.get("shared")),
           "versions": [{"n": x["n"], "at": x["at"], "bytes": x.get("bytes"), "nBoards": len(version_canvas(meta, x["n"])["boards"])}
                        for x in meta.get("versions") or []]}
    if with_canvas:
        cv = version_canvas(meta, v) or version_canvas(meta)
        out["canvas"] = cv
        out["canvasVersion"] = v if v and version_canvas(meta, v) else (meta["versions"][-1]["n"] if meta.get("versions") else None)
    return out


def listing():
    return sorted((public(m, with_canvas=False) for m in _all()), key=lambda a: a.get("updated") or 0, reverse=True)


def get(aid, v=None):
    m = _meta(aid)
    return public(m, v) if m else None


def file_for(aid, name):
    """O HTML de /api/artifacts/<id>/<n>.html, ou None."""
    m = re.fullmatch(r"([1-9][0-9]{0,4})\.html", name or "")
    if not m or not _meta(aid):
        return None
    f = DIR / aid / f"v{m.group(1)}.html"
    return f if f.is_file() else None


# ---- Comentários (fase 2) ----
# Um por item do mockup: {cid, n, version, selector, text, body, author, at, resolved, sent, replies:[{author, body, at}]}.
# selector e text vêm da página (não confiável): uma linha, curtos, sem controle. author vem do servidor, nunca do corpo.
_CTRL = re.compile(r"[\x00-\x1f\x7f  ]")
_clock = __import__("threading").Lock()


def _line(value, limit):
    return " ".join(_CTRL.sub(" ", str(value or "")).split())[:limit]


def _frac(v):
    return round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else None


def _cfile(aid):
    return DIR / aid / "comments.json"


def comments(aid):
    if not _meta(aid):
        return None
    try:
        data = json.loads(_cfile(aid).read_text())
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _csave(aid, items):
    _write(_cfile(aid), json.dumps(items, ensure_ascii=False, indent=1).encode())


def open_count(aid):
    return sum(1 for c in comments(aid) or [] if not c.get("resolved"))


def comment(aid, body, author, owner):
    """Uma operação vinda do app. body["op"]: add | reply | resolve | reopen | delete | sent. Devolve a lista nova.

    ValueError para pedido inválido; PermissionError quando só o dono pode (resolver, reabrir, marcar enviado,
    apagar comentário de outra pessoa)."""
    op = body.get("op")
    with _clock:
        items = comments(aid)
        if items is None:
            raise LookupError(i18n.t("Artifact not found."))
        meta = _meta(aid)
        if op == "add":
            text_body = _line(body.get("body"), 1000)
            if not text_body:
                raise ValueError(i18n.t("Write the comment."))
            version = body.get("version")
            if not isinstance(version, int) or not any(v["n"] == version for v in meta["versions"]):
                raise ValueError(i18n.t("Invalid version."))
            board = body.get("board")
            if board is not None and board not in {b["id"] for b in version_canvas(meta, version)["boards"]}:
                raise ValueError(i18n.t("Invalid board."))
            items.append({"cid": secrets.token_hex(4), "n": max([c["n"] for c in items] or [0]) + 1, "version": version,
                          "board": _line(board, 120) if board is not None else None,
                          "selector": _line(body.get("selector"), 300), "text": _line(body.get("text"), 80),
                          "fx": _frac(body.get("fx")), "fy": _frac(body.get("fy")),  # o ponto do clique dentro do item (0 a 1)
                          "claude": body.get("claude") is not False,  # com @Claude vai para a sessão; sem, fica só como comentário
                          "body": text_body, "author": author, "owner": bool(owner), "at": time.time(), "resolved": False, "sent": None, "replies": []})
        elif op in {"reply", "resolve", "reopen", "delete"}:
            c = next((c for c in items if c["cid"] == body.get("cid")), None)
            if not c:
                raise ValueError(i18n.t("Comment not found."))
            if op == "reply":
                text_body = _line(body.get("body"), 1000)
                if not text_body:
                    raise ValueError("Escreva a resposta.")
                c["replies"].append({"author": author, "owner": bool(owner), "body": text_body, "at": time.time()})
            elif op == "delete":
                if not owner and c["author"] != author:
                    raise PermissionError(i18n.t("Only the owner or the author can delete."))
                items.remove(c)
            else:
                if not owner:
                    raise PermissionError(i18n.t("Only the owner can resolve."))
                c["resolved"] = op == "resolve"
        elif op == "sent":
            if not owner:
                raise PermissionError(i18n.t("Only the owner can send to the session."))
            cids = set(body.get("cids") or [])
            version = meta["versions"][-1]["n"] if meta["versions"] else 0
            for c in items:
                if c["cid"] in cids:
                    c["sent"] = version
        else:
            raise ValueError(i18n.t("Unknown operation."))
        _csave(aid, items)
        return items


# ---- Ponte dentro do iframe ----
# Vai em todo HTML servido, dormente até o app ligar o modo comentário. Fala só por postMessage com o pai:
# recebe {jarbas:"mode"|"pins"} e manda {jarbas:"ready"|"pick"|"lost"|"focus"}. Não lê nem guarda nada do Jarbas.
BRIDGE = r"""<script>(function(){
if(window.__jarbas)return;window.__jarbas=1;
var on=false,pins=[],layer,hl,P=window.parent;
function say(m){m.jarbas=m.jarbas||'x';try{P.postMessage(m,'*')}catch(e){}}
function st(el,s){for(var k in s)el.style.setProperty(k,s[k],'important')}
function txt(el){return((el&&el.innerText)||'').replace(/\s+/g,' ').trim().slice(0,80)}
function path(el){var p=[];while(el&&el.nodeType===1&&el!==document.body&&el!==document.documentElement){
 if(el.id&&/^[A-Za-z][\w-]*$/.test(el.id)&&document.querySelectorAll('#'+el.id).length===1){p.unshift('#'+el.id);return p.join(' > ')}
 var i=1,s=el;while((s=s.previousElementSibling))if(s.tagName===el.tagName)i++;p.unshift(el.tagName.toLowerCase()+':nth-of-type('+i+')');el=el.parentElement}
 return p.length?'body > '+p.join(' > '):'body'}
function find(sel,t){var tag=(sel.split(' > ').pop()||'').split(':')[0],el=null;
 if(t&&/^[a-z][a-z0-9]*$/.test(tag)){var all=document.getElementsByTagName(tag);for(var i=0;i<all.length;i++)if(txt(all[i])===t){el=all[i];break}}
 if(!el){try{el=document.querySelector(sel)}catch(e){}if(el&&t&&txt(el)!==t)el=null}return el}
function ui(){if(layer)return;layer=document.createElement('div');st(layer,{position:'fixed',inset:'0','pointer-events':'none','z-index':'2147483647'});
 hl=document.createElement('div');st(hl,{position:'fixed',display:'none',outline:'2px dashed #ff5900','outline-offset':'2px','border-radius':'2px','pointer-events':'none'});
 layer.appendChild(hl);document.documentElement.appendChild(layer)}
function whole(el){return !el||el===document.body||el===document.documentElement}
function rect(el){if(!whole(el))return el.getBoundingClientRect();var d=document.documentElement;  // ponto livre: a página toda
 return{left:-scrollX,top:-scrollY,width:Math.max(d.scrollWidth,innerWidth),height:Math.max(d.scrollHeight,innerHeight)}}
function box(el,b){var r=el.getBoundingClientRect();st(b,{left:r.left+'px',top:r.top+'px',width:r.width+'px',height:r.height+'px'})}
function draw(){ui();[].slice.call(layer.querySelectorAll('[data-pin]')).forEach(function(x){x.remove()});var lost=[];
 pins.forEach(function(p){var el=p.selector?find(p.selector,p.text):null;if(!el){lost.push(p.n);return}
  var r=rect(el),x=r.left+(p.fx==null?1:p.fx)*r.width,y=r.top+(p.fy==null?0:p.fy)*r.height,d=document.createElement('button');
  d.setAttribute('data-pin',p.n);d.textContent=p.state==='draft'?'+':p.n;
  if(p.state==='draft'||p.active){var at=Math.round(x)+','+Math.round(y);if(at!==lastAt){lastAt=at;say({jarbas:'at',x:Math.round(x),y:Math.round(y)})}}
  var bg=p.state==='done'?'#1f7a4d':'#ff5900',fg=p.state==='done'?'#fff':'#080808';
  st(d,{position:'fixed',left:x+'px',top:(y-24)+'px',width:'24px',height:'24px','border-radius':'12px 12px 12px 2px',border:'0',margin:'0',padding:'0',
   background:bg,color:fg,font:'500 12px/24px ui-monospace,monospace','text-align':'center','box-shadow':'0 0 0 2px #fff,0 2px 6px rgba(0,0,0,.3)',
   cursor:'pointer','pointer-events':'auto',opacity:p.state==='done'?'.75':'1',transform:p.active?'scale(1.2)':'none'});
  d.addEventListener('click',function(e){e.preventDefault();e.stopPropagation();say({jarbas:'focus',n:p.n,x:Math.round(x),y:Math.round(y)})},true);layer.appendChild(d)});
 return lost}
var last='',lastAt='';function tick(){if(!pins.length&&!on){if(layer)draw();return}var lost=draw().join(',');if(lost!==last){last=lost;say({jarbas:'lost',ns:lost?lost.split(',').map(Number):[]})}}
addEventListener('message',function(e){if(e.source!==P)return;var d=e.data||{};
 if(d.jarbas==='mode'){on=!!d.on;if(!on&&hl)st(hl,{display:'none'});document.documentElement.style.cursor=on?'crosshair':''}
 if(d.jarbas==='pins'&&Array.isArray(d.pins)){pins=d.pins.slice(0,200).map(function(p){var f=function(v){return typeof v==='number'&&v>=0&&v<=1?v:null};
  return{n:+p.n||0,selector:String(p.selector||''),text:String(p.text||''),state:String(p.state||''),fx:f(p.fx),fy:f(p.fy),active:!!p.active}});last='\u0000';tick()}});
document.addEventListener('mousemove',function(e){if(!on)return;ui();var el=e.target;if(whole(el)||(layer&&layer.contains(el))){st(hl,{display:'none'});return}box(el,hl);st(hl,{display:'block'})},true);
['click','mousedown','mouseup','pointerdown','submit'].forEach(function(t){document.addEventListener(t,function(e){if(!on||(layer&&layer.contains(e.target)))return;e.preventDefault();e.stopPropagation();
 if(t==='click'&&e.target&&e.target.nodeType===1){var el=whole(e.target)?document.body:e.target,r=rect(el);
  say({jarbas:'pick',selector:path(el),text:whole(el)?'':txt(el),fx:Math.min(1,Math.max(0,(e.clientX-r.left)/(r.width||1))),fy:Math.min(1,Math.max(0,(e.clientY-r.top)/(r.height||1))),x:e.clientX,y:e.clientY})}},true)});
document.addEventListener('click',function(e){if(on||(layer&&layer.contains(e.target)))return;  // em Ver: clique fora do pino fecha o balão aberto
 if(pins.some(function(p){return p.active}))say({jarbas:'tap'})},true);
addEventListener('scroll',function(){if(pins.length)requestAnimationFrame(tick)},true);addEventListener('resize',tick);setInterval(tick,700);
document.addEventListener('click',function(e){if(on||e.defaultPrevented)return;var a=e.target&&e.target.closest&&e.target.closest('a[href]');if(!a)return;  // play: link para outro quadro
 var h=a.getAttribute('href')||'';if(/^[a-z][a-z0-9+.-]*:|^\/\//i.test(h)||!/\.html?(#.*)?$/i.test(h.split('?')[0]))return;e.preventDefault();say({jarbas:'nav',href:h.slice(0,300)})});
addEventListener('keydown',function(e){if(e.key==='Escape')say({jarbas:'key',key:'Escape'})},true);
var errs=0;addEventListener('error',function(e){if(errs++<3)say({jarbas:'error',msg:String((e&&e.message)||'Erro no script').slice(0,200)})});
say({jarbas:'ready'});
})();</script>"""


def _bridge(raw):
    i = raw.lower().rfind(b"</body>")
    bridge = BRIDGE.encode()
    return raw[:i] + bridge + raw[i:] if i >= 0 else raw + bridge


def served(aid, name):
    """O HTML de um artefato de .html só (/<n>.html) com a ponte dos comentários no fim do <body>; None se não existe."""
    f = file_for(aid, name)
    if not f:
        return None
    return _bridge(f.read_bytes())


_cache = OrderedDict()  # (id, versão, quadro) → HTML pronto; as versões não mudam, então não vence


def serve(aid, n, rel, bridge=True):
    """O HTML do quadro `rel` da versão n, com os arquivos da pasta embutidos e a ponte; None se não existe.

    Só quadros (.html): imagens, fontes, CSS e JS entram no próprio HTML, porque o quadro roda sem rede.
    bridge=False: o HTML puro, para baixar ou virar PNG."""
    meta = _meta(aid)
    if not meta or not isinstance(n, int):
        return None
    v = next((x for x in meta.get("versions") or [] if x["n"] == n), None)
    if not v:
        return None
    if not v.get("files"):
        if rel != "index.html":
            return None
        f = file_for(aid, f"{n}.html")
        return (_bridge(f.read_bytes()) if bridge else f.read_bytes()) if f else None
    if rel not in v["files"] or not canvas_mod.is_board(rel):
        return None
    key = (aid, n, rel)
    if key in _cache:
        _cache.move_to_end(key)
        return _bridge(_cache[key]) if bridge else _cache[key]
    def load(path):
        sha = v["files"].get(path)
        try:
            return _blob(aid, sha, os.path.splitext(path.lower())[1]).read_bytes() if sha else None
        except OSError:
            return None
    page = load(rel)
    if page is None:
        return None
    out = embed(page, rel, load)
    _cache[key] = out
    while len(_cache) > 20:
        _cache.popitem(last=False)
    return _bridge(out) if bridge else out


def board_of(aid, n, rel):
    """O quadro (do canvas da versão n) que mostra o arquivo rel; None se não há."""
    meta = _meta(aid)
    cv = version_canvas(meta, n) if meta else None
    return next((b for b in (cv or {}).get("boards") or [] if b["file"] == rel), None)


# ---- Embutir os arquivos da pasta no HTML do quadro (o quadro não tem rede) ----
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_SCRIPT = re.compile(r"<script\b([^>]*)\bsrc\s*=\s*([\"'])([^\"']+)\2([^>]*)>\s*</script\s*>", re.I)
_ATTR = re.compile(r"(\b(?:src|href|poster|xlink:href)\s*=\s*)([\"'])([^\"']+)\2", re.I)
_SRCSET = re.compile(r"(\bsrcset\s*=\s*)([\"'])([^\"']+)\2", re.I)
_URL = re.compile(r"url\(\s*([\"']?)([^\"')]+)\1\s*\)", re.I)
_IMPORT = re.compile(r"@import\s+([\"'])([^\"']+)\1\s*;", re.I)


def _resolve(ref, base):
    """O caminho na pasta para uma referência relativa (sem esquema, sem //); None se não é da pasta."""
    ref = html.unescape(ref.strip()).split("#", 1)[0].split("?", 1)[0]
    if not ref or re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I) or ref.startswith("//"):
        return None
    p = posixpath.normpath(ref.lstrip("/") if ref.startswith("/") else posixpath.join(posixpath.dirname(base), ref))
    return None if p.startswith("..") else p


def _data_uri(path, load):
    ext = os.path.splitext(path.lower())[1]
    if ext not in MEDIA:
        return None
    data = load(path)
    if data is None or len(data) > MAX_ASSET:
        return None
    return f"data:{MEDIA[ext]};base64,{base64.b64encode(data).decode()}"


def _css(text, base, load, depth=0):
    def imp(m):
        p = _resolve(m.group(2), base)
        data = load(p) if p and p.lower().endswith(".css") and depth < 3 else None
        return _css(data.decode("utf-8", "replace"), p, load, depth + 1) if data is not None else m.group(0)

    def url(m):
        p = _resolve(m.group(2), base)
        uri = _data_uri(p, load) if p else None
        return f'url("{uri}")' if uri else m.group(0)
    return _URL.sub(url, _IMPORT.sub(imp, text))


def embed(raw, rel, load):
    """Troca as referências a arquivos da pasta pelo conteúdo: <link> CSS vira <style>, <script src> vira inline,
    imagens e fontes viram data:. O que não é da pasta (ou passa do limite) fica como está."""
    text = raw.decode("utf-8", "replace")

    def link(m):
        tag = m.group(0)
        if not re.search(r"\brel\s*=\s*[\"']?[^\"'>]*stylesheet", tag, re.I):
            return tag
        h = re.search(r"\bhref\s*=\s*([\"'])([^\"']+)\1", tag, re.I)
        p = _resolve(h.group(2), rel) if h else None
        data = load(p) if p and p.lower().endswith(".css") else None
        if data is None or len(data) > MAX_ASSET:
            return tag
        css = _css(data.decode("utf-8", "replace"), p, load)
        return "<style>" + re.sub(r"</(style)", r"<\\/\1", css, flags=re.I) + "</style>"

    def script(m):
        p = _resolve(m.group(3), rel)
        data = load(p) if p and p.lower().endswith((".js", ".json")) else None
        if data is None or len(data) > MAX_ASSET:
            return m.group(0)
        js = re.sub(r"</(script)", r"<\\/\1", data.decode("utf-8", "replace"), flags=re.I)
        return f"<script{m.group(1)}{m.group(4)}>{js}</script>"

    def attr(m):
        p = _resolve(m.group(3), rel)
        uri = _data_uri(p, load) if p else None
        return f"{m.group(1)}{m.group(2)}{uri}{m.group(2)}" if uri else m.group(0)

    def srcset(m):
        parts = []
        for item in m.group(3).split(","):
            bits = item.strip().split(None, 1)
            p = _resolve(bits[0], rel) if bits else None
            uri = _data_uri(p, load) if p else None
            parts.append(" ".join([uri or bits[0]] + bits[1:]) if bits else item)
        return f"{m.group(1)}{m.group(2)}{', '.join(parts)}{m.group(2)}"

    text = _LINK.sub(link, text)
    text = _SCRIPT.sub(script, text)
    text = _SRCSET.sub(srcset, text)
    text = _ATTR.sub(attr, text)
    text = re.sub(r"<style\b[^>]*>.*?</style\s*>", lambda m: _css(m.group(0), rel, load), text, flags=re.I | re.S)
    text = re.sub(r"(\bstyle\s*=\s*)([\"'])(.*?)\2", lambda m: m.group(1) + m.group(2) + _css(m.group(3), rel, load) + m.group(2),
                  text, flags=re.I | re.S)
    out = text.encode("utf-8")
    return out if len(out) <= MAX_PAGE else raw


def board_response(aid, n, rel, query):
    """(status, bytes|None, content-type|erro, cabeçalhos extras) de um quadro, para o app e para o link público."""
    if not re.fullmatch(r"[1-9][0-9]{0,4}", n or "") or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,300}", rel or "") or ".." in rel:
        return 404, None, i18n.t("Board not found."), ()
    n = int(n)
    fmt = (query.get("download") or [""])[0]
    if not fmt:
        data = serve(aid, n, rel)
        return (200, data, "text/html; charset=utf-8", ()) if data is not None else (404, None, i18n.t("Board not found."), ())
    page = serve(aid, n, rel, bridge=False)
    board = board_of(aid, n, rel)
    if page is None or not board:
        return 404, None, i18n.t("Board not found."), ()
    meta = _meta(aid)
    plain = unicodedata.normalize("NFKD", f"{meta.get('title') or 'artefato'}-{board['title']}").encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", plain).strip("-")[:80] or "quadro"  # "número" → "numero", não "n-mero"
    if fmt == "html":
        return 200, page, "text/html; charset=utf-8", (("Content-Disposition", f'attachment; filename="{name}.html"'),)
    if fmt in {"png", "jpeg"}:
        from . import preview
        scale = 2 if (query.get("s") or ["1"])[0] == "2" else 1
        png = preview.render_png(page, board["w"], board["h"], scale)
        if not png:
            return 503, None, i18n.t("I could not generate the image right now (Chrome is busy or did not respond). Try again."), ()
        return 200, png, "image/png", (("Content-Disposition", f'attachment; filename="{name}.png"'),)
    return 404, None, i18n.t("Unknown format."), ()

