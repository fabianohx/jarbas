"""MCP jarbas-artifacts (stdio): a sessão publica um mockup HTML no Jarbas e recebe o link /a/<id>.

Roda: python3 -m jarbasd.artifacts_mcp (na pasta do Jarbas). Grava direto em ~/.jarbas/artifacts, sem passar pelo servidor.
Com "Artefatos no Jarbas" desligado em Ajustes, responde "desligado" e a sessão publica no Claude Artifacts como antes.
"""
import json
import os
import sys

from . import artifacts, endereco
INSTRUCTIONS = ("Artefatos no Jarbas: publique um mockup com artifact_publish e mande o link ao usuário. Vários quadros (telas, "
                "propostas A/B/C, mobile): uma pasta com canvas.json e um .html por quadro, como o Claude Design. "
                "Publicar a mesma origem de novo cria a próxima versão (v2, v3…) no mesmo link. "
                "Se a resposta disser DESLIGADO, publique no Claude Artifacts como de costume.")
TOOLS = [{
    "name": "artifact_publish",
    "description": ("Publica um mockup no Jarbas e devolve o link para ver e comentar, no Mac e no iPhone. path: um .html, ou uma "
                    "pasta com um .html comum por quadro (nunca .dc.html) e um canvas.json igual ao do Claude Design: "
                    '{"title":"…","boards":{"A.html":{"x":0,"y":0,"w":1280,"h":800,"title":"A · Lista"},'
                    '"B.html":{"x":1360,"y":0,"w":390,"h":844,"title":"B · Mobile"}},"order":["A.html","B.html"],'
                    '"notes":{"t1":{"x":0,"y":-260,"text":"Propostas","kind":"title1","maxW":1750}}}. '
                    "80 px entre quadros na linha, 120 entre linhas; is_interactive:true no quadro com cliques ou animação (ganha play "
                    "e recomeçar); <a href=\"B.html\"> leva ao outro quadro no play. Cada quadro é uma tela só, sem texto explicativo "
                    "em volta (a explicação vai na sua resposta); mobile é um quadro 390x844 próprio. Imagens, fontes, CSS e JS da pasta "
                    "entram no quadro (sem rede). A mesma origem publicada de novo vira a próxima versão no mesmo link. Responde "
                    "DESLIGADO quando o usuário desligou Artefatos no Jarbas: nesse caso use o Claude Artifacts."),
    "inputSchema": {"type": "object", "properties": {
        "path": {"type": "string", "description": "caminho absoluto do .html ou da pasta (pasta pessoal ou rascunho da sessão)"},
        "title": {"type": "string", "maxLength": 120, "description": "nome curto; sem ele vale o title do canvas.json ou o <title> do HTML"},
    }, "required": ["path"]},
}]


def _text(text, error=False):
    return {"content": [{"type": "text", "text": text}], **({"isError": True} if error else {})}


def call_tool(name, args):
    if name != "artifact_publish":
        return _text(f"Ferramenta desconhecida: {name}", True)
    try:
        out = artifacts.publish(args.get("path") or args.get("file_path") or "", args.get("title"),  # file_path: o nome do Artifact do Claude
                                session=os.environ.get("CLAUDE_CODE_SESSION_ID"), cwd=os.getcwd())
    except artifacts.Off:
        return _text("DESLIGADO: Artefatos no Jarbas está desligado em Ajustes. Publique no Claude Artifacts.")
    except (ValueError, OSError) as exc:
        return _text(str(exc), True)
    v = out["versions"][-1]["n"]
    what = f"Publicado como v{v}." if out["new"] else f"Sem mudança desde a v{v}."
    phone = artifacts.tailnet_base()
    extra = f"\nNo iPhone (Tailscale): {phone}/a/{out['id']}" if phone else ""
    lines = [f"{what} Link: {endereco.base()}/a/{out['id']}{extra}", f"Título: {out['title']}"]
    if out.get("kind") == "dir":
        lines.append("Quadros: " + "; ".join(f"{b['title']} ({b['file']}, {int(b['w'])}x{int(b['h'])})" for b in out["canvas"]["boards"]))
        lines += [f"Ignorado: {i['path']} ({i['why']})" for i in out.get("ignored") or []]
        lines += [f"Aviso: {w}" for w in out.get("warnings") or []]
    return _text("\n".join(lines))


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        res = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion") or "2025-06-18",
               "capabilities": {"tools": {}}, "serverInfo": {"name": "jarbas-artifacts", "version": "1.0"}, "instructions": INSTRUCTIONS}
    elif method == "tools/list":
        res = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params") or {}
        res = call_tool(p.get("name"), p.get("arguments") or {})
    elif method == "ping":
        res = {}
    elif mid is None:
        return None  # notificação
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"método desconhecido: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        out = handle(msg)
        if out is not None and msg.get("id") is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
