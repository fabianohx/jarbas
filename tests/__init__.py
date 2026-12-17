import os
import sys
import tempfile
from pathlib import Path

# as asserções foram escritas em português; os testes de inglês fixam o idioma no próprio teste
os.environ.setdefault("JARBAS_LANG", "pt-BR")

# Nenhum teste lê nem grava o ~/.jarbas nem o ~/.claude/projects de verdade. Em 16/12 o jarbasd foi importado antes
# do pacote de testes, a suíte rodou na pasta real e apagou instruções, níveis e ajustes. Por isso: pasta temporária
# sempre, e se o jarbasd já fixou uma pasta real, nada roda.
_TMP = Path(tempfile.mkdtemp(prefix="jarbas-tests-"))
os.environ["JARBAS_HOME"] = str(_TMP / "home")
os.environ["JARBAS_PROJECTS"] = str(_TMP / "projects")

_REAL = {os.path.realpath(p) for p in (Path.home() / ".jarbas", Path.home() / ".jarbas" / ".env",
                                        Path.home() / ".claude" / "projects")}
for _mod, _attr in (("jarbasd.classify", "HOME"), ("jarbasd.sessions", "PROJECTS_DIR"), ("jarbasd.login", "ENV")):
    _m = sys.modules.get(_mod)
    if _m is not None and os.path.realpath(getattr(_m, _attr)) in _REAL:
        raise RuntimeError(f"{_mod}.{_attr} aponta para a pasta real ({getattr(_m, _attr)}): "
                           "importe o pacote tests antes do jarbasd")
