"""MCP jarbas-browser (stdio): o navegador do Jarbas para as sessões do Claude Code e para o próprio Jarbas.

Roda: python3 -m jarbasd.browser_mcp (na pasta do Jarbas). Fala com o Jarbas em <endereco.base()>/api/browser,
com o token de ~/.jarbas/browser-token; o Jarbas repassa à extensão do Chrome. Qualquer site http(s), em abas do grupo "Jarbas".
"""
import base64
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import browser, endereco

GIF_FLAGS = ("showClickIndicators", "showDragPaths", "showActionLabels", "showProgressBar", "showWatermark")
COORD = {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "mesmo que x,y: [x, y]"}
SUMMARY = {"type": "string", "maxLength": 80, "description": "texto curto (até 80 caracteres) mostrado no rótulo do cursor e do quadro do GIF; não executa nada"}
TAB = {"tab": {"type": "integer", "description": "id da aba (de browser_open ou browser_tabs)"}}
INSTRUCTIONS = ("Navegador do Jarbas: controla abas do Chrome do usuário em qualquer site http(s) (nunca chrome://, file:// nem a Web Store), "
                "num grupo de abas \"Jarbas\", em segundo plano e sem mexer no mouse. Fluxo: browser_open → browser_snapshot "
                "(elementos com ref) → browser_click/browser_type pelo ref → browser_snapshot de novo. Também: browser_read_page/browser_page_text (ler), "
                "browser_form_input (campos), browser_hover/drag/keys/scroll_to/history/wait. Para clicar use browser_click: o usuário vê o cursor "
                "do Jarbas indo até o alvo; browser_eval é para ler e conferir. Popup da página na frente do alvo é fechado pelo browser_click "
                "(vem em closedPopup); alert/confirm do navegador fecham sozinhos (confirm é cancelado) e vêm em dialogs. Não digita em campo de senha; "
                "login com senha salva só em telas locais. Iframes visíveis entram na leitura com refs fNeM (use como qualquer ref). "
                "Download é bloqueado e vem em downloads; baixar só com browser_click download:true, depois de pedir ao usuário. "
                "Subagentes em paralelo: dê a cada um um nome e peça browser_open com aba=<nome>, nunca new=true; a aba de outra sessão é só para ler, "
                "e as abas da sessão fecham sozinhas quando ela termina ou depois de 30 min sem uso. Terminou o teste? Feche a sua com browser_close. Com mais de um Chrome conectado: browser_list_browsers / browser_select_browser.")
