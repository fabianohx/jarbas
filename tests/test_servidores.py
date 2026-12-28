import base64
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

if "jarbasd.classify" not in __import__("sys").modules:  # nunca a pasta real: test_jarbasd já pode ter fixado a dele
    os.environ["JARBAS_HOME"] = str(Path(tempfile.mkdtemp()) / "home")

import tests  # noqa: F401,E402  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import pedidos, servers  # noqa: E402

TMP = Path(tempfile.mkdtemp())
WT = TMP / "nectar-reloaded-variacoes"
CRM = TMP / "nectarcrm-variacoes"
OTHER = TMP / "outro"
for p in (WT, CRM, OTHER):
    p.mkdir()

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
JPG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * 20).decode()


def srv(name, owner="", dir_=WT, port=4100):
    return {"name": name, "url": f"http://{name}.localhost", "state": "no ar", "port": port, "started": "10:00",
            "session": owner[:8] if owner else "terminal", "session_open": False, "session_id": owner, "dir": str(dir_)}


def agent(sid, pid, cwd, name=None, status="idle"):
    return {"sessionId": sid, "pid": pid, "cwd": str(cwd), "name": name or sid, "status": status, "kind": "interactive"}


def fresh():
    for f in (servers.FILE, pedidos.LOG, pedidos.QUEUE, pedidos.ACOMP):
        if f.exists():
            f.unlink()


class VinculoTest(unittest.TestCase):
    def setUp(self):
        fresh()
        self.no_transcript = mock.patch.object(servers.sessions, "transcript_path", return_value=None)
        self.no_transcript.start()

    def tearDown(self):
        self.no_transcript.stop()

    def row(self, v, name):
        return next(s for s in v["servers"] if s["name"] == name)

    def test_dono_aberto(self):
        a = agent("s-dono", 10, OTHER, "variacoes")
        v = servers.view([a], [srv("feat-x.nectar-reloaded", "s-dono")])
        r = self.row(v, "feat-x.nectar-reloaded")
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-dono", "dono"))

    def test_dono_depois_do_clear_segue_pelo_processo(self):
        antes = agent("s-velho", 10, OTHER)
        servers.view([antes], [])  # o Jarbas viu a sessão antes do /clear
        depois = agent("s-novo", 10, OTHER)  # mesmo processo e pasta, id novo
        r = self.row(servers.view([depois], [srv("feat-x.nectar-reloaded", "s-velho")]), "feat-x.nectar-reloaded")
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-novo", "dono"))

    def test_outro_processo_na_mesma_pasta_nao_herda(self):
        servers.view([agent("s-velho", 10, OTHER)], [])
        r = self.row(servers.view([agent("s-outro", 99, OTHER)], [srv("a.nectarcrm", "s-velho", CRM)]), "a.nectarcrm")
        self.assertIsNone(r["session"])

    def test_escolhida_vence_o_dono_e_sobrevive_ao_clear(self):
        dono, eu = agent("s-dono", 10, OTHER), agent("s-eu", 20, WT)
        servers.bind("feat-x.nectar-reloaded", eu)
        s = srv("feat-x.nectar-reloaded", "s-dono")
        r = self.row(servers.view([dono, eu], [s]), "feat-x.nectar-reloaded")
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-eu", "escolhida"))
        eu2 = agent("s-eu-limpo", 20, WT)  # /clear: id novo, mesmo processo
        r = self.row(servers.view([dono, eu2], [s]), "feat-x.nectar-reloaded")
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-eu-limpo", "escolhida"))
        servers.bind("feat-x.nectar-reloaded", None)
        r = self.row(servers.view([dono, eu2], [s]), "feat-x.nectar-reloaded")
        self.assertEqual(r["how"], "dono")

    def test_par_da_mesma_branch(self):
        a = agent("s-dono", 10, OTHER)
        v = servers.view([a], [srv("feat-x.nectar-reloaded", "s-dono"), srv("feat-x.nectarcrm", "", CRM, 4200)])
        r = self.row(v, "feat-x.nectarcrm")
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-dono", "par"))

    def test_sem_dono_sugere_quem_esta_na_pasta_e_nao_adivinha(self):
        a, b = agent("s-wt", 10, WT, "variacoes"), agent("s-out", 20, OTHER)
        r = self.row(servers.view([a, b], [srv("feat-x.nectar-reloaded")]), "feat-x.nectar-reloaded")
        self.assertIsNone(r["session"])
        self.assertEqual([x["sessionId"] for x in r["suggest"]], ["s-wt"])

    def test_citado_por_todas_nao_vira_sugestao(self):
        todas = [agent(f"s{i}", i + 1, OTHER) for i in range(3)]
        with mock.patch.object(servers, "_mentions", return_value=True):
            r = self.row(servers.view(todas, [srv("jarbas", "", TMP / "jarbas")]), "jarbas")
        self.assertEqual(r["suggest"], [])
        with mock.patch.object(servers, "_mentions", side_effect=lambda a, n: a["sessionId"] == "s1"):
            r = self.row(servers.view(todas, [srv("jarbas", "", TMP / "jarbas")]), "jarbas")
        self.assertEqual([x["sessionId"] for x in r["suggest"]], ["s1"])

    def test_sessao_repetida_aparece_uma_vez(self):
        a, b = agent("s-dup", 10, WT), agent("s-dup", 11, WT)
        v = servers.view([a, b], [srv("solto")])
        self.assertEqual([x["sessionId"] for x in v["sessions"]], ["s-dup"])
        self.assertEqual(len(self.row(v, "solto")["suggest"]), 1)

    def test_sem_nada_nem_sugestao(self):
        r = self.row(servers.view([agent("s-out", 20, OTHER)], [srv("solto")]), "solto")
        self.assertIsNone(r["session"])
        self.assertEqual(r["suggest"], [])

    def test_sessao_de_background_nao_recebe(self):
        bg = {**agent("s-bg", 10, OTHER), "kind": "background"}
        r = self.row(servers.view([bg], [srv("x.y", "s-bg")]), "x.y")
        self.assertIsNone(r["session"])

    def test_by_url_pelo_host(self):
        ss = [srv("feat-x.nectar-reloaded"), srv("nectarcrm", "", CRM)]
        self.assertEqual(servers.by_url("http://feat-x.nectar-reloaded.localhost/crm/#/x", ss)["name"], "feat-x.nectar-reloaded")
        self.assertIsNone(servers.by_url("http://outro.localhost/", ss))


class ListaSrvTest(unittest.TestCase):
    def setUp(self):
        with servers._srv_lock:  # leitura de verdade que outro teste deixou em segundo plano: espera, senão ela cai no meio deste
            pass
        servers._cache.update(at=0.0, list=[])

    def tearDown(self):
        servers._cache.update(at=0.0, list=[])

    def test_falha_do_srv_mantem_a_lista_anterior(self):
        with mock.patch.object(servers, "MODE", "srv"), mock.patch.object(servers, "_read_srv", return_value=[srv("a")]):
            self.assertEqual([s["name"] for s in servers.srv_list()], ["a"])
        with mock.patch.object(servers, "MODE", "srv"), mock.patch.object(servers, "_read_srv", return_value=None):
            self.assertEqual([s["name"] for s in servers.srv_list(fresh=True)], ["a"])

    def test_lista_velha_volta_na_hora_e_atualiza_atras(self):
        servers._cache.update(at=1.0, list=[srv("velho")])
        import threading
        ran = threading.Event()
        def slow():
            ran.set()
            return [srv("novo")]
        with mock.patch.object(servers, "MODE", "srv"), mock.patch.object(servers, "_read_srv", side_effect=slow):
            self.assertEqual([s["name"] for s in servers.srv_list()], ["velho"])
            self.assertTrue(ran.wait(2))
            for _ in range(50):
                if servers._cache["list"][0]["name"] == "novo":
                    break
                __import__("time").sleep(0.01)
        self.assertEqual(servers._cache["list"][0]["name"], "novo")


