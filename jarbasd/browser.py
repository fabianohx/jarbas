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
EXT_LOJA = "conkkkdhbdlnnehhkmjigjjofkplllph"  # a da Chrome Web Store
EXT_ORIGIN = f"chrome-extension://{EXT_ID}"
EXT_ORIGINS = {EXT_ORIGIN, f"chrome-extension://{EXT_LOJA}"}
ALIVE_S = 75   # a extensão pergunta a cada 20 s e o alarme a acorda a cada 30 s
OFF = "A extensão do Jarbas não está conectada no Chrome."
OPS = {"reload", "tabs", "open", "navigate", "close", "snapshot", "click", "type", "key", "scroll", "screenshot", "console",
       "network", "performance", "eval", "login",
       "history", "hover", "drag", "keys", "scroll_to", "wait", "read_page", "page_text", "form_input",
       "find", "resize", "file_upload", "gif", "batch", "wait_for",
       "overlay_state", "inspect"}  # overlay_state: interno, só para testes (sem ferramenta no MCP)
MAX_UPLOAD = 10 * 1024 * 1024
UPLOAD_MAX_AGE = 3600  # cópias em ~/.jarbas/upload; o Chrome só lê quando a página pede
FECHA_S = 5  # close na fila atrás de outro pedido da mesma aba: passou disso, avisa em vez de esperar o outro acabar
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


RELER = {"tabs", "screenshot", "page_text", "read_page", "snapshot", "find", "performance"}  # só leem: repetir não muda nada. Console e
# rede ficam de fora: a extensão que reiniciou perdeu o que tinha guardado, e a repetição diria "nenhum erro"
PERDIDO = "A extensão reiniciou no meio deste pedido: ele pode ter sido feito ou não. Confira a tela antes de repetir."


def _perdidos(bid, boot):
    """A extensão voltou com outro boot: o que ela tinha pegado antes se perdeu. Leitura volta para a fila (uma vez); o resto avisa na hora."""
    for jid, t in list(_ext["taken"].items()):
        if boot is None or t["bid"] != bid or t["boot"] == boot or _ext["done"].get(jid, "") is not None:
            continue
        del _ext["taken"][jid]
        if t["job"]["op"] in RELER and not t["again"]:
            _ext["jobs"].insert(0, {**t["job"], "again": True})
        else:
            _ext["done"][jid] = {"result": "", "error": "falha", "detail": PERDIDO, "data": None}
        _cond.notify_all()


def _livre(bid):
    """O próximo pedido deste navegador: abas diferentes andam juntas, e na mesma aba um por vez, na ordem em que chegaram."""
    presas = {t for v in _ext["taken"].values() if v["bid"] == bid for t in _tabs(v["job"].get("args"))}
    for j in _ext["jobs"]:
        if j.get("browser") not in (None, bid):
            continue
        abas = set(_tabs(j.get("args")))
        if not abas & presas:
            return j
        presas |= abas
    return None


def next_job(timeout=20, bid=None, name="", boot=None):
    """Chamado pela extensão (espera longa): a próxima operação deste navegador, ou None. boot muda quando a extensão reinicia."""
    bid = bid_of(bid)
    with _cond:
        _seen(bid, name)
        _perdidos(bid, boot)
        end = time.monotonic() + timeout
        while True:
            job = _livre(bid)
            if job or time.monotonic() >= end:
                break
            _cond.wait(end - time.monotonic())
        _seen(bid, name)
        if not job:
            return None
        _ext["jobs"].remove(job)
        _ext["taken"][job["id"]] = {"bid": bid, "boot": boot, "job": job, "again": job.get("again", False)}
        return {k: v for k, v in job.items() if k not in ("browser", "again")}


def result(body, bid=None):
    with _cond:
        jid = str(body.get("id") or "")
        if (_ext["taken"].get(jid) or {}).get("bid") != bid_of(bid):
            return  # só quem pegou o job responde por ele
        _seen(bid_of(bid), "")
        del _ext["taken"][jid]  # a aba já pode receber o próximo
        if jid in _ext["done"]:
            out = {k: str(body.get(k) or "")[:300] for k in ("result", "error", "detail")}
            out["data"] = body.get("data")
            _ext["done"][jid] = out
            _own(out["data"], bid_of(bid))
        _cond.notify_all()


