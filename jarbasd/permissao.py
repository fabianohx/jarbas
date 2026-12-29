"""O pedido de permissão do Claude Code: ler o diálogo na tela do terminal e responder pelo toque da pessoa.

Só os diálogos dos quais há captura real são lidos (comando, editar arquivo, criar arquivo, abrir página); os outros ficam para o
terminal. A tela é dado: as réguas do diálogo começam na primeira coluna e o corpo (comando, diff, prompt) vem sempre recuado,
então ele não forja régua nem opção.
`responder` só pode ser chamado pelo server.py, num toque da pessoa: nenhum código automático responde permissão.
"""
import hashlib
import re

from . import answer, i18n, missao, scope, sessions, terminal

RODAPE = re.compile(r"\besc to cancel\b", re.I)
OPCAO = re.compile(r"^ {0,3}(❯ *)?(\d)\. (\S.*)$")
NAO_PERGUNTE = re.compile(r"^Yes, and don['’]t ask again(?: for:?)?\s*(.*)$")
EDICOES = re.compile(r"^Yes, and switch to accept edits \(auto-approve file edits and common file commands\) for this session"
                     r"(?:; Yes, and always allow access to (.+?) for this session)?(?: \(shift\+tab\))?$")
AUTOMATICO = "Yes, and switch to auto mode · auto mode handles these prompts for you"
CORTADO = re.compile(r"…\s*\+\d+ lines|…\s*$")  # só no comando: diff e prompt com "…" são comuns
# título da moldura → (tipo, a pergunta que tem que estar logo acima das opções)
TIPOS = {"Bash command": ("comando", r"Do you want to proceed\?"), "Edit file": ("editar", r"Do you want to make this edit to .+\?"),
         "Create file": ("criar", r"Do you want to create .+\?"), "Fetch": ("abrir", r"Do you want to allow Claude to fetch this content\?")}


def _junta(partes, cheia):
    """As linhas de um rótulo quebrado. Linha que vai até a borda cortou uma palavra ao meio (um caminho): volta sem espaço."""
    out = partes[0]
    for anterior, parte in zip(partes, partes[1:]):
        out += ("" if len(anterior) >= cheia else " ") + parte.strip()
    return out


def _opcoes(linhas):
    """As opções numeradas logo acima do rodapé: (índice da primeira, [rótulos]) ou None."""
    cheia = max((len(l) for l in linhas if l.startswith("─")), default=0) - 1  # a régua tem a largura do terminal
    achadas, resto, i = [], [], len(linhas) - 2
    while i >= 0 and not linhas[i]:
        i -= 1
    while i >= 0:
        if m := OPCAO.match(linhas[i]):
            rotulo = _junta([linhas[i], *resto], cheia)
            achadas.append((int(m[2]), bool(m[1]), OPCAO.match(rotulo)[3].strip()))
            resto = []
        elif linhas[i].startswith("      ") and linhas[i].strip():  # rótulo comprido que quebrou de linha
            resto.insert(0, linhas[i])
        else:
            break
        i -= 1
    achadas.reverse()
    if resto or len(achadas) < 2 or [n for n, _, _ in achadas] != list(range(1, len(achadas) + 1)) or sum(sel for _, sel, _ in achadas) != 1:
        return None
    return i + 1, [texto for _, _, texto in achadas]


def _opcao(n, texto, tipo):
    if texto == "Yes":
        return {"n": n, "rotulo": i18n.t("Yes"), "efeito": i18n.t("Only this time.")}
    if texto == "No" or texto == "No, and tell Claude what to do differently":
        return {"n": n, "rotulo": i18n.t("No"), "efeito": i18n.t("The session stops and waits for you.")}
    if texto == AUTOMATICO:
        return {"n": n, "rotulo": i18n.t("Yes, and switch to auto mode"), "efeito": i18n.t("Claude stops asking for permission in this session and decides by itself what is safe.")}
    if tipo in {"editar", "criar"} and (m := EDICOES.match(texto)):
        efeito = i18n.t("It stops asking to edit files and to run common file commands until the session ends.")
        if m[1]:
            efeito += " " + i18n.t("It also opens the folder {folder}.", folder=m[1])
        return {"n": n, "rotulo": i18n.t("Yes, and accept the next edits in this session"), "efeito": efeito}
    if m := NAO_PERGUNTE.match(texto):
        if tipo == "abrir" and m[1]:
            return {"n": n, "rotulo": i18n.t("Yes, and don't ask again for {what}", what=m[1])}
        if tipo == "comando":
            return {"n": n, "rotulo": i18n.t("Yes, and don't ask again"), **({"efeito": i18n.t("Applies to: {what}", what=m[1])} if m[1] else {})}
    return {"n": n, "rotulo": texto}  # desconhecida: literal e inteira


def _corpo(tipo, cabeca, meio):
    """(comando, detalhe) de cada tipo, ou None. cabeca: entre o título e a 1ª pontilhada; meio: entre as duas."""
    if tipo == "comando":
        comando = "\n".join(l.removeprefix(" ") for l in meio).strip("\n")
        return comando, " ".join(l.strip() for l in cabeca if l.strip())
    if tipo in {"editar", "criar"}:
        caminho = [l.strip().removeprefix("│").strip() for l in cabeca if l.strip()]
        if len(caminho) > 1 and not all(l.strip().startswith("│") for l in cabeca if l.strip()):
            return None
        return "".join(caminho), "\n".join(l.removeprefix(" ") for l in meio).strip("\n")
    meio = [l.strip() for l in meio if l.strip()]
    if not meio or not meio[0].startswith("url: "):
        return None
    fim = next((i for i, l in enumerate(meio) if l.startswith("│")), len(meio))
    return "".join(meio[:fim]).removeprefix("url: "), " ".join(l.removeprefix("│").strip() for l in meio[fim:]).removeprefix("prompt: ")


