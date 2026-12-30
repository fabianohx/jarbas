"""API HTTP e app: /api/state (retrato), /api/events (SSE com o retrato a cada mudança) e o build do app."""
import json
import urllib.parse
import mimetypes
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import ajustes, alive, ask, botia, bots, missao, skills, i18n, permissao, answer, aprender, artifacts, public, browser, classify, decide, deperto, goals, login, pedidos, preview, push, quota, regras, revisao, scope, servers, sessions, sessionview, summary, terminal, uso, validate
from .state import _read as read_turn, build_state

REFRESH_S = 10
LOCAL_HOSTS = {"jarbas.localhost", "localhost", "127.0.0.1"}
_refresh_now = threading.Event()
HEARTBEAT_S = 20
DIST = Path(__file__).resolve().parent.parent / "app" / "dist"
mimetypes.add_type("application/manifest+json", ".webmanifest")
HOST = socket.gethostname().split(".")[0].lower()

_snapshot = {"generatedAt": None, "pending": [], "decided": [], "sessions": [], "errors": [], "warming": True, "host": HOST}
_version = 0
_built_from = 0.0  # quando começou a última volta que terminou (monotonic): o Reavaliar espera uma que começou depois dele
REEVAL_WAIT_S = 60
_cond = threading.Condition()


def _content(snap):
    """O que importa para o app: sem o carimbo de hora, que muda a cada rodada."""
    return json.dumps({k: v for k, v in snap.items() if k != "generatedAt"}, sort_keys=True, ensure_ascii=False)


def _drop_pending(match):
    """"Dispensar": o card sai da tela na hora, sem esperar a próxima leitura das sessões (que leva minutos)."""
    global _snapshot, _version
    with _cond:
        keep = [p for p in _snapshot.get("pending", []) if not match(p)]
        if len(keep) != len(_snapshot.get("pending", [])):
            _snapshot = {**_snapshot, "pending": keep}
            _version += 1
            _cond.notify_all()


def _notify(pending):
    try:
        for p, results in push.notify_new(pending):
            got = ", ".join(f"{r['device'] or 'aparelho'}={r['status']}" for r in results or []) or "nenhum aparelho ativo"
            print(f"jarbasd: aviso de {p['name']}: {got}", flush=True)
    except Exception as exc:
        print(f"jarbasd: falha ao avisar: {exc}", file=sys.stderr, flush=True)


_retrying = set()
_retry_lock = threading.Lock()


def _retry(due, gave_up):
    """Erro de conexão: digita "continua" (uma sessão por vez) ou, no teto, avisa você no celular."""
    for s in due:
        with _retry_lock:
            if s["sessionId"] in _retrying:
                continue
            _retrying.add(s["sessionId"])
        try:
            row = decide.retry(s)
            if row:
                print(f"jarbasd: retomei {s['name']}: {'ok' if row['ok'] else row.get('error')}", flush=True)
            if row and not row["ok"]:  # não deu para digitar: fica com você, e você precisa saber
                push.send_all({"title": s["name"], "body": i18n.t("The connection dropped and I could not resume: {error}", error=row.get("error")),
                               "tag": s["sessionId"], "url": "/"})
        except Exception as exc:
            print(f"jarbasd: falha ao retomar {s['name']}: {exc}", file=sys.stderr, flush=True)
        finally:
            with _retry_lock:
                _retrying.discard(s["sessionId"])
    for s in gave_up:
        row = decide.give_up(s)
        if row:
            results = push.send_all({"title": s["name"], "body": i18n.t("The connection dropped again. {error}", error=row["error"]),
                                     "tag": s["sessionId"], "url": "/"})
            print(f"jarbasd: desisti de retomar {s['name']}; aviso: {results}", flush=True)
    if due or gave_up:
        _refresh_now.set()


def _avisa_fim(p, row):
    """De perto: chegou no que é seu, e os pedidos do fim entraram mesmo."""
    if row and row["ok"] and row.get("what") == "deperto-fim":
        push.send_all({"title": p["name"], "body": i18n.t("Close watch: only your part is left. I sent the closing requests; I'll tell you on the card when it stops."),
                       "tag": p["sessionId"], "url": f"/?open={p['sessionId']}"})


def _answer_auto(items):
    """Responder sozinho: o prazo de 1 min venceu sem você cancelar."""
    for p in items:
        with _retry_lock:
            if p["sessionId"] in _retrying:
                continue
            _retrying.add(p["sessionId"])
        try:
            row = decide.answer_auto(p)
            if row:
                print(f"jarbasd: respondi {p['name']} com {row['answer']!r}: {'ok' if row['ok'] else row.get('error')}", flush=True)
            if row and not row["ok"] and not row.get("again"):  # passageiro: tenta de novo e só avisa se esgotar
                push.send_all({"title": p["name"], "body": i18n.t("I could not answer on my own: {error}", error=row.get("error")),
                               "tag": p["sessionId"], "url": f"/?open={p['sessionId']}"})
            _avisa_fim(p, row)
        except Exception as exc:
            print(f"jarbasd: falha ao responder {p['name']}: {exc}", file=sys.stderr, flush=True)
        finally:
            with _retry_lock:
                _retrying.discard(p["sessionId"])
    _refresh_now.set()


def _redo(items, gave_up):
    """Resposta ou passo que não pegou por motivo passageiro: tenta de novo; esgotou, avisa você no celular."""
    for p in gave_up:  # antes das tentativas: uma sessão lenta ali faria a próxima volta desistir (e avisar) de novo
        row = decide.redo_give_up(p)
        if row:
            push.send_all({"title": p["name"], "body": row["error"], "tag": p["sessionId"], "url": f"/?open={p['sessionId']}"})
            print(f"jarbasd: desisti em {p['name']}: {row['error']}", flush=True)
    for p in items:
        with _retry_lock:
            if p["sessionId"] in _retrying:
                continue
            _retrying.add(p["sessionId"])
        try:
            row = decide.redo(p)
            if row:
                print(f"jarbasd: tentei de novo em {p['name']} ({row['tentativa']}): {'ok' if row['ok'] else row.get('error')}", flush=True)
            _avisa_fim(p, row)
            if row and not row["ok"] and not row.get("again") and (row.get("avisa") or not row.get("largou")):  # esta não se repete: fica com você
                push.send_all({"title": p["name"], "body": i18n.t("I could not answer on my own: {error}", error=row.get("error")),
                               "tag": p["sessionId"], "url": f"/?open={p['sessionId']}"})
        except Exception as exc:
            print(f"jarbasd: falha ao tentar de novo em {p['name']}: {exc}", file=sys.stderr, flush=True)
        finally:
            with _retry_lock:
                _retrying.discard(p["sessionId"])
    _refresh_now.set()


def _login(items):
    """Login de teste: a sessão pediu para você entrar numa tela local e a extensão do Jarbas está ligada."""
    for p in items:
        with _retry_lock:
            if p["sessionId"] in _retrying:
                continue
            _retrying.add(p["sessionId"])
        try:
            row = decide.login_now(p)
            if row:
                print(f"jarbasd: login de {p['name']} em {row['host']}: {'ok' if row['ok'] else row.get('error')}", flush=True)
            if row and not row["ok"]:
                push.send_all({"title": p["name"], "body": i18n.t("I could not log in on my own: {error}", error=row.get("error")),
                               "tag": p["sessionId"], "url": f"/?open={p['sessionId']}"})
        except Exception as exc:
            print(f"jarbasd: falha no login de {p['name']}: {exc}", file=sys.stderr, flush=True)
        finally:
            with _retry_lock:
                _retrying.discard(p["sessionId"])
    _refresh_now.set()


def _reeval_note(snap, sid):
    """O que o Jarbas fez com a leitura nova: vai responder, deixou com você (e por quê) ou não há o que fazer."""
    s = next((x for x in snap.get("sessions", []) if x["sessionId"] == sid), None) or {}
    p = next((x for x in snap.get("pending", []) if x["sessionId"] == sid), None)
    if not p:
        line = s.get("line") or ""
        return i18n.t("Reread: {state}{line}. Nothing to answer right now.", state=s.get("state") or i18n.t("nothing new"), line=" · " + line.rstrip(".") if line else "")
    if (p.get("login") or {}).get("doing"):
        return p["login"]["doing"] + "."
    if p.get("autoAnswer"):
        return i18n.t("Reread and I will answer: “{answer}”.", answer=p["autoAnswer"][:160])
    if p.get("redoAt") and decide.proposals({"pending": [p]}):
        return i18n.t("Reread. The answer did not get in before; I will try again in a moment.")
    on = {x["sessionId"] for x in snap.get("sessions", []) if x.get("auto")}
    why = p.get("autoHeld") or decide.why_not(p, on, quota.held(snap.get("quota")))
    return i18n.t("Reread: “{question}”. Left to you: {why}.", question=p.get("question") or "", why=why or i18n.t("there is no safe answer"))


def _review():
    try:
        revisao.run(stats_fn=decide.rule_stats, push_fn=push.send_all)
    except Exception as exc:  # noqa: BLE001 — o Sonnet ou a mineração falharam: amanhã tenta de novo, o aviso fica
        revisao.mark(erro=str(exc)[:200])
        print(f"revisao: {exc}", file=sys.stderr)
    _refresh_now.set()


_faxina_lock = threading.Lock()


