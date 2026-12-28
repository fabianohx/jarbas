"""Acompanhar de perto: por um tempo, o Jarbas responde cada parada da sessão na hora, rumo ao objetivo.

Quando só sobra o que é seu (ou o objetivo foi atingido), manda uma vez os pedidos do fim (testes, loop de validação,
revisões) e te avisa. Acaba no tempo marcado ou quando você para. Commit, push, apagar e produção continuam com você:
as travas de decide.py valem igual; aqui só muda a pressa e a insistência.
Estado em ~/.jarbas/deperto.json, uma entrada por sessão.
"""
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone

from . import i18n
from .classify import HOME

FILE = HOME / "deperto.json"
MINUTOS = (30, 60, 120, 240)
TETO_MIN = 480  # "até concluir" também acaba: 8 h
_SEGUIR = "Continue to the next step of the goal without asking me. Stop only for commit, push, delete or production."
MAX_INSTRUCAO = 400
LOG_KEPT = 20
LOOP_INSISTE = 3  # rodadas extras no máximo; depois fica com você
LOOP_AJUSTES = 1  # "sem muito ajuste": até 1 ajuste na rodada nova, com os últimos ciclos limpos
LOOP_LINHA = "LOOP: <ciclos> ciclos nesta rodada, <n> com ajuste, <m> limpos no fim"
_lock = threading.Lock()


def __getattr__(name):  # o texto no idioma de agora, para quem lê a constante de fora (testes)
    if name == "SEGUIR":
        return i18n.t(_SEGUIR)
    raise AttributeError(name)


def _now(now):
    return now or datetime.now(timezone.utc)


def _ts(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _load():
    try:
        data = json.loads(FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, FILE)


def _fim(raw):
    """Os pedidos do fim, só os conhecidos: {"testes", "loop": {"limpos", "max"}, "design", "clareza"}."""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: raw.get(k) is True for k in ("testes", "design", "clareza")}
    loop = raw.get("loop")
    if loop:
        loop = loop if isinstance(loop, dict) else {}
        limpos = int(loop.get("limpos") or 2)
        maximo = int(loop.get("max") or 5)
        if not 1 <= limpos <= 10 or not limpos <= maximo <= 20:
            raise ValueError(i18n.t("Loop: 1 to 10 clean cycles, and a maximum between that and 20."))
        out["loop"] = {"limpos": limpos, "max": maximo}
    else:
        out["loop"] = None
    return out


def start(agent, minutos, instrucao="", fim=None, now=None):
    """Liga (ou ajusta) para a sessão. minutos None = até concluir, com o teto de 8 h."""
    now = _now(now)
    if minutos is not None and minutos not in MINUTOS:
        raise ValueError(i18n.t("Pick 30 min, 1 h, 2 h, 4 h or until done."))
    from .decide import NEGATED, NEVER  # aqui: decide.py importa este módulo
    texto = " ".join(str(instrucao or "").split())[:MAX_INSTRUCAO]
    if texto and NEVER.search(NEGATED.sub(" ", texto)):
        raise ValueError(i18n.t("The instruction cannot ask for commit, push, delete, deploy or production: those stay with you."))
    entry = {"sessionId": agent["sessionId"], "name": agent.get("name") or agent["sessionId"][:8],
             "inicio": now.isoformat(), "ate": (now + timedelta(minutes=minutos or TETO_MIN)).isoformat(),
             "concluir": minutos is None, "instrucao": texto, "fim": _fim(fim), "enviado": None,
             "respostas": 0, "retomadas": 0, "log": []}
    with _lock:
        data = _load()
        old = data.get(agent["sessionId"])
        if old and (_ts(old.get("ate")) or now) > now:  # ajustar: guarda o que já fez
            entry.update(inicio=old["inicio"], enviado=old.get("enviado"), respostas=old.get("respostas", 0),
                         retomadas=old.get("retomadas", 0), log=old.get("log", []))
            if old.get("fim") == entry["fim"]:
                entry.update({k: old[k] for k in ("loopRodadas", "loopVisto", "loopFim") if k in old})
            else:  # pedido novo do fim: ainda não foi
                entry["enviado"] = None
        entry["log"] = (entry["log"] + [{"at": now.isoformat(), "txt": _started(minutos, bool(old))}])[-LOG_KEPT:]
        data[agent["sessionId"]] = entry
        _save(data)
    return entry