FIND = {"find": {"type": "string", "maxLength": 100, "description": "no lugar do ref: descrição curta ('botão Salvar', 'campo de busca') resolvida na hora pela busca local; empate recusa com os candidatos"}}
TOOLS = [
    ("browser_tabs", "tabs", "Lista as abas do Jarbas (id, url, título e dono: esta sessão, livre, outra sessão ou tela ao vivo). create_if_empty=true abre uma aba em branco do grupo quando não há nenhuma.",
     {"create_if_empty": {"type": "boolean", "description": "sem nenhuma aba do grupo, que esta sessão possa usar, abre uma aba about:blank no grupo Jarbas; com abas não muda nada"}}, []),
    ("browser_open", "open", "Abre a url numa aba do grupo Jarbas, em segundo plano, e devolve o id da aba. Se esta sessão já tem aba no "
     "mesmo site (host:porta), reusa ela (reused=true). Vários agentes ao mesmo tempo: cada um passa sempre o mesmo nome em aba (ex.: \"qa-login\") e volta "
     "para a aba dele, sem mexer na dos outros. Evite new=true: abre mais uma aba a cada vez. Sem url abre uma aba em branco.",
     {"url": {"type": "string", "description": "http(s) de qualquer site; sem url abre aba em branco (about:blank). Sem esquema vira https"},
      "aba": {"type": "string", "maxLength": 40, "description": "nome da aba deste agente (letras, números, hífen); o mesmo nome volta para a mesma aba, em qualquer site"},
      "new": {"type": "boolean", "description": "abre uma aba nova mesmo que a sessão já tenha uma no mesmo site; prefira aba. Com aba, é ignorado"}}, []),
    ("browser_navigate", "navigate", "Leva a aba para outra url (qualquer site http(s)) e espera carregar. url \"back\" ou \"forward\" volta/avança no histórico (devolve moved).",
     {**TAB, "url": {"type": "string", "description": "http(s); ou \"back\" / \"forward\" para o histórico"}}, ["tab", "url"]),
    ("browser_history", "history", "Volta, avança ou recarrega a aba. moved=false quando não há entrada para ir.",
     {**TAB, "direction": {"type": "string", "enum": ["back", "forward", "reload"]}}, ["tab", "direction"]),
    ("browser_snapshot", "snapshot", "Lê a página: url, título, texto e os elementos clicáveis com ref (e1, e2…). Os refs mudam a cada leitura.",
     TAB, ["tab"]),
    ("browser_click", "click", "Clica num elemento pelo ref, pela descrição (find) ou em x, y da página; botão, duplo/triplo clique e modificadores opcionais.",
     {**TAB, "ref": {"type": "string"}, **FIND, "x": {"type": "number"}, "y": {"type": "number"},
      "button": {"type": "string", "enum": ["left", "right", "middle"], "description": "padrão left"},
      "clicks": {"type": "integer", "minimum": 1, "maximum": 3, "description": "1, 2 (duplo) ou 3 (triplo); padrão 1"},
      "modifiers": {"type": "string", "description": "ex.: cmd, shift, alt, ctrl ou combinados com +: cmd+shift"},
      "download": {"type": "boolean", "description": "true libera o download que este clique dispara (vai para Downloads/Jarbas e volta em downloads[].path). Sem isso todo download é bloqueado e vem em downloads. Peça ao usuário antes."},
      "coordinate": COORD}, ["tab"]),
    ("browser_hover", "hover", "Passa o mouse sobre um elemento (ref ou find) ou ponto x, y, sem clicar (:hover, menus, tooltips).",
     {**TAB, "ref": {"type": "string"}, **FIND, "x": {"type": "number"}, "y": {"type": "number"}, "coordinate": COORD}, ["tab"]),
    ("browser_drag", "drag", "Arrasta da origem (ref ou x, y) até o destino (to_ref ou to_x, to_y).",
     {**TAB, "ref": {"type": "string", "description": "origem por ref"}, "x": {"type": "number"}, "y": {"type": "number"},
      "to_ref": {"type": "string", "description": "destino por ref"}, "to_x": {"type": "number"}, "to_y": {"type": "number"},
      "start_coordinate": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "mesmo que x,y (origem)"},
      "coordinate": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "mesmo que to_x,to_y (destino)"}}, ["tab"]),
    ("browser_keys", "keys", "Aperta teclas e combinações (cmd+a, shift+Tab, ArrowDown, F5), com repeat. Não cola da área de transferência.",
     {**TAB, "keys": {"type": "string", "description": "teclas separadas por espaço; combos com +: 'cmd+a', 'shift+Tab', 'ArrowDown', 'ctrl+Enter', 'F5'"},
      "repeat": {"type": "integer", "minimum": 1, "maximum": 100}}, ["tab", "keys"]),
    ("browser_type", "type", "Digita texto no elemento do ref ou do find (clica nele antes) ou no que estiver em foco. Nunca em senha.",
     {**TAB, "ref": {"type": "string"}, **FIND, "text": {"type": "string"}}, ["tab", "text"]),
    ("browser_key", "key", "Aperta uma tecla.", {**TAB, "key": {"type": "string", "enum": [
        "Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown", "Space"]}},
     ["tab", "key"]),
    ("browser_scroll", "scroll", "Rola a página ou um painel interno (dy positivo desce; ou direction + amount em ticks de 100 px).",
     {**TAB, "dy": {"type": "number"},
      "x": {"type": "number", "description": "onde a roda atua (padrão centro da janela)"}, "y": {"type": "number"}, "dx": {"type": "number"},
      "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
      "amount": {"type": "integer", "minimum": 1, "maximum": 10, "description": "ticks de 100 px (padrão 3), usado com direction"},
      "coordinate": COORD}, ["tab"]),
    ("browser_scroll_to", "scroll_to", "Traz um elemento (ref ou find) para a vista, sem clicar.", {**TAB, "ref": {"type": "string"}, **FIND}, ["tab"]),
    ("browser_wait", "wait", "Espera N segundos (máximo 10); duration é o mesmo que seconds.",
     {"seconds": {"type": "number", "minimum": 0, "maximum": 10},
      "duration": {"type": "number", "minimum": 0, "maximum": 10, "description": "mesmo que seconds"},
      "tab": {"type": "integer", "description": "opcional, ignorado (só para uniformizar no batch)"}}, []),
    ("browser_wait_for", "wait_for", "Espera a página chegar num estado em vez de segundos fixos: text (aparece no texto da página), url (trecho da url) ou find "
     "(elemento achável e visível); gone=true espera sumir (ex.: 'Carregando'). Devolve quanto esperou; passou do timeout é erro (o batch para).",
     {**TAB, "text": {"type": "string", "maxLength": 200}, "url": {"type": "string", "maxLength": 200}, "find": {"type": "string", "maxLength": 200},
      "gone": {"type": "boolean"}, "timeout": {"type": "number", "minimum": 0.5, "maximum": 15, "description": "segundos, padrão 8"}}, ["tab"]),
    ("browser_screenshot", "screenshot", "Print da aba (JPEG). full=true pega a página inteira; region recorta [x0,y0,x1,y1] da janela; save_to_disk=true diz o caminho do arquivo em ~/.jarbas/shots/.",
     {**TAB, "full": {"type": "boolean"},
      "region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4, "description": "[x0,y0,x1,y1] em pixels da janela (zoom)"},
      "scale": {"type": "number", "minimum": 0.1, "maximum": 1},
      "save_to_disk": {"type": "boolean", "description": "devolve também o caminho absoluto do JPEG gravado (0600)"}}, ["tab"]),
    ("browser_read_page", "read_page", "Lê a árvore da página (um nó por linha, com ref). Padrão filter=interactive (só os clicáveis); use all para a árvore completa; ref lê só aquele elemento.",
     {**TAB, "filter": {"type": "string", "enum": ["interactive", "all"]},
      "depth": {"type": "integer", "minimum": 1, "maximum": 50},
      "ref": {"type": "string", "description": "lê só esse elemento e seus filhos"},
      "max_chars": {"type": "integer", "minimum": 500, "maximum": 200000}}, ["tab"]),
    ("browser_page_text", "page_text", "Texto principal da página (artigo/main), sem menus e rodapé.",
     {**TAB, "max_chars": {"type": "integer", "minimum": 500, "maximum": 200000}}, ["tab"]),
    ("browser_form_input", "form_input", "Preenche um campo pelo ref ou pelo find: texto, select (valor ou texto), checkbox/radio (true/false). Nunca senha.",
     {**TAB, "ref": {"type": "string"}, **FIND,
      "value": {"type": ["string", "number", "boolean"], "description": "checkbox/radio: true/false; select: valor ou texto da opção; demais: texto"}},
     ["tab", "value"]),
    ("browser_console", "console", "Mensagens do console e exceções desde que o Jarbas se ligou na aba. Filtros opcionais: pattern (regex), only_errors, limit.",
     {**TAB, "clear": {"type": "boolean"},
      "pattern": {"type": "string", "maxLength": 100, "description": "regex (máx 100 caracteres) aplicada ao texto; inválida recusa"},
      "only_errors": {"type": "boolean"}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}}, ["tab"]),
    ("browser_network", "network", "Requisições de rede (método, url, status, falhas) desde que o Jarbas se ligou na aba. Filtros opcionais: url_pattern, limit.",
     {**TAB, "clear": {"type": "boolean"},
      "url_pattern": {"type": "string", "description": "trecho da url (já com segredos trocados por REDACTED)"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 300}}, ["tab"]),
    ("browser_performance", "performance", "Performance da página: TTFB, FCP, LCP, CLS, load, recursos, memória JS, tempo de script e de layout.",
     TAB, ["tab"]),
    ("browser_eval", "eval", "Roda JavaScript na página, em qualquer site: js é corpo de função async (use return); text (ou expression) é uma expressão avaliada como no console, com await no topo, e devolve o último valor. Fora de telas locais a saída passa por filtro de segredo e "
     "código que cite cookie/storage/credenciais é recusado. Recusado se a página tem senha preenchida.",
     {**TAB, "js": {"type": "string"},
      "text": {"type": "string", "description": "expressão (REPL, await no topo); devolve a última expressão. Ignorado se js vier"},
      "expression": {"type": "string", "description": "mesmo que text"}}, ["tab"]),
    ("browser_find", "find", "Acha elementos por linguagem natural curta ('botão de enviar', 'campo de busca', 'link Entrar') por texto, rótulo, papel e placeholder. "
     "Busca local, sem modelo. Devolve refs que o browser_click/form_input aceitam.",
     {**TAB, "query": {"type": "string", "description": "linguagem natural curta: 'botão de enviar', 'campo de busca', 'link Entrar'"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 20}}, ["tab", "query"]),
    ("browser_resize", "resize", "Muda o tamanho da área da aba (mode viewport, padrão) ou da janela (mode window, só se todas as abas dela forem do Jarbas). "
     "reset=true volta ao normal.",
     {**TAB, "width": {"type": "integer", "minimum": 200, "maximum": 3840}, "height": {"type": "integer", "minimum": 200, "maximum": 2160},
      "mode": {"type": "string", "enum": ["viewport", "window"], "description": "viewport (padrão) emula só a aba; window muda a janela, só se todas as abas dela forem do grupo Jarbas"},
      "reset": {"type": "boolean"}}, ["tab"]),
    ("browser_file_upload", "file_upload", "Sobe arquivos num <input type=file> (ref). Só de caminhos absolutos em pastas permitidas (projetos, scratchpad), até 10 MB cada.",
     {**TAB, "ref": {"type": "string", "description": "ref do <input type=file> (de read_page/find/snapshot)"},
      "paths": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 10, "description": "caminhos absolutos de pastas permitidas"}},
     ["tab", "ref", "paths"]),
    ("browser_upload_image", "file_upload", "Sobe o último print da aba (browser_screenshot, até 5 min) num <input type=file> (ref) ou solta num ponto da página (x, y ou coordinate).",
     {**TAB, "ref": {"type": "string"}, "filename": {"type": "string", "description": "nome do arquivo enviado (padrão print.jpg)"},
      "x": {"type": "number"}, "y": {"type": "number"}, "coordinate": COORD}, ["tab"]),
    ("browser_gif", "gif", "Grava as ações da aba e exporta um GIF em ~/.jarbas/gifs/. action: start, stop, export (filename e options opcionais) ou clear; start_recording e stop_recording são o mesmo que start e stop.",
     {**TAB, "action": {"type": "string", "enum": ["start", "stop", "export", "clear", "start_recording", "stop_recording"]},
      "options": {"type": "object", "description": "só no export. Sem options, saída igual à de sempre. Com options, o que faltar vem ligado: showClickIndicators, showDragPaths, showActionLabels, showProgressBar, showWatermark (marca Jarbas); quality 1 (melhor) a 30 (menor)",
                  "properties": {k: {"type": "boolean"} for k in GIF_FLAGS} | {"quality": {"type": "integer", "minimum": 1, "maximum": 30}}},
      "filename": {"type": "string", "description": "só para export: nome sem pasta, [a-z0-9._-], padrão jarbas-<epoch>.gif"}}, ["tab", "action"]),
    ("browser_batch", "batch", "Roda várias ações numa chamada, em ordem, e para no primeiro erro (máx 20; soma dos wait e timeout de wait_for até 45 s). "
     "Para um caminho conhecido sem ler a página antes: alvo por find ('link Oportunidades') e browser_wait_for entre as telas. "
     "Não aceita browser_batch, browser_gif export, browser_file_upload nem browser_upload_image.",
     {"tab": {"type": "integer", "description": "aba padrão das ações que não têm tab"},
      "actions": {"type": "array", "minItems": 1, "maxItems": 20, "items": {"type": "object", "properties": {
          "tool": {"type": "string", "description": "nome de uma ferramenta browser_* (menos browser_batch, browser_gif export, browser_file_upload, browser_upload_image)"},
          "args": {"type": "object"},
          "name": {"type": "string", "description": "mesmo que tool; aceita sem o prefixo browser_ e nomes da Claude in Chrome (navigate, find, read_page, form_input...). computer e javascript_tool não existem aqui"},
          "input": {"type": "object", "description": "mesmo que args"}}}}}, ["actions"]),
    ("browser_close", "close", "Fecha uma aba do Jarbas.", TAB, ["tab"]),
    ("browser_list_browsers", "browsers", "Lista os navegadores (Chrome, perfis) com a extensão do Jarbas no ar e qual esta sessão usa. "
     "Sem escolha, o que conectou primeiro; o pedido com aba vai sempre para o navegador dono dela.", {}, []),
    ("browser_select_browser", "select", "Escolhe em qual navegador (id de browser_list_browsers) esta sessão abre abas daqui para frente. "
     "browser vazio volta ao padrão.", {"browser": {"type": "string", "description": "id do navegador; vazio = padrão"}}, []),
]
BY_NAME = {name: op for name, op, *_ in TOOLS}
PROPS = {name: props for name, _, _, props, _ in TOOLS}
BATCH_DENY = {"browser_batch", "browser_file_upload", "browser_upload_image", "browser_list_browsers", "browser_select_browser"}
SHOT_KEEP, SHOT_MAX_AGE, PRINT_MAX_AGE = 10, 3600, 300  # prints guardados, idade máxima em disco, idade máxima para subir
GIF_MAX_AGE, GIF_W = 7 * 86400, 800
_last_shot = {}  # aba -> caminho do último print gravado
OWNER = f"{os.path.realpath(os.getcwd())}#{os.getppid()}"  # pasta + pid do claude: o browser_open reusa só as abas desta sessão
_chosen = {"browser": None}  # navegador escolhido por esta sessão (cada sessão tem o seu processo do MCP)


