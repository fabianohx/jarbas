"""Onde o Jarbas está no ar: JARBAS_URL, se definido; senão jarbas.localhost (srv/portless) ou 127.0.0.1:<JARBAS_PORT|4790>."""
import os
import time
import urllib.request

PORT = int(os.environ.get("JARBAS_PORT") or 4790)
_cache = {"url": None, "at": 0.0}


def candidates():
    env = (os.environ.get("JARBAS_URL") or "").rstrip("/")
    return [env] if env else ["http://jarbas.localhost", f"http://127.0.0.1:{PORT}"]


def responde(url, timeout=2.0):
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def achar():
    """O primeiro endereço que responde, ou None."""
    return next((u for u in candidates() if responde(u)), None)


def base():
    """Endereço para falar com o Jarbas (guarda por 30 s); fora do ar, o primeiro candidato, para o erro sair com ele."""
    if _cache["url"] and time.monotonic() - _cache["at"] < 30:
        return _cache["url"]
    url = achar()
    if url:
        _cache.update(url=url, at=time.monotonic())
    return url or candidates()[0]
