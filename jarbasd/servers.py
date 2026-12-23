"""Os servidores do `srv` e a sessão do Claude dona de cada um, para mandar pedidos de correção à sessão certa.

A ordem para achar a sessão (o Jarbas nunca chuta):
1. a que você escolheu para esse servidor (guardada em servidores.json), se seguir aberta;
2. a dona: a sessão que rodou `srv up` (o srv guarda o id);
3. depois de um /clear o id muda e o processo fica: o mesmo pid na mesma pasta que a dona tinha;
4. o par: o Vue e o CRM da mesma branch (mesmo nome antes do primeiro ponto) vão para a mesma sessão.
Sem nenhum desses, o servidor fica "sem sessão" e o app sugere as sessões abertas na mesma pasta (ou que citam o
servidor no transcript) para você confirmar uma vez.

Sem o srv instalado, a lista vem das portas abertas (`lsof`): fica só o processo cuja pasta está num repositório git e
cuja porta responde HTTP. O nome é o do srv (`<branch>.<repo>` em worktree, `<repo>` no checkout principal), então a
escolha guardada sobrevive à troca de porta. A dona é a sessão do Claude de onde o processo descende.
"""
import json
import os
import shutil
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import scope, sessions
from .classify import HOME

FILE = HOME / "servidores.json"
SRV = shutil.which("srv") or str(Path.home() / "bin" / "srv")
# srv: lista do srv; portas: descobre pelas portas abertas. Sem o srv na máquina, portas.
MODE = os.environ.get("JARBAS_SERVERS") or ("srv" if Path(SRV).exists() else "portas")
SEEN_DAYS = 30
_lock = threading.Lock()
_cache = {"at": 0.0, "list": []}
_srv_lock = threading.Lock()


def _read_srv():
    try:
        out = subprocess.run([SRV, "ls", "--json"], capture_output=True, text=True, timeout=20, env={**os.environ, "PORTLESS": "0"})
        servers = json.loads(out.stdout or "{}").get("servers")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(servers, list):
        return None
    return [s for s in servers if isinstance(s, dict) and s.get("name") and s.get("url")]


def _run(args, timeout=10):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _listening():
    """{pid: (comando, {portas})} de quem escuta TCP."""
    out, pid, cmd = {}, None, ""
    for line in _run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpcn"]).splitlines():
        tag, val = line[:1], line[1:]
        if tag == "p":
            pid, cmd = int(val), ""
        elif tag == "c":
            cmd = val
        elif tag == "n" and pid and ":" in val:
            port = val.rsplit(":", 1)[1]
            if port.isdigit():
                out.setdefault(pid, (cmd, set()))[1].add(int(port))
    return out


def _cwds(pids):
    out, pid = {}, None
    if not pids:
        return out
    for line in _run(["lsof", "-a", "-p", ",".join(map(str, pids)), "-d", "cwd", "-Fpn"]).splitlines():
        if line[:1] == "p":
            pid = int(line[1:])
        elif line[:1] == "n" and pid:
            out[pid] = line[1:]
    return out


def _parents():
    out = {}
    for line in _run(["ps", "-A", "-o", "pid=,ppid="]).splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            out[int(parts[0])] = int(parts[1])
    return out


def _chain(pid, parents):
    seen = []
    while pid and pid > 1 and pid not in seen and len(seen) < 40:
        seen.append(pid)
        pid = parents.get(pid)
    return seen


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


_git_names = {}  # pasta -> (quando, resultado): a lista é relida a cada 5 s e o repositório quase nunca muda


def _git_name(cwd):
    at, got = _git_names.get(cwd, (0, None))
    if time.monotonic() - at > 60:
        got = _read_git_name(cwd)
        _git_names[cwd] = (time.monotonic(), got)
    return got


def _read_git_name(cwd):
    """(raiz do repositório, nome no padrão do srv) ou None se a pasta não está num repositório."""
    out = _run(["git", "-C", cwd, "rev-parse", "--show-toplevel", "--git-dir", "--git-common-dir"], 5).split("\n")
    if len(out) < 3 or not out[0]:
        return None
    top, git_dir, common = out[0], out[1], out[2]
    branch = _run(["git", "-C", cwd, "branch", "--show-current"], 5).strip()  # vazio em HEAD solto
    common = os.path.realpath(os.path.join(top, common) if not os.path.isabs(common) else common)
    git_dir = os.path.realpath(os.path.join(top, git_dir) if not os.path.isabs(git_dir) else git_dir)
    repo_ = _slug(os.path.basename(os.path.dirname(common)))
    worktree = git_dir != common
    return top, (f"{_slug(branch)}.{repo_}" if worktree and branch else repo_)