def ler_tela(vt):
    """{id, tipo, comando, detalhe, opcoes} do diálogo aberto no fim da tela, ou None se não der para ler com certeza."""
    linhas = [terminal.plain(l).rstrip() for l in (vt or "").split("\n")]
    while linhas and not linhas[-1]:
        linhas.pop()
    if not linhas or not RODAPE.search(linhas[-1]):
        return None
    got = _opcoes(linhas)
    if not got:
        return None
    primeira, textos = got
    pergunta = primeira - 1
    inicio = next((i for i in range(pergunta - 1, -1, -1) if linhas[i].startswith("─") and linhas[i + 1].startswith(" ")
                   and linhas[i + 1].strip().split(" · ")[0] in TIPOS), None) if pergunta > 0 else None
    if inicio is None:
        return None
    tipo, esperada = TIPOS[linhas[inicio + 1].strip().split(" · ")[0]]
    cercas = [i for i in range(inicio, pergunta) if linhas[i].startswith("╌")]
    if len(cercas) != 2 or not re.fullmatch(esperada, linhas[pergunta].strip()):
        return None
    abre, fecha = cercas
    got = _corpo(tipo, linhas[inicio + 2:abre], linhas[abre + 1:fecha])
    if not got or not got[0].strip():
        return None
    comando, detalhe = got
    motivo = "\n".join(t for l in linhas[fecha + 1:pergunta] if (t := l.strip().lstrip("│").strip()) and t != "settings.json to update hooks")
    cortado = i18n.t("The screen cut part of the request. See all of it in the terminal.") if tipo == "comando" and CORTADO.search(comando) else ""
    inteiro = "\n".join(linhas[inicio:]).replace("❯", " ")  # mover o cursor no terminal não muda o pedido
    return {"id": hashlib.sha256(inteiro.encode()).hexdigest()[:16], "tipo": tipo, "comando": comando,
            "detalhe": "\n".join(x for x in (cortado, detalhe, motivo) if x), "opcoes": [_opcao(n, t, tipo) for n, t in enumerate(textos, 1)]}


def _terminal(agent):
    pid = (agent or {}).get("pid")
    target = terminal.find(pid) if pid else None
    return target if target and terminal.foreground_pid(target) == pid else None


def _ler_sessao(agent):
    target = _terminal(agent)
    return ler_tela(terminal.screen(target)) if target else None


def tem_cartao(agent, cfg=None, missoes=None):
    """A sessão aparece em Para você (Avisa, Age, de perto ou de missão)? Fora disso a tela dela não é lida nem respondida."""
    missoes = missao.sessoes() if missoes is None else missoes
    return agent["sessionId"] in missoes or scope.acts(agent, cfg or scope.load())


def lidas(agents, turns, ler=None, cfg=None, missoes=None):
    """{sessionId: diálogo} das sessões com cartão esperando permissão. Pergunta de opções aberta não é permissão."""
    out = {}
    for a in agents:
        sid = a["sessionId"]
        if (a.get("status") or a.get("state")) != "waiting" or (turns.get(sid) or {}).get("ask") or not tem_cartao(a, cfg, missoes):
            continue
        try:
            dialogo = (ler or _ler_sessao)(a)
        except Exception:  # noqa: BLE001 — terminal fechado no meio: só fica de fora
            continue
        if dialogo:
            out[sid] = dialogo
    return out


def responder(agent, ident, opcao):
    """Digita o número da opção, só se o diálogo na tela for o mesmo que a pessoa viu."""
    with answer._lock:
        entry = {"sessionId": (agent or {}).get("sessionId"), "permissao": ident, "opcao": opcao, "ok": False, "auto": False}
        try:
            if not agent or agent.get("status") != "waiting":
                raise answer.Refused(i18n.t("The session is not asking for this permission any more. Nothing was sent."))
            if not tem_cartao(agent):
                raise answer.Refused(i18n.t("Jarbas does not act on this session. Turn on its switch in Sessions."))
            path = sessions.transcript_path(agent["sessionId"])
            if path and (sessions.read_turn(path) or {}).get("ask"):
                raise answer.Refused(i18n.t("The session is not asking for this permission any more. Nothing was sent."))
            target = _terminal(agent)
            if not target:
                raise answer.Refused(i18n.t("I could not find this session's terminal."), "terminal")
            dialogo = ler_tela(terminal.screen(target))
            if not dialogo or dialogo["id"] != ident:
                raise answer.Refused(i18n.t("The request on screen is not the one you saw. Nothing was sent."))
            escolhida = next((o for o in dialogo["opcoes"] if type(opcao) is int and o["n"] == opcao), None)
            if not escolhida:
                raise answer.Refused(i18n.t("That option no longer exists."))
            entry.update(comando=dialogo["comando"][:2000], label=escolhida["rotulo"])
            terminal.type_text(target, str(opcao))

            def fechou():
                vt = answer._tenta(lambda: terminal.screen(target))
                return bool(vt and vt.strip()) and (ler_tela(vt) or {}).get("id") != ident
            if not answer._wait(fechou, 5):
                raise answer.Refused(i18n.t("I typed the number, but a request just like it is still on screen. Check the terminal before you tap again."), "digitado")
            entry["ok"] = True
        except answer.Refused as exc:
            entry["error"] = str(exc)
            raise
        finally:
            answer._tenta(lambda: answer._log(entry))