def _own(data, bid):
    """Lembra de qual navegador é cada aba (open e tabs dizem), para o próximo job da aba ir para ele."""
    rows = data if isinstance(data, list) else [data]
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("tab"), int):
            _ext["owner"][r["tab"]] = bid
            _sumidas.pop(r["tab"], None)  # existe: o Chrome reaproveitou o número
    if len(_ext["owner"]) > 500:
        for k in list(_ext["owner"])[:100]:
            del _ext["owner"][k]


OWNERS_FILE = HOME / "abas-donas.json"  # aba -> dono: "<pasta>#<pid do claude>" (browser_open) ou "tela:<servidor>" (tela ao vivo);
# com nome (args.aba do browser_open) o valor é [dono, nome]: o nome nunca entra no dono, que a trava da missão lê
SO_LER = {"screenshot", "console", "network", "performance", "page_text"}  # o que uma sessão pode na aba de outra: nada que mude a página
DE_OUTRA = "Essa aba é de outra sessão: nela você só pode ler (print, texto, console, rede). Abra a sua com browser_open."
SEM_DONO_S = 120  # sessão que fechou: espera isto antes de fechar as abas dela (quem retoma pega de volta)
_mortos = {}  # dono -> quando se viu que a sessão dele fechou (bloqueio e faxina contam o mesmo prazo)
OCIOSA_S = 1800  # aba sem uso há tanto tempo fecha, mesmo com a sessão aberta
OLHA_S = 60  # de quanto em quanto tempo a faxina pergunta ao Chrome quais abas existem
MAX_ABAS = 5  # por sessão; passou disso, fecham as paradas há mais tempo
EM_USO_S = 300  # usada há menos que isto não fecha por causa do limite: com mais agentes que o limite, cada um fica com a sua
FOLGA_S = 120  # terminou um ciclo: a aba que o agente ainda está usando espera isto
_uso = {}  # aba -> último pedido nela (ou a última vez vista na frente); quem não tem conta a partir de quando a faxina a vê
_olhou = {"em": None}
_ciclos = {}  # sessão -> (qual ciclo, quando se viu que terminou bem)
_sumidas = {}  # aba que a faxina fechou com a sessão viva -> {"dono", "nome", "url"}, para o agente saber e voltar a ela
_owners_lock = threading.Lock()


