"""Cota semanal: lida na barra de status de uma sessão ("Week 45%"), a cada 10 min. Alta → o Jarbas segura o que faz sozinho."""
import os
import re
import time

from . import ajustes, i18n, sessions, terminal

EVERY_S = 600
BAR_LINES = 4
WEEK = re.compile(r"\bWeek\s+(\d{1,3})%(?:\s*↺\s*((?:\d+[dhm])+)(?![\ddhm]*…))?")  # "↺ 16…" (barra cortada): só a %
UNIT = {"d": 1440, "h": 60, "m": 1}


def _left(text):
    """ "3d15h" -> minutos até zerar; sem o ↺ conta como infinito."""
    return sum(int(n) * UNIT[u] for n, u in re.findall(r"(\d+)([dhm])", text or "")) if text else float("inf")
_last = {"at": 0.0, "value": None}


def _active(agent):
    """Quando a sessão escreveu por último no transcript (a barra se redesenha a cada resposta); 0 se não souber."""
    try:
        p = sessions.transcript_path(agent["sessionId"]) if agent.get("sessionId") else None
        return os.path.getmtime(p) if p else 0
    except OSError:
        return 0


def read(agents, find=None, screen=None, now=None, active=None):
    """{"weekly": N, "renova": minutos} da barra de status mais recente. A barra só se redesenha com atividade, então a de uma sessão parada
    mostra um número velho, até de outra conta (trocou de login: as paradas seguem com o número da antiga). Vale a barra
    da sessão que respondeu por último; empate: a que falta menos para zerar (↺). Se ela veio cortada, sem o ↺, a hora de
    zerar vem de outra barra da mesma semana. None se nenhuma mostra."""
    now = now or time.monotonic()
    if _last["at"] and now - _last["at"] < EVERY_S:
        return _last["value"]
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
            bars.append((-active(a), _left(m[1]), -int(m[0])))  # a que respondeu por último; depois menos tempo para zerar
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