def _ask(op, args):
    req = urllib.request.Request(endereco.base() + "/api/browser", data=json.dumps({"op": op, "args": args, "timeout": 90, "browser": _chosen["browser"], "owner": OWNER}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Jarbas-Token": browser.token()})
    try:
        with urllib.request.urlopen(req, timeout=100) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return {"error": f"O Jarbas recusou ({exc.code})."}
    except OSError:
        return {"error": "O Jarbas não está no ar. Suba com: jarbas up (ou srv up na pasta do Jarbas)."}


CIC_NAMES = {"navigate": "browser_navigate", "find": "browser_find", "read_page": "browser_read_page", "form_input": "browser_form_input",
             "get_page_text": "browser_page_text", "read_console_messages": "browser_console", "read_network_requests": "browser_network",
             "resize_window": "browser_resize", "tabs_context_mcp": "browser_tabs", "tabs_context": "browser_tabs",
             "tabs_create_mcp": "browser_open", "tabs_close_mcp": "browser_close", "gif_creator": "browser_gif",
             "file_upload": "browser_file_upload", "upload_image": "browser_upload_image",
             "list_connected_browsers": "browser_list_browsers", "select_browser": "browser_select_browser", "switch_browser": "browser_select_browser"}
NOT_HERE = {"computer", "javascript_tool"}  # regra 7: aqui as ferramentas são separadas (browser_click, browser_eval...)
GIF_ACTIONS = {"start_recording": "start", "stop_recording": "stop"}


def tool_name(name):
    """Nome de ferramenta do batch: browser_*, sem o prefixo ou da Claude in Chrome; None se não existe."""
    n = str(name or "").strip()
    n = n[len("mcp__claude-in-chrome__"):] if n.startswith("mcp__claude-in-chrome__") else n
    if n in NOT_HERE:
        return None
    return n if n in BY_NAME else CIC_NAMES.get(n) or (f"browser_{n}" if f"browser_{n}" in BY_NAME else None)


def _pt(v):
    return isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in v)


def normalize(name, args):
    """Aliases da Claude in Chrome -> argumentos do Jarbas; o nome antigo sempre ganha. Só acrescenta (regra 7)."""
    a = dict(args or {})
    for k in ("ref", "to_ref"):
        m = re.fullmatch(r"ref_(\d+)", str(a.get(k) or ""), re.I)
        if m:
            a[k] = "e" + m.group(1)
    co, st = a.pop("coordinate", None), a.pop("start_coordinate", None)
    if name == "browser_drag":
        if _pt(st):
            a.setdefault("x", st[0]), a.setdefault("y", st[1])
        if _pt(co):
            a.setdefault("to_x", co[0]), a.setdefault("to_y", co[1])
    else:
        for pt in (co, st):
            if _pt(pt):
                a.setdefault("x", pt[0]), a.setdefault("y", pt[1])
                break
    if name == "browser_wait" and "duration" in a:
        d = a.pop("duration")
        a.setdefault("seconds", d)
    if name == "browser_gif":
        a["action"] = GIF_ACTIONS.get(a.get("action"), a.get("action"))
    if name == "browser_eval":
        t = a.pop("expression", None)
        if a.get("text") is None and t is not None:
            a["text"] = t
    if "action_summary" in a:
        s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(a["action_summary"] or "")).strip()[:80]
        if s:
            a["action_summary"] = s
        else:
            del a["action_summary"]
    return a