def _faxina_abas(snap):
    """Fecha as abas do navegador que já não servem (sessão que acabou, ciclo que terminou bem, sem uso); uma por vez."""
    if not _faxina_lock.acquire(blocking=False):
        return
    try:
        for s in snap.get("sessions") or []:
            if s.get("cicloLimpo"):
                browser.terminou(s["sessionId"], s.get("since"))
        for m in missao.todas():
            if m["estado"] == "pronta":
                browser.terminou(m.get("sessionId"), m.get("pronta"))
        browser.faxina()
    except browser.Failed as exc:
        print(f"faxina das abas: {exc}", file=sys.stderr)
    finally:
        _faxina_lock.release()


def _refresh_forever():
    global _snapshot, _version, _built_from
    missao.on_change = _refresh_now.set
    missao.on_call = lambda m, text: threading.Thread(target=push.send_all, args=({"title": m["nome"], "tag": "missao-" + m["id"], "url": f"/#/missao/{m['id']}", "body": text.replace("**", "").replace("`", "")[:300]},), daemon=True).start()
    missao.retomar()
    pedidos.retomar()
    bots.on_done = _refresh_now.set  # o bot terminou: a resposta dele entra na próxima volta
    while True:
        begin = time.monotonic()
        try:
            alive.beat()
            snap = {**build_state(), "host": HOST}
            retry_on = snap.get("scope", {}).get("retry", False)
            new = decide.record(snap, retry=retry_on)  # sombra: só registra o que o Jarbas responderia
            decide.record_skips(snap)  # e por que deixou com você o que não responderia
            if decide.promote_rules():  # instrução que você confirmou 3 vezes passa a valer na próxima volta
                _refresh_now.set()
            due, gave_up = decide.retry_due(snap, retry_on)
            fila = {e["sessionId"] for e in pedidos.queued()}
            due = [s for s in due if s["sessionId"] not in fila]  # o seu pedido na fila já retoma a sessão
            if due or gave_up:
                threading.Thread(target=_retry, args=(due, gave_up), daemon=True).start()
            answer_now = decide.schedule(snap)  # marca "vou responder X" nos cards; devolve os que venceram
            for p in decide.trocadas(snap):
                threading.Thread(target=push.send_all, args=(push.message_for(p),), daemon=True).start()
            if answer_now:
                threading.Thread(target=_answer_auto, args=(answer_now,), daemon=True).start()
            for e in deperto.sweep():  # acabou o tempo de perto: volta ao nível de antes e avisa
                threading.Thread(target=push.send_all, args=({"title": e.get("name") or "Jarbas", "tag": e["sessionId"],
                                 "url": f"/?open={e['sessionId']}", "body": i18n.t("Close watch time is up. I went back to the previous level.")},),
                                 daemon=True).start()
                _refresh_now.set()
            try:
                artifacts.sync()  # o Claude editou o .html de um artefato sem republicar: vira a próxima versão
            except Exception as exc:  # noqa: BLE001 — artefato nunca derruba a volta
                print(f"artifacts.sync: {exc}", file=sys.stderr)
            missao.tick(_agents(fresh=missao.digitando()), read_turn, hold=quota.held(snap.get("quota")), fator=(snap.get("uso") or {}).get("fator"))
            if (fila or pedidos.queued()) and not _snapshot.get("warming"):  # logo ao subir ainda não há foto: fica para a próxima volta
                threading.Thread(target=_deliver_queue, daemon=True).start()
            if any(e.get("status") == "trabalhando" for e in pedidos.acomp()):
                threading.Thread(target=_check_done, daemon=True).start()
            redo_now, redo_out = decide.redo_due(snap)  # o que não pegou: tenta de novo até conseguir ou esgotar
            if redo_now or redo_out:
                threading.Thread(target=_redo, args=(redo_now, redo_out), daemon=True).start()
            login_now = decide.logins(snap)
            if login_now:
                threading.Thread(target=_login, args=(login_now,), daemon=True).start()
            if new:
                snap["decided"] = [{**d, "reply": None, "verdict": "pendente"} for d in reversed(new)] + snap["decided"]
            if revisao.due() and i18n.known() and not (snap.get("scope") or {}).get("paused"):  # revisão diária: com o idioma já conhecido; marca antes, para não rodar duas vezes
                revisao.mark()
                threading.Thread(target=_review, daemon=True).start()
            if summary.due():
                summary.mark()
                threading.Thread(target=push.send_all, args=({"title": i18n.t("Daily summary"), "body": summary.text(snap), "tag": "resumo", "url": "/"},),
                                 daemon=True).start()
            threading.Thread(target=_faxina_abas, args=(snap,), daemon=True).start()
            uso.refresh(on_done=_refresh_now.set)  # quanto da semana é de cada bot
            quota_now = snap.get("quota") or {}
            if decide.quota_crossed(quota_now):
                threading.Thread(target=push.send_all, args=({"title": "Jarbas", "tag": "cota", "url": "/",
                                 "body": i18n.t("Weekly quota at {pct}%: I held back what I do on my own. Answers and next steps are left to you.", pct=quota_now["weekly"])},),
                                 daemon=True).start()
            quiet = [p for p in snap["pending"]  # próximo passo, contexto e fechamento não avisam; travou e círculos sim
                     if p.get("source") not in {"proximo", "contexto", "fechamento"} or p.get("stuck")]
            threading.Thread(target=_notify, args=(quiet,), daemon=True).start()
            with _cond:
                changed = _content(snap) != _content(_snapshot)
                _snapshot = snap
                if changed:
                    _version += 1
                _built_from = begin
                _cond.notify_all()
        except Exception as exc:
            print(f"jarbasd: falha ao montar o estado: {exc}", file=sys.stderr, flush=True)
        _refresh_now.wait(REFRESH_S)
        _refresh_now.clear()


def _deliver(agent, text):
    """Digita um pedido seu na sessão (o mesmo caminho do "Mandar" da tela da sessão) e devolve a hora de antes do Enter.
    Levanta answer.Refused só se não entrou: Enter dado e sessão lenta para registrar conta como entregue (mandar de novo dobraria)."""
    sid = agent["sessionId"]
    with _cond:
        row = next((s for s in _snapshot.get("sessions", []) if s["sessionId"] == sid), None)
        open_p = next((p for p in _snapshot.get("pending", []) if p["sessionId"] == sid), None)
    if not row:
        raise answer.Refused(i18n.t("That session left the list. Refresh the screen."))
    if open_p and open_p.get("source") == "ask":
        raise answer.Refused(i18n.t("That session has an options dialog open. Answer it first."), "ocupada")
    if open_p and not (open_p.get("source") in {"texto", "proximo", "circulo", "contexto", "fechamento", "regra"} and open_p.get("answerable")):
        raise answer.Refused(i18n.t("That session is waiting for something in the terminal (a permission, for example). Answer there."), "ocupada")
    item = {"sessionId": sid, "name": row["name"], "since": row.get("since"), "answerable": True, "source": "texto", "options": []}
    antes = time.time()
    try:
        answer.send(item, agent, text=text, missao=sid in missao.sessoes())  # pedido seu na tela da missão: o nível da sessão não se aplica
    except answer.Refused as exc:
        if exc.code != "enviado":
            raise
    missao.recebeu(sid)
    return antes


_NO_AR = time.monotonic()
SO_LEITURA = {"/api/session", "/api/session/screen", "/api/tela", "/api/validation/shot", "/api/ask/plan"}
_pedidos_feitos = {}  # id do pedido do app -> (hora, Future com a resposta), por 10 min: a conexão que cai depois de o pedido chegar não o faz duas vezes
_pedidos_lock = threading.Lock()


def _pedido_unico(chave):
    """(é a primeira vez, o Future da resposta). A repetição espera e recebe a mesma resposta."""
    with _pedidos_lock:
        if chave in _pedidos_feitos:
            return False, _pedidos_feitos[chave][1]
        for velho, (quando, fut) in list(_pedidos_feitos.items()):
            if time.monotonic() - quando < 600:
                break
            if fut.done():
                del _pedidos_feitos[velho]
        fut = Future()
        _pedidos_feitos[chave] = time.monotonic(), fut
        return True, fut


_queue_lock = threading.Lock()
_STOPPED = {"idle", "waiting"}  # sessão parada: o pedido entra agora; trabalhando, vai para a fila


def _foto_velha(sid):
    """A tela ainda mostra o turno de antes (a foto nova sai no fim da volta): o envio seria recusado, e um diálogo novo passaria despercebido."""
    with _cond:
        row = next((s for s in _snapshot.get("sessions", []) if s["sessionId"] == sid), None)
    turn = read_turn(sid)
    return bool(row and turn) and row.get("since") != sessions.turn_since(turn)


