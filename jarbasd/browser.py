"""Navegador do Jarbas: fila de operações para a extensão do Chrome (extension/) e quem pode pedir.

A extensão pergunta por trabalho em /api/ext/next (espera longa) e devolve em /api/ext/result; só ela lê a fila
(origem chrome-extension:// fixa). Quem pede operações: o próprio Jarbas e o MCP jarbas-browser (rota /api/browser,
com o token local de ~/.jarbas/browser-token). A extensão só age em abas do grupo "Jarbas".
"""
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
import uuid
from pathlib import Path

from .classify import HOME

EXT_ID = "phjhcfjhgdmnkgoanacngpigbfnopebn"  # fixo pela "key" do extension/manifest.json
EXT_ORIGIN = f"chrome-extension://{EXT_ID}"
ALIVE_S = 75   # a extensão pergunta a cada 20 s e o alarme a acorda a cada 30 s
OFF = "A extensão do Jarbas não está conectada no Chrome."
OPS = {"reload", "tabs", "open", "navigate", "close", "snapshot", "click", "type", "key", "scroll", "screenshot", "console",
       "network", "performance", "eval", "login",
       "history", "hover", "drag", "keys", "scroll_to", "wait", "read_page", "page_text", "form_input",
       "find", "resize", "file_upload", "gif", "batch", "wait_for",
       "overlay_state", "inspect"}  # overlay_state: interno, só para testes (sem ferramenta no MCP)
MAX_UPLOAD = 10 * 1024 * 1024
UPLOAD_MAX_AGE = 3600  # cópias em ~/.jarbas/upload; o Chrome só lê quando a página pede
BATCH_MAX = 20
BATCH_WAIT_MAX = 45  # soma dos wait e dos timeout de wait_for de um batch, em segundos (o batch todo tem 90 s)
WAIT_FOR_DEFAULT = 8  # timeout padrão do wait_for (o mesmo da extensão)
BATCH_DENY = {"reload", "login", "batch", "file_upload"}  # gif só sem export (quem monta o GIF é o MCP)
SECRET_DIRS = {".ssh", ".aws", ".gnupg", ".git", ".kube", ".docker"}
SECRET_FILES = {"credentials", "browser-token", ".netrc", ".npmrc", ".pgpass"}
TOKEN_FILE = HOME / "browser-token"
_ext = {"seen": 0.0, "jobs": [], "done": {}, "browsers": {}, "taken": {}, "owner": {}}  # browsers: id -> nome, visto, desde; owner: aba -> id
_cond = threading.Condition()


class Failed(Exception):
    pass


def token():
    """O segredo que o MCP manda em X-Jarbas-Token; criado na primeira vez, só o seu usuário lê."""
    try:
        return TOKEN_FILE.read_text().strip()
    except OSError:
        HOME.mkdir(parents=True, exist_ok=True)
        t = secrets.token_urlsafe(32)
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(t)
        return t


def bid_of(raw):
    """Id do navegador que a extensão manda em X-Jarbas-Browser; extensão antiga (sem id) vira "padrao"."""
    return re.sub(r"[^a-z0-9]", "", str(raw or "").lower())[:16] or "padrao"


def connected(now=None, bid=None):
    now = now or time.monotonic()
    if bid is not None:
        b = _ext["browsers"].get(bid)
        return bool(b) and now - b["seen"] < ALIVE_S
    return now - _ext["seen"] < ALIVE_S


def browsers(now=None):
    """Os navegadores com a extensão no ar, do mais antigo para o mais novo (o 1º é o padrão de quem não escolheu)."""
    now = now or time.monotonic()
    on = [(k, v) for k, v in _ext["browsers"].items() if now - v["seen"] < ALIVE_S]
    return [{"browser": k, "name": v["name"]} for k, v in sorted(on, key=lambda kv: kv[1]["since"])]


def _seen(bid, name):
    now = time.monotonic()
    if bid != "padrao":
        _ext["browsers"].pop("padrao", None)  # a mesma extensão antes de saber o próprio id (versão velha ou recém-recarregada)
    b = _ext["browsers"].setdefault(bid, {"name": "Chrome", "since": now})
    if name:
        b["name"] = str(name)[:80]
    if now - b.get("seen", now) >= ALIVE_S:
        b["since"] = now  # voltou depois de cair: entra no fim da fila de padrão
    b["seen"] = _ext["seen"] = now