def _err(text):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _save_shot(tab, b64):
    """Grava o print em ~/.jarbas/shots/<aba>-<epoch>.jpg (0600), guarda os 10 mais recentes e apaga os de mais de 1 h."""
    try:
        d = browser.HOME / "shots"
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = d / f"{int(tab)}-{int(time.time())}.jpg"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64decode(b64))
        _last_shot[int(tab)] = path
        saved = path
        mine = sorted((f for f in d.iterdir() if re.fullmatch(r"\d+-\d+\.jpg", f.name)), key=lambda f: f.stat().st_mtime, reverse=True)
        for i, f in enumerate(mine):
            if i >= SHOT_KEEP or time.time() - f.stat().st_mtime > SHOT_MAX_AGE:
                f.unlink(missing_ok=True)
        return saved
    except (OSError, ValueError, TypeError):
        return None


def safe_name(name, default):
    """Nome de arquivo sem pasta: só [A-Za-z0-9._-], sem ponto no começo."""
    base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(str(name or ""))).lstrip(".")[:64]
    return base or default


def _upload_image_args(args):
    """browser_upload_image -> args da op file_upload (último print da aba, até 5 min); devolve (args, erro)."""
    try:
        tab = int(args.get("tab"))
    except (TypeError, ValueError):
        return None, "browser_upload_image precisa de tab."
    shot = _last_shot.get(tab)
    try:
        fresh = shot and time.time() - shot.stat().st_mtime <= PRINT_MAX_AGE
    except OSError:
        fresh = False
    if not fresh:
        return None, "Não há print recente dessa aba: tire um print novo (browser_screenshot)."
    dest = shot.parent / safe_name(args.get("filename"), "print.jpg")
    try:
        if dest != shot:
            dest.unlink(missing_ok=True)
            shutil.copyfile(shot, dest)
            dest.chmod(0o600)
    except OSError as exc:
        return None, f"Não consegui preparar o print: {exc}"
    out = {"tab": tab, "ref": args.get("ref"), "paths": [str(dest)]}
    if not out["ref"]:
        if not (isinstance(args.get("x"), (int, float)) and isinstance(args.get("y"), (int, float))):
            return None, "browser_upload_image precisa de ref (do <input type=file>) ou de x e y (onde soltar)."
        out.update(x=args["x"], y=args["y"])
    return out, None