def _answers_http(port):
    try:
        urllib.request.urlopen(f"http://localhost:{port}/", timeout=1.5)
        return True
    except urllib.error.HTTPError as e:
        return e.code != 426  # 404, 401...: é HTTP; 426 é o websocket do hot reload (Vite), não é tela
    except (OSError, ValueError):
        return False


def _read_ports():
    """Os servidores de dev pelas portas abertas, no formato do `srv ls --json` (+ pids: a linhagem do processo)."""
    me = os.getpid()
    # fora: o próprio Jarbas, o Claude (escuta porta para a IDE) e portas abaixo de 1024 (o proxy do portless, p.ex.)
    listen = {pid: (cmd, {p for p in ports if p >= 1024}) for pid, (cmd, ports) in _listening().items()
              if pid != me and cmd.lower() != "claude"}
    listen = {pid: v for pid, v in listen.items() if v[1]}
    cwds = _cwds(list(listen))
    parents = _parents()
    home = scope.real(str(Path.home()))
    procs = [(pid, cmd, sorted(ports), cwds[pid]) for pid, (cmd, ports) in listen.items()
             if cwds.get(pid) and cwds[pid] != "/" and scope.real(cwds[pid]) != home]
    with ThreadPoolExecutor(max_workers=8) as pool:
        names = list(pool.map(lambda p: _git_name(p[3]), procs))
        found = [(pid, cmd, ports, g) for (pid, cmd, ports, _cwd), g in zip(procs, names) if g]
        candidates = [(item, port) for item in found for port in item[2]]
        ok = list(pool.map(lambda c: _answers_http(c[1]), candidates))
    by_name = {}
    for (item, port), http in zip(candidates, ok):
        if http:
            by_name.setdefault(item[3][1], []).append((item, port))
    servers = []
    for name, hits in sorted(by_name.items()):
        for i, ((pid, cmd, _ports, (top, _n)), port) in enumerate(sorted(hits, key=lambda h: h[1])):
            servers.append({"name": name if i == 0 else f"{name}:{port}", "url": f"http://localhost:{port}", "state": "no ar",
                            "port": port, "started": "", "session": "", "session_open": False, "session_id": "",
                            "dir": top, "cmd": cmd, "pids": _chain(pid, parents)})
    return servers


def _read():
    return _read_srv() if MODE == "srv" else _read_ports()


def _fetch(block, need=lambda: True):
    """Lê a lista (uma leitura por vez). Falhou: fica a anterior, não some tudo da tela."""
    if not _srv_lock.acquire(blocking=block):
        return
    try:
        if need():
            got = _read()
            if got is not None:
                _cache.update(at=time.monotonic(), list=got)
            elif not _cache["at"]:
                _cache["at"] = time.monotonic() - 4  # fora do ar: tenta de novo daqui a pouco
    finally:
        _srv_lock.release()


def srv_list(fresh=False):
    """Os servidores (srv ou portas). A leitura leva segundos: depois da primeira, devolve a última lista na hora e
    atualiza em segundo plano quando ela passa de 5 s. fresh=True espera a leitura."""
    cur = _cache["list"]
    if fresh:
        _fetch(True)
    elif not _cache["at"]:
        _fetch(True, lambda: not _cache["at"])  # quem chegou junto na primeira vez espera a mesma leitura
    elif time.monotonic() - _cache["at"] > 5:
        threading.Thread(target=_fetch, args=(False,), daemon=True).start()
        return cur
    return _cache["list"]


def _load():
    try:
        d = json.loads(FILE.read_text())
    except (OSError, ValueError):
        d = {}
    binds = d.get("binds") if isinstance(d.get("binds"), dict) else {}
    seen = d.get("seen") if isinstance(d.get("seen"), dict) else {}
    return {"binds": binds, "seen": seen}


def _save(d):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(tmp, FILE)


def _open(agents):
    """As sessões interativas abertas (as de background não recebem pedido digitado)."""
    return [a for a in agents if a.get("sessionId") and a.get("pid") and a.get("kind", "interactive") == "interactive"]