def _deliver_queue():
    """Pedidos que esperavam a sessão parar: um por sessão a cada volta, só com ela parada."""
    if not _queue_lock.acquire(blocking=False):
        return
    try:
        by_id = {a.get("sessionId"): a for a in _agents(fresh=True)}  # digita: lê na hora (o 2º pedido não cai em cima do 1º)
        done = set()
        for e in pedidos.queued():
            agent = by_id.get(e["sessionId"])
            if agent and agent.get("status") not in _STOPPED:
                pedidos.esperando(e["id"], None)  # voltou a trabalhar: o motivo da outra parada não vale mais
                continue
            if e["sessionId"] in done:
                continue
            done.add(e["sessionId"])
            entry = {k: v for k, v in e.items() if k not in ("queuedAt", "espera", "tentou")}
            antes = e.get("tentou")
            try:
                if not agent:
                    raise answer.Refused(i18n.t("The session closed before it stopped."))
                if _foto_velha(e["sessionId"]):
                    continue
                if antes and answer.chegou(e["sessionId"], datetime.fromtimestamp(antes["at"], timezone.utc).isoformat(), e["text"]):
                    _entrou(entry, agent, antes["at"])  # entrou depois, pelo Jarbas ou pelo seu Enter: não vai de novo
                    continue
                if antes and antes["duvida"]:
                    raise answer.Refused(i18n.t("Jarbas restarted while writing in the session, and the text may not have gone in. Check the terminal."), "digitado")
                pedidos.tentou(e["id"], True)  # antes de digitar: se o Jarbas cair no meio, não digita de novo
                missao.avulso(e["sessionId"], e["text"])
                _entrou(entry, agent, _deliver(agent, e["text"]))
            except answer.Refused as exc:
                pedidos.tentou(e["id"], False)
                agora = agent and exc.code != "digitado" and next((a for a in _agents(fresh=True) if a.get("sessionId") == e["sessionId"]), None)
                if agora and agora.get("status") not in _STOPPED:
                    continue  # voltou a trabalhar no meio: tenta na próxima. O que já foi digitado nunca volta: iria duas vezes
                if exc.code in {"ocupada", "caixa", "vazia"}:
                    if pedidos.esperando(e["id"], str(exc)) and exc.code != "ocupada":  # a pergunta aberta já tem o aviso dela
                        _avisa_pedido(entry, i18n.t("Your fix request is waiting: {error}", error=str(exc)))
                    continue  # parou perguntando algo, ou tem texto na caixa: entra quando você resolver
                pedidos.log({**entry, "ok": False, "error": str(exc)})
                _nao_entrou(entry, str(exc))
            except Exception as exc:  # noqa: BLE001 — terminal que não respondeu: este fica para a próxima volta e os outros seguem
                pedidos.tentou(e["id"], False)  # depois de digitar nada sobe como exceção: parou antes
                print(f"jarbasd: falha ao entregar pedido da fila: {exc}", file=sys.stderr, flush=True)
                continue
            pedidos.unqueue(e["id"])
            _refresh_now.set()
    finally:
        _queue_lock.release()


def _entrou(entry, agent, quando):
    pedidos.unqueue(entry["id"])  # primeiro: nada daqui para baixo pode mandá-lo de novo
    _sent({**entry, "name": agent.get("name") or entry.get("name")}, quando)  # o nome de agora (a sessão pode ter sido renomeada)
    pedidos.log({**entry, "ok": True, "late": True})
    _refresh_now.set()


def _nao_entrou(entry, erro):
    """O pedido saiu da fila sem entrar na sessão: avisa você; o "não ficou" volta para conferir, com o que você escreveu."""
    if (entry.get("track") or {}).get("id"):
        pedidos.acomp_set(entry["track"]["id"], status="conferir", naoFoi=erro, falta=entry.get("falta"))
    _avisa_pedido(entry, i18n.t("Your fix request did not go in: {error}", error=erro))


def _avisa_pedido(entry, texto):
    threading.Thread(target=push.send_all, args=({"title": entry.get("name") or "Jarbas", "tag": "pedido-fila", "url": "/#/servidores",
                     "body": texto[:300]},), daemon=True).start()


pedidos.on_expire = _nao_entrou


def _sent(entry, quando):
    """O pedido entrou na sessão: passa a ser acompanhado até você conferir."""
    missao.recebeu(entry["sessionId"])  # de novo aqui: pode ter entrado antes de o Jarbas reiniciar
    if entry.get("track"):
        pedidos.track({**entry["track"], "sessionId": entry["sessionId"], "name": entry.get("name")}, quando)


def _hand(entry, agent):
    """Entrega agora (sessão parada) ou põe na fila (trabalhando) → (status, resposta)."""
    parada = agent.get("status") in _STOPPED
    antes = next((e for e in pedidos.queued() if e["sessionId"] == entry["sessionId"]), None)
    if not parada or antes:  # o que já espera entra antes
        e = pedidos.enqueue(entry)
        return 200, {"ok": True, "queued": True, "atras": parada, "motivo": parada and (antes.get("espera") or {}).get("erro") or "", "id": e["id"], "session": agent.get("name"), "prints": entry.get("prints") or {}}
    try:
        missao.avulso(entry["sessionId"], entry["text"])
        quando = _deliver(agent, entry["text"])
    except answer.Refused as exc:
        pedidos.log({**entry, "ok": False, "error": str(exc)})
        return 409, {"error": str(exc), "prints": entry.get("prints") or {}}
    _sent(entry, quando)
    pedidos.log({**entry, "ok": True})
    _refresh_now.set()
    return 200, {"ok": True, "session": agent.get("name"), "prints": entry.get("prints") or {}}


def _points(body):
    """O pedido novo traz points [{text, element, ponto}]; o de antes, um texto, um elemento e shots.ponto."""
    pts = body.get("points")
    if isinstance(pts, list) and pts:
        return [{"text": p.get("text"), "element": p.get("element") if isinstance(p.get("element"), dict) else {}, "ponto": p.get("ponto")}
                for p in pts if isinstance(p, dict)]
    return [{"text": body.get("text"), "element": body.get("element") or {}, "ponto": (body.get("shots") or {}).get("ponto")}]


def _ref(ref, paths):
    """"Deveria ficar assim": um artefato do Jarbas (o .html dele) ou o print que você anexou."""
    if ref.get("artifact"):
        meta = artifacts._meta(str(ref["artifact"]))
        if not meta or not meta.get("source"):
            raise ValueError(i18n.t("That mockup no longer exists."))
        path = artifacts.main_path(meta["source"])
        if not path:
            raise ValueError(i18n.t("That mockup no longer exists."))
        return {"title": meta.get("title") or "mockup", "path": path}
    return {"path": paths["ref"]} if paths.get("ref") else None


def pedido(body, agents):
    """Um pedido de correção na tela (do app ou do painel da extensão) → (status, resposta).
    {server|url, sessionId?, points:[{text, element, ponto}] | text+element+shots.ponto, tela|shots.tela, errors?, ref?:{artifact}|{image}}"""
    name = str(body.get("server") or "")
    srv = servers.find(name) if name else servers.by_url(body.get("url"))
    if not srv:
        return 409, {"error": i18n.t("That screen does not belong to any of the listed servers.")}
    url = str(body.get("url") or "")
    if servers.by_url(url, [srv]) is None:
        url = srv["url"]
    sid = body.get("sessionId")
    if sid:
        agent = next((a for a in agents if a.get("sessionId") == sid), None)
        if not agent:
            return 409, {"error": i18n.t("That session is no longer open.")}
        cur = servers.session_for(srv["name"], agents)
        if not cur or cur.get("sessionId") != sid:
            servers.bind(srv["name"], agent)  # você escolheu: vale para os próximos pedidos desse servidor
    else:
        agent = servers.session_for(srv["name"], agents)
        if not agent:
            return 409, {"error": i18n.t("Choose the session that receives this server's requests."), "choose": True}
    pts = _points(body)
    many = len(pts) > 1
    key = lambda i: f"ponto-{i}" if many else "ponto"  # noqa: E731
    ref = body.get("ref") if isinstance(body.get("ref"), dict) else {}
    errors = body.get("errors") if isinstance(body.get("errors"), list) else []
    try:
        if len(pts) > 12:
            raise ValueError(i18n.t("At most 12 points per request."))
        raw = {key(i): p["ponto"] for i, p in enumerate(pts, 1) if p.get("ponto")}
        raw.update(tela=body.get("tela") or (body.get("shots") or {}).get("tela"), ref=ref.get("image"))
        paths = pedidos.save_shots(raw)
        refp = _ref(ref, paths)
        text = (pedidos.compose_many(pts, url, paths, errors, refp) if many
                else pedidos.compose(pts[0]["text"], url, pts[0]["element"], paths, errors, refp))
    except ValueError as exc:
        return 400, {"error": str(exc)}
    notes = [" ".join(str(p.get("text") or "").split()) for p in pts]
    resumo = (notes[0] if not many else i18n.t("{n} points: ", n=len(pts)) + " · ".join(notes))[:300]
    track = {"server": srv["name"], "url": url, "pedido": resumo, "tela": paths.get("tela"), "round": 1,
             "points": [{"text": n[:300], "selector": str(p["element"].get("selector") or "")[:400], "frame": bool(p["element"].get("frame")),
                         "antes": paths.get(key(i))} for i, (p, n) in enumerate(zip(pts, notes), 1)]}
    entry = {"sessionId": agent["sessionId"], "name": agent.get("name"), "server": srv["name"], "url": url,
             "pedido": resumo, "prints": paths, "text": text, "track": track}
    return _hand(entry, agent)


def conferir(body, agents):
    """Você conferiu o antes e depois: {id, ok: true} fecha; {id, ok: false, text} manda o que falta para a mesma sessão."""
    e = pedidos.acomp_get(str(body.get("id") or ""))
    if not e:
        return 404, {"error": i18n.t("That request is no longer in the list.")}
    if body.get("ok") is True:
        pedidos.acomp_set(e["id"], status="ok", okAt=time.time(), naoFoi=None, falta=None)
        _refresh_now.set()
        return 200, {"ok": True}
    if e.get("status") not in {"conferir", "ok"}:
        return 409, {"error": i18n.t("That request is still with the session.")}
    agent = next((a for a in agents if a.get("sessionId") == e["sessionId"]), None)
    if not agent:
        return 409, {"error": i18n.t("That request's session closed.")}
    try:
        text = pedidos.compose_again(e, body.get("text"))
    except ValueError as exc:
        return 400, {"error": str(exc)}
    t = {**pedidos.again(e), "pedido": " ".join(str(body.get("text") or "").split())[:300]}
    entry = {"sessionId": e["sessionId"], "name": agent.get("name"), "server": e.get("server"), "url": e.get("url"),
             "pedido": t["pedido"], "prints": {}, "text": text, "track": t, "falta": str(body.get("text") or "").strip()[:700]}
    code, out = _hand(entry, agent)
    if out.get("queued"):
        pedidos.acomp_set(e["id"], status="fila", naoFoi=None, falta=None)
    return code, out