def gif_name(name):
    """Nome do GIF: [a-z0-9._-], sem pasta; padrão jarbas-<epoch>.gif. Inválido vira ValueError."""
    if not name:
        return f"jarbas-{int(time.time())}.gif"
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", name) or ".." in name:
        raise ValueError("filename inválido: use só [a-z0-9._-], sem pasta.")
    return name if name.endswith(".gif") else name + ".gif"


def _arrow(d, a, b):
    """Seta laranja de a até b (rastro do arrasto)."""
    import math
    d.line((*a, *b), fill=(255, 89, 0), width=3)
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    for da in (2.6, -2.6):
        d.line((*b, b[0] + 14 * math.cos(ang + da), b[1] + 14 * math.sin(ang + da)), fill=(255, 89, 0), width=3)


def gif_options(opts):
    """options do export -> (flags, cores). Sem options: o GIF de sempre (sem seta de arrasto nem marca, 128 cores).
    Com options, o que faltar vem ligado; quality 1 (melhor) a 30 vira de 256 a 16 cores. Inválido vira ValueError."""
    if opts is None:
        return {"showClickIndicators": True, "showActionLabels": True, "showProgressBar": True, "showDragPaths": False, "showWatermark": False}, 128
    if not isinstance(opts, dict):
        raise ValueError("options precisa ser um objeto.")
    flags = {}
    for k in GIF_FLAGS:
        v = opts.get(k, True)
        if not isinstance(v, bool):
            raise ValueError(f"options.{k} precisa ser true ou false.")
        flags[k] = v
    q = opts.get("quality")
    if q is None:
        return flags, 128
    if isinstance(q, bool) or not isinstance(q, int) or not 1 <= q <= 30:
        raise ValueError("options.quality: inteiro de 1 a 30.")
    return flags, max(16, min(256, round(256 - (q - 1) * 240 / 29)))


