"""Idioma do servidor: texto-fonte em inglês, português em jarbasd/locales/pt_BR.py (chave = texto em inglês).

Ajustes → Idioma manda; "auto" segue o Accept-Language do navegador que abriu o app por último; sem nada, inglês.
JARBAS_LANG (env) fixa o idioma, para testes.
"""
import os

from . import ajustes
from .locales import pt_BR

SUPPORTED = ("en", "pt-BR")
_DICTS = {"pt-BR": pt_BR.TEXTS}
_client = {"lang": None}


def from_header(value):
    """Accept-Language → 'pt-BR' ou 'en' (o primeiro idioma da lista decide)."""
    first = (value or "").split(",")[0].strip().lower()
    return "pt-BR" if first.startswith("pt") else "en" if first else None


def seen(header):
    """Guarda o idioma do navegador do app (vem em cada pedido dele)."""
    got = from_header(header)
    if got:
        _client["lang"] = got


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
