"""Login de teste sozinho: a sessão parou pedindo para você entrar numa tela local; o Jarbas entra por você.

Pela extensão do Jarbas (pasta extension/): ela abre uma aba própria em segundo plano e digita pelo protocolo de
depuração do Chrome, sem mexer no mouse nem no foco. O login vem de ~/.jarbas/.env (JARBAS_LOGIN_EMAIL e
JARBAS_LOGIN_SENHA), que vale para toda tela local e todo worktree; sem o arquivo, a extensão escolhe a senha salva no
Chrome para aquele host. A senha nunca passa pelo Haiku, pelo app nem pelo log. Só hosts locais: localhost, 127.0.0.1 e
*.localhost.
"""
import os
import re
from pathlib import Path
from urllib.parse import urlparse

LOCAL = re.compile(r"^(localhost|127\.0\.0\.1|([a-z0-9-]+\.)+localhost)$")
ENV = Path(os.environ.get("JARBAS_HOME", Path.home() / ".jarbas")) / ".env"
ENV_HINT = "~/.jarbas/.env (JARBAS_LOGIN_EMAIL e JARBAS_LOGIN_SENHA)"


SCREEN_SAID = ". A tela diz: "  # a tela de login mostrou um erro do app: o defeito é do backend, não do login


class Failed(Exception):
    pass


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


def credentials():
    """(email, senha) de ~/.jarbas/.env, ou None se o arquivo ou uma das duas faltar."""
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
    email, senha = vals.get("JARBAS_LOGIN_EMAIL"), vals.get("JARBAS_LOGIN_SENHA")
    return (email, senha) if email and senha else None


def sign_in(t):
    """Entra na tela: "logou" ou "ja" (não havia campo de senha); senão levanta Failed com o motivo (sem a senha)."""
    return ext_sign_in(t)


# ---- Senha salva no Chrome, pela extensão ----
EXT_ERRORS = {
    "semsenha": "O Chrome não tem senha salva para {host}. Ponha o login em " + ENV_HINT + " e vale para toda tela local.",
    "sememail": "Abri {host}, mas não achei o campo de email.",
    "continua": "Usei a senha salva no Chrome em {host}, mas a tela de login continua (senha salva errada?).",
    "naolocal": "A extensão só entra em telas locais.",
    "branco": "Abri {host}, mas a tela ficou em branco, sem o formulário de login, mesmo depois de limpar o login vencido. Veja se o app está de pé.",
}


def ext_sign_in(t, timeout=90):
    from . import browser
    job = {"url": t["url"], "origin": t["origin"], "host": t["host"]}
    cred = credentials()
    if cred:
        job.update(email=cred[0], senha=cred[1])  # só na fila em memória até a extensão; nunca no log nem no erro
    try:
        out = browser.call("login", job, timeout=timeout, flat=True)
    except browser.Failed as exc:
        raise Failed(str(exc))
    if out["result"] in {"logou", "ja"}:
        return out["result"]
    if cred and out["error"] == "semsenha":
        raise Failed(f"Digitei o login de ~/.jarbas/.env em {t['host']}, mas a senha não ficou no campo.")
    if cred and out["error"] == "continua":
        said = f"{SCREEN_SAID}{out['detail'][:140]}" if out.get("detail") else " (senha errada?)"
        raise Failed(f"Usei o login de ~/.jarbas/.env em {t['host']}, mas a tela de login continua{said}.")
    msg = EXT_ERRORS.get(out["error"])
    raise Failed(msg.format(host=t["host"]) if msg else f"A extensão não conseguiu entrar em {t['host']}" + (f" ({out['detail']})" if out["detail"] else "") + ".")