def build_gif(frames, name, options=None):
    """Monta o GIF (Pillow) com os quadros {image: base64 jpeg, meta: {label, at: [x,y], from: [x,y], vw, scale}} e devolve (caminho, bytes)."""
    flags, colors = gif_options(options)
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise RuntimeError("Falta o Pillow (pip install pillow) para montar o GIF.")
    font = ImageFont.load_default(size=13)
    out, size = [], None
    for i, fr in enumerate(frames):
        meta = fr.get("meta") or {}
        im = Image.open(io.BytesIO(base64.b64decode(fr.get("image") or ""))).convert("RGB")
        vw = meta.get("vw")
        if im.width > GIF_W:
            im = im.resize((GIF_W, round(im.height * GIF_W / im.width)))
        size = size or im.size
        if im.size != size:
            im = im.resize(size)
        d = ImageDraw.Draw(im)
        at, src = meta.get("at"), meta.get("from")
        k = float(meta.get("scale") or (im.width / vw if isinstance(vw, (int, float)) and vw > 0 else 1))
        if flags["showDragPaths"] and _pt(at) and _pt(src):
            _arrow(d, (src[0] * k, src[1] * k), (at[0] * k, at[1] * k))
        if flags["showClickIndicators"] and _pt(at):
            x, y = at[0] * k, at[1] * k
            d.ellipse((x - 16, y - 16, x + 16, y + 16), outline=(255, 140, 0), width=4)
        w, h = size
        if flags["showActionLabels"]:
            d.rectangle((0, h - 22, w, h), fill=(0, 0, 0))
            d.text((6, h - 19), f"{i + 1}/{len(frames)}  {str(meta.get('label') or '')[:80]}", fill=(255, 255, 255), font=font)
        if flags["showProgressBar"]:
            d.rectangle((0, h - 3, round(w * (i + 1) / len(frames)), h), fill=(255, 140, 0))
        if flags["showWatermark"]:
            d.text((w - 6, 4), "Jarbas", fill=(255, 89, 0), font=font, anchor="ra")
        out.append(im.convert("P", palette=Image.ADAPTIVE, colors=colors))
    d = browser.HOME / "gifs"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    d.chmod(0o700)
    for f in d.glob("*.gif"):
        if time.time() - f.stat().st_mtime > GIF_MAX_AGE:
            f.unlink(missing_ok=True)
    path = d / name
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        out[0].save(f, format="GIF", save_all=True, append_images=out[1:], duration=700, loop=0)
    return path, path.stat().st_size