def _owners():
    try:
        d = json.loads(OWNERS_FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _set_owner(tab, owner, alive=None, antes=(), se=...):
    """Grava (ou, com owner None, apaga) o dono de uma aba. alive: as abas que existem, para limpar as fechadas; só sai o que já
    estava anotado (antes) quando a lista foi pedida, senão a lista velha de um agente apagaria a aba que outro acabou de abrir.
    se: só grava se o anotado ainda for esse. Devolve se gravou."""
    with _owners_lock:
        d = _owners()
        if se is not ... and d.get(str(tab)) != se:
            return False
        if alive is not None and len(_ext["browsers"]) < 2:  # com dois Chromes (mesmo um fora do ar agora), a lista é só de um: não apaga os donos do outro
            d = {k: v for k, v in d.items() if k in alive or k not in antes}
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
        return True


def _dono(v):
    """(dono, nome da aba) do que está anotado."""
    return (v[0], v[1]) if isinstance(v, list) and len(v) == 2 else (v, None)


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _free(o, owner):
    """A aba de dono o pode ser pega por owner: dele, sem dono, de uma sessão que já fechou (nos primeiros SEM_DONO_S, só por
    outra da mesma pasta: quem retoma pega de volta), ou só com a pasta (anotada antes do dono por sessão) quando é a mesma pasta."""
    if o is None or o == owner:
        return True
    if owner is None or o.startswith("tela:"):
        return False
    pasta, _, pid = o.rpartition("#")
    minha = owner.rpartition("#")[0]
    if not pid.isdigit():
        return o == minha
    if _alive(int(pid)):
        return False
    agora = time.monotonic()
    return pasta == minha or agora - _mortos.setdefault(o, agora) >= SEM_DONO_S


def owned(owner):
    """A aba desse dono (a última anotada), ou None."""
    return next((int(k) for k, v in reversed(list(_owners().items())) if _dono(v)[0] == owner), None)


def forget(tab):
    _set_owner(tab, None)


def nome_aba(raw):
    """O nome que o agente deu à aba dele: curto e só letras, números, ponto, hífen e _; None se não veio."""
    return re.sub(r"[^\w.-]+", "-", str(raw or "")).strip("-")[:40] or None


def _donos_das(tabs, d=None):
    """aba -> (dono, nome) das abas abertas; a que nasceu de um clique (popup) é de quem é a aba de origem."""
    d = _owners() if d is None else d
    out = {}
    for t in tabs:
        v = d.get(str(t.get("tab")))
        mae = _dono(d.get(str(t.get("opener"))))[0]
        out[t.get("tab")] = _dono(v) if v is not None else (mae, "popup" if mae else None)
    return out


_abrindo = {}  # (dono, nome ou site) -> trava: dois pedidos iguais ao mesmo tempo dão a mesma aba, não duas


def open_for(url, owner, timeout=60, browser=None, go=True, aba=None):
    from .servers import where
    if owner is None:
        return _open_for(url, owner, timeout, browser, go, aba)
    chave = (owner, aba or where(url if "://" in url else f"https://{url}"), bool(aba))
    with _owners_lock:
        trava, _ = _abrindo[chave] = (_abrindo.get(chave, (threading.Lock(), 0))[0], _abrindo.get(chave, (None, 0))[1] + 1)
    try:
        with trava:
            return _open_for(url, owner, timeout, browser, go, aba)
    finally:
        with _owners_lock:
            _abrindo[chave] = (trava, _abrindo[chave][1] - 1)
            if not _abrindo[chave][1]:
                del _abrindo[chave]


def _open_for(url, owner, timeout, browser, go, aba):
    """Abre a url reusando a aba do grupo que já está no mesmo site (host:porta) e é desse dono, ou de ninguém (sessão
    fechada conta como ninguém); só abre outra se não houver. Com aba (nome), volta para a aba com esse nome em qualquer site;
    a aba com nome nunca é pega por quem não disse o nome. owner None (MCP de antes desta versão): reusa só aba sem dono e não
    anota. go=False: aba reusada fica onde está (a tela ao vivo volta para a página em que estava). Devolve o mesmo que open, com reused=True."""
    from .servers import where
    antes = _owners()
    tabs = call("tabs", {}, timeout=20, web=True, browser=browser) or []
    agora = _owners()
    donos = _donos_das(tabs, agora)
    site = where(url if "://" in url else f"https://{url}")
    local = re.sub(r":\d+$", "", site or "") in ("localhost", "127.0.0.1") or re.sub(r":\d+$", "", site or "").endswith(".localhost")

    def serve(t):
        dono, nome = donos[t.get("tab")]
        if dono == owner and dono is not None:
            return nome == aba and (aba is not None or where(t.get("url") or "") == site)
        mesmo = where(t.get("url") or "") == site
        if dono is None:  # sem dono num site da internet pode ser sua (ex.: outra página do mesmo site): não toma
            return mesmo and (local or owner is None)
        if not _free(dono, owner) or nome != aba:
            return False
        return mesmo or (aba is not None and dono.rpartition("#")[0] == str(owner).rpartition("#")[0])  # a sessão retomada acha pelo nome
    hits = [t for t in tabs if serve(t)]
    hits.sort(key=lambda t: (donos[t["tab"]][0] != owner, not t.get("active")))  # a dele primeiro
    alive = {str(t.get("tab")) for t in tabs}
    if owner is not None:  # anota antes de navegar, e só se ninguém anotou no meio: a perdida para outro agente sai da lista
        while hits and not _set_owner(hits[0]["tab"], [owner, aba] if aba else owner, alive=alive, antes=antes, se=agora.get(str(hits[0]["tab"]))):
            hits.pop(0)
    if hits and not go:
        out = {"tab": hits[0]["tab"], "url": hits[0].get("url"), "title": hits[0].get("title"), "reused": True}
    elif hits:
        out = {"tab": hits[0]["tab"], **(call("navigate", {"tab": hits[0]["tab"], "url": url}, timeout=timeout, web=True, browser=browser) or {}),
               "reused": True}
    else:
        if aba and not go:  # pediu a aba dela pelo nome e a faxina tinha fechado: volta onde estava
            url = next((x["url"] for x in reversed(list(_sumidas.values())) if (x["dono"], x["nome"]) == (owner, aba)), url)
        out = call("open", {"url": url}, timeout=timeout, web=True, browser=browser)
        if owner is not None:
            _set_owner(out["tab"], [owner, aba] if aba else owner, alive=alive | {str(out["tab"])}, antes=antes)
    return out


def _confere(op, args, owner, browser=None):
    """Recusa (Failed) mexer na aba de outra sessão aberta; a de ninguém, a de sessão fechada e a sua passam."""
    acts = [a for a in args.get("actions") or [] if isinstance(a, dict)] if op == "batch" else [{"op": op, "args": args}]
    alvo = {t for a in acts if a.get("op") not in SO_LER for t in _tabs(a.get("args"))}
    d = _owners()
    if alvo - {int(k) for k in d if k.isdigit()}:  # aba sem dono anotado: pode ser popup da aba de alguém
        donos = _donos_das(call("tabs", {}, timeout=20, web=True, browser=browser) or [])
    else:
        donos = {t: _dono(d[str(t)]) for t in alvo}
    if any(not _free(donos.get(t, (None, None))[0], owner) for t in alvo):
        raise Failed(DE_OUTRA)
    if op != "close":  # mexeu numa aba livre: passa a ser desta sessão (com o nome que tinha), e outra não a pega em uso
        for t in alvo:
            if t in donos and donos[t][0] != owner and not _set_owner(t, [owner, donos[t][1]] if donos[t][1] else owner, se=d.get(str(t))):
                raise Failed(DE_OUTRA)


def _limpa(op, args):
    """Cópia dos args com toda aba em número inteiro: "101.0" ou "0x65" a extensão entenderia, mas a checagem de dono não.
    No batch, a aba de cima desce para as ações sem aba, como a extensão faz."""
    def aba_de(a):
        a = dict(a)
        if a.get("tab") is not None:
            try:
                if isinstance(a["tab"], bool) or (isinstance(a["tab"], float) and a["tab"] % 1):
                    raise ValueError
                a["tab"] = int(a["tab"])
            except (TypeError, ValueError, OverflowError):
                raise Failed("tab inválida: use o número que browser_open ou browser_tabs devolveu.")
        return a
    args = aba_de(args)
    if op != "batch" or not isinstance(args.get("actions"), list):
        return args if op != "batch" else {**args, "actions": None}  # sem lista: o check_batch recusa
    acts = []
    for x in args["actions"]:
        if not isinstance(x, dict) or not isinstance(x.get("op"), str) or not isinstance(x.get("args") or {}, dict):
            raise Failed("Batch recusado: cada ação precisa de op e args.")
        sub = dict(x.get("args") or {})
        if args.get("tab") is not None and sub.get("tab") is None and x["op"] not in ("open", "tabs"):
            sub["tab"] = args["tab"]
        acts.append({**x, "args": aba_de(sub)})
    return {**args, "actions": acts}


def pela_sessao(op, args, owner, timeout=60, browser=None):
    """Um pedido do MCP: abrir reusa a aba da sessão (ou a do nome), e nas outras operações a aba tem de ser dela ou de ninguém."""
    args = _limpa(op, args)
    aba, nova = nome_aba(args.pop("aba", None)), args.pop("new", None)
    if owner is None:  # MCP de antes de haver dono
        if op == "open" and args.get("url") and not nova:
            return open_for(args["url"], None, timeout=timeout, browser=browser)
        return call(op, args, timeout=timeout, web=True, browser=browser)
    if op == "open" and (aba or (args.get("url") and not nova)):
        # só o nome, sem url: a aba volta como estava, sem perder a página
        return open_for(args.get("url") or "about:blank", owner, timeout=timeout, browser=browser, **({"aba": aba} if aba else {}), **({} if args.get("url") else {"go": False}))
    if op == "tabs":
        return _lista(args, owner, timeout, browser)
    if op != "open":
        _confere(op, args, owner, browser)
    out = call(op, args, timeout=timeout, web=True, browser=browser)
    if op == "open":  # nova de propósito: fica com um nome só dela, para o próximo browser_open não a pegar em uso
        _set_owner(out["tab"], [owner, f"nova-{out['tab']}"])
    elif op == "close":
        _herda(args.get("tab"), out)
    elif op == "batch":
        for a, res in zip(args.get("actions") or [], (out or {}).get("results") or []):
            if a.get("op") == "close" and res.get("ok"):
                _herda(a["args"].get("tab"), res.get("data"))
            tab = (res.get("data") or {}).get("tab") if a.get("op") == "open" and res.get("ok") else None
            if tab is not None:
                _set_owner(tab, [owner, nome_aba((a.get("args") or {}).get("aba")) or f"nova-{tab}"])
    return out


def _herda(tab, out):
    """Fechou a aba: os popups dela que ficaram abertos seguem com o mesmo dono, em vez de virar aba de ninguém."""
    d = _owners()
    dono = _dono(d.get(str(tab)))[0]
    for p in (out or {}).get("popups") or []:
        if dono is not None and str(p) not in d:
            _set_owner(p, [dono, "popup"])
    forget(tab)


def _lista(args, owner, timeout, browser):
    """browser_tabs dizendo de quem é cada aba; create_if_empty olha só as que esta sessão pode usar."""
    tabs = call("tabs", {}, timeout=timeout, web=True, browser=browser) or []
    donos = _donos_das(tabs)
    out = []
    for t in tabs:
        dono, nome = donos[t.get("tab")]
        de = "esta sessão" if dono == owner else "livre" if _free(dono, owner) else "tela ao vivo" if dono.startswith("tela:") else "outra sessão"
        out.append({**{k: v for k, v in t.items() if k != "opener"}, "dono": de, **({"aba": nome} if nome and dono == owner else {})})
    if args.get("create_if_empty") is True and not any(t["dono"] in ("esta sessão", "livre") for t in out):
        nova = open_for("about:blank", owner, timeout=timeout, browser=browser)
        out.append({"tab": nova["tab"], "url": nova.get("url"), "title": nova.get("title"), "active": False, "dono": "esta sessão"})
    return out


def ainda_aberta(args):
    """Recusa (Failed) o pedido numa aba que a faxina fechou, dizendo como voltar a ela: os refs antigos já não valem."""
    x = next((_sumidas[t] for t in _tabs(args) if t in _sumidas), None)
    if x:
        com = f' e aba="{x["nome"]}"' if x["nome"] and x["nome"] != "popup" and not x["nome"].startswith("nova-") else ""
        raise Failed(f"O Jarbas fechou esta aba porque ela estava sem uso. Se ainda precisar dela, chame browser_open com url={x['url']}{com} e tire um snapshot novo.")


def terminou(sid, ciclo, now=None):
    """A sessão terminou bem um ciclo: na próxima faxina fecham as abas dela que não foram usadas depois disso. O mesmo ciclo só conta uma vez."""
    if sid and (_ciclos.get(sid) or (None,))[0] != ciclo:
        _ciclos[sid] = (ciclo, now or time.monotonic())


def _ocupada(tab):
    with _cond:
        return any(tab in _tabs(j.get("args") or j) for j in [*_ext["jobs"], *(v["job"] for v in _ext["taken"].values())])


def _paradas(tabs, d, now):
    """As abas de sessão viva (ou sem dono conhecido) que já podem fechar: sem uso há OCIOSA_S, de um ciclo que terminou ou além de
    MAX_ABAS. Nunca a da frente, a tela ao vivo nem página da internet que nenhum agente abriu (pode ser sua)."""
    from . import sessions
    from .servers import where
    donos = _donos_das(tabs, d)
    for t in tabs:
        if t.get("active"):
            _uso[t["tab"]] = now
        _uso.setdefault(t["tab"], now)

    def pode(t):
        host = re.sub(r":\d+$", "", where(t.get("url") or "") or "")
        daqui = host in ("localhost", "127.0.0.1") or host.endswith(".localhost") or (t.get("url") or "") == "about:blank"
        return not t.get("active") and not str(donos[t["tab"]][0] or "").startswith("tela:") and (str(t["tab"]) in d or daqui)

    def passou(t):
        parada = now - _uso[t["tab"]]
        fim = _ciclos and _ciclos.get(sessions.do_pid(str(donos[t["tab"]][0] or "").rpartition("#")[2]))
        return parada >= OCIOSA_S or bool(fim) and _uso[t["tab"]] <= fim[1] and parada >= FOLGA_S
    sai = [t for t in tabs if pode(t) and passou(t)]
    for dono in {x[0] for x in donos.values() if x[0] and not x[0].startswith("tela:")}:
        dela = [t for t in tabs if donos[t["tab"]][0] == dono and t not in sai]
        velhas = sorted((t for t in dela if pode(t) and now - _uso[t["tab"]] >= EM_USO_S), key=lambda t: _uso[t["tab"]])
        sai += velhas[:max(0, len(dela) - MAX_ABAS)]
    return [(t, donos[t["tab"]]) for t in sai]


def faxina(now=None):
    """Fecha as abas que já não servem: as das sessões que acabaram há SEM_DONO_S e as paradas (_paradas). A que está na frente
    nunca fecha (você pode estar olhando). Popup sem dono de aba de sessão fechada vai junto."""
    now = now or time.monotonic()

    def morto(v):
        dono = _dono(v)[0]
        pid = str(dono or "").rpartition("#")[2] if "#" in str(dono or "") else ""
        return pid.isdigit() and not _alive(int(pid))
    mortos = {k: _dono(v)[0] for k, v in _owners().items() if morto(v)}
    for o in set(_mortos) - set(mortos.values()):
        _mortos.pop(o, None)
    vencidos = {k for k, o in mortos.items() if now - _mortos.setdefault(o, now) >= SEM_DONO_S}
    if not connected() or not (vencidos or _olhou["em"] is None or now - _olhou["em"] >= OLHA_S):
        return []
    _olhou["em"] = now
    fechadas, vistas = [], set()
    for b in browsers():
        tabs = call("tabs", {}, timeout=20, web=True, browser=b["browser"]) or []
        for t in tabs:
            k = str(t["tab"])
            vistas.add(k)
            mae = str(t.get("opener")) if k not in _owners() else None
            if t.get("active") or not (k in vencidos or mae in vencidos) or (k in vencidos and not morto(_owners().get(k))):
                continue
            if _fecha(t["tab"], b["browser"]):
                fechadas.append(t["tab"])
        paradas = _paradas([t for t in tabs if t["tab"] not in fechadas], _owners(), now)
        antes = {t["tab"]: _uso[t["tab"]] for t, _ in paradas}
        for t, (dono, nome) in paradas:
            tab = t["tab"]
            if _ocupada(tab) or _uso.get(tab) != antes[tab]:
                continue  # alguém voltou a usar enquanto a faxina olhava
            if _fecha(tab, b["browser"]):
                fechadas.append(tab)
                _sumidas[tab] = {"dono": dono, "nome": nome, "url": t.get("url") or "about:blank"}
    for tab in list(_sumidas)[:-200]:
        _sumidas.pop(tab, None)
    if len(browsers()) >= len(_ext["browsers"]):  # com um Chrome fora do ar não dá para saber se a aba dele fechou
        for k in vencidos - vistas:  # já não existe em nenhum Chrome
            forget(k)
        for tab in [x for x in list(_uso) if str(x) not in vistas and now - _uso.get(x, now) >= OLHA_S]:
            _uso.pop(tab, None)
    return fechadas


def _fecha(tab, browser):
    try:
        out = call("close", {"tab": tab}, timeout=20, web=True, browser=browser)
    except Failed:
        return False  # não deu: tenta na próxima volta
    _uso.pop(tab, None)
    _herda(tab, out)
    return True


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
    em_uso = _tabs(args) if op != "close" else []
    _uso.update(dict.fromkeys(em_uso, time.monotonic()))
    jid = uuid.uuid4().hex
    job = {"id": jid, "op": op, **({"args": args or {}} if op != "login" else (args or {}))}
    job.pop("web", None)
    if web is True and op != "login":
        job["web"] = True
    if target:
        job["browser"] = target
    presa = None
    with _cond:
        _ext["done"][jid] = None
        _ext["jobs"].append(job)
        _cond.notify_all()
        end = time.monotonic() + timeout
        cede = time.monotonic() + FECHA_S
        while _ext["done"][jid] is None and time.monotonic() < end:
            espera = end - time.monotonic()
            if op == "close" and job in _ext["jobs"]:
                if time.monotonic() < cede:
                    espera = min(espera, cede - time.monotonic())
                else:
                    presa = next((v["job"]["op"] for v in _ext["taken"].values() if set(_tabs(v["job"].get("args"))) & set(_tabs(args))), None)
                    if presa:
                        break
            _cond.wait(max(espera, 0))
        out = _ext["done"].pop(jid)
        _ext["taken"].pop(jid, None)
        _ext["jobs"] = [j for j in _ext["jobs"] if j["id"] != jid]
        _cond.notify_all()  # a aba deste pedido ficou livre
    _uso.update(dict.fromkeys(em_uso, time.monotonic()))  # pedido demorado: conta de quando acabou
    if out is None and presa:
        raise Failed(f"A aba não fechou: ela está ocupada com outro pedido ({presa}). Tente fechar de novo quando ele acabar.")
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