def remember(agents, now=None):
    """Guarda pid e pasta de cada sessão aberta: é o que permite seguir a dona depois de um /clear."""
    now = now or time.time()
    with _lock:
        d = _load()
        changed = False
        for a in _open(agents):
            row = {"pid": a["pid"], "cwd": scope.real(a.get("cwd")), "at": int(now)}
            old = d["seen"].get(a["sessionId"])
            if not old or old.get("pid") != row["pid"] or old.get("cwd") != row["cwd"] or now - old.get("at", 0) > 86400:
                d["seen"][a["sessionId"]] = row
                changed = True
        for sid in [s for s, r in d["seen"].items() if now - (r.get("at") or 0) > SEEN_DAYS * 86400]:
            del d["seen"][sid]
            changed = True
        if changed:
            _save(d)
        return d


def group(name):
    """O par do mesmo trabalho: feat-x.nectar-reloaded e feat-x.nectarcrm → feat-x."""
    return name.split(".", 1)[0]


def repo(name):
    return name.split(".", 1)[1] if "." in name else name


def _by_process(open_, pid, cwd):
    return next((a for a in open_ if pid and a.get("pid") == pid and scope.real(a.get("cwd")) == cwd), None)


def _resolve_one(srv, open_, d):
    by_id = {a["sessionId"]: a for a in open_}
    b = d["binds"].get(srv["name"])
    if b:
        hit = by_id.get(b.get("sessionId")) or _by_process(open_, b.get("pid"), b.get("cwd"))
        if hit:
            return hit, "escolhida"
    pids = srv.get("pids") or []
    if pids:  # sem srv: a sessão de onde o processo do servidor descende
        hit = next((a for a in open_ if a.get("pid") in pids), None)
        if hit:
            return hit, "dono"
    owner = srv.get("session_id") or ""
    if owner in by_id:
        return by_id[owner], "dono"
    seen = d["seen"].get(owner)
    if seen:
        hit = _by_process(open_, seen.get("pid"), seen.get("cwd"))
        if hit:
            return hit, "dono"
    return None, None


_mentioned = {}  # (sessão, termos) -> (quando, citou): a lista é pedida a cada 10 s e o transcript muda devagar


def _mentions(agent, needles):
    key = (agent["sessionId"], needles)
    at, hit = _mentioned.get(key, (0, False))
    if time.monotonic() - at < 60:
        return hit
    hit = _read_mentions(agent, needles)
    _mentioned[key] = (time.monotonic(), hit)
    return hit


def _read_mentions(agent, needles):
    path = sessions.transcript_path(agent["sessionId"])
    if not path:
        return False
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 400_000))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return False
    return any(n in tail for n in needles if n)


def _suggest(srv, open_):
    """Quem pode ser o dono de um servidor sem sessão: mesma pasta primeiro, depois quem cita o servidor."""
    d = scope.real(srv.get("dir"))
    same = [a for a in open_ if scope.real(a.get("cwd")) == d]
    if same:
        return _uniq(same)
    hits = _uniq([a for a in open_ if _mentions(a, (where(srv["url"]), d))])
    return hits if len(hits) <= 2 else []  # citado por quase todas (o jarbas.localhost do MCP, p.ex.): não diz nada


def _uniq(agents):
    """A mesma sessão retomada em dois terminais aparece duas vezes no `claude agents`: fica a primeira."""
    seen = set()
    return [a for a in agents if not (a["sessionId"] in seen or seen.add(a["sessionId"]))]


def _who(a):
    return {"sessionId": a["sessionId"], "name": a.get("name") or a["sessionId"][:8], "status": a.get("status") or ""}


def _resolve_all(servers, open_, d):
    """[(servidor, sessão ou None, como)]: o vínculo de cada um e, sem vínculo, o do par da mesma branch."""
    rows = [(s, *_resolve_one(s, open_, d)) for s in servers]
    by_group = {}
    for s, hit, _how in rows:
        if hit:
            by_group.setdefault(group(s["name"]), hit)
    out = []
    for s, hit, how in rows:
        if not hit and "." in s["name"] and group(s["name"]) in by_group:
            hit, how = by_group[group(s["name"])], "par"
        out.append((s, hit, how))
    return out


def view(agents, servers=None, now=None):
    """O que o app e o painel mostram: os servidores com a sessão de cada um, e as sessões abertas para escolher."""
    servers = srv_list() if servers is None else servers
    d = remember(agents, now)
    open_ = _open(agents)
    out = []
    for s, hit, how in _resolve_all(servers, open_, d):
        sugg = [] if hit else [_who(a) for a in _suggest(s, open_)]
        out.append({
            "name": s["name"], "url": s["url"], "state": s.get("state") or "", "started": s.get("started") or "",
            "dir": s.get("dir") or "", "group": group(s["name"]), "repo": repo(s["name"]),
            "owner": s.get("session") or "", "ownerOpen": bool(s.get("session_open")),
            "session": _who(hit) if hit else None, "how": how, "suggest": sugg,
        })
    return {"servers": out, "sessions": [_who(a) for a in sorted(_uniq(open_), key=lambda a: (a.get("name") or "").lower())]}