def _gif_export(args):
    try:
        name = gif_name(args.get("filename"))
        gif_options(args.get("options"))
    except ValueError as exc:
        return _err(str(exc))
    frames, start, total = [], 0, None
    while total is None or start < total:
        out = _ask("gif", {"tab": args.get("tab"), "action": "export", "from": start, "count": 10})
        if out.get("error"):
            return _err(out["error"])
        data = out.get("data") or {}
        got = data.get("frames") or []
        total = min(int(data.get("total") or 0), 40)
        frames += got
        start += len(got)
        if not got:
            break
    if not frames:
        return _err("Não há quadros para exportar (browser_gif start primeiro).")
    try:
        path, size = build_gif(frames, name, args.get("options"))
    except (RuntimeError, OSError, ValueError) as exc:
        return _err(f"Não consegui montar o GIF: {exc}")
    shown = str(path).replace(str(Path.home()), "~", 1)
    return {"content": [{"type": "text", "text": f"GIF salvo em {shown} ({len(frames)} quadros, {size} bytes)"}]}


def _blocks(op, data, args=None):
    """Formata o retorno de uma op em blocos de conteúdo MCP."""
    if op == "screenshot" and isinstance(data, dict) and data.get("image"):
        saved = _save_shot(args["tab"], data["image"]) if (args or {}).get("tab") is not None else None
        content = [{"type": "image", "data": data["image"], "mimeType": data.get("mime", "image/jpeg")}]
        if data.get("viewport"):
            w, h = data["viewport"][:2]
            content.append({"type": "text", "text": f"janela {w}x{h}, dpr {data.get('dpr', 1)}"})
        if (args or {}).get("save_to_disk") is True:
            content.append({"type": "text", "text": f"salvo em {saved}" if saved else "não consegui gravar o print em disco"})
        return content
    if op == "snapshot" and isinstance(data, dict):
        text = f"{data.get('title')}\n{data.get('url')}\n\nElementos:\n" + "\n".join(data.get("elements") or []) + "\n\nTexto:\n" + (data.get("text") or "")
        return [{"type": "text", "text": text}]
    if op == "read_page" and isinstance(data, dict):
        tail = "\n[cortado: %s caracteres no total]" % data.get("total_chars") if data.get("truncated") else ""
        return [{"type": "text", "text": f"{data.get('title')}\n{data.get('url')}\n\n{data.get('tree') or ''}{tail}"}]
    if op == "page_text" and isinstance(data, dict):
        tail = "\n[cortado]" if data.get("truncated") else ""
        return [{"type": "text", "text": f"{data.get('title')}\n{data.get('url')}\n\n{data.get('text') or ''}{tail}"}]
    if op == "find" and isinstance(data, dict):
        ms = data.get("matches") or []
        if not ms:
            return [{"type": "text", "text": f"Nada encontrado para \"{data.get('query', '')}\". Use browser_read_page para ver a página."}]
        lines = [f"[{m.get('ref')}] {m.get('role')} \"{m.get('name')}\" (score {m.get('score')})" + ("" if m.get("visible", True) else " [oculto]") for m in ms]
        return [{"type": "text", "text": f"{len(ms)} de {data.get('total', len(ms))} encontrados\n" + "\n".join(lines)}]
    if op == "gif" and isinstance(data, dict) and data.get("path"):
        return [{"type": "text", "text": f"GIF em {data['path']} ({data.get('frames')} quadros, {data.get('bytes')} bytes)"}]
    return [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}]