_acomp_lock = threading.Lock()
_RECT_JS = """const el = document.querySelector(%s); if (!el) return null;
el.scrollIntoView({block: 'center', inline: 'center'}); await new Promise((r) => setTimeout(r, 350));
const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) return null;
return {x: r.x, y: r.y, w: r.width, h: r.height, vw: innerWidth, vh: innerHeight}"""


def _region(r, vw, vh, pad=12):
    """O recorte de um elemento (x, y, w, h de CSS) com folga, dentro da janela; None se ficar pequeno demais."""
    box = [max(0, int(r.get("x", 0) - pad)), max(0, int(r.get("y", 0) - pad)),
           min(vw, int(r.get("x", 0) + r.get("w", 0) + pad + 1)), min(vh, int(r.get("y", 0) + r.get("h", 0) + pad + 1))]
    return box if box[2] - box[0] >= 4 and box[3] - box[1] >= 4 else None


def _after_shots(e):
    """O "depois": recarrega a tela do pedido na aba da tela ao vivo e tira o print de cada ponto pelo mesmo seletor."""
    srv = servers.find(e.get("server") or "")
    if not srv or not srv.get("url"):
        raise browser.Failed(i18n.t("The server went offline; I could not take the after shot."))
    owner = f"tela:{e['server']}"
    tab = browser.owned(owner) or browser.open_for(srv["url"], owner, timeout=40, go=False)["tab"]
    url = e.get("url") or srv["url"]
    if servers.by_url(url, [srv]) is None:
        url = srv["url"]
    browser.call("navigate", {"tab": tab, "url": url}, timeout=40)
    browser.call("history", {"tab": tab, "direction": "reload"}, timeout=40)  # mesma url com # não recarrega no navigate
    at, pts = pedidos.stamp(), []
    for i, p in enumerate(e.get("points") or [], 1):
        q = {**p, "depois": None, "moved": False}
        if p.get("selector") and not p.get("frame"):
            try:
                r = json.loads(browser.call("eval", {"tab": tab, "js": _RECT_JS % json.dumps(p["selector"])}, timeout=20)["value"])
            except (browser.Failed, ValueError, KeyError, TypeError):
                r = None
            box = _region(r, int(r["vw"]), int(r["vh"])) if r else None
            if box:
                img = browser.call("screenshot", {"tab": tab, "region": box}, timeout=40)["image"]
                q["depois"] = pedidos.save_shots({f"depois-{i}": "data:image/jpeg;base64," + img}, at)[f"depois-{i}"]
        q["moved"] = not q["depois"]
        pts.append(q)
    full = browser.call("screenshot", {"tab": tab}, timeout=40)["image"]
    tela = pedidos.save_shots({"tela-depois": "data:image/jpeg;base64," + full}, at)["tela-depois"]
    return {"points": [{**q, "depois": q["depois"] or tela} for q in pts], "telaDepois": tela}


def _check_done():
    """Pedidos com a sessão: quem terminou o turno ganha o print depois, vira "conferir" e te avisa."""
    if not _acomp_lock.acquire(blocking=False):
        return
    try:
        by_id = {a.get("sessionId"): a for a in _agents(fresh=True)}  # a lista guardada ainda diz "parada" logo depois do envio
        for e in pedidos.acomp():
            if e.get("status") != "trabalhando":
                continue
            agent = by_id.get(e["sessionId"])
            path = sessions.transcript_path(e["sessionId"]) if agent and agent.get("status") == "idle" else None
            turn = sessions.read_turn(path) if path else None
            st = pedidos.finished(e, agent, turn)
            if st == "fechou":
                pedidos.acomp_set(e["id"], status="fechou")
            if st != "conferir":
                continue
            pedidos.acomp_set(e["id"], status="conferindo")
            try:
                got = _after_shots(e)
            except Exception as exc:  # noqa: BLE001 — sem o depois, o pedido ainda vai para conferir
                got = {"error": str(exc)[:200]}
            pedidos.acomp_set(e["id"], status="conferir", doneAt=time.time(), reply=str((turn or {}).get("text") or "")[:900], **got)
            push.send_all({"title": i18n.t("Ready to check"), "tag": f"pedido-{e['id']}", "url": f"/#/pedido/{e['id']}",
                           "body": i18n.t("{name} finished: {request}", name=e.get("name") or i18n.t("The session"), request=e.get("pedido") or "")[:180]})
            _refresh_now.set()
    finally:
        _acomp_lock.release()


def servers_view():
    v = servers.view(_agents())
    q = pedidos.queued()
    v["pedidos"] = [{"at": e.get("at"), "name": e.get("name"), "server": e.get("server"), "pedido": e.get("pedido"), "ok": e.get("ok"),
                     "error": e.get("error"), "prints": e.get("prints") or {}} for e in pedidos.recent(15)]
    v["fila"] = [{"id": e["id"], "name": e.get("name"), "server": e.get("server"), "pedido": e.get("pedido")} for e in q]
    v["acomp"] = [acomp_view(e) for e in reversed(pedidos.acomp())]
    return v


def acomp_view(e):
    """O pedido acompanhado para o app e o painel: os prints pelo nome (servidos em /api/pedidos/print/<nome>)."""
    name = lambda p: os.path.basename(p) if p else None  # noqa: E731
    return {"id": e["id"], "name": e.get("name"), "sessionId": e["sessionId"], "server": e.get("server"), "url": e.get("url"),
            "pedido": e.get("pedido"), "status": e.get("status"), "round": e.get("round") or 1, "sentAt": e.get("sentAt"),
            "doneAt": e.get("doneAt"), "reply": e.get("reply"), "error": e.get("error"), "naoFoi": e.get("naoFoi"), "falta": e.get("falta"), "tela": name(e.get("tela")),
            "telaDepois": name(e.get("telaDepois")),
            "points": [{"text": p.get("text"), "selector": p.get("selector"), "antes": name(p.get("antes")), "depois": name(p.get("depois")),
                        "moved": bool(p.get("moved"))} for p in e.get("points") or []]}


_owner = None
_owner_at = 0.0


def owner_login():
    """O login Tailscale dono desta máquina; só ele responde pelo tailnet. Falhou? Tenta de novo depois de 60 s."""
    global _owner, _owner_at
    if _owner is None or (not _owner and time.monotonic() - _owner_at > 60):
        _owner_at = time.monotonic()
        _owner = os.environ.get("JARBAS_OWNER", "")
        if not _owner:
            try:
                st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=10).stdout)
                _owner = st["User"][str(st["Self"]["UserID"])]["LoginName"]
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                _owner = ""
    return _owner


_agents_cache = {"at": 0.0, "list": []}


