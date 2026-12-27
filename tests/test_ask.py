"""Ask Jarbas: plano e execução, com o Haiku e a entrega mockados."""
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

import tests  # noqa: F401  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
answer = ask = i18n = regras = None


def setUpModule():
    # import só na hora de rodar: o discover já carregou o test_jarbasd, que fixa JARBAS_HOME e JARBAS_PROJECTS
    # antes do primeiro import do jarbasd (o sessions guarda a pasta no import)
    global answer, ask, i18n, regras
    from jarbasd import answer, ask, i18n, regras  # noqa: F811

A = {"sessionId": "aaaaaaaa-1111", "name": "api", "cwd": "/tmp", "pid": 1}
B = {"sessionId": "bbbbbbbb-2222", "name": "web", "cwd": "/tmp", "pid": 2}
AGENTS = [A, B]


def caller(out):
    return lambda prompt, system=None, schema=None: out


class Plan(unittest.TestCase):
    def test_escopo_invalido(self):
        for scope in (None, {"kind": "x"}, {"kind": "sessions"}, {"kind": "sessions", "sessionIds": []},
                      {"kind": "sessions", "sessionIds": ["zzz"]}):
            with self.assertRaises(ValueError):
                ask.plan("faz algo", scope, AGENTS, caller({"actions": []}))

    def test_texto_invalido(self):
        for text in ("", "   ", "x" * 2001):
            with self.assertRaises(ValueError):
                ask.plan(text, {"kind": "all"}, AGENTS, caller({"actions": []}))

    def test_descarta_fora_do_escopo_e_tipo_desconhecido(self):
        out = {"actions": [
            {"type": "send", "sessionIds": ["aaaaaaaa", "bbbbbbbb"], "text": "roda o e2e"},
            {"type": "send", "sessionIds": ["bbbbbbbb"], "text": "só a outra"},
            {"type": "shell", "text": "apaga tudo"},
            {"type": "rule", "onde": "sessao", "sessionId": "bbbbbbbb", "quando": "q", "faca": "f"},
        ]}
        got = ask.plan("x", {"kind": "sessions", "sessionIds": [A["sessionId"]]}, AGENTS, caller(out))
        self.assertEqual(len(got["actions"]), 1)
        self.assertEqual(got["actions"][0]["sessionIds"], [A["sessionId"]])
        self.assertEqual(got["actions"][0]["names"], ["api"])

    def test_vazio_tem_nota_e_limita_tamanho(self):
        got = ask.plan("oi", {"kind": "all"}, AGENTS, caller({"actions": [], "note": "não é uma ação"}))
        self.assertEqual(got, {"actions": [], "note": "não é uma ação"})
        out = {"actions": [{"type": "rule", "onde": "todas", "quando": "q" * 500, "faca": "f" * 900}] * 7}
        acts = ask.plan("x", {"kind": "all"}, AGENTS, caller(out))["actions"]
        self.assertEqual(len(acts), 5)
        self.assertEqual((len(acts[0]["quando"]), len(acts[0]["faca"])), (regras.MAX_WHEN, regras.MAX_DO))
        self.assertEqual(acts[0]["whereLabel"], "todas as sessões")