def _started(minutos, adjusted):
    quanto = i18n.t("until done") if minutos is None else f"{minutos} min" if minutos < 60 else f"{minutos // 60} h"
    return i18n.t("Adjusted: {time}", time=quanto) if adjusted else i18n.t("Started: {time}", time=quanto)


def stop(session_id):
    with _lock:
        data = _load()
        e = data.pop(session_id, None)
        if e is not None:
            _save(data)
    return e


def get(session_id, now=None):
    """A entrada ativa da sessão, ou None (inclui a que venceu e ainda não foi varrida)."""
    e = _load().get(session_id)
    ate = _ts((e or {}).get("ate"))
    return e if e and ate and ate > _now(now) else None


def sweep(now=None):
    """Tira as que venceram e as devolve, para avisar você."""
    now = _now(now)
    with _lock:
        data = _load()
        gone = [e for e in data.values() if not (_ts(e.get("ate")) and _ts(e["ate"]) > now)]
        if gone:
            for e in gone:
                data.pop(e["sessionId"], None)
            _save(data)
    return gone


def note(session_id, txt, kind=None, now=None, visto=0, fim=None):
    """Registra o que o Jarbas fez de perto. kind "resposta" ou "retomada" conta no resumo; "fim" marca o envio (fim: os pedidos que foram; se você os mudou enquanto iam, os novos ainda faltam);
    "loop" conta a insistência (visto: o último ciclo já relatado); "loopok"/"loopdesiste" encerram o loop."""
    now = _now(now)
    with _lock:
        data = _load()
        e = data.get(session_id)
        if not e:
            return
        e["log"] = (e.get("log", []) + [{"at": now.isoformat(), "txt": str(txt)[:200]}])[-LOG_KEPT:]
        if kind == "resposta":
            e["respostas"] = e.get("respostas", 0) + 1
        elif kind == "retomada":
            e["retomadas"] = e.get("retomadas", 0) + 1
        elif kind == "fim":
            if fim is None or fim == (e.get("fim") or {}):
                e["enviado"] = now.isoformat()
        elif kind == "loop":
            e["loopRodadas"] = e.get("loopRodadas", 0) + 1
            e["loopVisto"] = max(e.get("loopVisto", 0), int(visto or 0))
        elif kind in {"loopok", "loopdesiste"}:
            e["loopFim"] = kind
        _save(data)


def instruction(e):
    return e.get("instrucao") or i18n.t(_SEGUIR)


def step_text(e, proposal):
    """O que vai em cada parada: a sua instrução e o próximo passo que a sessão mesma propôs."""
    prop = " ".join(str(proposal or "").split())
    return i18n.t("{instruction} Next step: {step}", instruction=instruction(e), step=prop) if prop else instruction(e)


def final_message(fim):
    """Os pedidos do fim numa linha só (Enter no meio mandaria pela metade). "" se não pediu nada."""
    fim = fim or {}
    items = []
    if fim.get("testes"):
        items.append(i18n.t("run the tests and show me only failures and the summary"))
    if fim.get("loop"):
        lp = fim["loop"]
        key = ("run the browser validation loop (skill n-loop-validacao-e2e) until {n} clean cycles in a row, max {max}"
               if lp["limpos"] > 1 else
               "run the browser validation loop (skill n-loop-validacao-e2e) until {n} clean cycle in a row, max {max}")
        items.append(i18n.t(key, n=lp["limpos"], max=lp["max"]) + i18n.t(", and end the report with the line “{line}”", line=LOOP_LINHA))
    if fim.get("design"):
        items.append(i18n.t("review the design with the frontend-design skill and fix what you find"))
    if fim.get("clareza"):
        items.append(i18n.t("review clarity and objectivity with the product-designer skill and fix what you find"))
    if not items:
        return ""
    return i18n.t("Goal reached. Before wrapping up, in order: {items}.",
                  items="; ".join(f"{i}) {item}" for i, item in enumerate(items, 1)))


def _report(text):
    """O relatório do loop no texto da sessão. A linha LOOP vale primeiro; senão os blocos "Ciclo: N … Ajuste: …".
    Devolve {"ciclos": [(n, limpo)], "linha": {...} ou None} ou None se o texto não é relatório de loop."""
    text = str(text or "")
    m = re.search(r"LOOP:\s*(\d+)\s*ciclos?[^,\n]*,\s*(\d+)\s*com ajuste[^,\n]*,\s*(\d+)\s*limpos?", text, re.I)
    linha = {"ciclos": int(m[1]), "ajustes": int(m[2]), "limposFim": int(m[3])} if m else None
    ciclos = []
    for b in re.split(r"(?im)^\W*(?:ciclo|cycle)\W*:?\s*(?=\d)", text)[1:]:
        n = re.match(r"(\d+)", b)
        aj = re.search(r"(?im)^\W*(?:ajuste|adjustments?)[\s*_]*:[\s*_]*(.*)$", b)
        if n and aj:
            ciclos.append((int(n[1]), bool(re.match(r"(nenhum|nada|sem ajuste|none|nothing|no adjustments?)\b|[-—–]\s*$", aj[1].strip(" *_").lower()))))
    return {"ciclos": ciclos, "linha": linha} if ciclos or linha else None


