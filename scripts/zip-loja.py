"""Monta o zip da extensão para a Chrome Web Store: python3 scripts/zip-loja.py [pasta de saída].

Vai sem "key" (o ID quem dá é a loja) e sem o que o git ignora.
"""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXT = RAIZ / "extension"
out = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "tasks" / "loja"

manifest = json.loads((EXT / "manifest.json").read_text())
manifest.pop("key", None)
manifest["host_permissions"] = ["<all_urls>"]  # já cobre os endereços listados um a um
for f in EXT.glob("_locales/*/messages.json"):
    n = len(json.loads(f.read_text())["extDescription"]["message"])
    if n > 132:
        sys.exit(f"{f}: descrição com {n} caracteres; a loja aceita 132.")

out.mkdir(parents=True, exist_ok=True)
alvo = out / f"jarbas-{manifest['version']}.zip"
arquivos = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "."], cwd=EXT, capture_output=True, text=True, check=True).stdout.split("\n")
with zipfile.ZipFile(alvo, "w", zipfile.ZIP_DEFLATED) as z:
    for nome in filter(None, arquivos):
        z.writestr(nome, json.dumps(manifest, indent=2, ensure_ascii=False) if nome == "manifest.json" else (EXT / nome).read_bytes())
print(alvo)