class PedidoTest(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_prints_viram_arquivos_privados(self):
        paths = pedidos.save_shots({"ponto": PNG, "tela": JPG})
        self.assertTrue(paths["ponto"].endswith("-ponto.png") and paths["tela"].endswith("-tela.jpg"))
        for p in paths.values():
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)

    def test_print_que_nao_e_imagem_e_recusado(self):
        with self.assertRaises(ValueError):
            pedidos.save_shots({"tela": base64.b64encode(b"<html>oi</html>").decode()})

    def test_mensagem_em_uma_linha_com_o_essencial(self):
        el = {"selector": "div.card > button.btn", "text": "Salvar\n  agora", "vue": "/Users/x/proj/src/components/Card.vue",
              "rect": {"x": 10.4, "y": 20, "w": 120, "h": 32}, "viewport": {"w": 1440, "h": 900}, "path": "main › div.card › button",
              "html": "<button class=\"btn\">Salvar</button>"}
        msg = pedidos.compose("botão   desalinhado\ncom o título", "http://a.localhost/x", el, {"ponto": "/p/1.png", "tela": "/p/2.jpg"})
        self.assertNotIn("\n", msg)
        for piece in ("botão desalinhado com o título", "Tela: http://a.localhost/x", "div.card > button.btn “Salvar agora”",
                      "Componente: /Users/x/proj/src/components/Card.vue", "x 10, y 20 · 120×32 px · janela 1440×900",
                      "Print do elemento: /p/1.png", "Print da tela: /p/2.jpg", "HTML: <button"):
            self.assertIn(piece, msg)

    def test_html_enorme_sai_mas_o_pedido_fica(self):
        el = {"selector": "x", "path": "a" * 300, "html": "<div>" + "b" * 5000}
        msg = pedidos.compose("conserta", "http://a.localhost/" + "c" * 280, el, {"tela": "/p/" + "d" * 900 + ".jpg"})
        self.assertLessEqual(len(msg), pedidos.LIMIT)
        self.assertIn("conserta", msg)
        self.assertIn("Abra os prints", msg)

    def test_nunca_vira_comando(self):
        self.assertFalse(pedidos.compose("/clear", "http://a.localhost", {}, {}).startswith("/"))

    def test_pedido_vazio(self):
        with self.assertRaises(ValueError):
            pedidos.compose("   ", "http://a.localhost", {}, {})

    def test_fila_expira_e_vira_falha_no_registro(self):
        pedidos.enqueue({"id": "q1", "server": "a", "name": "s", "sessionId": "s1", "pedido": "x", "text": "t"})
        self.assertEqual([q["id"] for q in pedidos.queued()], ["q1"])
        import time
        with mock.patch.object(pedidos, "on_expire") as avisa:
            self.assertEqual(pedidos.queued(time.time() + pedidos.QUEUE_TTL + 5), [])
        self.assertEqual(avisa.call_args[0][0]["id"], "q1")  # vencer não é silencioso
        self.assertFalse(pedidos.recent()[0]["ok"])


class PedidoV2Test(unittest.TestCase):
    """Vários pontos, erros da página, "deveria ficar assim" e o acompanhamento até você conferir."""

    def setUp(self):
        fresh()

    def test_varios_pontos_numa_mensagem(self):
        pts = [{"text": "alinha\no botão", "element": {"selector": "button.add", "vue": "/p/ProductsTab.vue"}},
               {"text": "preço à direita", "element": {"selector": "td.price"}}]
        msg = pedidos.compose_many(pts, "http://a.localhost/x", {"ponto-1": "/p/1.png", "ponto-2": "/p/2.png", "tela": "/p/t.jpg"},
                                   ["TypeError: x is undefined", "GET /api/v 500"], {"title": "Variações", "path": "/m/v.html"})
        self.assertNotIn("\n", msg)
        for piece in ("2 pontos", "Tela: http://a.localhost/x", "1) alinha o botão — Elemento: button.add · Componente: /p/ProductsTab.vue · Print: /p/1.png",
                      "2) preço à direita — Elemento: td.price · Print: /p/2.png", "Print da tela: /p/t.jpg",
                      "Erros da página: TypeError: x is undefined ; GET /api/v 500", "Deveria ficar assim: o mockup “Variações” em /m/v.html",
                      "corrija cada ponto"):
            self.assertIn(piece, msg)

    def test_ponto_sem_nota_e_recusado(self):
        with self.assertRaises(ValueError):
            pedidos.compose_many([{"text": "a"}, {"text": "  "}], "http://a.localhost", {})

    def test_doze_pontos_longos_cabem(self):
        pts = [{"text": "n" * 900, "element": {"selector": "s" * 400, "vue": "v" * 300}} for _ in range(12)]
        msg = pedidos.compose_many(pts, "http://a.localhost", {f"ponto-{i}": "/p/" + "x" * 60 for i in range(1, 13)})
        self.assertLessEqual(len(msg), pedidos.LIMIT)
        self.assertIn("12) ", msg)

    def test_print_de_referencia(self):
        msg = pedidos.compose("assim", "http://a.localhost", {}, {"ref": "/p/r.png"}, ref={"path": "/p/r.png"})
        self.assertIn("Deveria ficar assim (print de referência): /p/r.png", msg)

    def test_erros_da_pagina(self):
        now = 1_000_000_000
        console = [{"type": "error", "at": now - 500_000, "text": "velho"}, {"type": "log", "at": now, "text": "só log"},
                   {"type": "exception", "at": now - 1000, "text": "TypeError: x\n  at y"}]
        reqs = [{"method": "GET", "url": "http://a.localhost/api/ok", "status": 200}, {"method": "POST", "url": "http://a.localhost/api/v", "status": 500},
                {"method": "GET", "url": "http://a.localhost/x.js", "failed": "net::ERR_ABORTED"},
                {"method": "GET", "url": "http://a.localhost/velha", "status": 500, "at": now - 500_000}]
        self.assertEqual(pedidos.page_errors(console, reqs, now), ["TypeError: x", "POST /api/v → 500", "GET /x.js → net::ERR_ABORTED"])
        many = [{"type": "error", "at": now, "text": f"e{i}"} for i in range(9)]
        self.assertEqual(len(pedidos.page_errors(many, [], now)), 5)

    def test_print_so_da_pasta(self):
        p = pedidos.save_shots({"ponto-2": PNG})["ponto-2"]
        self.assertEqual(str(pedidos.print_file(os.path.basename(p))), p)
        for bad in ("../x.png", "a/b.png", "x.html", ""):
            self.assertIsNone(pedidos.print_file(bad))

    def test_termina_so_depois_do_envio_e_sem_pergunta(self):
        import time
        from datetime import datetime, timezone
        e = pedidos.track({"id": "a1", "sessionId": "s1", "points": []})
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
        idle, busy = {"status": "idle"}, {"status": "busy"}
        self.assertIsNone(pedidos.finished(e, busy, {"startedAt": iso(time.time() + 5)}))
        self.assertIsNone(pedidos.finished(e, idle, {"startedAt": iso(time.time() - 600)}))  # turno de antes do envio
        self.assertIsNone(pedidos.finished(e, idle, {"startedAt": iso(time.time() + 5), "ask": {"questions": []}}))
        self.assertEqual(pedidos.finished(e, idle, {"startedAt": iso(time.time() + 5)}), "conferir")
        self.assertEqual(pedidos.finished(e, None, None), "fechou")

    def test_nao_ficou_o_depois_vira_antes(self):
        e = {"id": "a1", "sessionId": "s1", "status": "conferir", "round": 1, "pedido": "alinha", "url": "http://a.localhost",
             "tela": "/p/t.jpg", "telaDepois": "/p/td.jpg", "reply": "feito",
             "points": [{"text": "alinha", "selector": "button.add", "antes": "/p/1.png", "depois": "/p/d1.jpg", "moved": False}]}
        t = pedidos.again(e)
        self.assertEqual((t["round"], t["tela"], t["points"][0]["antes"], t["points"][0]["depois"]), (2, "/p/td.jpg", "/p/d1.jpg", None))
        self.assertNotIn("reply", t)
        msg = pedidos.compose_again(e, "ainda\ntorto")
        self.assertTrue(msg.startswith("Ainda não ficou, pelo Jarbas: ainda torto"))
        for piece in ("Pedido anterior: alinha", "1) alinha — Elemento: button.add · Print de agora: /p/d1.jpg", "Print da tela agora: /p/td.jpg"):
            self.assertIn(piece, msg)