def _tabs(args):
    """Abas que o pedido toca: a do próprio pedido e, no batch, as de cada ação."""
    args = args or {}
    out = [args.get("tab")] + [(x.get("args") or {}).get("tab") for x in args.get("actions") or [] if isinstance(x, dict)]
    tabs = []
    for t in out:
        try:
            tabs.append(int(t))
        except (TypeError, ValueError):
            pass
    return tabs


def _target(browser, args):
    """Para qual navegador vai o job: o dono da aba (sempre); senão o escolhido; senão o mais antigo no ar (com um só, ele)."""
    on = [b["browser"] for b in browsers()]
    owners = {_ext["owner"].get(t) for t in _tabs(args)} & set(on)
    if len(owners) > 1:
        raise Failed("As ações são de abas em navegadores diferentes: faça um browser_batch por navegador.")
    if owners:
        return owners.pop()
    if browser:
        bid = bid_of(browser)
        if bid not in on:
            raise Failed("Esse navegador não está conectado (veja browser_list_browsers).")
        return bid
    return on[0] if on else None


def next_job(timeout=20, bid=None, name=""):
    """Chamado pela extensão (espera longa): a próxima operação deste navegador, ou None."""
    bid = bid_of(bid)
    with _cond:
        _seen(bid, name)
        end = time.monotonic() + timeout
        while True:
            job = next((j for j in _ext["jobs"] if j.get("browser") in (None, bid)), None)
            if job or time.monotonic() >= end:
                break
            _cond.wait(end - time.monotonic())
        _seen(bid, name)
        if not job:
            return None
        _ext["jobs"].remove(job)
        _ext["taken"][job["id"]] = bid
        return {k: v for k, v in job.items() if k != "browser"}


def result(body, bid=None):
    with _cond:
        jid = str(body.get("id") or "")
        if _ext["taken"].get(jid) != bid_of(bid):
            return  # só quem pegou o job responde por ele
        if jid in _ext["done"]:
            out = {k: str(body.get(k) or "")[:300] for k in ("result", "error", "detail")}
            out["data"] = body.get("data")
            _ext["done"][jid] = out
            _own(out["data"], _ext["taken"][jid])
            _cond.notify_all()


def _own(data, bid):
    """Lembra de qual navegador é cada aba (open e tabs dizem), para o próximo job da aba ir para ele."""
    rows = data if isinstance(data, list) else [data]
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("tab"), int):
            _ext["owner"][r["tab"]] = bid
    if len(_ext["owner"]) > 500:
        for k in list(_ext["owner"])[:100]:
            del _ext["owner"][k]


OWNERS_FILE = HOME / "abas-donas.json"  # aba -> dono: "<pasta>#<pid do claude>" (browser_open) ou "tela:<servidor>" (tela ao vivo)
_owners_lock = threading.Lock()


def _owners():
    try:
        d = json.loads(OWNERS_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _set_owner(tab, owner, alive=None):
    """Grava (ou, com owner None, apaga) o dono de uma aba; alive: as abas que existem, para limpar as fechadas."""
    with _owners_lock:
        d = _owners()
        if alive is not None:
            d = {k: v for k, v in d.items() if k in alive}
        if owner is None:
            d.pop(str(tab), None)
        else:
            d[str(tab)] = owner
        tmp = OWNERS_FILE.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(d))
            os.replace(tmp, OWNERS_FILE)
        except OSError:
            pass


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _free(o, owner):
    """A aba de dono o pode ser pega por owner: dele, sem dono, de uma sessão que já fechou, ou só com a pasta (anotada antes
    do dono por sessão) quando é a mesma pasta."""
    if o is None or o == owner:
        return True
    if owner is None or o.startswith("tela:"):
        return False
    _, _, pid = o.rpartition("#")
    return not _alive(int(pid)) if pid.isdigit() else o == owner.rpartition("#")[0]


def owned(owner):
    """A aba desse dono (a última anotada), ou None."""
    return next((int(k) for k, v in reversed(list(_owners().items())) if v == owner), None)


def forget(tab):
    _set_owner(tab, None)