def _batch(args):
    acts = args.get("actions")
    if not isinstance(acts, list) or not 1 <= len(acts) <= browser.BATCH_MAX:
        return _err(f"browser_batch: de 1 a {browser.BATCH_MAX} ações.")
    ops, wait = [], 0.0
    for i, a in enumerate(acts, 1):
        raw = a.get("tool") or a.get("name") if isinstance(a, dict) else None
        tool = raw if raw in BY_NAME else tool_name(raw)
        sub = next((a[k] for k in ("args", "input") if isinstance(a, dict) and isinstance(a.get(k), dict)), {})
        if tool not in BY_NAME or tool in BATCH_DENY or (tool == "browser_gif" and sub.get("action") == "export"):
            return _err(f"browser_batch: a ação {i} ({raw}) não pode rodar em batch.")
        sub = normalize(tool, sub)
        if args.get("action_summary") and not sub.get("action_summary"):
            sub["action_summary"] = normalize(tool, {"action_summary": args["action_summary"]}).get("action_summary", "")
        if "tab" in PROPS[tool] and sub.get("tab") is None and args.get("tab") is not None:
            sub["tab"] = args["tab"]
        if tool == "browser_wait":
            wait += float(sub.get("seconds") or 0)
        if tool == "browser_wait_for":
            wait += float(browser.WAIT_FOR_DEFAULT if sub.get("timeout") is None else sub["timeout"])
        ops.append({"tool": tool, "op": BY_NAME[tool], "args": sub})
    if wait > browser.BATCH_WAIT_MAX:
        return _err(f"browser_batch: a soma dos wait e wait_for passa de {browser.BATCH_WAIT_MAX} s.")
    out = _ask("batch", {"actions": [{"op": a["op"], "args": a["args"]} for a in ops]})
    if out.get("error"):
        return _err(out["error"])
    data = out.get("data") or {}
    content, stopped = [], data.get("stopped_at")
    for i, res in enumerate(data.get("results") or []):
        if i >= len(ops):
            break
        a = ops[i]
        content.append({"type": "text", "text": f"[{i + 1}] {a['tool']}"})
        if res.get("ok", not res.get("error")):
            content += _blocks(a["op"], res.get("data"), a["args"])
        else:
            content.append({"type": "text", "text": f"erro: {res.get('error')}"})
    if stopped is not None:
        bad = (data.get("results") or [{}])[-1].get("error") if data.get("results") else ""
        content.append({"type": "text", "text": f"parou na ação {int(stopped) + 1}: {bad}"})
    return {"content": content, **({"isError": True} if stopped is not None else {})}


def _browsers(name, args):
    out = _ask("browsers", {})
    if out.get("error"):
        return _err(out["error"])
    on = out.get("data") or []
    if name == "browser_select_browser":
        want = str(args.get("browser") or "").strip()
        if want and want not in {b["browser"] for b in on}:
            return _err(f"Navegador {want} não está conectado. No ar: " + (", ".join(f"{b['browser']} ({b['name']})" for b in on) or "nenhum"))
        _chosen["browser"] = want or None
    using = _chosen["browser"] or (on[0]["browser"] if on else None)
    lines = [f"{'→ ' if b['browser'] == using else '  '}{b['browser']}  {b['name']}" for b in on] or ["nenhum navegador com a extensão no ar"]
    note = "" if _chosen["browser"] else "\n(sem escolha: o primeiro; aba já aberta vai sempre para o navegador dela)"
    return {"content": [{"type": "text", "text": "\n".join(lines) + note}]}


def call_tool(name, args):
    op = BY_NAME.get(name)
    if not op:
        return _err(f"Ferramenta desconhecida: {name}")
    args = normalize(name, args)
    if name in ("browser_list_browsers", "browser_select_browser"):
        return _browsers(name, args)
    if name == "browser_batch":
        return _batch(args)
    if name == "browser_gif" and args.get("action") == "export":
        return _gif_export(args)
    if name == "browser_upload_image":
        summary = args.get("action_summary")
        args, why = _upload_image_args(args)
        if why:
            return _err(why)
        if summary:
            args["action_summary"] = summary
    if name == "browser_resize" and not args.get("reset") and not (args.get("width") and args.get("height")):
        return _err("browser_resize precisa de width e height (ou reset=true).")
    if name == "browser_eval" and args.get("js") is None and args.get("text") is None:
        return _err("browser_eval precisa de js (corpo de função) ou text (expressão).")
    if name == "browser_wait" and args.get("seconds") is None:
        return _err("browser_wait precisa de seconds (ou duration).")
    out = _ask(op, args)
    if out.get("error"):
        return _err(out["error"])
    return {"content": _blocks(op, out.get("data"), args)}


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        res = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion") or "2025-06-18",
               "capabilities": {"tools": {}}, "serverInfo": {"name": "jarbas-browser", "version": "1.0"}, "instructions": INSTRUCTIONS}
    elif method == "tools/list":
        res = {"tools": [{"name": n, "description": d, "inputSchema": {"type": "object", "properties": {**props, "action_summary": SUMMARY}, "required": req}}
                         for n, _, d, props, req in TOOLS]}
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
