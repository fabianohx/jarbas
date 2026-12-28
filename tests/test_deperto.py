import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

if "jarbasd.classify" not in __import__("sys").modules:  # nunca a pasta real: test_jarbasd já pode ter fixado a dele
    os.environ["JARBAS_HOME"] = str(Path(tempfile.mkdtemp()) / "home")

import tests  # noqa: F401,E402  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import decide, deperto  # noqa: E402
from jarbasd.state import build_state  # noqa: E402

NOW = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
AGENT = {"sessionId": "dp1", "name": "copilot", "pid": 42, "cwd": "/tmp", "status": "idle"}
FIM = {"testes": True, "loop": {"limpos": 2, "max": 5}, "design": False, "clareza": True}


def fresh():
    for f in (deperto.FILE, decide.LOG):
        if f.exists():
            f.unlink()
    decide._logged = decide._auto = None
    decide._scheduled.clear()


class DePertoTest(unittest.TestCase):
    def setUp(self):
        fresh()

    def tearDown(self):
        fresh()

    def test_liga_expira_e_para(self):
        deperto.start(AGENT, 30, fim=FIM, now=NOW)
        self.assertIsNotNone(deperto.get("dp1", NOW + timedelta(minutes=29)))
        self.assertIsNone(deperto.get("dp1", NOW + timedelta(minutes=31)))
        self.assertEqual(deperto.sweep(NOW + timedelta(minutes=10)), [])
        gone = deperto.sweep(NOW + timedelta(minutes=31))
        self.assertEqual([e["sessionId"] for e in gone], ["dp1"])
        self.assertIsNone(deperto.get("dp1", NOW))  # varrida: some de vez
        deperto.start(AGENT, None, now=NOW)  # até concluir: teto de 8 h
        self.assertIsNotNone(deperto.get("dp1", NOW + timedelta(hours=7, minutes=59)))
        self.assertIsNone(deperto.get("dp1", NOW + timedelta(hours=8, minutes=1)))
        self.assertEqual(deperto.stop("dp1")["sessionId"], "dp1")
        self.assertIsNone(deperto.get("dp1", NOW))

    def test_ajustar_guarda_o_que_fez(self):
        deperto.start(AGENT, 60, now=NOW)
        deperto.note("dp1", "x", kind="resposta", now=NOW)
        e = deperto.start(AGENT, 120, now=NOW + timedelta(minutes=5))
        self.assertEqual((e["respostas"], e["inicio"]), (1, NOW.isoformat()))
        self.assertEqual([x["txt"] for x in e["log"]], ["Começou: 1 h", "x", "Ajustado: 2 h"])

    def test_ajustar_so_o_tempo_nao_refaz_o_fim_e_pedido_novo_do_fim_sai(self):
        deperto.start(AGENT, 60, fim=FIM, now=NOW)
        deperto.note("dp1", "x", kind="fim", now=NOW)
        deperto.note("dp1", "x", kind="loop", visto=2, now=NOW)
        deperto.note("dp1", "x", kind="loopok", now=NOW)
        e = deperto.start(AGENT, 120, fim=FIM, now=NOW)
        self.assertEqual((e["loopRodadas"], e["loopVisto"], e["loopFim"], bool(e["enviado"])), (1, 2, "loopok", True))
        e = deperto.start(AGENT, 120, fim={"clareza": True}, now=NOW)
        self.assertEqual((e.get("loopFim"), e["enviado"]), (None, None))
        deperto.note("dp1", "x", kind="fim", now=NOW, fim=deperto._fim(FIM))  # os antigos ainda estavam sendo digitados
        self.assertIsNone(deperto.get("dp1", NOW)["enviado"])
        deperto.note("dp1", "x", kind="fim", now=NOW, fim=e["fim"])
        self.assertTrue(deperto.get("dp1", NOW)["enviado"])

    def test_recusa_instrucao_perigosa_e_tempo_invalido(self):
        with self.assertRaises(ValueError):
            deperto.start(AGENT, 60, instrucao="Quando acabar, faz o commit e o push", now=NOW)
        with self.assertRaises(ValueError):
            deperto.start(AGENT, 45, now=NOW)
        e = deperto.start(AGENT, 60, instrucao="Segue sem commit nenhum, só testando", now=NOW)  # negado: passa
        self.assertIn("só testando", deperto.step_text(e, "rodar a suíte"))
        self.assertTrue(deperto.step_text({"instrucao": ""}, "abrir a tela").startswith(deperto.SEGUIR))

    def test_mensagem_do_fim_em_ordem_numa_linha(self):
        msg = deperto.final_message(FIM)
        self.assertNotIn("\n", msg)
        self.assertLess(msg.index("1) rode os testes"), msg.index("2) rode o loop"))
        self.assertIn("até 2 ciclos seguidos sem ajuste, no máximo 5", msg)
        self.assertIn("3) revise clareza", msg)
        self.assertNotIn("frontend-design", msg)
        self.assertEqual(deperto.final_message({}), "")
        with self.assertRaises(ValueError):
            deperto.start(AGENT, 60, fim={"loop": {"limpos": 6, "max": 3}}, now=NOW)

    def pend(self, **kw):
        e = deperto.start(AGENT, 60, fim=FIM, now=NOW)
        base = {"sessionId": "dp1", "name": "copilot", "since": "t1", "source": "proximo", "answerable": True,
                "proposal": "Conferir na lista se o aviso apareceu", "question": "Sigo com o próximo passo?",
                "options": [], "jarbas": {}, "deperto": deperto.public(e, NOW)}
        return {**base, **kw}

    def state(self, p):
        return {"pending": [p], "sessions": [{"sessionId": "dp1", "name": "copilot", "auto": True}]}

    def test_proximo_passo_sai_na_hora_com_a_instrucao(self):
        p = self.pend()
        due = decide.schedule(self.state(p), now=NOW)
        self.assertEqual([x["sessionId"] for x in due], ["dp1"])
        self.assertTrue(p["autoAnswer"].startswith(deperto.SEGUIR))
        self.assertTrue(p["autoAnswer"].endswith("Próximo passo: Conferir na lista se o aviso apareceu"))
        normal = self.pend(sessionId="n1", since="t2", deperto=None)  # sem de perto: espera o aviso de antes
        st = {"pending": [normal], "sessions": [{"sessionId": "n1", "name": "x", "auto": True}]}
        self.assertEqual(decide.schedule(st, now=NOW), [])

    def test_cota_so_segura_de_perto_acima_de_95(self):
        p = self.pend()
        normal = self.pend(sessionId="n1", since="t2", deperto=None)
        st = {"pending": [p, normal], "quota": {"weekly": 92},
              "sessions": [{"sessionId": "dp1", "auto": True, "deperto": p["deperto"]}, {"sessionId": "n1", "auto": True}]}
        self.assertEqual([x["sessionId"] for x in decide.schedule(st, now=NOW)], ["dp1"])
        self.assertIn("limite 80%", normal["autoHeld"])
        decide._scheduled.clear()
        p2 = self.pend(since="t3")
        st = {"pending": [p2], "quota": {"weekly": 96}, "sessions": [{"sessionId": "dp1", "auto": True, "deperto": p2["deperto"]}]}
        self.assertEqual(decide.schedule(st, now=NOW), [])
        self.assertIn("acima de 95%", p2["autoHeld"])

    def test_pedido_de_confirmacao_segue_mesmo_com_o_haiku_dizendo_que_e_seu(self):
        opts = [{"label": "Sim, seguir", "recommended": True}, {"label": "Não"}]
        p = self.pend(source="texto", question="Posso criar o passo3.txt agora?", options=opts,
                      jarbas={"choice": "Sim, seguir", "safe": False}, why="confirmar cada passo")
        self.assertEqual(decide.why_not(p, on={"dp1"}), "")
        due = decide.schedule(self.state(p), now=NOW)
        self.assertEqual([x["autoAnswer"] for x in due], ["Sim, seguir"])
        row = decide.answer_auto(due[0], list_fn=lambda: [AGENT], send_fn=lambda *a, **k: None, now=NOW)
        self.assertEqual(row["rule"], decide.CLOSE_ASK_RULE)
        self.assertEqual(deperto.get("dp1", NOW)["respostas"], 1)
        fora = {**p, "deperto": None, "sessionId": "n1", "since": "t9"}  # sem de perto: continua com você
        self.assertIn("julgou que é seu", decide.why_not(fora, on={"n1"}))
        c = {"label": "Sim, seguir", "effect": "Cria o passo3.txt. Nada é commitado."}  # "nada é commitado" é negação
        self.assertEqual(decide.gate("Posso criar o passo3.txt?", "Sim, seguir", c), "")
        c = {"label": "Sim", "effect": "Nada impede o push depois."}  # isso não nega o push
        self.assertEqual(decide.gate("Sigo?", "Sim", c), "toca em algo que é seu")
        perigo = self.pend(source="texto", since="t5", question="Posso fazer o push?", options=[{"label": "Sim", "recommended": True}],
                           jarbas={"choice": "Sim", "safe": False})
        self.assertEqual(decide.schedule(self.state(perigo), now=NOW), [])  # a trava fixa continua

    def test_pergunta_com_commit_responde_as_outras_decisoes(self):
        # caso real (n-ai-sdr, 12/12): M3 A ou B, commit, nome do menu e DROP num pedido só; o commit barrava tudo
        opts = [{"label": "Sim, commita", "recommended": True}, {"label": "Ainda não"}]
        p = self.pend(source="texto", question="Posso fazer um commit só no reloaded, sem push?", options=opts,
                      jarbas={"choice": "Sim, commita", "safe": False}, partial="1. B. 3. Mantém Chatbot Nectar AI.")
        self.assertEqual(decide.why_not(p, on={"dp1"}), "")
        sent = []
        due = decide.schedule(self.state(p), now=NOW)
        self.assertEqual([x["autoAnswer"] for x in due], ["1. B. 3. Mantém Chatbot Nectar AI." + decide.PART_TAIL])
        row = decide.answer_auto(due[0], list_fn=lambda: [AGENT], send_fn=lambda *a, **k: sent.append(k), now=NOW)
        self.assertEqual((row["rule"], row["what"]), (decide.CLOSE_PART_RULE, "deperto-parcial"))
        self.assertEqual(sent[0]["text"], "1. B. 3. Mantém Chatbot Nectar AI." + decide.PART_TAIL)  # texto, sem o NUDGE_GUARD
        self.assertNotIn("label", sent[0])
        self.assertEqual(deperto.get("dp1", NOW)["respostas"], 1)
        fora = {**p, "deperto": None, "sessionId": "n1", "since": "t9"}  # sem de perto: continua com você
        self.assertEqual(decide.partial_answer(fora), "")
        self.assertIn("julgou que é seu", decide.why_not(fora, on={"n1"}))
        for ruim in ("1. B. 2. Pode commitar.", "Apaga os bancos de teste.", "Ainda não sei.", ""):
            q = {**p, "partial": ruim, "since": "x" + ruim}
            self.assertEqual(decide.partial_answer(q), "", ruim)  # a trava fixa vale para o texto do Haiku
            self.assertEqual(decide.why_not(q, on={"dp1"}), "toca em algo que é seu")
        m3 = self.pend(source="texto", since="t7", question="Qual opção para a função antes do objetivo?",  # o Haiku pode eleger o M3
                       options=[{"label": "B", "recommended": True}, {"label": "A"}], jarbas={"choice": "B", "safe": False},
                       partial="1. B.")
        decide._scheduled.clear()
        self.assertEqual([x["autoAnswer"] for x in decide.schedule(self.state(m3), now=NOW)], ["1. B." + decide.PART_TAIL])
        self.assertEqual(decide.partial_answer({**p, "partial": "1. B, sem commit por enquanto."}),
                         "1. B, sem commit por enquanto." + decide.PART_TAIL)

    def test_reavaliar_troca_a_resposta_agendada(self):
        opts = [{"label": "Sim, seguir", "recommended": True}]
        p = self.pend(source="texto", question="Posso criar o passo3.txt?", options=opts, jarbas={"choice": "Sim, seguir", "safe": True},
                      deperto=None)
        st = self.state(p)
        decide.schedule(st, now=NOW)
        self.assertEqual(p["autoAnswer"], "Sim, seguir")
        opts[0]["label"] = p["jarbas"]["choice"] = "Sim, e roda o lint"  # a leitura nova mudou a resposta
        decide.schedule(st, now=NOW)
        self.assertEqual(p["autoAnswer"], "Sim, seguir")  # sem reavaliar: fica a agendada
        decide.forget_scheduled("dp1")
        decide.schedule(st, now=NOW)
        self.assertEqual(p["autoAnswer"], "Sim, e roda o lint")
        decide.cancel("dp1", "t1")
        decide.forget_scheduled("dp1")
        self.assertTrue(decide._scheduled[("dp1", "t1")]["cancelled"])  # cancelada no app continua cancelada

    def test_instrucao_em_sombra_nao_segura_a_resposta_segura(self):
        # caso real (variacao-produto, 13/12): "Retomar o loop?" casou com a instrução do loop, ainda em sombra, e nada saía
        opts = [{"label": "Sim, retoma o loop", "recommended": True}, {"label": "Não"}]
        rule = {"id": "r1", "quando": "oferecer validação", "faca": "Faz loop de validação", "answer": "Faz loop de validação", "sombra": True}
        p = self.pend(source="texto", question="Retomar o loop de validação agora?", options=opts, deperto=None,
                      jarbas={"choice": "Sim, retoma o loop", "safe": True}, rule=rule)
        due = decide.schedule(self.state(p), now=NOW + timedelta(minutes=5))
        self.assertEqual(p["autoAnswer"], "Sim, retoma o loop")
        self.assertEqual([d.get("ruleId") for d in decide.proposals(self.state(p))], ["r1", None])  # a sombra ainda registra
        decide._scheduled.clear()
        p2 = {**p, "since": "t2", "rule": {**rule, "sombra": False}}  # ligada de vez: ela decide
        decide.schedule(self.state(p2), now=NOW)
        self.assertEqual([d.get("ruleId") for d in decide.proposals(self.state(p2))], ["r1"])

    def test_trava_continua_valendo(self):
        p = self.pend(proposal="Fazer o push da branch")
        self.assertEqual(decide.schedule(self.state(p), now=NOW), [])
        self.assertEqual(p["autoHeld"], "o próximo passo depende de você")

    def test_so_falta_o_seu_manda_os_pedidos_do_fim_uma_vez(self):
        sent = []
        p = self.pend(yours=True, question="Espera você: autorizar os commits")
        due = decide.schedule(self.state(p), now=NOW)
        self.assertEqual(due[0]["autoAnswer"], deperto.final_message(FIM))
        row = decide.answer_auto(due[0], list_fn=lambda: [AGENT], send_fn=lambda *a, **k: sent.append(k["text"]), now=NOW)
        self.assertEqual((row["what"], row["ok"]), ("deperto-fim", True))
        self.assertTrue(sent[0].startswith("Objetivo atingido.") and sent[0].endswith(decide.NUDGE_GUARD))
        self.assertIsNotNone(deperto.get("dp1", NOW)["enviado"])
        again = self.pend(yours=True, since="t3")  # parou de novo: não repete
        self.assertEqual(decide.schedule(self.state(again), now=NOW), [])

    RELATO = ("Ciclo: 29\nFoco: Painel de variações\nAjuste: Depois de Limpar, o foco ia para a página\nCorrigido: sim\n\n"
              "Ciclo: 30\nFoco: Buscas recentes\nAjuste: Fechar o catálogo perdia o foco\nCorrigido: sim\n\n"
              "Ciclo: 31\nFoco: Busca sem resultado\nAjuste: nenhum\nCorrigido: —\n\n"
              "Ciclo: 32\nFoco: Adicionar produto pelo teclado\nAjuste: nenhum\nCorrigido: —\n\n"
              "Quer que eu faça o push da feat/variacoes-produto nos dois repositórios?")

    def test_ciclo_limpo_nos_textos_reais_das_sessoes(self):
        for t in ("Ciclo 3/8 · foco: navegação · nenhum ajuste · ciclos limpos seguidos 1/2.", "**Ciclo 118 fechou limpo**, sem defeito médio nem grave: **1/3**.",
                  "- **Ciclo 1, limpo:** testei na tela", "Limpos seguidos: **2/3**", "LOOP: 4 ciclos nesta rodada, 1 com ajuste, 2 limpos no fim"):
            self.assertTrue(deperto.ciclo_limpo(t), t)
        for t in ("Ciclo 4/8 · 1 ajuste · ciclos limpos seguidos 0/2.", "**Ciclo 203 fechado com 3 ajustes** (limpos seguidos: 0 de 3).", "Limpos seguidos: **0/3**.",
                  "Ciclo 203 até aqui: 1 ajuste, então este loop já não conta como limpo", "Commit e push continuam esperando 3 ciclos limpos.",
                  "LOOP: 4 ciclos nesta rodada, 4 com ajuste, 0 limpos no fim", "", None):
            self.assertFalse(deperto.ciclo_limpo(t), t)

    def test_loop_insiste_mesmo_com_dois_limpos_e_aceita_a_rodada_boa(self):
        deperto.start(AGENT, 60, fim=FIM, now=NOW)
        e = deperto.get("dp1", NOW)
        self.assertIsNone(deperto.loop_check(e, self.RELATO))  # pedidos do fim ainda não foram: nada a conferir
        deperto.note("dp1", "fim", kind="fim", now=NOW)
        e = deperto.get("dp1", NOW)
        self.assertIsNone(deperto.loop_check(e, "Testes passaram, 191 ok."))  # não é relatório de loop
        c = deperto.loop_check(e, self.RELATO)
        self.assertEqual((c["acao"], c["visto"]), ("insistir", 32))  # 2 limpos no fim, mas a primeira vez insiste
        p = self.pend(source="texto", question="Quer que eu faça o push?", options=[{"label": "Sim", "recommended": True}],
                      jarbas={"choice": "Sim", "safe": False}, loopCheck=c, deperto=deperto.public(e, NOW))
        due = decide.schedule(self.state(p), now=NOW)
        self.assertEqual(len(due), 1)
        self.assertIn("Ainda não encerra", due[0]["autoAnswer"])
        self.assertNotIn("\n", due[0]["autoAnswer"])
        sent = []
        row = decide.answer_auto(due[0], list_fn=lambda: [AGENT], send_fn=lambda *a, **k: sent.append(k["text"]), now=NOW)
        self.assertEqual((row["what"], row["rule"]), ("deperto-loop", decide.CLOSE_LOOP_RULE))
        self.assertTrue(sent[0].endswith(decide.NUDGE_GUARD))
        e = deperto.get("dp1", NOW)
        self.assertEqual((e["loopRodadas"], e["loopVisto"]), (1, 32))
        ruim = self.RELATO + "\nCiclo: 33\nAjuste: botão sumia\nCiclo: 34\nAjuste: foco perdido\nCiclo: 35\nAjuste: nenhum"
        c = deperto.loop_check(e, ruim)  # rodada nova com 2 ajustes e só 1 limpo no fim: insiste de novo
        self.assertEqual((c["acao"], c["resumo"]), ("insistir", "3 ciclos, 2 com ajuste, 1 limpos no fim"))
        self.assertIn("A última rodada deu 3 ciclos", deperto.insist_text(e, c))
        boa = "Ciclo: 33\nAjuste: texto do aviso\nCiclo: 34\nAjuste: nenhum\nCiclo: 35\nAjuste: nenhum\nLOOP: 3 ciclos nesta rodada, 1 com ajuste, 2 limpos no fim"
        c = deperto.loop_check(e, boa)
        self.assertEqual(c["acao"], "aceitar")
        p2 = self.pend(since="t7", source="texto", question="Quer que eu faça o push?", options=[{"label": "Sim", "recommended": True}],
                       jarbas={"choice": "Sim", "safe": False}, loopCheck=c, deperto=deperto.public(e, NOW))
        self.assertEqual(decide.schedule(self.state(p2), now=NOW), [])  # aceito: o push fica com você
        self.assertEqual(deperto.get("dp1", NOW)["loopFim"], "loopok")
        self.assertIsNone(deperto.loop_check(deperto.get("dp1", NOW), ruim))  # encerrado: não insiste mais

    def test_loop_desiste_depois_de_tres_rodadas(self):
        deperto.start(AGENT, 60, fim=FIM, now=NOW)
        deperto.note("dp1", "fim", kind="fim", now=NOW)
        for i in range(deperto.LOOP_INSISTE):
            deperto.note("dp1", "loop", kind="loop", now=NOW, visto=10 * (i + 1))
        c = deperto.loop_check(deperto.get("dp1", NOW), "Ciclo: 31\nAjuste: quebrou\nCiclo: 32\nAjuste: nenhum")
        self.assertEqual(c["acao"], "desistir")
        self.assertIn("LOOP:", deperto.final_message(FIM))
        self.assertNotIn("\n", deperto.final_message(FIM))

    def test_login_que_falha_vai_para_a_sessao_e_aparece_no_card(self):
        import json
        from unittest import mock
        from jarbasd import scope
        key = ("dp1", "t1")
        rows = [{"at": NOW.isoformat(), "mode": "auto", "what": "login", "sessionId": "dp1", "since": "t1", "ok": False,
                 "error": "Usei o login, mas a tela de login continua. A tela diz: Erro desconhecido."}]
        decide.LOG.parent.mkdir(parents=True, exist_ok=True)
        decide.LOG.write_text("".join(json.dumps(r) + "\n" for r in rows))
        decide._logged = decide._auto = None
        self.assertEqual(len(decide.login_failures(key)), 1)
        lg = {"url": "http://x.localhost/", "origin": "http://x.localhost", "host": "x.localhost", "ready": True}
        p = {"sessionId": "dp1", "name": "copilot", "since": "t1", "source": "login", "login": lg, "answerable": False}
        with mock.patch.object(decide.ajustes, "get", side_effect=lambda k: {"login": True, "loginTentativas": 3, "loginIntervalo": 10}[k]):
            deperto.start(AGENT, 60)  # agora de verdade: scope.acts confere o de perto no relógio
            out = decide.logins({"pending": [{**p, "deperto": {"ate": "x"}}]}, now=NOW)
        self.assertIn("Erro desconhecido", out[0]["loginTell"])
        sent = []
        with mock.patch.object(scope, "load", return_value={"paused": False, "levels": [], "ignored": [], "default": "fora"}):
            row = decide.login_now(out[0], list_fn=lambda: [AGENT], send_fn=lambda *a, **k: sent.append(k["text"]), now=NOW)
        self.assertEqual((row["what"], row["ok"]), ("login-aviso", True))
        self.assertIn("srv logs", sent[0])
        self.assertEqual(decide.login_failures(key), [])  # tratada: não conta de novo
        self.assertEqual(deperto.get("dp1")["respostas"], 1)

    def test_login_com_erro_do_app_vai_para_a_sessao_mesmo_sem_de_perto(self):
        import json
        from unittest import mock
        from jarbasd import login
        lg = {"url": "http://x.localhost/", "origin": "http://x.localhost", "host": "x.localhost", "ready": True}
        p = {"sessionId": "s9", "name": "n-sidebars", "since": "t1", "source": "login", "login": lg, "answerable": False}
        cfg = {"login": True, "loginTentativas": 3, "loginIntervalo": 10}
        for err, n, tells in ((f"Usei o login, mas a tela de login continua{login.SCREEN_SAID}Erro ao tentar fazer login.", 1, True),
                              ("Usei o login, mas a tela de login continua (senha errada?).", 1, False),
                              ("Usei o login, mas a tela de login continua (senha errada?).", 3, True)):  # esgotou: pode ser o backend
            decide.LOG.write_text(n * (json.dumps({"at": NOW.isoformat(), "mode": "auto", "what": "login", "sessionId": "s9",
                                                   "since": "t1", "ok": False, "error": err}) + "\n"))
            decide._logged = decide._auto = None
            with mock.patch.object(decide.ajustes, "get", side_effect=cfg.get):
                out = decide.logins({"pending": [p]}, now=NOW)
            self.assertEqual(bool(out and out[0].get("loginTell")), tells, err)

    def test_erro_de_conexao_retoma_na_hora_mesmo_com_a_chave_desligada(self):
        since = (NOW - timedelta(seconds=2)).isoformat()
        s = {"sessionId": "dp1", "name": "copilot", "since": since, "apiError": "server_error", "scope": "atua",
             "deperto": {"ate": "x"}}
        due, gave = decide.retry_due({"sessions": [s]}, False, now=NOW)
        self.assertEqual(([x["sessionId"] for x in due], gave), (["dp1"], []))
        rows = [{"at": NOW.isoformat(), "mode": "auto", "sessionId": "dp1", "since": f"x{i}", "ok": True, "rule": decide.RETRY_RULE}
                for i in range(decide.CLOSE_RETRIES)]
        decide.LOG.write_text("\n".join(__import__("json").dumps(r) for r in rows) + "\n")
        decide._logged = decide._auto = None
        due, gave = decide.retry_due({"sessions": [s]}, False, now=NOW)
        self.assertEqual((due, [x["sessionId"] for x in gave]), ([], ["dp1"]))
        self.assertIn(f"{decide.CLOSE_RETRIES} vezes", decide.give_up(s, now=NOW)["error"])

    def test_estado_trata_como_age_enquanto_dura(self):
        scope = {"default": "fora", "levels": [], "ignored": [], "retry": False, "paused": False}
        turn = {"text": "rodando", "at": "t", "ask": None}
        kw = dict(list_fn=lambda: [{**AGENT, "status": "busy"}], read_fn=lambda sid: turn, classify_fn=lambda *a: None,
                  watch_fn=lambda a: {}, now=NOW)
        s = build_state(scope=scope, **kw)["sessions"][0]
        self.assertEqual((s["scope"], s.get("deperto")), ("fora", None))
        deperto.start(AGENT, 60, now=NOW)
        s = build_state(scope=scope, **kw)["sessions"][0]
        self.assertEqual((s["scope"], s["auto"], s["level"]), ("atua", True, "fora"))  # o nível escolhido não muda
        self.assertEqual(s["deperto"]["restanteMin"], 60)
        s = build_state(scope={**scope, "paused": True}, **kw)["sessions"][0]
        self.assertEqual(s["scope"], "fora")  # Jarbas desligado vence


if __name__ == "__main__":
    unittest.main()
