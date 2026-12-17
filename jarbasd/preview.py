"""Prévia do protótipo que a sessão publicou para você aprovar: um print do HTML local e o link do artifact.

O print sai do arquivo no disco, pelo Chrome headless num perfil à parte: nada de abrir o claude.ai nem usar o seu login.
Só vale um .html na sua pasta pessoal ou no rascunho das sessões (/tmp/claude-<uid>). O print fica em ~/.jarbas/previews, um por versão do arquivo.
"""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading

from .classify import HOME

DIR = HOME / "previews"
CHROME = next((c for c in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                          *(shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")))
               if c and os.path.exists(c)), "")
KEY = re.compile(r"[0-9a-f]{16}")
_busy = set()
_lock = threading.Lock()


def _key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16]


def roots():
    """Pasta pessoal e o rascunho das sessões. O /tmp é de todos: o rascunho só vale se for pasta de verdade (não link)
    e minha, senão outro usuário poderia apontar /tmp/claude-<uid> para onde quisesse."""
    home = os.path.realpath(os.path.expanduser("~"))
    scratch = os.path.join(os.path.realpath("/tmp"), f"claude-{os.getuid()}")
    try:
        st = os.lstat(scratch)
        mine = stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
    except OSError:
        mine = False
    return (home, scratch) if mine else (home,)


def _allowed(path):
    p = os.path.realpath(path or "")
    roots_ = roots()
    return any(p.startswith(r + "/") for r in roots_) and p.lower().endswith((".html", ".htm")) and os.path.isfile(p)


def _render(path, key):
    DIR.mkdir(parents=True, exist_ok=True)
    out = DIR / f"{key}.png"
    try:
        with tempfile.TemporaryDirectory() as prof:
            subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                            "--disable-extensions", f"--user-data-dir={prof}", "--window-size=1280,860",
                            "--virtual-time-budget=5000", f"--screenshot={out}", "file://" + os.path.realpath(path)],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        with _lock:
            _busy.discard(key)


# O quadro vem de sessão: no print ele segue a mesma regra de quando é mostrado (o CSP do quadro, sem sandbox, que <meta> não aceita):
# nada de arquivo local nem de rede, fora os CDNs e as fontes que o quadro também pode usar.
_DOCTYPE = re.compile(rb"\A\s*<!doctype[^>]*>", re.I)
MAX_PIXELS = 4096 * 4096
_png_lock = threading.Lock()  # um Chrome por vez; quem chega com ele ocupado recebe None


def _csp():
    from .artifacts import CSP
    rules = [r for r in CSP.split("; ") if not r.startswith(("sandbox", "frame-ancestors"))]
    return ('<meta http-equiv="Content-Security-Policy" content="' + "; ".join(rules) + '">').encode()


def _hosts():
    from .artifacts import CSP
    return sorted({h for h in re.findall(r"https://([a-z0-9.-]+)", CSP)})


def _locked(page):
    m = _DOCTYPE.match(page)
    at = m.end() if m else 0
    return page[:at] + _csp() + page[at:]


def render_png(page, w, h, scale=1):
    """O PNG de um HTML (quadro do artefato) em w×h, com escala 1 ou 2; None se o Chrome não está, falhou ou é grande demais."""
    if not os.path.exists(CHROME) or w * h * scale * scale > MAX_PIXELS:
        return None
    page = _locked(page)
    if not _png_lock.acquire(blocking=False):
        return None
    try:
        return _render(page, w, h, scale)
    finally:
        _png_lock.release()


def _render(page, w, h, scale):
    with tempfile.TemporaryDirectory() as tmp:
        src, out = os.path.join(tmp, "q.html"), os.path.join(tmp, "q.png")
        with open(src, "wb") as f:
            f.write(page)
        try:
            subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--disable-extensions",
                            f"--user-data-dir={tmp}/prof", f"--window-size={int(w)},{int(h)}", f"--force-device-scale-factor={scale}",
                            "--host-resolver-rules=MAP * ~NOTFOUND, " + ", ".join(f"EXCLUDE {h}" for h in _hosts()),
                            "--virtual-time-budget=3000", f"--screenshot={out}", "file://" + src], capture_output=True, timeout=60)
            with open(out, "rb") as f:
                return f.read()
        except (OSError, subprocess.SubprocessError):
            return None


def get(artifact):
    """{"url", "img"} para o card. Sem print ainda, começa a gerar e "img" fica None até a próxima volta."""
    out = {"url": artifact["url"], "img": None}
    if artifact["url"].startswith("/a/"):  # artefato do Jarbas: o card mostra quantos comentários estão abertos
        from . import artifacts
        out["comments"] = artifacts.open_count(artifact["url"][3:])
    path = artifact.get("path")
    if path and os.path.isdir(path):  # artefato em pasta: o print é do quadro principal
        from . import artifacts
        path = artifacts.main_path(path)
    if not _allowed(path) or not os.path.exists(CHROME):
        return out
    key = _key(path)
    if not key:
        return out
    if (DIR / f"{key}.png").exists():
        out["img"] = f"/api/preview/{key}.png"
        return out
    with _lock:
        if key in _busy:
            return out
        _busy.add(key)
    threading.Thread(target=_render, args=(path, key), daemon=True).start()
    return out


def file_for(name):
    """O PNG servido em /api/preview/<chave>.png, ou None."""
    key = name[:-4] if name.endswith(".png") else ""
    if not KEY.fullmatch(key):
        return None
    f = DIR / f"{key}.png"
    return f if f.exists() else None
