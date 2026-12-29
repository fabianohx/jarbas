"""Login de teste sozinho: a sessão parou pedindo para você entrar numa tela local; o Jarbas entra por você.

Pela extensão do Jarbas (pasta extension/): ela abre uma aba própria em segundo plano e digita pelo protocolo de
depuração do Chrome, sem mexer no mouse nem no foco. O login vem de ~/.jarbas/.env (JARBAS_LOGIN_EMAIL e
JARBAS_LOGIN_SENHA), que vale para toda tela local e todo worktree. Projeto com conta própria usa as mesmas chaves com o
nome dele no fim (JARBAS_LOGIN_EMAIL_BSOFT vale para bsoft.localhost e feat-x.bsoft.localhost). Sem o arquivo, a
extensão escolhe a senha salva no Chrome para aquele host. A senha nunca passa pelo Haiku, pelo app nem pelo log. Só hosts locais: localhost, 127.0.0.1 e
*.localhost.
"""
import re
from urllib.parse import urlparse

from . import i18n
from .classify import HOME

LOCAL = re.compile(r"^(localhost|127\.0\.0\.1|([a-z0-9-]+\.)+localhost)$")
ENV = HOME / ".env"


SCREEN_SAID = ". A tela diz: "  # a tela de login mostrou um erro do app: o defeito é do backend, não do login
SCREEN_SAID_EN = ". The screen says: "


def screen_said():
    return i18n.t(SCREEN_SAID_EN)


def said_in(err):
    """A mensagem de Failed traz o erro do app na tela de login (em qualquer idioma)?"""
    return SCREEN_SAID in err or SCREEN_SAID_EN in err


class Failed(Exception):
    """app: a tela recusou ou não abriu, e a sessão pode achar a causa; sem isso (extensão desligada, senha faltando), só você resolve."""
    def __init__(self, msg, app=False):
        super().__init__(msg)
        self.app = app


def target(url):
    """{"url", "origin", "host"} se a URL é de um host local; senão None. host inclui a porta."""
    try:
        u = urlparse((url or "").strip())
    except ValueError:
        return None
    if u.scheme not in {"http", "https"} or not u.hostname or not LOCAL.match(u.hostname.lower()):
        return None
    host = u.hostname.lower() + (f":{u.port}" if u.port else "")
    return {"url": u.geturl(), "origin": f"{u.scheme}://{host}", "host": host}


def project_key(host):
    """O final das chaves do projeto: "feat-x.nectar-reloaded.localhost" -> "NECTAR_RELOADED"; None em localhost e 127.0.0.1."""
    labels = (host or "").lower().partition(":")[0].split(".")
    return re.sub(r"[^A-Z0-9]", "_", labels[-2].upper()) if len(labels) > 1 and labels[-1] == "localhost" else None


def credentials_for(host):
    """As do projeto do host, senão as gerais."""
    key = project_key(host)
    return (_pair(f"_{key}") if key else None) or credentials()


def credentials():
    """(email, senha) gerais de ~/.jarbas/.env, ou None se o arquivo ou uma das duas faltar."""
    return _pair("")


def _pair(suffix):
    try:
        text = ENV.read_text(encoding="utf-8")
    except OSError:
        return None
    vals = {}
    for line in text.splitlines():
        key, sep, val = line.strip().partition("=")
        key = key.strip().removeprefix("export ").strip()
        if not sep or key.startswith("#"):
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]
        vals[key] = val
    email, senha = vals.get(f"JARBAS_LOGIN_EMAIL{suffix}"), vals.get(f"JARBAS_LOGIN_SENHA{suffix}")
    return (email, senha) if email and senha else None


def sign_in(t):
    """Entra na tela: "logou" ou "ja" (não havia campo de senha); senão levanta Failed com o motivo (sem a senha)."""
    return ext_sign_in(t)


# ---- Senha salva no Chrome, pela extensão ----
EXT_ERRORS = {
    "semsenha": "Chrome has no saved password for {host}. Put the login in {hint} and it works for every local screen.",
    "sememail": "I opened {host}, but I could not find the email field.",
    "continua": "I used the password saved in Chrome on {host}, but the login screen is still there (wrong saved password?).",
    "naolocal": "The extension only signs in on local screens.",
    "branco": "I opened {host}, but the screen went blank, with no login form, even after clearing the expired login. Check that the app is up.",
}


def ext_sign_in(t, timeout=90):
    from . import browser
    job = {"url": t["url"], "origin": t["origin"], "host": t["host"]}
    cred = credentials_for(t["host"])
    if cred:
        job.update(email=cred[0], senha=cred[1])  # só na fila em memória até a extensão; nunca no log nem no erro
    try:
        out = browser.call("login", job, timeout=timeout, flat=True)
    except browser.Failed as exc:
        raise Failed(str(exc))
    if out["result"] in {"logou", "ja"}:
        return out["result"]
    if cred and out["error"] == "semsenha":
        raise Failed(i18n.t("I typed the login from ~/.jarbas/.env on {host}, but the password did not stay in the field.", host=t["host"]))
    if cred and out["error"] == "continua":
        said = f"{screen_said()}{out['detail'][:140]}" if out.get("detail") else i18n.t(" (wrong password?)")
        raise Failed(i18n.t("I used the login from ~/.jarbas/.env on {host}, but the login screen is still there{said}.", host=t["host"], said=said), app=bool(out.get("detail")))
    msg = EXT_ERRORS.get(out["error"])
    raise Failed(i18n.t(msg, host=t["host"], hint=i18n.t("~/.jarbas/.env (JARBAS_LOGIN_EMAIL and JARBAS_LOGIN_SENHA)")) if msg else i18n.t("The extension could not sign in on {host}", host=t["host"]) + (f" ({out['detail']})" if out["detail"] else "") + ".", app=out["error"] == "branco")