def ciclo_limpo(text):
    """O texto da sessão diz que um ciclo de validação terminou sem ajuste? Vale a linha LOOP, "limpos seguidos 1/2" e "Ciclo 118 fechou limpo"."""
    text = str(text or "")
    rep = _report(text)
    if rep and rep["linha"]:
        return rep["linha"]["limposFim"] > 0
    return bool(re.search(r"limpos? seguidos?\W*[1-9]\d*\W{0,4}(?:/|de)\W*\d", text, re.I)
                or re.search(r"\bciclo\W*\d+\W{1,6}(?:(?:fech|termin|conclu|finaliz)\w*\W+)?limpo\b", text, re.I))


def loop_check(e, text):
    """De perto com loop pedido e os pedidos do fim já mandados: o relatório que chegou basta?
    A primeira vez que a sessão diz que acabou, insiste mesmo assim. Depois aceita quando a rodada nova termina com os
    ciclos limpos pedidos e no máximo LOOP_AJUSTES ajuste; sem isso insiste de novo, até LOOP_INSISTE vezes.
    Devolve {"acao": "insistir"|"aceitar"|"desistir", "visto", "resumo"} ou None (não é relatório, ou já encerrou)."""
    lp = (e.get("fim") or {}).get("loop")
    if not lp or not e.get("enviado") or e.get("loopFim"):
        return None
    rep = _report(text)
    if not rep:
        return None
    visto = max([n for n, _ in rep["ciclos"]] + [e.get("loopVisto", 0)])
    novos = [limpo for n, limpo in rep["ciclos"] if n > e.get("loopVisto", 0)]
    if rep["linha"]:
        ajustes, limpos_fim, total = rep["linha"]["ajustes"], rep["linha"]["limposFim"], rep["linha"]["ciclos"]
    else:
        ajustes, total = sum(1 for x in novos if not x), len(novos)
        limpos_fim = next((i for i, x in enumerate(reversed(novos)) if not x), len(novos))
    resumo = i18n.t("{total} cycles, {adjusted} with adjustments, {clean} clean at the end", total=total, adjusted=ajustes, clean=limpos_fim)
    rodadas = e.get("loopRodadas", 0)
    if rodadas and limpos_fim >= lp["limpos"] and ajustes <= LOOP_AJUSTES:
        return {"acao": "aceitar", "visto": visto, "resumo": resumo}
    if rodadas >= LOOP_INSISTE:
        return {"acao": "desistir", "visto": visto, "resumo": resumo}
    return {"acao": "insistir", "visto": visto, "resumo": resumo}


def insist_text(e, check):
    """Mais uma rodada do loop, numa linha."""
    lp = e["fim"]["loop"]
    feito = i18n.t("The last round gave {summary}. ", summary=check["resumo"]) if e.get("loopRodadas") else ""
    return feito + i18n.t("Not done yet: run one more round of the browser validation loop (skill n-loop-validacao-e2e), "
                          "focusing on what you have not tested yet, until {n} clean cycles in a row, max {max}, "
                          "and end the report with the line “{line}”.", n=lp["limpos"], max=lp["max"], line=LOOP_LINHA)


def public(e, now=None):
    """O que o app mostra."""
    now = _now(now)
    left = max(0, int((_ts(e["ate"]) - now).total_seconds() // 60))
    return {"ate": e["ate"], "inicio": e["inicio"], "restanteMin": left, "concluir": e.get("concluir", False),
            "instrucao": e.get("instrucao", ""), "fim": e.get("fim") or {}, "enviado": e.get("enviado"),
            "respostas": e.get("respostas", 0), "retomadas": e.get("retomadas", 0),
            "loopRodadas": e.get("loopRodadas", 0), "loopFim": e.get("loopFim"),
            "mensagemFim": final_message(e.get("fim")), "log": list(reversed(e.get("log", [])))[:8]}