def open_for(url, owner, timeout=60, browser=None, go=True):
    """Abre a url reusando a aba do grupo que já está no mesmo site (host:porta) e é desse dono, ou de ninguém (sessão
    fechada conta como ninguém); só abre outra se não houver. owner None (MCP de antes desta versão): reusa só aba sem dono e não anota. go=False: aba reusada
    fica onde está (a tela ao vivo volta para a página em que estava). Devolve o mesmo que open, com reused=True."""
    from .servers import where
    tabs = call("tabs", {}, timeout=20, web=True, browser=browser) or []
    owners = _owners()
    site = where(url if "://" in url else f"https://{url}")
    hits = [t for t in tabs if where(t.get("url") or "") == site and _free(owners.get(str(t.get("tab"))), owner)]
    hits.sort(key=lambda t: (owners.get(str(t["tab"])) != owner, not t.get("active")))  # a dele primeiro
    if hits and not go:
        out = {"tab": hits[0]["tab"], "url": hits[0].get("url"), "title": hits[0].get("title"), "reused": True}
    elif hits:
        out = {"tab": hits[0]["tab"], **(call("navigate", {"tab": hits[0]["tab"], "url": url}, timeout=timeout, web=True, browser=browser) or {}),
               "reused": True}
    else:
        out = call("open", {"url": url}, timeout=timeout, web=True, browser=browser)
    if owner is not None:
        _set_owner(out["tab"], owner, alive={str(t.get("tab")) for t in tabs} | {str(out["tab"])})
    return out


def call(op, args=None, timeout=60, flat=False, web=False, browser=None):
    """Pede uma operação à extensão e espera. Devolve "data" (ou, com flat, a resposta inteira); erro vira Failed.

    web=True (só a rota /api/browser, do MCP) libera qualquer site; vai no topo do job, nunca nos args.
    """
    if op == "browsers":
        return browsers()
    if op not in OPS:
        raise Failed(f"Operação desconhecida: {op}.")
    if op == "file_upload":
        args = {**(args or {}), "paths": check_upload((args or {}).get("paths"), copy=True)}
    elif op == "batch":
        check_batch(args or {})
        timeout = max(timeout, 90)
    if not connected():
        raise Failed(OFF)
    target = _target(browser, args)
    jid = uuid.uuid4().hex
    job = {"id": jid, "op": op, **({"args": args or {}} if op != "login" else (args or {}))}
    job.pop("web", None)
    if web is True and op != "login":
        job["web"] = True
    if target:
        job["browser"] = target
    with _cond:
        _ext["done"][jid] = None
        _ext["jobs"].append(job)
        _cond.notify_all()
        end = time.monotonic() + timeout
        while _ext["done"][jid] is None and time.monotonic() < end:
            _cond.wait(end - time.monotonic())
        out = _ext["done"].pop(jid)
        _ext["taken"].pop(jid, None)
        _ext["jobs"] = [j for j in _ext["jobs"] if j["id"] != jid]
    if out is None:
        raise Failed("A extensão do Jarbas não respondeu a tempo.")
    if flat:
        return out
    if out["error"]:
        raise Failed(out["detail"] or out["error"])
    return out["data"]


def upload_dirs():
    """Pastas de onde se pode subir arquivo: prints do Jarbas, projetos e scratchpad (JARBAS_UPLOAD_DIRS soma outras)."""
    dirs = [HOME / "shots", Path.home() / "Developer", Path.home() / "IdeaProjects", Path("/tmp") / f"claude-{os.getuid()}"]
    dirs += [Path(p) for p in os.environ.get("JARBAS_UPLOAD_DIRS", "").split(os.pathsep) if p]
    return dirs


def _secret_name(path):
    name = path.name.lower()
    return (name.startswith(".env") or name in SECRET_FILES or name.endswith((".pem", ".key", ".p12", ".pfx", ".keystore"))
            or name.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")) or bool(SECRET_DIRS & set(path.parts)))


def _fd_path(fd):
    """Caminho real do arquivo aberto (macOS: F_GETPATH); None onde não existe."""
    import fcntl
    if not hasattr(fcntl, "F_GETPATH"):
        return None
    return Path(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).split(b"\0", 1)[0].decode())