def _agents(fresh=False):
    """A lista do `claude agents`; a tela da sessão lê a cada 3 s, então guarda por 5 s. Quem digita lê na hora."""
    now = time.monotonic()
    if fresh or now - _agents_cache["at"] > 5:
        _agents_cache.update(at=now, list=sessions.list_sessions())
    return _agents_cache["list"]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code, data, ctype, cache="no-store", frame=False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if frame:  # o app só abre dentro dele mesmo: outra página não o põe por baixo de um clique
            self.send_header("Content-Security-Policy", "frame-ancestors 'self' http://jarbas.localhost")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, body):
        if self._pedido and not self._pedido.done():
            self._pedido.set_result((code, body))
        self._send(code, json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        seen = -1
        try:
            while True:
                with _cond:
                    if seen == _version:
                        _cond.wait(HEARTBEAT_S)
                    version, snap = _version, _snapshot
                if version != seen:
                    seen = version
                    self.wfile.write(b"data: " + json.dumps(snap, ensure_ascii=False).encode() + b"\n\n")
                else:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def _static(self):
        rel = self.path.split("?", 1)[0].lstrip("/") or "index.html"
        target = (DIST / rel).resolve()
        if not target.is_relative_to(DIST) or not target.is_file():
            target = DIST / "index.html"  # SPA
        if not target.is_file():
            return self._send(503, "App sem build: rode `npm run build` em app/".encode(), "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        cache = "public, max-age=31536000, immutable" if "/assets/" in str(target) else "no-cache"
        self._send(200, target.read_bytes(), ctype, cache, frame=ctype == "text/html")

    def _who(self):
        """Quem está pedindo: ("tailnet", login), ("local", None) ou (None, motivo)."""
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        # o tailscale serve sempre põe Tailscale-Headers-Info; o Host pode ser forjado por quem está no tailnet
        via_tailnet = any(k.lower().startswith("tailscale-") for k in self.headers.keys())
        if via_tailnet or host.endswith(".ts.net"):
            login = self.headers.get("Tailscale-User-Login") or ""
            if not login:
                return None, i18n.t("no Tailscale identity")
            return "tailnet", login
        if host in LOCAL_HOSTS or host.endswith(".jarbas.localhost"):  # o segundo: o Jarbas de uma worktree, no endereço que o srv dá
            return "local", None
        return None, i18n.t("unknown address")

    def _may_answer(self):
        kind, who = self._who()
        if kind is None:
            return False, who
        if kind == "tailnet" and who != owner_login():
            return False, i18n.t("only the machine owner can answer")
        host = self.headers.get("Host") or ""
        origin = self.headers.get("Origin") or ""
        if origin not in {f"https://{host}", f"http://{host}"}:
            return False, i18n.t("different origin")
        if self.headers.get("X-Jarbas") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return False, i18n.t("request without the app headers")
        return True, ""

    def _extension(self, path, raw):
        """Só a extensão do Jarbas (origem fixa, cabeçalho próprio, pela máquina): página da web não forja a origem."""
        kind, _ = self._who()
        if kind != "local" or self.headers.get("Origin") not in browser.EXT_ORIGINS or self.headers.get("X-Jarbas-Ext") != "1":
            return self._json(403, {"error": i18n.t("Refused.")})
        bid = self.headers.get("X-Jarbas-Browser")
        if path in {"/api/ext/servers", "/api/ext/bind", "/api/ext/pedido"}:  # o painel lateral da extensão
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._json(400, {"error": i18n.t("Invalid JSON.")})
            if path == "/api/ext/servers":
                return self._json(200, servers_view())
            if path == "/api/ext/bind":
                return self._servers_post("/api/servers/bind", body)
            return self._uma_vez(path, lambda: self._servers_post("/api/pedido", body))
        if path == "/api/ext/next":
            from urllib.parse import unquote
            return self._json(200, {"job": browser.next_job(bid=bid, name=unquote(self.headers.get("X-Jarbas-Browser-Name") or ""),
                                                              boot=(self.headers.get("X-Jarbas-Boot") or "")[:40] or None)})
        try:
            browser.result(json.loads(raw or b"{}"), bid=bid)
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        return self._json(200, {"ok": True})

    def _browser(self, raw):
        """O MCP jarbas-browser (e quem tiver o token local) pede uma operação à extensão; só daqui sai web=True (qualquer site)."""
        import hmac
        kind, _ = self._who()
        if kind != "local" or self.headers.get("Origin") or not hmac.compare_digest(self.headers.get("X-Jarbas-Token") or "", browser.token()):
            return self._json(403, {"error": i18n.t("Refused.")})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        op = body.get("op")
        if op == "login" or not isinstance(body.get("args", {}), dict):
            return self._json(400, {"error": i18n.t("Invalid request.")})
        args, wait = body.get("args") or {}, min(int(body.get("timeout") or 60), 120)
        try:
            browser.ainda_aberta(args)
            m = missao.do_dono(body.get("owner"))
            if m:  # sessão do modo Autônomo: clica e digita só na tela dela
                missao.pode_navegar(m, op, args)
            owner = str(body["owner"])[:500] if body.get("owner") else None
            data = browser.pela_sessao(op, args, owner, timeout=wait, browser=body.get("browser"))  # cada sessão só mexe nas abas dela
            if m:
                missao.navegou(m, op, args, data)
            return self._json(200, {"data": data})
        except (browser.Failed, missao.Fora) as exc:
            return self._json(200, {"error": str(exc)})

    def do_POST(self):
        # lê o corpo sempre, senão as sobras viram o próximo pedido na mesma conexão
        length = int(self.headers.get("Content-Length") or 0)
        big = {"/api/ext/result", "/api/ext/pedido", "/api/pedido"}  # print vem da extensão ou do app
        limit = 12 * 1024 * 1024 if self.path.split("?", 1)[0] in big else 256 * 1024 if self.path == "/api/missao" else 16384  # aprovar devolve o plano que a tela mostrava
        if length > limit:
            self.close_connection = True
            return self._json(413, {"error": i18n.t("Request too large.")})
        raw = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]
        if path in {"/api/ext/next", "/api/ext/result", "/api/ext/servers", "/api/ext/bind", "/api/ext/pedido"}:
            return self._extension(path, raw)
        if path == "/api/browser":
            return self._browser(raw)
        if path == "/api/artifacts/comment":
            return self._uma_vez(path, lambda: self._artifact_comment(raw))
        if path == "/api/artifacts/share":
            return self._artifact_share(raw)
        if path not in {"/api/answer", "/api/push/subscribe", "/api/push/test", "/api/scope", "/api/ajustes", "/api/regras", "/api/reevaluate", "/api/goal", "/api/auto", "/api/deperto",
                        "/api/session", "/api/session/focus", "/api/session/keys", "/api/session/screen", "/api/session/permissao", "/api/nudge", "/api/validate", "/api/validation/shot",
                        "/api/servers/bind", "/api/pedido", "/api/pedido/conferir", "/api/tela", "/api/ask/plan", "/api/ask/do", "/api/missao", "/api/errado"}:
            return self._json(404, {"error": i18n.t("not found")})
        ok, why = self._may_answer()
        if not ok:
            return self._json(403, {"error": i18n.t("Refused: {why}.", why=why)})
        return self._uma_vez(path, lambda: self._atende(path, raw))

    _pedido = None  # o Future do pedido com id que esta conexão está atendendo

    def _uma_vez(self, path, atende):
        """O app manda um id em cada pedido (X-Pedido) e há quantos ms foi a 1ª tentativa (X-Desde)."""
        pid = str(self.headers.get("X-Pedido") or "")[:64]
        if not pid or path in SO_LEITURA:
            return atende()
        meu, fut = _pedido_unico(path + pid)
        if not meu:
            return self._json(*fut.result())
        desde = str(self.headers.get("X-Desde") or "")
        if desde.isdigit() and int(desde) > max(100, (time.monotonic() - _NO_AR - .3) * 1000):  # a primeira tentativa foi no Jarbas de antes do reinício: não dá para saber se ela entrou
            fut.set_result((409, {"error": i18n.t("Jarbas restarted in the middle of this. Check whether it was already sent before sending again.")}))
            return self._json(*fut.result())
        self._pedido = fut
        try:
            return atende()
        finally:
            self._pedido = None
            if not fut.done():
                fut.set_result((500, {"error": i18n.t("It failed halfway and I cannot tell whether it went in. Check before sending again.")}))

    def _atende(self, path, raw):
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        if path == "/api/push/subscribe":
            try:
                n = push.subscribe(body.get("subscription") or {}, body.get("device") or "")
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, {"ok": True, "devices": n})
        if path == "/api/scope":
            return self._scope(body)
        if path == "/api/pedido/conferir":
            code, out = conferir(body, _agents(fresh=True))
            return self._json(code, out)
        if path in {"/api/servers/bind", "/api/pedido"}:
            return self._servers_post(path, body)
        if path == "/api/tela":
            return self._tela(body)
        if path in {"/api/ask/plan", "/api/ask/do"}:
            return self._ask(path, body)
        if path == "/api/regras":
            return self._regras(body)
        if path == "/api/missao":
            return self._missao(body)
        if path == "/api/errado":  # {sessionId, at, desfazer?}: o "Errado" do Feito
            try:
                decide.errado(str(body.get("sessionId") or ""), str(body.get("at") or ""), body.get("desfazer") is True)
            except ValueError as exc:
                return self._json(409, {"error": str(exc)})
            _refresh_now.set()
            return self._json(200, {"ok": True})
        if path == "/api/session/permissao":  # {sessionId, id, opcao}: só o toque da pessoa chega aqui
            agent = next((a for a in _agents(fresh=True) if a.get("sessionId") == body.get("sessionId")), None)
            try:
                permissao.responder(agent, body.get("id"), body.get("opcao"))
            except answer.Refused as exc:
                return self._json(409, {"error": str(exc)})
            _refresh_now.set()
            return self._json(200, {"ok": True})
        if path == "/api/ajustes":  # {"reset": true} | {chave: valor, ...}
            try:
                out = ajustes.reset() if body.get("reset") is True else ajustes.update(body, da_tela=True)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            missao.licencas_mudaram()
            _refresh_now.set()
            return self._json(200, {"ok": True, "ajustes": out})
        if path == "/api/reevaluate":
            return self._reevaluate(body)
        if path in {"/api/goal", "/api/auto", "/api/deperto"}:
            return self._session_change(path, body)
        if path in {"/api/session", "/api/session/focus", "/api/session/keys", "/api/session/screen", "/api/nudge", "/api/validate", "/api/validation/shot"}:
            return self._session_page(path, body)
        if path == "/api/push/test":
            results = push.send_all({"title": "Jarbas", "body": i18n.t("Test: notifications are reaching this device."),
                                     "tag": "teste", "url": "/"})
            return self._json(200, {"ok": any(200 <= r["status"] < 300 for r in results), "results": results})
        sid = body.get("sessionId")
        with _cond:
            item = next((p for p in _snapshot.get("pending", []) if p["sessionId"] == sid), None)
        if not item or item.get("since") != body.get("since"):
            return self._json(409, {"error": i18n.t("That question changed or already left the list. Refresh the screen.")})
        agent = next((a for a in sessions.list_sessions() if a.get("sessionId") == sid), None)
        try:
            answer.send(item, agent, label=body.get("label"), text=body.get("text"), slash=item.get("source") == "contexto", answers=body.get("answers"))
        except answer.Refused as exc:
            return self._json(409, {"error": str(exc)})
        _refresh_now.set()
        return self._json(200, {"ok": True})

    def _missao(self, body):
        """Modo Autônomo: {acao: "criar", pedido, projeto, teto?, sessao?: assume essa sessão} | {acao: "dizer", id, texto} | {acao: "licenca", id, licenca, resposta: uma|missao|sempre|nao}
        | {acao: "limite", id, valor} | {acao: "recomendado", id, duvida} | {acao: "aprovar", id, visto, fechar?: a linha "Pronto" do plano}
        | {acao: "push", id, visto, ticket?: {id, texto}: avisa nele também} | {acao: tentar|pausar|cancelar|deixar|dispensar|resolver|avisar, id}."""
        mid, acao = str(body.get("id") or ""), body.get("acao")
        simple = {"resolver": missao.resolver, "tentar": missao.tentar, "pausar": missao.pausar, "cancelar": missao.cancelar,
                  "deixar": missao.deixar, "dispensar": missao.dispensar, "avisar": missao.avisar}
        try:
            if acao == "criar":
                sid = body.get("sessao")
                sessao = next((a for a in _agents(fresh=True) if a.get("sessionId") == sid), None) if sid else None
                if sid and not sessao:
                    raise missao.Fora(i18n.t("That session is no longer open."))
                m = missao.criar(body.get("pedido"), body.get("projeto"), body.get("teto"), sessao and {"sessionId": sid, "name": str(sessao.get("name") or sid[:8]), "cwd": sessao["cwd"], "status": sessao.get("status")})
            elif acao == "dizer":
                m = missao.dizer(mid, body.get("texto"), body.get("duvida"))
            elif acao == "recomendado":
                m = missao.recomendado(mid, body.get("duvida"))
            elif acao == "limite":
                m = missao.limite(mid, body.get("valor"))
            elif acao == "licenca":
                m = missao.licenca(mid, body.get("licenca"), body.get("resposta"))
            elif acao == "aprovar":
                m = missao.aprovar(mid, body.get("visto"), body.get("fechar"))
            elif acao == "push":
                m = missao.push(mid, body.get("visto"), body.get("ticket"))
            elif acao in simple:
                m = simple[acao](mid, body.get("visto")) if acao == "resolver" else simple[acao](mid)
            else:
                raise missao.Fora(i18n.t("Unknown action."))
        except missao.Fora as exc:
            return self._json(409, {"error": str(exc)})
        _refresh_now.set()
        return self._json(200, {"ok": True, "missao": missao.public(m)})

    def _reevaluate(self, body):
        """Botão Reavaliar: relê a sessão do zero, olha a tela e, se caiu por erro de conexão, retoma já."""
        sid = body.get("sessionId")
        agent = next((a for a in sessions.list_sessions() if a.get("sessionId") == sid), None)
        if not agent:
            return self._json(409, {"error": i18n.t("That session is no longer open.")})
        classify.forget(sid)
        decide.forget_scheduled(sid)
        asked = time.monotonic()
        _refresh_now.set()
        with _cond:  # espera a volta que relê a sessão (o Haiku leva alguns segundos) para dizer o que o Jarbas fez
            fresh = _cond.wait_for(lambda: _built_from >= asked, timeout=REEVAL_WAIT_S)
            snap = _snapshot
        snap_s = next((s for s in snap.get("sessions", []) if s["sessionId"] == sid), None)
        note = _reeval_note(snap, sid) if fresh else i18n.t("Still reading the session; the screen updates by itself when it finishes.")
        target = terminal.find(agent["pid"]) if agent.get("pid") else None
        wait = terminal.api_wait(terminal.screen(target)) if target else None
        if wait:
            note = i18n.t("Claude is waiting on the API and retries by itself in {wait}. It is the network or the API; it does not need you.", wait=wait)
        elif snap_s and scope.load().get("paused"):
            note = i18n.t("Jarbas is off: I only reread the session.")
        elif snap_s:
            row = decide.retry_now(snap_s, scope.load().get("retry"))
            if row:
                note = i18n.t("I resumed with “continue”.") if row.get("ok") else i18n.t("I did not resume: {error}", error=row.get("error"))
            elif snap_s.get("apiError") in decide.RETRY_ERRORS and not scope.load().get("retry"):
                note = i18n.t("It dropped on a connection error. Turn on “Resume after a connection error” in “Acts on” so I can resume.")
        _refresh_now.set()
        return self._json(200, {"ok": True, "note": note})

    def _session_page(self, path, body):
        """Tela da sessão: /api/session (terminal e ações), /api/session/focus e /api/nudge {sessionId, text}."""
        sid = body.get("sessionId")
        agent = next((a for a in _agents(fresh=path == "/api/nudge") if a.get("sessionId") == sid), None)
        if not agent:
            return self._json(409, {"error": i18n.t("That session is no longer open.")})
        if path == "/api/session":
            return self._json(200, {**sessionview.view(agent), "validation": validate.view(sid), "browserOn": browser.connected()})
        if path == "/api/validation/shot":
            return self._json(200, {"image": validate.shot(sid)})
        if path == "/api/validate":
            with _cond:
                row = next((s for s in _snapshot.get("sessions", []) if s["sessionId"] == sid), None)
            why = validate.start(agent, (row or {}).get("goal"))
            return self._json(409, {"error": why}) if why else self._json(200, {"ok": True})
        if path == "/api/session/focus":
            return self._json(200, {"ok": True, "note": sessionview.focus(agent.get("pid"))})
        if path == "/api/session/screen":  # a tela rápida do modo teclado: só o terminal, e conta como você digitando
            sessionview.mark_typing(sid)
            return self._json(200, {"screen": sessionview.screen(agent.get("pid"))})
        if path == "/api/session/keys":
            try:
                sessionview.keys(agent, text=body.get("text"), key=body.get("key"))
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            except LookupError as exc:
                return self._json(409, {"error": str(exc)})
            return self._json(200, {"ok": True})
        text = str(body.get("text") or "").strip()
        if not text or len(text) > 2000:
            return self._json(400, {"error": i18n.t("Write what to send (up to 2000 characters).")})
        try:
            _deliver(agent, text)
        except answer.Refused as exc:
            return self._json(409, {"error": str(exc)})
        _refresh_now.set()
        return self._json(200, {"ok": True})

    def _ask(self, path, body):
        """Ask Jarbas: /api/ask/plan {text, scope} devolve o plano; /api/ask/do {actions} executa as aprovadas."""
        agents = _agents(fresh=True)
        try:
            if path == "/api/ask/plan":
                try:
                    return self._json(200, ask.plan(body.get("text"), body.get("scope"), agents))
                except ValueError:
                    raise
                except Exception as exc:  # o Haiku não respondeu
                    return self._json(502, {"error": i18n.t("Jarbas could not read it right now ({error}). Try again.", error=str(exc)[:120])})
            out = ask.run(body.get("actions"), agents, _deliver, read_turn=read_turn)
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        _refresh_now.set()
        return self._json(200, out)

    def _servers_post(self, path, body):
        """/api/servers/bind {server, sessionId|null} | /api/pedido {server|url, sessionId?, text, element, shots}."""
        if path == "/api/servers/bind":
            name = str(body.get("server") or "")
            if not servers.find(name):
                return self._json(404, {"error": i18n.t("That server is no longer running.")})
            sid = body.get("sessionId")
            agent = next((a for a in _agents(fresh=True) if a.get("sessionId") == sid), None) if sid else None
            if sid and not agent:
                return self._json(409, {"error": i18n.t("That session is no longer open.")})
            servers.bind(name, agent)
            return self._json(200, servers_view())
        code, out = pedido(body, _agents(fresh=True))
        return self._json(code, out)

    def _tela(self, body):
        """Tela ao vivo: {op, server, ...} numa aba do grupo Jarbas aberta só por aqui e só no endereço do servidor do srv.
        open → {tab, url, title} | shot {scale?} → {image, viewport} | click {x,y} | type {text} | key {key} | scroll {dy}
        | size {w,h | reset} | login | back | reload | pick {x,y} → {element, shots:{ponto, tela}} (o pedido vai depois por /api/pedido)
        | errors → {errors: [texto]}."""
        op = str(body.get("op") or "")
        if body.get("missao"):  # a aba em que o Jarbas está testando a missão: só olhar
            agora = missao.testando(str(body["missao"]))
            if op != "shot" or not agora:
                return self._json(409, {"error": i18n.t("Jarbas is not testing the screen now.")})
            try:
                r = browser.call("screenshot", {"tab": agora["tab"], "scale": min(max(float(body.get("scale") or 1), 0.3), 1)}, timeout=20)
            except (browser.Failed, ValueError) as exc:
                return self._json(409, {"error": str(exc)})
            return self._json(200, {"image": r["image"], "mime": r["mime"], "viewport": r["viewport"], "dpr": r.get("dpr") or 1})
        name = str(body.get("server") or "")
        srv = servers.find(name)
        if not srv or not srv.get("url"):
            return self._json(404, {"error": i18n.t("That server is no longer running.")})
        owner = f"tela:{name}"  # as abas da tela são só dela: o browser_open das sessões não reusa
        tab = browser.owned(owner)
        try:
            if op == "open" or not tab:
                got = browser.open_for(srv["url"], owner, timeout=40, go=False)
                tab = got["tab"]
                if op == "open":
                    return self._json(200, {"tab": tab, "url": got.get("url"), "title": got.get("title")})
            if op == "shot":
                scale = min(max(float(body.get("scale") or 1), 0.3), 1)
                r = browser.call("screenshot", {"tab": tab, **({"scale": scale} if scale < 1 else {})}, timeout=20)
                return self._json(200, {"image": r["image"], "mime": r["mime"], "viewport": r["viewport"], "dpr": r.get("dpr") or 1})
            if op in {"click", "pick"}:
                x, y = float(body.get("x")), float(body.get("y"))
                if op == "click":
                    browser.call("click", {"tab": tab, "x": x, "y": y}, timeout=20)
                    return self._json(200, {"ok": True})
                el = browser.call("inspect", {"tab": tab, "x": x, "y": y}, timeout=40)
                full = browser.call("screenshot", {"tab": tab}, timeout=40)
                box = _region(el.get("rect") or {}, *full["viewport"])
                ponto = browser.call("screenshot", {"tab": tab, "region": box}, timeout=40)["image"] if box else None
                jpg = "data:image/jpeg;base64,"
                return self._json(200, {"element": el, "url": el.get("url"), "shots": {"ponto": ponto and jpg + ponto, "tela": jpg + full["image"]}})
            if op == "errors":  # os erros da aba para o pedido (você tira o que não quiser)
                c = browser.call("console", {"tab": tab, "only_errors": True, "limit": 30}, timeout=20)
                n = browser.call("network", {"tab": tab, "limit": 150}, timeout=20)
                return self._json(200, {"errors": pedidos.page_errors(c.get("messages"), n.get("requests"), time.time() * 1000)})
            if op == "type":
                browser.call("type", {"tab": tab, "text": str(body.get("text") or "")[:2000]}, timeout=30)
            elif op == "key":
                browser.call("key", {"tab": tab, "key": str(body.get("key") or "")[:40]}, timeout=20)
            elif op == "scroll":
                browser.call("scroll", {"tab": tab, "dy": max(-4000, min(4000, int(body.get("dy") or 0)))}, timeout=20)
            elif op == "login":  # a senha salva (Chrome ou ~/.jarbas/.env), pelo mesmo caminho do login automático; nunca passa pelo app
                t = login.target(srv["url"])
                if not t:
                    return self._json(400, {"error": i18n.t("Local screens only.")})
                try:
                    login.sign_in(t)
                except login.Failed as exc:
                    return self._json(409, {"error": str(exc)})
                browser.call("history", {"tab": tab, "direction": "reload"}, timeout=40)
            elif op == "size":  # a aba no tamanho de quem olha (celular) ou de volta ao da janela
                if body.get("reset"):
                    browser.call("resize", {"tab": tab, "reset": True}, timeout=20)
                else:
                    w, h = int(body.get("w")), int(body.get("h"))
                    browser.call("resize", {"tab": tab, "width": max(320, min(w, 2400)), "height": max(400, min(h, 2400))}, timeout=20)
            elif op == "back":
                browser.call("history", {"tab": tab, "direction": "back"}, timeout=20)
            elif op == "reload":
                browser.call("history", {"tab": tab, "direction": "reload"}, timeout=40)
            else:
                return self._json(400, {"error": i18n.t("Unknown operation.")})
            return self._json(200, {"ok": True})
        except browser.Failed as exc:
            if "não é do Jarbas" in str(exc) or "saiu" in str(exc):
                browser.forget(tab)
            return self._json(409, {"error": str(exc)})
        except (TypeError, ValueError):
            return self._json(400, {"error": i18n.t("Invalid request.")})

    def _regras(self, body):
        """{"rascunho": texto} → Quando/Faça para conferir | {quando, faca, texto, onde, sombra} cria |
        {id, ligada | sombra: false | quando, faca, onde} muda | {id, apagar: true} apaga."""
        try:
            if "rascunho" in body:
                try:
                    return self._json(200, {"ok": True, **regras.draft(str(body.get("rascunho") or ""))})
                except ValueError:
                    raise
                except Exception as exc:  # o Haiku não respondeu: você escreve Quando e Faça na mão
                    return self._json(502, {"error": i18n.t("Jarbas could not read it right now ({error}). Try again.", error=str(exc)[:120])})
            if "rascunhoBot" in body or "sugerirSkills" in body:  # a IA monta o bot / acha skills; nada é gravado
                try:
                    if "rascunhoBot" in body:
                        return self._json(200, {"ok": True, "bot": botia.draft_bot(str(body.get("rascunhoBot") or ""))})
                    raw = body.get("sugerirSkills")
                    return self._json(200, {"ok": True, **botia.suggest_skills(raw if isinstance(raw, dict) else {})})
                except ValueError:
                    raise
                except Exception as exc:  # noqa: BLE001 — o modelo não respondeu: dá para montar na mão
                    return self._json(502, {"error": i18n.t("Jarbas could not read it right now ({error}). Try again.", error=str(exc)[:120])})
            if "aprender" in body:
                aprender.start(int(body.get("aprender") or 0), on_done=_refresh_now.set, bots=body.get("bots") is True)
                _refresh_now.set()
                return self._json(202, {"ok": True})
            if body.get("desfazer"):  # linha do diário da revisão diária
                revisao.undo(str(body["desfazer"]))
                _refresh_now.set()
                return self._json(200, {"ok": True})
            if body.get("desarquivar"):
                if not regras.unarchive(str(body["desarquivar"])):
                    raise ValueError(i18n.t("That instruction no longer exists."))
                _refresh_now.set()
                return self._json(200, {"ok": True})
            if body.get("sugestao") and body.get("descartar") is True:
                aprender.drop(str(body["sugestao"]))  # já fora da lista (adicionada pelo Editar, ou leitura nova): descartar já está feito
                _refresh_now.set()
                return self._json(200, {"ok": True})
            agents = sessions.list_sessions()
            if body.get("apagar") is True:
                regras.remove(str(body.get("id") or ""))
                out = None
            elif body.get("id"):
                out = regras.update(str(body["id"]), body, agents)
            elif isinstance(body.get("bot"), dict):  # bot novo com os casos (e as instruções suas que ele assume)
                if body.get("sugestao") and not aprender.has(str(body["sugestao"])):
                    raise ValueError(i18n.t("That suggestion was already added or dismissed."))
                out = regras.add_bot(body, agents)
                if body.get("sugestao"):
                    aprender.drop(str(body["sugestao"]), dismiss=False)
            else:
                if body.get("sugestao") and not aprender.has(str(body["sugestao"])):  # 2º toque antes da tela atualizar
                    raise ValueError(i18n.t("That suggestion was already added or dismissed."))
                out = regras.add(body, agents)
                if body.get("sugestao"):  # veio de "Aprender": sai da lista de sugestões
                    aprender.drop(str(body["sugestao"]), dismiss=False)
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc) if isinstance(exc, ValueError) else i18n.t("Invalid request.")})
        _refresh_now.set()
        return self._json(200, {"ok": True, "regra": out})

    def _session_change(self, path, body):
        """/api/goal {sessionId, text} | {sessionId, keep}; /api/auto {sessionId, on} | {sessionId, since, cancel}."""
        sid = body.get("sessionId")
        if path == "/api/auto" and body.get("cancel"):
            foi = decide.cancel(sid, body.get("since"), assumiu=bool(body.get("assumiu")))
            if not foi:
                return self._json(409, {"error": i18n.t("Too late: I was already sending it.") if foi is None else i18n.t("There was no answer marked for that question.")})
            _refresh_now.set()
            return self._json(200, {"ok": True})
        if path == "/api/deperto" and body.get("parar"):  # parar vale mesmo com a sessão já fechada
            deperto.stop(sid)
            _refresh_now.set()
            return self._json(200, {"ok": True, "deperto": None})
        agent = next((a for a in sessions.list_sessions() if a.get("sessionId") == sid), None)
        if not agent:
            return self._json(409, {"error": i18n.t("That session is no longer open. Refresh the screen.")})
        if path == "/api/deperto":  # {sessionId, minutos|null, instrucao, fim, alvo} | {sessionId, parar}
            try:
                e = deperto.start(agent, body.get("minutos"), body.get("instrucao") or "", body.get("fim"))
            except (ValueError, TypeError) as exc:
                return self._json(400, {"error": str(exc) if isinstance(exc, ValueError) else i18n.t("Invalid request.")})
            goals.hide_card(agent, "")  # De perto de novo: o card dispensado antes não cala o próximo passo nem os pedidos do fim
            goals.hide_close(agent, "")
            if str(body.get("alvo") or "").strip():  # "escrever outro": vira o objetivo da sessão
                goals.edit(agent, str(body["alvo"]))
            _refresh_now.set()
            return self._json(200, {"ok": True, "deperto": deperto.public(e)})
        if path == "/api/auto":
            scope.set_auto(agent, body.get("on") is True)
        elif "keep" in body:
            goals.dismiss(agent, str(body.get("keep") or ""))
        elif "hideCard" in body:
            goals.hide_card(agent, body.get("hideCard"))
            _drop_pending(lambda p: p["sessionId"] == agent["sessionId"] and p.get("since") == body.get("hideCard"))
        elif "hideClose" in body:
            goals.hide_close(agent, str(body.get("hideClose") or ""))
            with _cond:  # e a parada de agora: a resposta já a caminho e a insistência do loop não olham o objetivo
                since = next((p.get("since") for p in _snapshot.get("pending", []) if p["sessionId"] == agent["sessionId"] and p.get("source") == "fechamento"), None)
            if since:
                goals.hide_card(agent, since)
            _drop_pending(lambda p: p["sessionId"] == agent["sessionId"] and p.get("source") == "fechamento")
        else:
            goals.edit(agent, str(body.get("text") or ""))
        _refresh_now.set()
        return self._json(200, {"ok": True})

    def _scope(self, body):
        """Muda quanto o Jarbas faz: {"default"} | {"sessionId", "level"} | {"paused"} | {"retry"} | {"ignore", "on"}."""
        try:
            if "default" in body:
                scope.set_default(str(body["default"]), sessions.list_sessions())
            elif "paused" in body:
                scope.set_paused(body["paused"] is True)
            elif "retry" in body:
                scope.set_retry(body["retry"] is True)
            elif "sessionId" in body:
                agent = next((a for a in sessions.list_sessions() if a.get("sessionId") == body["sessionId"]), None)
                if not agent:
                    return self._json(409, {"error": i18n.t("That session is no longer open. Refresh the screen.")})
                scope.set_level(agent, str(body.get("level")))
            elif "ignore" in body:
                scope.ignore(str(body["ignore"]), bool(body.get("on", True)))
            else:
                return self._json(400, {"error": i18n.t("Request with no change.")})
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        with _cond:  # o que já está aberto não vira aviso só porque entrou no escopo
            keys = [f"{s['sessionId']}|{s.get('since')}" for s in _snapshot.get("sessions", [])]
        push.mark_seen(keys)
        _refresh_now.set()
        return self._json(200, {"ok": True, "scope": scope.public(scope.load())})

    def _guest(self):
        """Alguém do tailnet que não é o dono: só vê e comenta artefatos (/a), nada das sessões."""
        kind, who = self._who()
        return kind == "tailnet" and who != owner_login()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path != "/healthz" and self._who()[0] is None:  # nem local, nem tailnet com login (Funnel, DNS rebinding): nada
            return self._json(403, {"error": i18n.t("Refused.")})
        if self._guest() and path.startswith("/api/") and not (path == "/api/whoami" or path.startswith("/api/artifacts/")):  # a lista não: o link é o segredo
            return self._json(403, {"error": i18n.t("Refused: only the machine owner sees this.")})
        if path == "/api/state":
            if "Headless" not in f'{self.headers.get("User-Agent")} {self.headers.get("Sec-CH-UA")}':  # checagem automática abre em inglês e trocaria o seu idioma
                i18n.seen(self.headers.get("Accept-Language"))  # só depois de confirmar o dono: pedido sem autorização não muda o idioma
            with _cond:
                return self._json(200, _snapshot)
        if path == "/api/events":
            return self._events()
        if path == "/api/push/key":
            return self._json(200, {"key": push.vapid()[1], "devices": len(push.subscriptions())})
        if path == "/api/servers":
            return self._json(200, servers_view())
        if path == "/api/skills":  # as skills instaladas que um bot pode carregar, com o custo em tokens
            return self._json(200, {"skills": skills.describe()})
        if path == "/api/missao/projetos":
            return self._json(200, {"projetos": missao.projetos([a["cwd"] for a in _agents() if a.get("cwd")])})
        if path.startswith("/api/missao/"):  # a prévia e as mudanças de uma missão; /artefato: o mockup dela
            try:
                if path.endswith("/artefato"):
                    return self._mockup(missao.artefato(path.split("/")[3]))
                if path.endswith("/diff"):
                    arquivo = urllib.parse.parse_qs(self.path.partition("?")[2]).get("arquivo") or [""]
                    return self._json(200, missao.diff(path.split("/")[3], arquivo[0]))
                return self._json(200, missao.resultado(path.rsplit("/", 1)[1]))
            except missao.Fora as exc:
                return self._json(404, {"error": str(exc)})
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                return self._json(409, {"error": str(exc)[:300]})
        if path.startswith("/api/bots/"):  # o histórico de um bot: o que ele fez e, em sombra, se você fez igual
            return self._json(200, {"runs": bots.history(path.rsplit("/", 1)[1], verdict=decide.known_outcome)})
        if path == "/api/whoami":
            kind, who = self._who()
            can = kind == "local" or (kind == "tailnet" and who == owner_login())
            return self._json(200, {"via": kind, "login": who if kind == "tailnet" else None, "canAnswer": can})
        if path == "/healthz":
            return self._json(200, {"ok": True})
        if path.startswith("/api/pedidos/print/"):
            f = pedidos.print_file(path.rsplit("/", 1)[1])
            if not f:
                return self._json(404, {"error": i18n.t("no screenshot")})
            return self._send(200, f.read_bytes(), "image/png" if f.suffix == ".png" else "image/jpeg", "private, max-age=86400")
        if path.startswith("/api/preview/"):
            f = preview.file_for(path.rsplit("/", 1)[1])
            if not f:
                return self._json(404, {"error": i18n.t("no preview")})
            return self._send(200, f.read_bytes(), "image/png", "private, max-age=86400")
        if path == "/api/artifacts" or path.startswith("/api/artifacts/"):
            return self._artifact(path)
        if path.startswith("/api/"):
            return self._json(404, {"error": i18n.t("not found")})
        return self._static()

    def _artifact_comment(self, raw):
        """Comentar num artefato: o dono e quem do tailnet abriu o link. O autor vem da identidade, nunca do corpo."""
        kind, who = self._who()
        if kind is None:
            return self._json(403, {"error": i18n.t("Refused: {why}.", why=who)})
        host = self.headers.get("Host") or ""
        if (self.headers.get("Origin") or "") not in {f"https://{host}", f"http://{host}"}:
            return self._json(403, {"error": i18n.t("Refused: different origin.")})
        if self.headers.get("X-Jarbas") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json(403, {"error": i18n.t("Refused: request without the app headers.")})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        owner = kind == "local" or who == owner_login()
        author = (who if kind == "tailnet" else owner_login()) or "dono"
        try:
            items = artifacts.comment(str(body.get("id") or ""), body, author, owner)
        except LookupError as exc:
            return self._json(404, {"error": str(exc)})
        except PermissionError as exc:
            return self._json(403, {"error": str(exc)})
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        return self._json(200, {"items": items})

    def _artifact_share(self, raw):
        """Privado ou qualquer um com o link: só o dono decide."""
        ok, why = self._may_answer()
        if not ok:
            return self._json(403, {"error": i18n.t("Refused: {why}.", why=why)})
        try:
            body = json.loads(raw or b"{}")
            meta = artifacts.set_shared(str(body.get("id") or ""), body.get("shared") is True)
        except ValueError:
            return self._json(400, {"error": i18n.t("Invalid JSON.")})
        except LookupError as exc:
            return self._json(404, {"error": str(exc)})
        return self._json(200, {"shared": meta["shared"], "publicUrl": artifacts.public_url(meta["id"])})

    def _artifact(self, path):
        """Lista, detalhe e o HTML de uma versão. O HTML vem de sessão: CSP sandbox (origem opaca) e sem rede."""
        parts = path.split("/")[3:]  # /api/artifacts[/<id>[/<n>.html | /<n>/<quadro>]]
        query = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        if len(parts) >= 3:
            return self._board(parts[0], parts[1], "/".join(parts[2:]), query)
        if not parts:
            return self._json(200, {"enabled": artifacts.enabled(), "items": artifacts.listing()})
        if len(parts) == 1:
            try:
                artifacts.sync()  # a página pergunta a cada 4 s: edição no .html aparece sem esperar a volta do servidor
            except Exception as exc:  # noqa: BLE001
                print(f"artifacts.sync: {exc}", file=sys.stderr)
            v = (query.get("v") or [""])[0]
            meta = artifacts.get(parts[0], int(v) if v.isdigit() else None)
            if meta and self._guest():
                meta = {k: v for k, v in meta.items() if k not in {"cwd", "session"}}  # visita não vê de onde veio
            if meta:
                meta = {**meta, "share": artifacts.tailnet_base(), "comments": artifacts.comments(parts[0]),
                        "publicUrl": artifacts.public_url(parts[0]) if not self._guest() else ""}
            return self._json(200, meta) if meta else self._json(404, {"error": i18n.t("Artifact not found.")})
        return self._mockup(artifacts.served(parts[0], parts[1]) if len(parts) == 2 else None)

    def _mockup(self, data):
        """HTML escrito por uma sessão: origem opaca e sem rede, para não falar com o Jarbas em seu nome."""
        if data is None:
            return self._json(404, {"error": i18n.t("Version not found.")})
        self.send_response(200)
        for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                     ("Content-Security-Policy", artifacts.CSP), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _board(self, aid, n, rel, query):
        """O HTML de um quadro (/api/artifacts/<id>/<n>/<arquivo>), ou ele para baixar (?download=html|png&s=1|2)."""
        status, data, ctype, extra = artifacts.board_response(aid, n, rel, query)
        if data is None:
            return self._json(status, {"error": ctype})
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                     ("Content-Security-Policy", artifacts.CSP), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *extra):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        pass


def _stop(signum, frame):
    alive.clean()  # desligado de propósito: não é queda
    sys.exit(0)


_lock = None


def _only_one():
    """Um servidor só por máquina: dois responderiam as mesmas sessões duas vezes (srv e o plugin subindo juntos, p.ex.)."""
    global _lock
    import fcntl
    classify.HOME.mkdir(parents=True, exist_ok=True)
    _lock = open(classify.HOME / "server.lock", "w")
    try:
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("jarbasd: outro servidor do Jarbas já está no ar nesta máquina", flush=True)
        sys.exit(1)


def serve():
    _only_one()
    port = int(os.environ.get("PORT", "4790"))
    down = alive.on_start()
    if down:
        threading.Thread(target=push.send_all, args=({"title": "Jarbas", "body": down, "tag": "queda", "url": "/"},), daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, _stop)
    threading.Thread(target=_refresh_forever, daemon=True).start()
    threading.Thread(target=servers.srv_list, daemon=True).start()  # o primeiro `srv ls` demora: a tela de Servidores já abre com a lista
    public.start()  # o link público dos artefatos compartilhados, à parte (o Tailscale Funnel aponta para ele)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    print(f"jarbasd: http://127.0.0.1:{port}", flush=True)
    server.serve_forever()