class RotaPedidoTest(unittest.TestCase):
    """server.pedido: acha o servidor, a sessão, salva os prints e entrega (ou põe na fila)."""

    def setUp(self):
        fresh()
        from jarbasd import server
        self.server = server
        self.sent = []
        self.deliver = server._deliver
        self.patches = [mock.patch.object(servers.sessions, "transcript_path", return_value=None),
                        mock.patch.object(servers, "srv_list", return_value=[srv("feat-x.nectar-reloaded", "s-dono"), srv("solto", "", OTHER, 4300)]),
                        mock.patch.object(server, "_deliver", side_effect=lambda a, t: self.sent.append((a["sessionId"], t)))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def body(self, **kw):
        return {"url": "http://feat-x.nectar-reloaded.localhost/#/boards", "text": "alinha o botão",
                "element": {"selector": "button.x"}, "shots": {"ponto": PNG}, **kw}

    def test_pela_url_vai_para_a_dona(self):
        code, out = self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, "variacoes")])
        self.assertEqual((code, out["session"]), (200, "variacoes"))
        sid, text = self.sent[0]
        self.assertEqual(sid, "s-dono")
        self.assertIn("Tela: http://feat-x.nectar-reloaded.localhost/#/boards", text)
        self.assertIn(out["prints"]["ponto"], text)
        self.assertTrue(pedidos.recent()[0]["ok"])

    def test_sessao_trabalhando_vai_para_a_fila(self):
        code, out = self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        self.assertTrue(out["queued"])
        self.assertEqual(self.sent, [])
        self.assertEqual(len(pedidos.queued()), 1)

    def test_sem_sessao_pede_para_escolher_e_a_escolha_fica(self):
        a = agent("s-eu", 20, WT, "eu")
        code, out = self.server.pedido(self.body(server="solto", url="http://solto.localhost/"), [a])
        self.assertEqual((code, out.get("choose")), (409, True))
        code, out = self.server.pedido(self.body(server="solto", url="http://solto.localhost/", sessionId="s-eu"), [a])
        self.assertEqual(code, 200)
        code, out = self.server.pedido(self.body(server="solto", url="http://solto.localhost/"), [a])
        self.assertEqual((code, len(self.sent)), (200, 2))

    def test_url_de_outro_host_vira_a_do_servidor(self):
        self.server.pedido(self.body(server="feat-x.nectar-reloaded", url="http://evil.example/x"), [agent("s-dono", 10, OTHER)])
        self.assertIn("Tela: http://feat-x.nectar-reloaded.localhost |", self.sent[0][1])

    def test_varios_pontos_com_erros_e_referencia_e_acompanha(self):
        body = {"url": "http://feat-x.nectar-reloaded.localhost/#/boards", "errors": ["GET /api/v → 500"], "ref": {"image": PNG}, "tela": JPG,
                "points": [{"text": "botão", "element": {"selector": "button.add"}, "ponto": PNG},
                           {"text": "preço", "element": {"selector": "td.price", "frame": "http://x/f"}, "ponto": PNG}]}
        code, out = self.server.pedido(body, [agent("s-dono", 10, OTHER, "variacoes")])
        self.assertEqual(code, 200, out)
        text = self.sent[0][1]
        for piece in ("2 pontos", out["prints"]["ponto-1"], out["prints"]["ponto-2"], "Erros da página: GET /api/v → 500",
                      "Deveria ficar assim (print de referência): " + out["prints"]["ref"]):
            self.assertIn(piece, text)
        [e] = pedidos.acomp()
        self.assertEqual((e["status"], e["sessionId"], e["round"], e["tela"]), ("trabalhando", "s-dono", 1, out["prints"]["tela"]))
        self.assertEqual([(p["selector"], p["frame"], p["antes"]) for p in e["points"]],
                         [("button.add", False, out["prints"]["ponto-1"]), ("td.price", True, out["prints"]["ponto-2"])])
        self.assertEqual(self.server.servers_view()["acomp"][0]["points"][0]["antes"], os.path.basename(out["prints"]["ponto-1"]))

    def test_referencia_de_artefato_vai_pelo_html(self):
        with mock.patch.object(self.server.artifacts, "_meta", return_value={"title": "Variações", "source": "/m/v.html"}):
            self.server.pedido(self.body(ref={"artifact": "abc"}), [agent("s-dono", 10, OTHER)])
        self.assertIn("Deveria ficar assim: o mockup “Variações” em /m/v.html", self.sent[0][1])

    def test_na_fila_so_acompanha_quando_entra(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        self.assertEqual(pedidos.acomp(), [])
        with mock.patch.object(self.server, "_agents", return_value=[agent("s-dono", 10, OTHER, "variacoes")]):
            self.server._deliver_queue()
        self.assertEqual([(e["status"], e["name"]) for e in pedidos.acomp()], [("trabalhando", "variacoes")])

    def test_nao_ficou_que_venceu_na_fila_volta_para_conferir(self):
        import time
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, "variacoes")])
        [e] = pedidos.acomp()
        pedidos.acomp_set(e["id"], status="conferir")
        self.server.conferir({"id": e["id"], "ok": False, "text": "ainda torto"}, [agent("s-dono", 10, OTHER, status="busy")])
        with mock.patch.object(self.server.push, "send_all"):
            pedidos.queued(time.time() + pedidos.QUEUE_TTL + 5)
        self.assertEqual((pedidos.acomp()[0]["status"], pedidos.acomp()[0]["falta"]), ("conferir", "ainda torto"))

    def test_fila_sem_terminal_avisa_na_hora(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        push = self.fila("terminal")
        self.server.threading.Event().wait(.1)
        push.assert_called_once()
        self.assertEqual(pedidos.queued(), [])

    def test_sessao_que_volta_a_trabalhar_no_meio_nao_perde_o_pedido(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        parada, andando = agent("s-dono", 10, OTHER, "variacoes"), agent("s-dono", 10, OTHER, "variacoes", status="busy")
        with mock.patch.object(self.server, "_agents", side_effect=[[parada], [andando]]), \
                mock.patch.object(self.server, "_foto_velha", return_value=False), mock.patch.object(self.server.push, "send_all") as push, \
                mock.patch.object(self.server, "_deliver", side_effect=self.server.answer.Refused("já foi respondida")):
            self.server._deliver_queue()
        push.assert_not_called()
        self.assertEqual(len(pedidos.queued()), 1)

    def envia(self, erro, hand=False):
        """A entrega de verdade, com o terminal respondendo `erro` (None = registrou)."""
        parada = agent("s-dono", 10, OTHER, "variacoes")
        foto = {"sessions": [{"sessionId": "s-dono", "name": "variacoes", "since": "t1"}], "pending": []}
        demora = lambda *a, **k: (self.server.time.sleep(.05), erro and (_ for _ in ()).throw(erro))
        with mock.patch.object(self.server, "_agents", return_value=[agent("s-dono", 10, OTHER, "variacoes", status="busy") if erro else parada]) as ags, \
                mock.patch.object(self.server, "_foto_velha", return_value=False), mock.patch.object(self.server.push, "send_all") as push, \
                mock.patch.object(self.server, "_snapshot", foto), mock.patch.object(self.server, "_deliver", self.deliver), \
                mock.patch.object(self.server.answer, "send", side_effect=demora) as send:
            ags.side_effect = lambda *a, **k: [parada] if not send.called else [agent("s-dono", 10, OTHER, "variacoes", status="busy")]
            if hand:
                return self.server._hand({"id": "h1", "sessionId": "s-dono", "text": "oi", "track": {"pedido": "oi"}}, parada), send
            self.server._deliver_queue()
        return push, send

    def test_a_missao_fica_sabendo_de_tudo_o_que_entra_na_sessao_dela(self):
        """Prévia, artefato e "Falar com o Jarbas" passam todos por _deliver: sem isto, a missão pronta deixava o push subir sem o pedido."""
        foto = {"sessions": [{"sessionId": "s-dono", "name": "variacoes", "since": "t1"}], "pending": []}
        for erro, avisa in ((None, 1), ("enviado", 1), ("digitado", 0), ("caixa", 0)):
            falha = self.server.answer.Refused("não deu", erro) if erro else None
            with self.subTest(erro=erro), mock.patch.object(self.server, "_snapshot", foto), mock.patch.object(self.server.answer, "send", side_effect=falha), \
                    mock.patch.object(self.server.missao, "recebeu") as recebeu:
                try:
                    self.deliver(agent("s-dono", 10, OTHER, "variacoes"), "oi")
                except self.server.answer.Refused:
                    pass
                self.assertEqual(recebeu.call_count, avisa)

    def test_enter_dado_e_registro_lento_conta_como_entregue_uma_vez(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        antes = self.server.time.time()
        push, send = self.envia(self.server.answer.Refused("ainda não registrou", "enviado"))
        push.assert_not_called()
        self.assertEqual((send.call_count, pedidos.queued()), (1, []))
        self.assertTrue(pedidos.recent()[0]["ok"])
        self.assertLess(pedidos.acomp()[0]["sentAt"] - antes, .05)  # a hora de antes do Enter: o turno dela já começou quando registrou

    def test_digitado_sem_certeza_do_enter_sai_da_fila_com_aviso(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        push, send = self.envia(self.server.answer.Refused("Digitei, mas confira no terminal.", "digitado"))
        self.assertEqual((send.call_count, pedidos.queued()), (1, []))  # ocupada depois de digitar: pode ser o próprio pedido rodando
        push.assert_called_once()
        self.assertFalse(pedidos.recent()[0]["ok"])

    def test_jarbas_que_caiu_no_meio_do_envio_nao_digita_de_novo(self):
        for chegou in (True, False):
            with self.subTest(chegou=chegou):
                fresh()
                self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
                pedidos.tentou(pedidos.queued()[0]["id"], True)
                texto = pedidos.queued()[0]["text"]
                with mock.patch.object(self.server.sessions, "prompts_since", return_value=[("t", texto)] if chegou else []):
                    push, send = self.envia(None)
                self.assertEqual((send.call_count, pedidos.queued(), pedidos.recent()[0]["ok"], push.call_count), (0, [], chegou, 0 if chegou else 1))

    def test_terminal_que_nao_recebeu_o_texto_tenta_de_novo(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        push, _ = self.envia(self.server.answer.Refused("O terminal não recebeu o texto.", "vazia"))
        push.assert_not_called()
        self.assertEqual([e["tentou"]["duvida"] for e in pedidos.queued()], [False])
        push, send = self.envia(None)
        self.assertEqual((send.call_count, pedidos.queued(), pedidos.recent()[0]["ok"]), (1, [], True))

    def test_enter_dado_direto_na_sessao_parada_tambem_conta(self):
        (status, resp), send = self.envia(self.server.answer.Refused("ainda não registrou", "enviado"), hand=True)
        self.assertEqual((status, send.call_count), (200, 1))

    def test_terminal_que_nao_respondeu_deixa_na_fila(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        push, _ = self.envia(TimeoutError("tmux"))
        push.assert_not_called()
        self.assertEqual(len(pedidos.queued()), 1)

    def test_pedido_novo_nao_passa_na_frente_do_que_espera(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        pedidos.esperando(pedidos.queued()[0]["id"], "Há texto na caixa.")
        resp = self.server._hand({"id": "h2", "sessionId": "s-dono", "text": "outro"}, agent("s-dono", 10, OTHER))[1]
        self.assertEqual((resp["queued"], resp["atras"], resp["motivo"]), (True, True, "Há texto na caixa."))  # parada: não diz que está trabalhando
        self.assertEqual((self.sent, [e["id"] for e in pedidos.queued()][-1]), ([], "h2"))

    def test_motivo_da_espera_some_quando_a_sessao_volta_a_trabalhar(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        self.fila("caixa")
        self.assertIn("espera", pedidos.queued()[0])
        with mock.patch.object(self.server, "_agents", return_value=[agent("s-dono", 10, OTHER, status="busy")]):
            self.server._deliver_queue()
        self.assertNotIn("espera", pedidos.queued()[0])

    def test_texto_esquecido_na_caixa_avisa_uma_vez_com_o_motivo(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        self.fila("caixa").assert_not_called()
        self.assertEqual(pedidos.queued()[0]["espera"]["erro"], "não deu")
        with mock.patch.object(pedidos, "AVISA_ESPERA", 0):
            push = self.fila("caixa")
            self.server.threading.Event().wait(.1)
            push.assert_called_once()
            self.assertIn("não deu", push.call_args[0][0]["body"])
            self.fila("caixa").assert_not_called()
        self.assertEqual(len(pedidos.queued()), 1)
        self.fila()  # você limpou a caixa: entra
        self.assertEqual((len(self.sent), pedidos.queued()), (1, []))

    def test_print_interrompido_pelo_reinicio_volta_a_ser_acompanhado(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER)])
        [e] = pedidos.acomp()
        pedidos.acomp_set(e["id"], status="conferindo")
        pedidos.retomar()
        self.assertEqual(pedidos.acomp()[0]["status"], "trabalhando")

    def test_gravar_ao_mesmo_tempo_nao_perde_pedido(self):
        import threading
        ts = [threading.Thread(target=lambda i=i: (pedidos.enqueue({"id": f"q{i}", "sessionId": "s", "text": "t"}), pedidos.track({"id": f"a{i}", "sessionId": "s"}),
                                                   pedidos.acomp_set(f"a{i}", status="conferir"))) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual((len(pedidos.queued()), sum(e["status"] == "conferir" for e in pedidos.acomp())), (20, 20))

    def test_fila_e_conferencia_leem_a_lista_na_hora(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        with mock.patch.object(self.server, "_agents", return_value=[]) as lista, mock.patch.object(self.server.push, "send_all"):
            self.server._deliver_queue()
            self.server._check_done()
        self.assertEqual([c.kwargs for c in lista.call_args_list], [{"fresh": True}] * 2)

    def test_card_de_instrucao_nao_bloqueia_o_que_voce_manda(self):
        self.patches[-1].stop()
        try:
            snap = {"sessions": [{"sessionId": "s-dono", "name": "x", "since": "t1"}], "pending": [{"sessionId": "s-dono", "source": "regra", "answerable": True}]}
            with mock.patch.object(self.server, "_snapshot", snap), mock.patch.object(self.server.answer, "send") as send:
                self.server._deliver(agent("s-dono", 10, OTHER), "oi")
            send.assert_called_once()
        finally:
            self.patches[-1].start()

    def fila(self, code=None, foto="t1", agente=True):
        """Uma volta da fila: a sessão parou no turno t1; foto = o turno que a tela ainda mostra."""
        def deliver(a, t):
            if code is not None:
                raise self.server.answer.Refused("não deu", code)
            self.sent.append((a["sessionId"], t))
        agentes = [agent("s-dono", 10, OTHER, "variacoes")] if agente else []
        with mock.patch.object(self.server, "_agents", return_value=agentes), mock.patch.object(self.server, "_deliver", side_effect=deliver), \
                mock.patch.object(self.server, "_snapshot", {"sessions": [{"sessionId": "s-dono", "since": foto}]}), \
                mock.patch.object(self.server, "read_turn", return_value={"x": 1}), mock.patch.object(self.server.sessions, "turn_since", return_value="t1"), \
                mock.patch.object(self.server.push, "send_all") as push:
            self.server._deliver_queue()
        return push

    def test_fila_espera_a_foto_nova_em_vez_de_perder_o_pedido(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        self.fila(foto="t0")
        self.assertEqual((self.sent, len(pedidos.queued())), ([], 1))
        self.fila()
        self.assertEqual((len(self.sent), pedidos.queued()), (1, []))

    def test_fila_com_dialogo_aberto_ou_texto_na_caixa_espera(self):
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, status="busy")])
        for code in ("ocupada", "caixa"):
            self.fila(code).assert_not_called()
            self.assertEqual(len(pedidos.queued()), 1)

    def test_fila_que_nao_entra_avisa_e_o_nao_ficou_volta_para_conferir(self):
        a = [agent("s-dono", 10, OTHER, "variacoes")]
        self.server.pedido(self.body(), a)
        [e] = pedidos.acomp()
        pedidos.acomp_set(e["id"], status="conferir")
        self.server.conferir({"id": e["id"], "ok": False, "text": "ainda torto"}, [agent("s-dono", 10, OTHER, status="busy")])
        self.assertEqual(pedidos.acomp()[0]["status"], "fila")
        push = self.fila(agente=False)
        self.assertIn("A sessão fechou antes de parar", push.call_args[0][0]["body"])
        self.assertEqual((pedidos.acomp()[0]["status"], pedidos.queued()), ("conferir", []))
        v = self.server.servers_view()["acomp"][0]  # a tela diz por que não foi e devolve o que você escreveu
        self.assertEqual((v["naoFoi"], v["falta"]), ("A sessão fechou antes de parar.", "ainda torto"))
        self.server.conferir({"id": e["id"], "ok": False, "text": "ainda torto"}, a)
        v = self.server.servers_view()["acomp"][0]
        self.assertEqual((v["status"], v["naoFoi"], v["falta"]), ("trabalhando", None, None))

    def test_pedido_na_sessao_da_missao_entra_em_qualquer_nivel(self):
        self.patches[-1].stop()
        try:
            for ids, vale in (({"s-dono"}, True), (set(), False)):
                with mock.patch.object(self.server, "_snapshot", {"sessions": [{"sessionId": "s-dono", "name": "x", "since": "t1"}]}), \
                        mock.patch.object(self.server.missao, "sessoes", return_value=ids), mock.patch.object(self.server.answer, "send") as send:
                    self.server._deliver(agent("s-dono", 10, OTHER), "oi")
                self.assertEqual(send.call_args.kwargs["missao"], vale)
        finally:
            self.patches[-1].start()

    def test_termina_tira_o_depois_e_avisa(self):
        import time
        from datetime import datetime, timezone
        self.server.pedido(self.body(), [agent("s-dono", 10, OTHER, "variacoes")])
        [e] = pedidos.acomp()
        later = datetime.fromtimestamp(time.time() + 3, timezone.utc).isoformat()
        after = {"points": [{**e["points"][0], "depois": "/p/d.jpg", "moved": False}], "telaDepois": "/p/td.jpg"}
        with mock.patch.object(self.server, "_agents", return_value=[agent("s-dono", 10, OTHER, "variacoes")]), \
                mock.patch.object(self.server.sessions, "transcript_path", return_value=Path("/x.jsonl")), \
                mock.patch.object(self.server.sessions, "read_turn", return_value={"startedAt": later, "text": "Alinhei."}), \
                mock.patch.object(self.server, "_after_shots", return_value=after), \
                mock.patch.object(self.server.push, "send_all") as push:
            self.server._check_done()
        [e] = pedidos.acomp()
        self.assertEqual((e["status"], e["reply"], e["points"][0]["depois"], e["telaDepois"]), ("conferir", "Alinhei.", "/p/d.jpg", "/p/td.jpg"))
        self.assertEqual(push.call_args[0][0]["url"], f"/#/pedido/{e['id']}")

    def test_conferir_nao_ficou_volta_para_a_sessao_e_ficou_bom_fecha(self):
        a = [agent("s-dono", 10, OTHER, "variacoes")]
        self.server.pedido(self.body(), a)
        [e] = pedidos.acomp()
        self.assertEqual(self.server.conferir({"id": e["id"], "ok": False, "text": "x"}, a)[0], 409)  # ainda com a sessão
        pedidos.acomp_set(e["id"], status="conferir", points=[{**e["points"][0], "depois": "/p/d.jpg"}], telaDepois="/p/td.jpg")
        code, out = self.server.conferir({"id": e["id"], "ok": False, "text": "ainda torto"}, a)
        self.assertEqual(code, 200, out)
        self.assertTrue(self.sent[-1][1].startswith("Ainda não ficou, pelo Jarbas: ainda torto"))
        [e] = pedidos.acomp()
        self.assertEqual((e["status"], e["round"], e["points"][0]["antes"], e["pedido"]), ("trabalhando", 2, "/p/d.jpg", "ainda torto"))
        self.assertEqual(self.server.conferir({"id": e["id"], "ok": True}, a), (200, {"ok": True}))
        self.assertEqual(pedidos.acomp()[0]["status"], "ok")
        self.assertEqual(self.server.conferir({"id": "nao-existe", "ok": True}, a)[0], 404)

    def test_tela_fora_do_srv(self):
        code, out = self.server.pedido(self.body(url="http://outro.localhost/"), [agent("s-dono", 10, OTHER)])
        self.assertEqual(code, 409)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()


def git(*args, cwd):
    import subprocess
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class PortasTest(unittest.TestCase):
    """Sem o srv: os servidores saem das portas abertas e a dona é a sessão de onde o processo descende."""

    @classmethod
    def setUpClass(cls):
        cls.main = TMP / "loja"
        cls.main.mkdir()
        git("init", "-q", "-b", "main", cwd=cls.main)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x", cwd=cls.main)
        cls.wt = TMP / "loja-carrinho"
        git("worktree", "add", "-q", "-b", "feat/Carrinho", str(cls.wt), cwd=cls.main)

    def read(self, listen, cwds, parents=None, http=lambda port: True):
        with mock.patch.object(servers, "_listening", return_value=listen), \
             mock.patch.object(servers, "_cwds", side_effect=lambda pids: {p: cwds[p] for p in pids if p in cwds}), \
             mock.patch.object(servers, "_parents", return_value=parents or {}), \
             mock.patch.object(servers, "_answers_http", side_effect=http):
            return servers._read_ports()

    def test_nome_no_padrao_do_srv(self):
        ss = self.read({10: ("node", {5173}), 11: ("java", {8080})}, {10: str(self.wt), 11: str(self.main / ".")})
        self.assertEqual({s["name"]: s["url"] for s in ss}, {"feat-carrinho.loja": "http://localhost:5173", "loja": "http://localhost:8080"})

    def test_segunda_porta_da_mesma_pasta_leva_a_porta_no_nome(self):
        ss = self.read({10: ("node", {5173, 5174})}, {10: str(self.wt)})
        self.assertEqual([s["name"] for s in ss], ["feat-carrinho.loja", "feat-carrinho.loja:5174"])

    def test_ruido_fica_fora(self):
        ss = self.read({1: ("claude", {50000}), 2: ("node", {80}), 3: ("Dropbox", {17600}), 4: ("node", {5000}), 5: ("node", {24678})},
                       {1: str(self.main), 2: str(self.main), 3: "/", 4: str(OTHER), 5: str(self.wt)}, http=lambda port: port != 24678)
        self.assertEqual(ss, [])  # o Claude, porta < 1024, pasta "/", pasta fora de git, hot reload que não é tela

    def test_dona_pela_linhagem_do_processo(self):
        ss = self.read({10: ("node", {5173})}, {10: str(self.wt)}, parents={10: 9, 9: 700, 700: 1})
        r = servers.view([agent("s-dona", 700, OTHER), agent("s-outra", 800, self.wt)], ss)["servers"][0]
        self.assertEqual((r["session"]["sessionId"], r["how"]), ("s-dona", "dono"))

    def test_fora_da_linhagem_sugere_pela_pasta(self):
        ss = self.read({10: ("node", {5173})}, {10: str(self.wt)}, parents={10: 1})
        with mock.patch.object(servers.sessions, "transcript_path", return_value=None):
            r = servers.view([agent("s-wt", 800, self.wt)], ss)["servers"][0]
        self.assertIsNone(r["session"])
        self.assertEqual([x["sessionId"] for x in r["suggest"]], ["s-wt"])

    def test_url_casa_pela_porta(self):
        ss = [{"name": "a", "url": "http://localhost:5173"}, {"name": "b", "url": "http://localhost:5174"}, srv("feat-x.nectarcrm")]
        self.assertEqual(servers.by_url("http://127.0.0.1:5174/#/x", ss)["name"], "b")
        self.assertEqual(servers.by_url("http://localhost:5173/", ss)["name"], "a")
        self.assertIsNone(servers.by_url("http://localhost:9999/", ss))
        self.assertEqual(servers.by_url("http://feat-x.nectarcrm.localhost/crm", ss)["name"], "feat-x.nectarcrm")


class AbaReusadaTest(unittest.TestCase):
    """browser_open de uma sessão reusa a aba do mesmo projeto no mesmo site em vez de abrir outra."""

    def setUp(self):
        from jarbasd import browser
        self.browser = browser
        browser.OWNERS_FILE.parent.mkdir(parents=True, exist_ok=True)
        if browser.OWNERS_FILE.exists():
            browser.OWNERS_FILE.unlink()
        self.tabs = []
        self.calls = []
        for guardado in (browser._mortos, browser._uso, browser._ciclos, browser._sumidas):
            guardado.clear()
        browser._olhou["em"] = None
        chromes = mock.patch.dict(browser._ext, browsers={})
        chromes.start()
        self.addCleanup(chromes.stop)

        def call(op, args=None, **kw):
            self.calls.append((op, args))
            if op == "tabs":
                return [dict(t) for t in self.tabs]
            if op == "open":
                tid = 100 + sum(1 for op_, _ in self.calls if op_ == "open")
                self.tabs.append({"tab": tid, "url": args["url"], "active": False})
                return {"tab": tid, "url": args["url"]}
            if op == "navigate":
                next(t for t in self.tabs if t["tab"] == args["tab"])["url"] = args["url"]
                return {"tab": args["tab"], "url": args["url"]}
        self.patch = mock.patch.object(browser, "call", side_effect=call)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def ops(self):
        return [op for op, _ in self.calls if op != "tabs"]

    def test_mesmo_projeto_mesmo_site_reusa(self):
        a = self.browser.open_for("http://x.localhost/#/a", "/proj")
        b = self.browser.open_for("http://x.localhost/#/b", "/proj")
        self.assertEqual(a["tab"], b["tab"])
        self.assertTrue(b["reused"])
        self.assertEqual(self.ops(), ["open", "navigate"])

    def test_outro_site_abre_outra(self):
        a = self.browser.open_for("http://x.localhost/", "/proj")
        b = self.browser.open_for("http://y.localhost/", "/proj")
        self.assertNotEqual(a["tab"], b["tab"])

    def test_aba_de_outro_projeto_nao_e_tocada(self):
        a = self.browser.open_for("http://localhost:5173/", "/outro")
        b = self.browser.open_for("http://localhost:5173/", "/proj")
        self.assertNotEqual(a["tab"], b["tab"])

    def test_aba_sem_dono_no_mesmo_site_e_adotada(self):
        self.tabs.append({"tab": 7, "url": "http://x.localhost/#/velha", "active": False})
        self.assertEqual(self.browser.open_for("http://x.localhost/#/nova", "/proj")["tab"], 7)

    def test_aba_sem_dono_em_site_da_internet_nao_e_adotada(self):
        self.tabs.append({"tab": 7, "url": "https://claude.ai/artifact/a", "active": False})
        self.assertNotEqual(self.browser.open_for("https://claude.ai/artifact/b", "/proj")["tab"], 7)

    def test_aba_da_tela_ao_vivo_fica_de_fora(self):
        tela = self.browser.open_for("http://x.localhost/", "tela:x")
        self.assertNotEqual(self.browser.open_for("http://x.localhost/", "/proj")["tab"], tela["tab"])
        self.assertEqual(self.browser.owned("tela:x"), tela["tab"])

    def test_tela_reusa_a_dela_sem_sair_da_pagina(self):
        a = self.browser.open_for("http://x.localhost/", "tela:x")
        self.tabs[0]["url"] = "http://x.localhost/#/outra"
        b = self.browser.open_for("http://x.localhost/", "tela:x", go=False)
        self.assertEqual((b["tab"], b["url"]), (a["tab"], "http://x.localhost/#/outra"))
        self.assertEqual(self.ops(), ["open"])

    def test_sem_dono_reusa_sem_anotar(self):  # MCP de antes desta versão
        self.tabs.append({"tab": 7, "url": "http://x.localhost/", "active": False})
        self.assertEqual(self.browser.open_for("http://x.localhost/b", None)["tab"], 7)
        self.assertFalse(self.browser.OWNERS_FILE.exists())

    def test_duas_sessoes_na_mesma_pasta_nao_dividem(self):
        a = self.browser.open_for("http://x.localhost/", f"/proj#{os.getpid()}")
        b = self.browser.open_for("http://x.localhost/", f"/proj#{os.getppid()}")
        self.assertNotEqual(a["tab"], b["tab"])
        self.assertEqual(self.browser.open_for("http://x.localhost/b", f"/proj#{os.getpid()}")["tab"], a["tab"])

    def test_aba_de_sessao_fechada_e_adotada(self):
        morto = subprocess.Popen(["true"])
        morto.wait()
        a = self.browser.open_for("http://x.localhost/", f"/outro#{morto.pid}")
        self.browser._mortos[f"/outro#{morto.pid}"] = time.monotonic() - self.browser.SEM_DONO_S  # já passou o prazo de quem retoma
        self.assertEqual(self.browser.open_for("http://x.localhost/", f"/proj#{os.getpid()}")["tab"], a["tab"])
        self.assertEqual(self.browser.owned(f"/proj#{os.getpid()}"), a["tab"])

    def test_aba_anotada_so_com_a_pasta_vai_para_a_sessao_da_mesma_pasta(self):
        a = self.browser.open_for("http://x.localhost/", "/proj")
        self.assertNotEqual(self.browser.open_for("http://x.localhost/", f"/outro#{os.getpid()}")["tab"], a["tab"])
        self.assertEqual(self.browser.open_for("http://x.localhost/", f"/proj#{os.getpid()}")["tab"], a["tab"])

    def test_nome_volta_para_a_mesma_aba_e_nao_divide(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        ida = b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "qa login"}, eu)
        outro = b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "qa-lista"}, eu)
        geral = b.pela_sessao("open", {"url": "http://x.localhost/"}, eu)
        self.assertEqual(len({ida["tab"], outro["tab"], geral["tab"]}), 3)
        volta = b.pela_sessao("open", {"url": "http://y.localhost/", "aba": "qa-login", "new": True}, eu)
        self.assertEqual((volta["tab"], volta["reused"]), (ida["tab"], True))  # em outro site e mesmo com new
        self.assertEqual(b.pela_sessao("open", {"url": "http://x.localhost/2"}, eu)["tab"], geral["tab"])

    def test_nova_tem_dono_e_nao_e_pega_por_ninguem(self):
        eu, outra, b = f"/proj#{os.getpid()}", f"/proj#{os.getppid()}", self.browser
        nova = b.pela_sessao("open", {"url": "http://x.localhost/", "new": True}, eu)["tab"]
        self.assertNotIn(nova, {b.pela_sessao("open", {"url": "http://x.localhost/"}, o)["tab"] for o in (eu, outra)})

    def test_aba_de_outra_sessao_so_para_ler(self):
        eu, outra, b = f"/proj#{os.getpid()}", f"/proj#{os.getppid()}", self.browser
        tab = b.pela_sessao("open", {"url": "http://x.localhost/"}, outra)["tab"]
        self.tabs.append({"tab": 7, "url": "http://x.localhost/popup", "active": False, "opener": tab})
        tela = b.open_for("http://x.localhost/", "tela:x")["tab"]
        lote = {"actions": [{"op": "page_text", "args": {"tab": tab}}, {"op": "click", "args": {"tab": tab}}]}
        for op, args in [("click", {"tab": tab}), ("navigate", {"tab": tab, "url": "http://z"}), ("close", {"tab": str(tab)}), ("eval", {"tab": tab}),
                         ("click", {"tab": 7}), ("click", {"tab": tela}), ("batch", lote)]:
            self.calls.clear()
            with self.assertRaisesRegex(b.Failed, "outra sessão"):
                b.pela_sessao(op, args, eu)
            self.assertEqual(self.ops(), [])
        b.pela_sessao("screenshot", {"tab": tab}, eu)
        b.pela_sessao("click", {"tab": tab}, outra)
        self.assertEqual(self.ops(), ["screenshot", "click"])
        self.assertEqual({t["tab"]: t["dono"] for t in b.pela_sessao("tabs", {}, eu)}, {tab: "outra sessão", 7: "outra sessão", tela: "tela ao vivo"})

    def test_mexer_numa_aba_livre_vira_dono(self):
        eu, outra, b = f"/proj#{os.getpid()}", f"/proj#{os.getppid()}", self.browser
        self.tabs.append({"tab": 7, "url": "http://x.localhost/", "active": False})
        b.pela_sessao("screenshot", {"tab": 7}, eu)  # só ler não toma
        self.assertEqual(b._owners(), {})
        b.pela_sessao("click", {"tab": 7}, eu)
        with self.assertRaisesRegex(b.Failed, "outra sessão"):
            b.pela_sessao("click", {"tab": 7}, outra)
        b.pela_sessao("click", {"tab": 7}, eu)

    def test_lista_vazia_para_esta_sessao_abre_uma_em_branco(self):
        eu, outra, b = f"/proj#{os.getpid()}", f"/proj#{os.getppid()}", self.browser
        b.pela_sessao("open", {"url": "http://x.localhost/"}, outra)
        got = b.pela_sessao("tabs", {"create_if_empty": True}, eu)
        self.assertEqual([t["dono"] for t in got], ["outra sessão", "esta sessão"])

    def test_faxina_fecha_so_as_da_sessao_que_acabou(self):
        morto = subprocess.Popen(["true"])
        morto.wait()
        b = self.browser
        velha = b.pela_sessao("open", {"url": "http://a.localhost/"}, f"/proj#{morto.pid}")["tab"]
        frente = b.pela_sessao("open", {"url": "http://b.localhost/"}, f"/proj#{morto.pid}")["tab"]
        viva = b.pela_sessao("open", {"url": "http://c.localhost/"}, f"/proj#{os.getpid()}")["tab"]
        tela = b.open_for("http://d.localhost/", "tela:d")["tab"]
        self.tabs[1]["active"] = True
        self.tabs += [{"tab": 7, "url": "http://e.localhost/", "active": False}, {"tab": 8, "url": "http://a.localhost/p", "active": False, "opener": velha}]
        b._mortos.clear()
        with mock.patch.object(b, "connected", return_value=True), mock.patch.object(b, "browsers", return_value=[{"browser": "um", "name": "Chrome"}]):
            self.assertEqual(b.faxina(now=1000), [])  # espera: quem retoma a sessão pega de volta
            self.assertEqual(b.faxina(now=1000 + b.SEM_DONO_S), [velha, 8])
        fechou = [a["tab"] for op, a in self.calls if op == "close"]
        self.assertFalse({frente, viva, tela, 7} & set(fechou))

    def limpa(self, now):
        b = self.browser
        with mock.patch.object(b, "connected", return_value=True), mock.patch.object(b, "browsers", return_value=[{"browser": "um", "name": "Chrome"}]):
            fechou = b.faxina(now=now)
        self.tabs[:] = [t for t in self.tabs if t["tab"] not in fechou]
        return fechou

    def test_sem_uso_fecha_com_a_sessao_viva(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        parada = b.pela_sessao("open", {"url": "http://a.localhost/#/tela", "aba": "qa"}, eu)["tab"]
        usada = b.pela_sessao("open", {"url": "http://b.localhost/", "aba": "outra"}, eu)["tab"]
        script = b.pela_sessao("open", {"url": "http://c.localhost/"}, "nome-sem-pid")["tab"]
        b.open_for("http://d.localhost/", "tela:d")
        b.pela_sessao("open", {"url": "http://e.localhost/", "aba": "frente"}, eu)
        self.tabs[-1]["active"] = True
        self.tabs += [{"tab": 7, "url": "https://site.com/", "active": False}, {"tab": 8, "url": "http://localhost:15191/x", "active": False},
                      {"tab": 9, "url": "https://claude.ai/artifact/a", "active": False, "opener": parada}]
        self.assertEqual(self.limpa(1000), [])  # sem uso conhecido conta a partir de agora, não de sempre
        b._uso[usada] = 2000
        self.assertEqual(self.limpa(1000 + b.OCIOSA_S), [parada, script, 8])
        for op in ("click", "screenshot", "close"):
            with self.assertRaisesRegex(b.Failed, r"sem uso.*url=http://a\.localhost/#/tela e aba=\"qa\""):
                b.ainda_aberta({"tab": str(parada), "op": op})
        b.ainda_aberta({"tab": usada})
        volta = b.pela_sessao("open", {"aba": "qa"}, eu)  # só o nome: volta onde estava
        self.assertEqual((volta["url"], volta.get("reused")), ("http://a.localhost/#/tela", None))

    def test_faxina_nao_pergunta_ao_chrome_a_cada_volta(self):
        self.limpa(1000)
        self.limpa(1000 + self.browser.OLHA_S - 1)
        self.assertEqual(len(self.calls), 1)

    def test_acima_do_limite_fecha_a_parada_ha_mais_tempo(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        abas = [b.pela_sessao("open", {"url": "http://x.localhost/", "aba": f"qa-{i}"}, eu)["tab"] for i in range(7)]
        b._uso.update({t: 5000 for t in abas})
        self.assertEqual(self.limpa(5000 + b.EM_USO_S - 1), [])  # sete agentes trabalhando: cada um fica com a sua
        b._uso.update({t: 5000 + i for i, t in enumerate(abas)})
        self.assertEqual(self.limpa(5100 + b.EM_USO_S), abas[:2])

    def test_ciclo_que_terminou_fecha_so_o_que_ficou_para_tras(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        velha, nova = (b.pela_sessao("open", {"url": "http://x.localhost/", "aba": a}, eu)["tab"] for a in ("c1", "c2"))
        outra = b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "c1"}, f"/proj#{os.getppid()}")["tab"]
        b._uso.update({velha: 900, outra: 900, nova: 1010})  # o ciclo 2 já estava rodando na dele
        with mock.patch("jarbasd.sessions.do_pid", side_effect=lambda pid: "s1" if pid == str(os.getpid()) else "s2"):
            b.terminou("s1", "ciclo 1", now=1000)
            b.terminou("s1", "ciclo 1", now=5000)  # a mesma mensagem lida de novo não conta outra vez
            self.assertEqual(self.limpa(1010), [])
            self.assertEqual(self.limpa(1200), [velha])
        self.assertIn(nova, [t["tab"] for t in self.tabs])

    def test_voltou_a_ser_usada_no_meio_da_faxina_fica(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        um, dois = (b.pela_sessao("open", {"url": "http://x.localhost/", "aba": a}, eu)["tab"] for a in ("a", "b"))
        self.limpa(1000)
        call = b.call.side_effect

        def no_meio(op, args=None, **kw):
            if op == "close":
                b._uso[dois] = 9999
            return call(op, args, **kw)
        with mock.patch.object(b, "call", side_effect=no_meio):
            self.assertEqual(self.limpa(1000 + b.OCIOSA_S), [um])

    def test_lista_velha_nao_apaga_o_dono_de_quem_abriu_no_meio(self):
        b, call = self.browser, self.browser.call.side_effect

        def no_meio(op, args=None, **kw):
            out = call(op, args, **kw)
            if op == "tabs":  # outro agente abriu depois que esta lista foi tirada
                b._set_owner(900, "/outro#1")
            return out
        with mock.patch.object(b, "call", side_effect=no_meio):
            b.open_for("http://x.localhost/", "/proj")
        self.assertIn("900", b._owners())

    def test_popup_segue_com_o_dono_quando_a_mae_fecha(self):
        b, eu = self.browser, f"/proj#{os.getpid()}"
        mae = b.pela_sessao("open", {"url": "http://x.localhost/"}, eu)["tab"]
        with mock.patch.object(b, "call", return_value={"closed": mae, "popups": [7]}):
            b.pela_sessao("close", {"tab": mae}, eu)
        self.assertEqual(b._owners(), {"7": [eu, "popup"]})

    def morta(self, pasta="/proj"):
        p = subprocess.Popen(["true"])
        p.wait()
        return f"{pasta}#{p.pid}"

    def test_retomada_acha_cada_aba_pelo_nome(self):
        b, eu, velha = self.browser, f"/proj#{os.getpid()}", self.morta()
        login, lista = (b.pela_sessao("open", {"url": "http://x.localhost/", "aba": n}, velha)["tab"] for n in ("login", "lista"))
        self.assertEqual(b.pela_sessao("open", {"url": "http://y.localhost/", "aba": "lista"}, eu)["tab"], lista)
        self.assertNotEqual(b.pela_sessao("open", {"url": "http://x.localhost/"}, eu)["tab"], login)
        b.pela_sessao("click", {"tab": login}, eu)  # mexer antes de abrir não perde o nome
        self.assertEqual(b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "login"}, eu)["tab"], login)

    def test_recem_fechada_so_a_mesma_pasta_mexe(self):
        b, velha = self.browser, self.morta()
        eu, outra = f"/proj#{os.getpid()}", f"/outro#{os.getpid()}"
        tab = b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "qa"}, velha)["tab"]
        for op, args in (("click", {"tab": tab}), ("close", {"tab": tab}), ("batch", {"actions": [{"op": "click", "args": {"tab": tab}}]})):
            with self.assertRaisesRegex(b.Failed, "outra sessão"):
                b.pela_sessao(op, args, outra)
        self.assertNotEqual(b.pela_sessao("open", {"url": "http://x.localhost/", "aba": "qa"}, outra)["tab"], tab)
        self.assertEqual([t["dono"] for t in b.pela_sessao("tabs", {}, outra)], ["outra sessão", "esta sessão"])
        self.assertEqual(b.pela_sessao("open", {"aba": "qa"}, eu)["tab"], tab)  # quem retoma pega na hora
        b._set_owner(tab, velha)
        b._mortos[velha] = time.monotonic() - b.SEM_DONO_S
        b.pela_sessao("click", {"tab": tab}, outra)  # passou o prazo: livre para todos
        self.assertEqual(b._owners()[str(tab)], outra)

    def test_mexer_e_depois_abrir_o_mesmo_site_volta_a_mesma_aba(self):
        self.tabs.append({"tab": 7, "url": "http://x.localhost/", "active": False})
        eu, b = f"/proj#{os.getpid()}", self.browser
        b.pela_sessao("click", {"tab": 7}, eu)
        self.assertEqual(b.pela_sessao("open", {"url": "http://x.localhost/b"}, eu)["tab"], 7)

    def test_so_o_nome_nao_perde_a_pagina(self):
        eu, b = f"/proj#{os.getpid()}", self.browser
        a = b.pela_sessao("open", {"url": "http://x.localhost/form", "aba": "qa"}, eu)
        self.assertEqual(b.pela_sessao("open", {"aba": "qa"}, eu)["url"], a["url"])
        self.assertEqual(self.ops(), ["open"])

    def test_aba_escrita_de_outro_jeito_nao_fura_o_bloqueio(self):
        eu, outra, b = f"/proj#{os.getpid()}", f"/proj#{os.getppid()}", self.browser
        tab = b.pela_sessao("open", {"url": "http://x.localhost/"}, outra)["tab"]
        self.calls.clear()
        for t in (f"{tab}.0", f"{tab}e0", hex(tab), float(tab), f" {tab} ", True, tab + .5, [tab]):
            for op, args in (("click", {"tab": t}), ("close", {"tab": t}), ("batch", {"tab": t, "actions": [{"op": "click", "args": {}}]}),
                             ("batch", {"actions": [{"op": "click", "args": {"tab": t}}]})):
                with self.assertRaises(b.Failed):
                    b.pela_sessao(op, args, eu)
        for acts in (5, [5], [{"op": ["click"]}], [{"op": "click", "args": "x"}]):
            try:
                b.pela_sessao("batch", {"actions": acts}, eu)
            except b.Failed:
                pass
        self.assertFalse({"click", "close"} & set(self.ops()))

    def test_fechar_a_mae_no_lote_deixa_o_popup_com_o_dono(self):
        b, eu = self.browser, f"/proj#{os.getpid()}"
        mae = b.pela_sessao("open", {"url": "http://x.localhost/"}, eu)["tab"]
        out = {"results": [{"op": "close", "ok": True, "data": {"closed": mae, "popups": [7]}}], "stopped_at": None}
        with mock.patch.object(b, "call", return_value=out):
            b.pela_sessao("batch", {"actions": [{"op": "close", "args": {"tab": mae}}]}, eu)
        self.assertEqual(b._owners(), {"7": [eu, "popup"]})

    def test_dois_chromes_um_nao_apaga_os_donos_do_outro(self):
        b = self.browser
        b._set_owner(900, "/outro#1")
        with mock.patch.dict(b._ext, browsers={"um": {}, "dois": {}}):  # vale mesmo com um deles fora do ar
            b.open_for("http://x.localhost/", "/proj")
        self.assertIn("900", b._owners())

    def test_aba_fechada_some_do_mapa(self):
        a = self.browser.open_for("http://x.localhost/", "/proj")
        self.tabs.clear()
        b = self.browser.open_for("http://x.localhost/", "/proj")
        self.assertEqual(self.ops(), ["open", "open"])
        self.assertNotIn(str(a["tab"]), __import__("json").loads(self.browser.OWNERS_FILE.read_text()))
        self.assertIn(str(b["tab"]), __import__("json").loads(self.browser.OWNERS_FILE.read_text()))
