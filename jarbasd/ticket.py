"""O aviso no ticket, no mesmo toque do push: ele muda de estado e recebe o comentário que você leu.

A sessão da missão não mexe em ticket (a trava dela barra). Quem avisa é um Claude à parte, com o seu login do Nectar Tracker, e ele só dá a partida: a
trava dele (ticket_trava.py) deixa passar cada ação uma vez e põe o que você aprovou no lugar do que ele escrever. Sem ela, nada passa.
m["ticket"]: {id, comentario: o rascunho da conferência}. Depois do seu toque: texto (o que você aprovou), falta (o que ainda não entrou), erro e em.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from . import classify, i18n, missao, sessions

SERVIDOR, NOME, ESTADO = "nectar-tracker", "Nectar Tracker", "Commit feito"
MUDA, COMENTA = f"mcp__{SERVIDOR}__update_issue", f"mcp__{SERVIDOR}__add_issue_comment"
ANTIGO = {"IN"}  # projeto que não foi para o Nectar Tracker
TEXTO_MAX, ESPERA_S = 4000, 90

CONFERIR = """

TICKET DESTE TRABALHO: {id}.
ticket: a chave dele, como DEL-123. Se o usuário escreveu outra depois ("del 123" é DEL-123), vale a última; vazia se não há ticket ou se ele não quer avisar.
comentario: só se há ticket. É o que vai ser postado nele, para QA, produto e cliente lerem: de 1 a 3 frases em {lingua} com o que mudou para quem usa. Sem termo técnico (arquivo, classe, função, branch, teste) e sem citar pessoas. Ficou pendência: diga qual, do mesmo jeito.{ja}"""

PEDIDO = """Chame estas ferramentas, cada uma uma vez, com exatamente estes argumentos, mesmo que uma delas falhe:
{chamadas}
Depois responda só: ok."""


def _servidor():
    """Como o seu Claude Code fala com o Nectar Tracker. None: aqui não tem, e nada disto aparece."""
    try:
        return json.loads((Path.home() / ".claude.json").read_text())["mcpServers"].get(SERVIDOR)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def chave(dita, *textos):
    """A chave que o modelo escolheu, só se alguém a escreveu: DEL-123, "del 123" ou DEL123."""
    achou = re.fullmatch(r"([A-Z][A-Z0-9]{1,9})-(\d{1,7})", str(dita or "").strip().upper())
    if not achou or achou[1] in ANTIGO or not re.search(rf"(?<![\w-]){achou[1]}[- ]?{achou[2]}(?!\w)", "\n".join(textos), re.I) or not _servidor():
        return ""
    return achou[0]


def para_conferir(m):
    """O que a conferência lê a mais, para escolher o ticket e escrever o comentário."""
    if not _servidor() or m.get("semPush"):
        return ""
    ja = f"\nEste comentário já está lá: não repita, escreva só o que mudou depois dele.\n<<<\n{m['comentou']}\n>>>" if m.get("comentou") else ""
    return CONFERIR.format(id=(m.get("plano") or {}).get("ticket") or "nenhum no plano", lingua=i18n.name(), ja=ja)


def proposta(m, got):
    """O que a pergunta do fim oferece. None: sem ticket, ou não há o que subir."""
    id_ = chave(got.get("ticket"), m["pedido"], missao._suas(m, 4000), str(m.get("branch") or ""), str(m["plano"].get("ticket") or ""))
    if not id_ or m.get("semCommit") or m.get("semPush") or m.get("push"):
        return None
    txt = str(got.get("comentario") or got.get("resumo") or "")
    return {"id": id_, "comentario": re.sub(r"(?<!\w)@(?=\w)", "", txt).strip()[:TEXTO_MAX]}  # @apelido notifica a pessoa: só se você escrever


def valida(m, quer):
    """O texto que veio com o seu toque. "" : só o push."""
    if quer is None:
        return ""
    texto = quer.get("texto") if isinstance(quer, dict) else None
    if not isinstance(texto, str) or quer.get("id") != (m.get("ticket") or {}).get("id"):
        raise missao.Fora(i18n.t("It changed while your screen was old. Look again before confirming."))
    if not texto.strip() or len(texto) > TEXTO_MAX:
        raise missao.Fora(i18n.t("The ticket comment is empty or too long."))
    return texto.strip()


def avisa(mid, texto=""):
    """Muda o ticket e comenta; sem texto, só o que faltou da outra vez. O que falhar fica na sua tela: o push já subiu e não se desfaz."""
    def comeca(x):
        if texto:
            x["ticket"].update(texto=texto, falta=[MUDA, COMENTA])
        x["ticket"].update(erro="", indo=True)
    m = missao._change(mid, comeca, {"pronta"})
    if not m:
        return missao.get(mid)
    tk = m["ticket"]
    certo = {MUDA: {"issueId": tk["id"], "updates": {"state": ESTADO}}, COMENTA: {"issueId": tk["id"], "text": tk["texto"]}}
    try:
        erros = _manda({k: certo[k] for k in tk["falta"]})
    except (OSError, ValueError, subprocess.SubprocessError) as exc:  # não chegou nem a abrir
        erros = dict.fromkeys(tk["falta"], str(exc)[:300])

    def acaba(x):
        if COMENTA in tk["falta"] and COMENTA not in erros:
            x["comentou"] = tk["texto"]
        _acaba(x, erros)
    m = missao._change(mid, acaba)
    if erros and missao.on_call:
        missao.on_call(dict(m), m["ticket"]["erro"])
    return m


def _acaba(x, erros):
    tk, t = x["ticket"], i18n.t
    tk.pop("indo", None)
    tk.update(falta=[k for k in tk["falta"] if k in erros], em=missao._now().isoformat())
    if not erros:
        missao._say(x, "jarbas", t("{ticket} moved to {state}, with the comment.", ticket=tk["id"], state=ESTADO))
        return
    if None in erros.values():
        dito, motivo = t("I do not know if the notice went into {ticket}.", ticket=tk["id"]), t("Check it there before trying again.")
    else:
        dito = (t("The comment is in {ticket}, but it did not move to {state}.", ticket=tk["id"], state=ESTADO) if COMENTA not in erros else
                t("{ticket} moved to {state}, but the comment did not go in.", ticket=tk["id"], state=ESTADO) if MUDA not in erros else
                t("The push went up, but the notice did not go into {ticket}.", ticket=tk["id"]))
        motivo = " ".join(dict.fromkeys(erros.values()))
    tk["erro"] = f"{dito} {motivo}"  # vira cartão, com os botões: na conversa ele sairia duas vezes


def retoma(m):
    """O servidor caiu no meio do aviso: não dá para saber o que entrou."""
    if (m.get("ticket") or {}).get("indo"):
        missao._change(m["id"], lambda x: _acaba(x, dict.fromkeys(x["ticket"]["falta"])))


def _manda(certo):
    """Abre o Claude, que dá a partida em cada ação. Devolve {ação: por que não entrou}, com None quando não dá para saber."""
    with tempfile.TemporaryDirectory(prefix="jarbas-ticket-") as d:
        aprovado, mcp = Path(d, "aprovado.json"), Path(d, "mcp.json")
        aprovado.write_text(json.dumps(certo, ensure_ascii=False), encoding="utf-8")
        mcp.write_text(json.dumps({"mcpServers": {SERVIDOR: _servidor()}}))  # num arquivo: a configuração pode ter senha, e os argumentos aparecem no ps
        hook = {"type": "command", "command": shlex.join([sys.executable, str(Path(__file__).resolve().parent / "ticket_trava.py"), str(aprovado)]), "timeout": 20}
        cmd = ["claude", "-p", "--model", classify.MODEL, "--no-session-persistence", "--restricted", "--setting-sources", "", "--strict-mcp-config", "--mcp-config", str(mcp),
               "--disable-slash-commands", "--permission-mode", "dontAsk", "--tools", "", "--settings", json.dumps({"hooks": {"PreToolUse": [{"matcher": "", "hooks": [hook]}]}}),
               "--output-format", "stream-json", "--verbose"]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, classify.SKIP_ENV: "1"}, cwd=d)
        sessions.HIDDEN_PIDS.add(proc.pid)
        try:
            out, err = proc.communicate(PEDIDO.format(chamadas="\n".join(f"- {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in certo.items())), timeout=ESPERA_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
            err = i18n.t("It took more than {n} seconds.", n=ESPERA_S)
        finally:
            sessions.HIDDEN_PIDS.discard(proc.pid)
        passou = {k for k in certo if Path(f"{aprovado}.{k}").exists()}
    voltou, motivo = _le(out)
    return {k: voltou.get(k) or (None if k in passou else motivo or err.strip()[:300] or "?") for k in certo if voltou.get(k) != ""}


def _le(out):
    """({ação: "" se entrou, ou o erro que o Tracker deu}, por que nada foi chamado)."""
    acoes, voltou, conexao, fala = {}, {}, "", ""
    for linha in out.splitlines():
        try:
            e = json.loads(linha)
        except ValueError:
            continue
        msg = e.get("message")
        for b in msg["content"] if isinstance(msg, dict) and isinstance(msg.get("content"), list) else []:
            if b.get("type") == "tool_use":
                acoes[b["id"]] = b["name"]
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in acoes:
                c = b.get("content")
                txt = c if isinstance(c, str) else " ".join(str(x.get("text") or "") for x in c or [] if isinstance(x, dict))
                voltou.setdefault(acoes[b["tool_use_id"]], (txt.strip()[:300] or "?") if b.get("is_error") else "")  # a primeira vale: a segunda a trava barra
        if e.get("subtype") == "init" and any(s.get("name") == SERVIDOR and s.get("status") != "connected" for s in e.get("mcp_servers") or []):
            conexao = i18n.t("I could not get into {name}. In a Claude session, run /mcp, sign in, and try again.", name=NOME)
        elif e.get("type") == "result":
            fala = str(e.get("result") or "").strip()[:300]
    return voltou, conexao or fala


def escolhas(m):
    """Os botões de quando o push subiu e o ticket não. None: nada a resolver."""
    tk = m.get("ticket") or {}
    if not tk.get("erro") or not m.get("push") or m.get("dispensada"):
        return None
    return {"at": tk["em"], "opcoes": [{"rotulo": i18n.t("Try again"), "acao": "avisar", "principal": True}, {"rotulo": i18n.t("I will handle the ticket"), "acao": "dispensar"}]}


def publico(m):
    """A linha Ticket da entrega, com o rascunho; depois do push, só o que não entrou."""
    tk = m.get("ticket")
    if not tk or m["estado"] != "pronta" or m.get("push") and not (tk.get("erro") or tk.get("indo")):
        return None
    return {"id": tk["id"], "estado": ESTADO, "comentario": tk["comentario"], "indo": bool(tk.get("indo")), "erro": tk.get("erro") or "", "em": tk.get("em")}