class Run(unittest.TestCase):
    def test_send_entrega_por_sessao_e_refused_vira_erro(self):
        calls = []

        def deliver(agent, text):
            calls.append((agent["sessionId"], text))
            if agent is B:
                raise answer.Refused("ocupada")
        acts = [{"type": "send", "sessionIds": [A["sessionId"], B["sessionId"]], "text": "oi"}]
        res = ask.run(acts, AGENTS, deliver)["results"]
        self.assertEqual(calls, [(A["sessionId"], "oi"), (B["sessionId"], "oi")])
        self.assertEqual([r["ok"] for r in res], [True, False])
        self.assertEqual(res[1]["error"], "ocupada")

    def test_cada_resultado_diz_de_qual_acao_e_sessao_ele_e(self):
        def deliver(agent, text):
            if agent is A:
                raise OSError("terminal sumiu")
        acts = [{"type": "send", "sessionIds": [A["sessionId"], "fechou", B["sessionId"]], "names": ["a", "Fechada", "b"], "text": "oi"}, {"type": "send", "sessionIds": [B["sessionId"]], "text": "dois"}]
        res = ask.run(acts, AGENTS, deliver)["results"]
        self.assertEqual([(r["acao"], r["ok"]) for r in res], [(0, False), (0, True), (0, False), (1, True)])
        self.assertEqual((res[0]["error"], res[2]["nome"]), ("terminal sumiu", "Fechada"))

    def _com_bot(self, turnos, deliver):
        regra = {"id": "r1", "nome": "Zeca", "agente": {"modelo": "haiku"}, "sombra": False, "ligada": True, "faca": "x"}
        acts = [{"type": "send", "sessionIds": [B["sessionId"]], "text": "rode a migração"}, {"type": "bot", "ruleId": "r1", "sessionIds": [A["sessionId"]], "text": ""}]
        with mock.patch.object(ask.regras, "get", return_value=regra), mock.patch.object(ask.bots, "document", return_value="doc"):
            return ask.run(acts, AGENTS, deliver, read_turn=lambda sid: turnos.pop(0) if len(turnos) > 1 else turnos[0],
                           runner=lambda *a: {"mensagem": "Sim, pode.", "motivo": "", "fica_comigo": False})["results"]

    def test_bot_nao_responde_a_outra_pergunta(self):
        foi = []
        res = self._com_bot([{"at": "1", "text": "Posso renomear?"}, {"at": "2", "text": "Posso dar push?"}], lambda a, t: foi.append(t))
        self.assertEqual((foi, [r["ok"] for r in res]), (["rode a migração"], [True, False]))
        foi.clear()
        self.assertTrue(self._com_bot([{"at": "1"}], lambda a, t: foi.append(t))[1]["bot"]["enviada"])
        self.assertEqual(foi, ["rode a migração", "Sim, pode."])

    def test_falha_no_envio_do_bot_nao_esconde_o_que_ja_foi(self):
        def deliver(agent, text):
            if agent is A:
                raise OSError("terminal fechou")
        self.assertEqual([r["ok"] for r in self._com_bot([{"at": "1"}], deliver)], [True, False])

    def test_rule_cai_em_sombra(self):
        with mock.patch.object(regras, "add", return_value={}) as add:
            acts = [{"type": "rule", "where": {"tipo": "sessao", "sessionId": A["sessionId"]}, "quando": "q", "faca": "f"}]
            res = ask.run(acts, AGENTS, mock.Mock())["results"]
        self.assertTrue(res[0]["ok"])
        body = add.call_args[0][0]
        self.assertIs(body["sombra"], True)
        self.assertEqual(body["onde"]["tipo"], "sessao")

    def test_acao_invalida_e_descartada(self):
        deliver = mock.Mock()
        res = ask.run([{"type": "send", "sessionIds": ["nao-existe"], "text": "x"}, {"type": "shell"}], AGENTS, deliver)["results"]
        deliver.assert_not_called()
        self.assertEqual([r["ok"] for r in res], [False, False])

    def test_limites(self):
        for acts in (None, [], [{}] * 6):
            with self.assertRaises(ValueError):
                ask.run(acts, AGENTS, mock.Mock())


class AcceptLanguage(unittest.TestCase):
    def test_pedido_sem_autorizacao_nao_muda_o_idioma(self):
        from jarbasd import server
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        before = dict(i18n._client)
        try:
            for headers in ({"Host": "evil.example.com", "Accept-Language": "pt-BR"},
                            {"Host": "mac.tail.ts.net", "Tailscale-User-Login": "joao@x.com", "Accept-Language": "pt-BR"}):
                i18n._client["lang"] = None
                req = urllib.request.Request(base + "/api/state", headers=headers)
                with mock.patch.object(server, "owner_login", return_value="dono@x.com"):
                    with self.assertRaises(urllib.error.HTTPError) as cm:
                        urllib.request.urlopen(req)
                self.assertEqual(cm.exception.code, 403)
                self.assertIsNone(i18n._client["lang"])
        finally:
            httpd.shutdown()
            i18n._client.update(before)


if __name__ == "__main__":
    unittest.main()