def _stage(name, data):
    """Grava a cópia validada em ~/.jarbas/upload/<uuid>/<nome> (0600) e apaga cópias de mais de 1 h."""
    base = HOME / "upload"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old in base.iterdir():
        try:
            if time.time() - old.stat().st_mtime > UPLOAD_MAX_AGE:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    d = base / uuid.uuid4().hex
    d.mkdir(mode=0o700)
    fd = os.open(d / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return str(d / name)


def check_upload(paths, copy=False):
    """Valida os caminhos de um upload e devolve os caminhos reais; recusa dizendo a regra (Failed).

    Abre sem seguir symlink e recusa hardlink; com copy=True devolve a cópia do conteúdo validado
    (~/.jarbas/upload/<uuid>/<nome>), que é o que a extensão sobe: trocar o original depois não muda nada.
    """
    if not isinstance(paths, list) or not 1 <= len(paths) <= 10:
        raise Failed("Upload recusado: paths precisa ter de 1 a 10 caminhos.")
    allowed = [Path(os.path.realpath(d)) for d in upload_dirs()]
    inside = lambda p: any(p == d or d in p.parents for d in allowed)  # noqa: E731
    out = []
    for raw in paths:
        if not isinstance(raw, str) or not os.path.isabs(raw):
            raise Failed(f"Upload recusado: o caminho precisa ser absoluto ({str(raw)[:80]}).")
        real = Path(os.path.realpath(raw))
        if not inside(real):
            raise Failed(f"Upload recusado: {real.name} está fora das pastas permitidas (projetos, scratchpad, ~/.jarbas/shots).")
        if _secret_name(Path(raw)) or _secret_name(real):
            raise Failed(f"Upload recusado: {real.name} parece segredo (.env, chave, credencial).")
        try:
            fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
        except OSError:
            raise Failed(f"Upload recusado: {real.name} não é um arquivo.")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise Failed(f"Upload recusado: {real.name} não é um arquivo.")
            if st.st_nlink > 1:
                raise Failed(f"Upload recusado: {real.name} tem mais de um nome (hardlink).")
            opened = _fd_path(fd)
            if opened is not None and not inside(Path(os.path.realpath(opened))):
                raise Failed(f"Upload recusado: {real.name} está fora das pastas permitidas (projetos, scratchpad, ~/.jarbas/shots).")
            if st.st_size > MAX_UPLOAD:
                raise Failed(f"Upload recusado: {real.name} passa de 10 MB.")
            if copy:
                with os.fdopen(os.dup(fd), "rb") as f:
                    data = f.read(MAX_UPLOAD + 1)
                if len(data) > MAX_UPLOAD:
                    raise Failed(f"Upload recusado: {real.name} passa de 10 MB.")
        finally:
            os.close(fd)
        out.append(_stage(real.name, data) if copy else str(real))
    return out


def check_batch(args):
    """Confere um batch (até 20 ações, soma dos wait <= 30 s, sem as ops fora da lista); erro vira Failed."""
    acts = args.get("actions")
    if not isinstance(acts, list) or not 1 <= len(acts) <= BATCH_MAX:
        raise Failed(f"Batch recusado: de 1 a {BATCH_MAX} ações.")
    wait = 0.0
    for i, a in enumerate(acts, 1):
        op = a.get("op") if isinstance(a, dict) else None
        if op not in OPS or op in BATCH_DENY or (op == "gif" and (a.get("args") or {}).get("action") == "export"):
            raise Failed(f"Batch recusado: a ação {i} ({op}) não pode rodar em batch.")
        if (a.get("args") or {}).get("download"):
            raise Failed(f"Batch recusado: a ação {i} pede download; baixe com browser_click fora do batch.")
        if op in ("wait", "wait_for"):
            sub = a.get("args") or {}
            try:
                wait += float((sub.get("seconds") or 0) if op == "wait" else WAIT_FOR_DEFAULT if sub.get("timeout") is None else sub["timeout"])
            except (TypeError, ValueError):
                raise Failed(f"Batch recusado: {op} da ação {i} sem número de segundos.")
    if wait > BATCH_WAIT_MAX:
        raise Failed(f"Batch recusado: a soma dos wait e wait_for passa de {BATCH_WAIT_MAX} s.")
