"""Idioma do servidor: texto-fonte em inglês, português em jarbasd/locales/pt_BR.py (chave = texto em inglês).

Ajustes → Idioma manda; "auto" segue o Accept-Language do navegador que abriu o app por último; sem nada, inglês.
JARBAS_LANG (env) fixa o idioma, para testes.
"""
import os

from . import ajustes
from .classify import HOME
from .locales import pt_BR

SUPPORTED = ("en", "pt-BR")
_DICTS = {"pt-BR": pt_BR.TEXTS}
SEEN_FILE = HOME / "idioma-visto"  # o último idioma do navegador: depois de reiniciar, a 1ª leitura já sai nele


def _last_seen():
    try:
        got = SEEN_FILE.read_text().strip()
    except OSError:
        return None
    return got if got in SUPPORTED else None


_client = {"lang": _last_seen()}


def from_header(value):
    """Accept-Language → 'pt-BR' ou 'en' (o primeiro idioma da lista decide)."""
    first = (value or "").split(",")[0].strip().lower()
    return "pt-BR" if first.startswith("pt") else "en" if first else None


def seen(header):
    """Guarda o idioma do navegador do app (vem em cada pedido dele)."""
    got = from_header(header)
    if got and got != _client["lang"]:
        _client["lang"] = got
        try:
            HOME.mkdir(parents=True, exist_ok=True)
            SEEN_FILE.write_text(got)
        except OSError:
            pass


def num(n):
    """6.2 → "6,2" em português."""
    return str(n).replace(".", ",") if lang() == "pt-BR" else str(n)


def known():
    """O idioma já está decidido (fixado, escolhido em Ajustes ou visto no navegador)? Trabalho em segundo plano que
    escreve texto para você espera por isso, para não sair em inglês logo depois de reiniciar."""
    return os.environ.get("JARBAS_LANG") in SUPPORTED or ajustes.get("idioma") in SUPPORTED or bool(_client["lang"])


def lang():
    forced = os.environ.get("JARBAS_LANG")
    if forced in SUPPORTED:
        return forced
    chosen = ajustes.get("idioma")
    if chosen in SUPPORTED:
        return chosen
    return _client["lang"] or "en"


def t(en, **params):
    s = _DICTS.get(lang(), {}).get(en, en)
    return s.format(**params) if params else s


def name():
    """Nome do idioma para os prompts do Haiku."""
    return {"pt-BR": "Brazilian Portuguese", "en": "English"}[lang()]
