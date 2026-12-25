"""Cota semanal: lida na barra de status de uma sessão ("Week 45%"), a cada 10 min. Alta → o Jarbas segura o que faz sozinho."""
import os
import re
import time
from datetime import datetime

from . import ajustes, i18n, sessions, terminal

EVERY_S = 600
BAR_LINES = 4
WEEK = re.compile(r"\bWeek\s+(\d{1,3})%(?:\s*↺\s*((?:\d+[dhm])+)(?![\ddhm]*…))?")  # "↺ 16…" (barra cortada): só a %
UNIT = {"d": 1440, "h": 60, "m": 1}


def _left(text):
    """ "3d15h" -> minutos até zerar; sem o ↺ conta como infinito."""
    return sum(int(n) * UNIT[u] for n, u in re.findall(r"(\d+)([dhm])", text or "")) if text else float("inf")
_last = {"at": 0.0, "value": None}
_vista = {}  # sessão -> (barra, quando foi vista assim pela primeira vez)


def _active(agent):
    """Quando a sessão respondeu por último (a barra se redesenha a cada resposta); 0 se não souber. A data do arquivo não serve:
    o Claude Code grava metadados em sessão parada, e a barra velha dela passaria na frente."""
    try:
        p = sessions.transcript_path(agent["sessionId"]) if agent.get("sessionId") else None
        ats = [e["timestamp"] for e in sessions._tail_entries(p) if e.get("type") in {"assistant", "user"} and e.get("timestamp")] if p else []
        return datetime.fromisoformat(max(ats).replace("Z", "+00:00")).timestamp() if ats else 0
    except (OSError, ValueError):
        return 0


def _touched(agent):
    """A última vez em que algo mexeu no transcript: a barra às vezes se redesenha sem resposta, então só vence depois disso."""
    try:
        p = sessions.transcript_path(agent["sessionId"]) if agent.get("sessionId") else None
        return os.path.getmtime(p) if p else 0
    except OSError:
        return 0


def read(agents, find=None, screen=None, now=None, active=None, clock=None):
    """{"weekly": N, "renova": minutos} da barra de status mais recente. A barra só se redesenha com atividade, então a de uma sessão parada
    mostra um número velho, até de outra conta (trocou de login: as paradas seguem com o número da antiga). Vale a barra
    da sessão que respondeu por último; empate: a que falta menos para zerar (↺). Se ela veio cortada, sem o ↺, a hora de
    zerar vem de outra barra da mesma semana. Barra que já passou da hora de zerar é da semana anterior: não conta.
    None se nenhuma mostra."""
    now = now or time.monotonic()
    if _last["at"] and now - _last["at"] < EVERY_S:
        return _last["value"]
    clock = clock or (time.time() if active is None else None)
    touched = active or _touched
    find, screen, active = find or terminal.find, screen or terminal.screen, active or _active
    bars = []
    for a in agents:
        try:
            t = find(a.get("pid")) if a.get("pid") else None
            # só a barra de status, no rodapé: o texto da sessão acima pode conter "Week N%" (não é confiável)
            tail = "\n".join(terminal.plain(screen(t)).rstrip().split("\n")[-BAR_LINES:]) if t else ""
            m = (WEEK.findall(tail) or [None])[-1]
        except Exception:
            m = None
        if m:
            quando, tocada, falta = active(a), touched(a), _left(m[1])
            if clock:  # o prazo conta de quando a barra apareceu assim: o toque no arquivo não a redesenha, e ela se redesenha sem toque
                quem = a.get("sessionId") or a.get("pid")
                if _vista.get(quem, ("",))[0] != "".join(m):
                    _vista[quem] = ("".join(m), clock if quem in _vista else min(tocada, clock))
                tocada = _vista[quem][1]
            if clock and tocada and clock - tocada >= falta * 60:
                continue
            bars.append((-quando, falta, -int(m[0])))  # a que respondeu por último; depois menos tempo para zerar
    value = None
    if bars:
        bars.sort()
        _, left, week = bars[0]
        if left == float("inf"):
            # a % só sobe na semana: barra com % maior é de outra conta ou de outra semana. A contagem só desce: a menor é a mais nova
            left = min(b[1] for b in bars if b[2] >= week)
        value = {"weekly": -week, **({"renova": left} if left != float("inf") else {})}
    _last.update(at=now, value=value)
    return value


CLOSE_LIMIT = 95  # de perto: só para acima disso (ou do limite de Ajustes, se for maior)


def held(quota, close=False):
    """O motivo para segurar o automático, ou "". close: sessão acompanhada de perto."""
    w, limit = (quota or {}).get("weekly", 0), ajustes.get("cota")
    if close and limit < CLOSE_LIMIT:
        return i18n.t("weekly quota at {w}% (watching closely only above {limit}%)", w=w, limit=CLOSE_LIMIT) if w > CLOSE_LIMIT else ""
    if quota and w >= limit:
        return i18n.t("weekly quota at {w}% (limit {limit}%)", w=w, limit=limit)
    return ""