def bind(name, agent):
    """Você escolheu a sessão desse servidor (agent=None desfaz). Guarda id, pid e pasta: sobrevive a /clear."""
    with _lock:
        d = _load()
        if agent is None:
            d["binds"].pop(name, None)
        else:
            d["binds"][name] = {"sessionId": agent["sessionId"], "pid": agent.get("pid"), "cwd": scope.real(agent.get("cwd")),
                                "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        _save(d)


def find(name):
    """O servidor com esse nome; se não estiver na lista guardada, pode ter acabado de subir: lê de novo."""
    return next((s for s in srv_list() if s.get("name") == name), None) or next((s for s in srv_list(fresh=True) if s.get("name") == name), None)


def session_for(name, agents):
    """A sessão (linha do `claude agents`) que recebe pedidos desse servidor, ou None. Sem as sugestões do view."""
    return next((hit for s, hit, _how in _resolve_all(srv_list(), _open(agents), remember(agents)) if s["name"] == name), None)


def where(url):
    """host:porta de uma URL; 127.0.0.1 e [::1] contam como localhost (o srv não usa porta: fica só o host)."""
    loc = (url or "").split("://", 1)[-1].split("/", 1)[0].split("#", 1)[0].split("?", 1)[0].lower()
    host, _, port = loc.rpartition(":") if loc.rsplit(":", 1)[-1].isdigit() else (loc, "", "")
    host = "localhost" if host in ("127.0.0.1", "[::1]") else host
    return f"{host}:{port}" if port and port != "80" else host


def by_url(url, servers=None):
    """O servidor que serve essa URL (pelo host e, sem o srv, pela porta), ou None."""
    site = where(url)
    servers = srv_list() if servers is None else servers
    return next((s for s in servers if where(s["url"]) == site), None)


# ---- Servidor caído atrás de uma tela de login: o Jarbas sobe de novo ----
RAISE_MAX, RAISE_EVERY_S = 2, 3600  # um servidor que cai toda hora precisa de alguém olhando, não de mais uma subida
_raised = {}  # nome → horas das subidas


class RaiseFailed(Exception):
    pass


def fallen(url, session_id, servers=None):
    """Os servidores do srv fora do ar ("caiu": o processo morreu; "subindo": ainda não responde; `srv down` tira da lista)
    e de que esta tela depende: o dela e os do mesmo trabalho (feat-x.nectar-reloaded → feat-x.nectarcrm); sem branch no nome, os da mesma sessão."""
    host = where(url).removesuffix(".localhost")
    out = []
    for s in (srv_list() if servers is None else servers) if MODE == "srv" else []:
        if s.get("state") not in {"caiu", "subindo"}:
            continue
        branch = "." in host and "." in s["name"]
        if s["name"] == host or (group(s["name"]) == group(host) if branch else "." not in host + s["name"] and s.get("session_id") == session_id):
            if len([t for t in _raised.get(s["name"], []) if time.monotonic() - t < RAISE_EVERY_S]) < RAISE_MAX:
                out.append(s["name"])
    return out


def raise_again(name, session_id):
    """`srv restart` com o mesmo comando e variáveis; a dona continua sendo a sessão. RaiseFailed com o fim do erro."""
    state = lambda: next((s for s in srv_list(fresh=True) if s["name"] == name), {}).get("state")
    now = state()
    if now not in {"caiu", "subindo"}:
        return  # alguém já subiu
    _raised.setdefault(name, []).append(time.monotonic())
    if now == "subindo":  # já tem quem suba: só espera responder
        end = time.monotonic() + 900
        while now == "subindo" and time.monotonic() < end:
            time.sleep(5)
            now = state()
        if now == "no ar":
            return
        if now != "caiu":
            raise RaiseFailed(f"srv: {now or 'down'}")
    env = {**os.environ, "PORTLESS": "0", "CLAUDE_CODE_SESSION_ID": session_id}
    env.pop("CLAUDE_CODE_BRIDGE_SESSION_ID", None)
    try:
        out = subprocess.run([SRV, "restart", name], capture_output=True, text=True, timeout=900, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RaiseFailed(str(exc)[:200])
    finally:
        _fetch(True)
    if out.returncode:
        raise RaiseFailed(" ".join((out.stderr or out.stdout or "").split())[-200:])
