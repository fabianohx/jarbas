import base64
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ["JARBAS_HOME"] = str(Path(TMP) / "home")
os.environ["JARBAS_PROJECTS"] = str(Path(TMP) / "projects")

from jarbasd import ajustes, classify, sessions  # noqa: E402
from jarbasd.state import build_state  # noqa: E402


def user(text, ts="2026-12-05T10:00:00Z"):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


def assistant(text=None, tool=None, ts="2026-12-05T10:01:00Z"):
    content = []
    if text:
        content.append({"type": "text", "text": text})
    if tool:
        content.append({"type": "tool_use", **tool})
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": content}}


def tool_result(tool_id):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "ok"}]}}


def write_transcript(session_id, entries):
    d = Path(os.environ["JARBAS_PROJECTS"]) / "-proj"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{session_id}.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return p


ASK = {"id": "t1", "name": "AskUserQuestion", "input": {"questions": [{"question": "Qual cor?", "options": [
    {"label": "Verde"}, {"label": "Azul (Recomendado)"}]}]}}


class ReadTurnTest(unittest.TestCase):
    def test_ultimo_texto_depois_do_ultimo_prompt(self):
        p = write_transcript("s1", [user("faz A"), assistant("feito A. Posso seguir?"), user("vai"),
                                    assistant("passo 2 pronto"), assistant("Posso commitar?")])
        turn = sessions.read_turn(p)
        self.assertEqual(turn["text"], "Posso commitar?")
        self.assertIsNone(turn["ask"])

    def test_prompt_novo_zera_o_texto(self):
        p = write_transcript("s2", [assistant("Posso commitar?"), user("roda os testes")])
        self.assertEqual(sessions.read_turn(p)["text"], "")

    def test_so_a_etiqueta_do_claude_code_nao_e_pedido_seu(self):
        for texto, pedido in (("<button> do topo sumiu", "<button> do topo sumiu"), ('<pasted_content id="1">\nlog\n</pasted_content id="1"> corrige', "(colado) «log» corrige"),
                              ("<task-notification>x</task-notification>", "antes"), ("<command-name>/compact</command-name>", "antes")):
            p = write_transcript("etq", [user("antes"), user(texto)])
            self.assertEqual(sessions.read_turn(p)["prompt"], pedido)

    def test_ask_sem_resposta_fica_aberta(self):
        p = write_transcript("s3", [user("x"), assistant("vou perguntar", tool=ASK)])
        self.assertEqual(sessions.read_turn(p)["ask"]["questions"][0]["question"], "Qual cor?")

    def test_turno_traz_pedido_e_trabalho(self):
        p = write_transcript("s6", [user("faz a tela"), assistant("li o código"), assistant("tela pronta. Posso commitar?")])
        turn = sessions.read_turn(p)
        self.assertEqual(turn["prompt"], "faz a tela")
        self.assertEqual(turn["work"], ["li o código"])

    def test_onde_esta_inicio_do_pedido_e_ultima_acao(self):
        bash = {"id": "b1", "name": "Bash", "input": {"command": "npm run test:e2e", "description": "Roda o e2e"}}
        p = write_transcript("s7", [user("roda os ciclos"), assistant("ciclo 16 limpo", ts="2026-12-05T10:05:00Z"),
                                    assistant(tool=bash, ts="2026-12-05T10:06:00Z")])
        turn = sessions.read_turn(p)
        self.assertEqual(turn["startedAt"], json.loads(p.read_text().splitlines()[0])["timestamp"])
        self.assertEqual(turn["tool"]["at"], "2026-12-05T10:06:00Z")
        from jarbasd import state as state_mod
        self.assertEqual(state_mod._progress(turn)["lastAction"], {"at": "2026-12-05T10:06:00Z", "kind": "comando", "text": "Roda o e2e"})
        from jarbasd import sessionview
        self.assertEqual(sessionview._describe("Yield", {}), "esperando os agentes")
        self.assertEqual(sessionview._describe("SendMessage", {"to": "dev-senior"}), "mensagem para dev-senior")
        p = write_transcript("s8", [user("x"), assistant(tool=bash), user("outra coisa")])
        self.assertIsNone(sessions.read_turn(p)["tool"])  # pedido novo zera a última ação
        self.assertNotIn("lastAction", state_mod._progress(sessions.read_turn(p)))

    def test_ask_respondida_some(self):
        p = write_transcript("s4", [user("x"), assistant(tool=ASK), tool_result("t1"), assistant("Azul.")])
        turn = sessions.read_turn(p)
        self.assertIsNone(turn["ask"])
        self.assertEqual(turn["text"], "Azul.")

    def test_compactacao_parada_nao_esconde_a_ultima_mensagem(self):
        # caso real (variacao-produto, 13/12): a compactação ociosa gravou 1,7 MB de registros depois da pergunta
        junk = {"type": "data-flow-records", "records": "x" * 4000}
        summary = {**user("This session is being continued from a previous conversation."), "isCompactSummary": True}
        p = write_transcript("s9", [user("valida"), assistant("Retomo o loop de validação?"), summary] + [junk] * 6)
        old = sessions.TAIL_BYTES
        sessions.TAIL_BYTES = 6000  # só cabem os registros
        try:
            turn = sessions.read_turn(p)
        finally:
            sessions.TAIL_BYTES = old
        self.assertEqual((turn["prompt"], turn["text"]), ("valida", "Retomo o loop de validação?"))

    def test_linha_cortada_no_inicio_do_tail(self):
        p = write_transcript("s5", [user("x" * 50), assistant("fim")])
        old = sessions.TAIL_BYTES
        sessions.TAIL_BYTES = len(json.dumps(assistant("fim"))) + 20  # corta a linha anterior no meio
        try:
            self.assertEqual(sessions.read_turn(p)["text"], "fim")
        finally:
            sessions.TAIL_BYTES = old


def TODAS():
    return {"default": "avisa", "levels": [], "ignored": []}


def set_scope(cfg):
    from jarbasd import scope
    scope.FILE.parent.mkdir(parents=True, exist_ok=True)
    scope.FILE.write_text(json.dumps(cfg))


def fake_result(kind, pergunta=""):
    return {"kind": kind, "pergunta": pergunta, "porque_seu": "commit" if pergunta else "",
            "opcoes": [{"label": "Sim", "recomendada": True, "efeito": "commita"},
                       {"label": "Não", "recomendada": False, "efeito": "espera"}] if pergunta else [],
            "jarbas": {"escolha": "Sim" if pergunta else "", "porque": "testes passaram" if pergunta else ""},
            "feito": "fez a tela", "contexto": "", "resumo": "estado"}


class BuildStateTest(unittest.TestCase):
    def build(self, agents, turns, results):
        calls = []

        def cls(sid, name, turn, *rest):
            calls.append(sid)
            return results[sid]
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=cls, scope=TODAS())
        return state, calls

    def test_tres_listas(self):
        agents = [
            {"sessionId": "a", "name": "feed", "status": "idle"},
            {"sessionId": "b", "name": "tickets", "status": "idle"},
            {"sessionId": "c", "name": "flow", "status": "busy"},
            {"sessionId": "d", "name": "cores", "status": "waiting"},
        ]
        turns = {
            "a": {"text": "Posso commitar?", "at": "t1", "ask": None, "prompt": "faz a tela do feed"},
            "b": {"text": 'Agora saem como ("e por funil?")', "at": "t2", "ask": None},
            "c": {"text": "rodando e2e", "at": "t3", "ask": None},
            "d": {"text": "", "at": "t4", "ask": {"questions": ASK["input"]["questions"]}},
        }
        ask_r = {**fake_result("pergunta", "Qual cor?"), "opcoes": [{"label": "Azul", "recomendada": True, "efeito": "pinta de azul"}]}
        state, calls = self.build(agents, turns, {"a": fake_result("pergunta", "Posso commitar?"), "b": fake_result("concluida"), "d": ask_r})
        self.assertEqual([p["name"] for p in state["pending"]], ["feed", "cores"])
        self.assertEqual(sorted(calls), ["a", "b", "d"])  # busy não chama o modelo
        feed, cores = state["pending"]
        self.assertEqual(feed["done"], "fez a tela")
        self.assertEqual(feed["request"], "faz a tela do feed")
        self.assertEqual(feed["jarbas"], {"choice": "Sim", "why": "testes passaram", "safe": False})
        self.assertEqual(feed["options"][1], {"label": "Não", "recommended": False, "effect": "espera", "risk": ""})
        self.assertEqual(cores["options"][0], {"label": "Azul", "recommended": True, "effect": "pinta de azul",
                                               "index": 2, "raw": "Azul (Recomendado)", "risk": ""})
        self.assertTrue(cores["answerable"] and feed["answerable"])
        self.assertEqual(cores["options"][1]["label"], "Verde")
        states = {s["name"]: s["state"] for s in state["sessions"]}
        self.assertEqual(states, {"feed": "espera", "tickets": "concluida", "flow": "trabalhando", "cores": "espera"})

    def test_erro_do_modelo_nao_derruba(self):
        agents = [{"sessionId": "a", "name": "feed", "status": "idle"}]

        def boom(*_):
            raise RuntimeError("falhou")
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: {"text": "oi", "at": None, "ask": None}, classify_fn=boom,
                            scope=TODAS())
        self.assertEqual(state["sessions"][0]["state"], "parada")
        self.assertEqual(state["errors"][0]["error"], "falhou")


    def test_outras_pendencias_vao_para_o_card(self):
        agents = [{"sessionId": "a", "name": "boards", "status": "idle"}]
        turns = {"a": {"text": "Como seguir o loop? Depende de você: commits do front e do back; qa3.", "at": "t1", "ask": None}}
        r = {**fake_result("pergunta", "Como seguir o loop?"), "outras": ["Commits do front e do back", "  ", "qa3"]}
        state, _ = self.build(agents, turns, {"a": r})
        self.assertEqual(state["pending"][0]["others"], ["Commits do front e do back", "qa3"])


class GuardTest(unittest.TestCase):
    def test_pergunta_com_trecho_real_passa(self):
        r = {**fake_result("pergunta", "Posso commitar?"), "trecho": "Posso **commitar** os dois repositórios?"}
        self.assertEqual(classify.guard(r, "Tudo pronto.\n\nPosso commitar os dois repositórios?")["kind"], "pergunta")

    def test_pergunta_inventada_vira_parada(self):
        r = {**fake_result("pergunta", "Qual escopo OAuth usar?"), "trecho": "Qual escopo OAuth usar na Fase 6?"}
        out = classify.guard(r, 'Validado no Chrome. Refino ("e por funil?") funciona. Nada foi commitado.')
        self.assertEqual(out["kind"], "parada")
        self.assertEqual(out["opcoes"], [])


class CacheTest(unittest.TestCase):
    def test_modelo_so_e_chamado_quando_a_mensagem_muda(self):
        calls = []

        def caller(doc):
            calls.append(doc)
            return fake_result("parada")
        for msg in ["msg 1", "msg 1", "msg 2"]:
            classify.classify("x", "n", {"text": msg, "prompt": "faz", "work": []}, caller=caller)
        self.assertEqual(len(calls), 2)
        self.assertIn("PEDIDO DO USUÁRIO", calls[0])

    def test_pergunta_aberta_nao_passa_pelo_trecho(self):
        r = {**fake_result("pergunta", "Qual cor?"), "trecho": "outra coisa"}
        out = classify.classify("y", "n", {"text": "", "ask": {"questions": ASK["input"]["questions"]}}, caller=lambda d: r)
        self.assertEqual(out["kind"], "pergunta")


VT_EMPTY = 'texto\n\x1b[2m───\x1b[0m\n❯\xa0\x1b[0m\x1b[2mTry "x"\x1b[0m\n────\n  rodapé'
VT_DRAFT = "texto\n───\n❯\xa0meu rascunho\n────\n"
# terminal baixo: a caixa não cresce, o começo do texto sai por cima e a primeira linha fica sem o ❯ (tela real, Claude Code 2.1.355)
VT_ROLADA = "texto\n\x1b[38;5;244m─── \x1b[38;5;248m↑ 1 more \x1b[38;5;244m───── jarbas ─\n  \x1b[39mfim do\n  rascunho\n\x1b[38;5;244m────\n  rodapé\n"
VT_ASK = "Qual cor?\n\n❯ 1. Verde\n     desc\n  2. Azul (Recomendado)\n  3. Type something.\n"


class InputBoxTest(unittest.TestCase):
    def test_vazia_com_texto_de_exemplo(self):
        from jarbasd import terminal
        self.assertEqual(terminal.input_box(VT_EMPTY), "")

    def test_rascunho(self):
        from jarbasd import terminal
        self.assertEqual(terminal.input_box(VT_DRAFT), "meu rascunho")

    def test_espacos_como_cursor_e_quebra_de_linha(self):
        from jarbasd import terminal
        vt = "───\n❯\xa0Não,\x1b[1Ccrie\x1b[1Capp2.txt\n  no\x1b[1Clugar\n────\n"
        self.assertEqual(" ".join(terminal.input_box(vt).split()), "Não, crie app2.txt no lugar")

    def test_rolada_mostra_so_o_fim(self):
        from jarbasd import terminal
        self.assertEqual(" ".join(terminal.input_box(VT_ROLADA).split()), "…fim do rascunho")

    def test_dialogo_nao_e_caixa(self):
        from jarbasd import terminal
        self.assertIsNone(terminal.input_box(VT_ASK))


class FakeTerminal:
    def __init__(self, vt, on_type=None):
        self.vt, self.typed, self.keys, self.on_type = vt, [], [], on_type

    def install(self, mod):
        mod.find = lambda pid: ("rex", "b1")
        mod.foreground_pid = lambda t: 42
        mod.screen = lambda t: self.vt
        mod.type_text = self.type_text
        mod.press = lambda t, k: self.keys.append(k)

    def type_text(self, t, text):
        self.typed.append(text)
        if self.on_type:
            self.on_type(text)


class SendTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import answer, terminal
        self.answer, self.terminal = answer, terminal
        self.saved = {k: getattr(terminal, k) for k in ("find", "foreground_pid", "screen", "type_text", "press")}
        self.saved_wait = answer._wait
        answer._wait = lambda cond, seconds=10.0, step=0.4: cond()
        self.agent = {"pid": 42, "status": "idle", "sessionId": "x", "cwd": TMP}
        set_scope(TODAS())
        if answer.LOG.exists():
            answer.LOG.unlink()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(self.terminal, k, v)
        self.answer._wait = self.saved_wait

    def item(self, sid, since, source="texto"):
        opts = [{"label": "Sim", "recommended": True}, {"label": "Não", "recommended": False}]
        if source == "ask":
            opts = [{"label": "Azul", "index": 2, "raw": "Azul (Recomendado)"}, {"label": "Verde", "index": 1, "raw": "Verde"}]
        return {"sessionId": sid, "name": "teste", "since": since, "source": source, "answerable": True, "options": opts}

    def test_palavra_maior_que_a_linha_da_caixa_nao_segura_o_enter(self):
        p = write_transcript("a1l", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)

        def on_type(text):  # 80 colunas: o endereço quebra no meio
            fake.vt = VT_DRAFT.replace("meu rascunho", text[:70] + "\r\n  " + text[70:])
            p.write_text(p.read_text() + json.dumps(user(text, ts="T2")) + "\n")
        fake.on_type = on_type
        fake.install(self.terminal)
        self.answer.send(self.item("a1l", "T1"), self.agent, text="Use https://www.figma.com/design/" + "a1b2c3d4" * 9 + " como base")
        self.assertEqual(fake.keys, ["enter"])

    def test_texto_maior_que_a_caixa_vale_pelo_fim_que_aparece(self):
        texto = "O começo desta resposta sai por cima da caixa, e só o fim dela fica à vista."
        for sid, visto, teclas in (("a1r", lambda t: t[40:60] + "\n  " + t[60:], ["enter"]), ("a1o", lambda t: t[40:60] + "\n  outra coisa", [])):
            p = write_transcript(sid, [user("faz"), assistant("Posso?", ts="T1")])
            fake = FakeTerminal(VT_EMPTY)

            def on_type(text):
                fake.vt = VT_ROLADA.replace("fim do\n  rascunho", visto(text))
                p.write_text(p.read_text() + json.dumps(user(text, ts="T2")) + "\n")
            fake.on_type = on_type
            fake.install(self.terminal)
            with self.subTest(sid):
                if teclas:
                    self.answer.send(self.item(sid, "T1"), self.agent, text=texto)
                else:
                    with self.assertRaises(self.answer.Refused) as r:
                        self.answer.send(self.item(sid, "T1"), self.agent, text=texto)
                    self.assertEqual(r.exception.code, "digitado")
                self.assertEqual(fake.keys, teclas)

    def test_texto_digita_e_confirma(self):
        p = write_transcript("a1", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)

        def on_type(text):  # a caixa mostra o texto; o Enter faz o transcript ganhar o prompt
            fake.vt = VT_DRAFT.replace("meu rascunho", text)
            p.write_text(p.read_text() + json.dumps(user(text, ts="T2")) + "\n")
        fake.on_type = on_type
        fake.install(self.terminal)
        self.answer.send(self.item("a1", "T1"), self.agent, label="Sim")
        self.assertEqual((fake.typed, fake.keys), (["Sim"], ["enter"]))
        with self.assertRaises(self.answer.Refused):  # toque duplo
            self.answer.send(self.item("a1", "T1"), self.agent, label="Sim")

    def test_desligado_enquanto_esperava_a_vez_nao_digita(self):
        write_transcript("a1v", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        with self.assertRaises(self.answer.Refused) as c:
            self.answer.send({**self.item("a1v", "T1"), "vale": lambda: False}, self.agent, label="Sim", auto=True)
        self.assertEqual((c.exception.code, fake.typed, fake.keys), ("mudou", [], []))

    def envio_sem_registro(self, sid, press):
        """O texto foi para a caixa e a sessão não registra; press(fake) é o que o terminal faz no Enter."""
        write_transcript(sid, [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.on_type = lambda text: setattr(fake, "vt", VT_DRAFT.replace("meu rascunho", text))
        fake.install(self.terminal)
        self.terminal.press = lambda t, k: press(fake)
        with self.assertRaises(self.answer.Refused) as r:
            self.answer.send(self.item(sid, "T1"), self.agent, label="Sim")
        return r.exception.code

    def test_enter_dado_e_diferente_de_texto_parado_na_caixa(self):
        self.assertEqual(self.envio_sem_registro("a1p", lambda fake: setattr(fake, "vt", VT_EMPTY)), "enviado")
        self.assertEqual(self.envio_sem_registro("a1q", lambda fake: None), "digitado")
        self.assertEqual(self.envio_sem_registro("a1s", lambda fake: setattr(fake, "vt", VT_DRAFT.replace("meu rascunho", "Sim @app/Fila.vue"))), "digitado")  # o Enter completou o @arquivo
        self.assertEqual(self.envio_sem_registro("a1t", lambda fake: setattr(fake, "vt", "")), "digitado")  # tela sem resposta

    def test_texto_aceito_que_nao_apareceu_nao_e_digitado_de_novo(self):
        write_transcript("a1w", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)  # terminal congelado: aceita, mas a tela segue vazia
        fake.install(self.terminal)
        with self.assertRaises(self.answer.Refused) as r:
            self.answer.send(self.item("a1w", "T1"), self.agent, label="Sim")
        self.assertEqual((r.exception.code, fake.typed, fake.keys), ("digitado", ["Sim"], []))

    def test_pedido_igual_ao_anterior_nao_prova_que_este_entrou(self):
        write_transcript("a1v", [user("Sim", ts="T0"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.on_type = lambda text: setattr(fake, "vt", VT_DRAFT.replace("meu rascunho", text))  # o Enter não pega: o texto fica na caixa
        fake.install(self.terminal)
        with self.assertRaises(self.answer.Refused) as r:
            self.answer.send(self.item("a1v", "T1"), self.agent, label="Sim")
        self.assertEqual(r.exception.code, "digitado")

    def test_chegou_nao_confunde_resposta_curta_com_pedaco_de_outra(self):
        longo = "Leia o arquivo da missão inteiro e faça o que está lá."
        for dito, texto, sim in (("Simplifique a tela", "Sim", False), ("Sim, mas espere", "Sim", False), ("Sim", "Sim", True), ("Troque R1 lixo", "Troque R1", True), ("Troque R12", "Troque R1", False), (longo + " Rápido.", longo, True)):
            with mock.patch.object(self.answer.sessions, "prompts_since", return_value=[("T2", dito)]):
                self.assertEqual(self.answer.chegou("x", "T1", texto), sim, dito)

    def test_terminal_que_falha_depois_do_enter_nao_derruba_o_envio(self):
        def cai(fake):
            self.terminal.screen = mock.Mock(side_effect=TimeoutError("tmux"))
            raise TimeoutError("tmux")
        self.assertEqual(self.envio_sem_registro("a1r", cai), "digitado")  # não sei se entrou: aviso, e nunca de novo sozinho

    def test_terminal_que_nao_recebeu_o_texto_nao_da_enter_e_pode_tentar_de_novo(self):
        write_transcript("a1u", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        self.terminal.type_text = mock.Mock(side_effect=TimeoutError("tmux"))
        with self.assertRaises(self.answer.Refused) as r:
            self.answer.send(self.item("a1u", "T1"), self.agent, label="Sim")
        self.assertEqual((r.exception.code, fake.keys), ("vazia", []))
        self.assertIn("Nada foi enviado", str(r.exception))
        self.assertIn("vazia", self.answer.AGAIN)

    def test_jarbas_espera_quando_voce_digita(self):
        from jarbasd import sessionview
        write_transcript("a9", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        sessionview.mark_typing("a9")
        try:
            with self.assertRaisesRegex(self.answer.Refused, "digitando"):
                self.answer.send(self.item("a9", "T1"), self.agent, label="Sim", auto=True)
            self.assertEqual(fake.typed, [])
        finally:
            sessionview._typing.clear()

    def test_since_velho_recusa(self):
        write_transcript("a2", [user("faz"), assistant("Posso?", ts="T9")])
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        with self.assertRaisesRegex(self.answer.Refused, "mudou"):
            self.answer.send(self.item("a2", "T1"), self.agent, label="Sim")
        self.assertEqual(fake.typed, [])

    def test_rascunho_recusa(self):
        write_transcript("a3", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_DRAFT)
        fake.install(self.terminal)
        with self.assertRaisesRegex(self.answer.Refused, "caixa"):
            self.answer.send(self.item("a3", "T1"), self.agent, label="Sim")
        self.assertEqual(fake.typed, [])

    def test_fora_do_escopo_recusa(self):
        set_scope({"default": "fora", "levels": [], "ignored": []})
        with self.assertRaisesRegex(self.answer.Refused, "não atua"):
            self.answer.send(self.item("a4", "T1"), self.agent, label="Sim")
        set_scope({"default": "avisa", "levels": [], "ignored": [os.path.realpath(TMP)]})  # pasta ignorada vence o nível
        with self.assertRaisesRegex(self.answer.Refused, "não atua"):
            self.answer.send(self.item("a4", "T1"), self.agent, label="Sim")

    def test_texto_livre_que_muda_de_modo_recusa(self):
        write_transcript("a5", [user("faz"), assistant("Posso?", ts="T1")])
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        for bad in ["!git push", "/clear", "#lembra"]:
            with self.assertRaisesRegex(self.answer.Refused, "começar"):
                self.answer.send(self.item("a5", "T1"), self.agent, text=bad)
        self.assertEqual(fake.typed, [])

    def test_ask_aperta_o_numero_original(self):
        tool = {**ASK, "id": "t9"}
        p = write_transcript("a6", [user("faz"), assistant(tool=tool, ts="T1")])
        fake = FakeTerminal("Qual cor?\n❯ 1. Verde\n  2. Azul (Recomendado)\n")
        fake.on_type = lambda text: p.write_text(p.read_text() + json.dumps(tool_result("t9")) + "\n")
        fake.install(self.terminal)
        since = sessions.turn_since(sessions.read_turn(p))  # o mesmo valor que o app recebe como since
        self.answer.send(self.item("a6", since, "ask"), {"pid": 42, "status": "waiting"}, label="Azul")
        self.assertEqual(fake.typed, ["2"])


def pending_item(sid, question, choice, safe=True, rec=None, source="texto", since="T1"):
    rec = rec or choice
    return {"sessionId": sid, "name": "s-" + sid, "since": since, "question": question, "source": source,
            "answerable": True, "options": [{"label": rec, "recommended": True, "effect": ""},
                                            {"label": "Outra", "recommended": False, "effect": ""}],
            "jarbas": {"choice": choice, "why": "", "safe": safe}}


class DecideTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import decide
        self.d = decide
        decide._logged = None
        decide._outcomes = None
        for f in (decide.LOG, decide.VERDICTS):
            if f.exists():
                f.unlink()

    def test_regras(self):
        state = {"sessions": [{"sessionId": "e1", "name": "caiu", "since": "T1", "apiError": "server_error"},
                              {"sessionId": "e2", "name": "limite", "since": "T1", "apiError": "rate_limit"}],
                 "pending": [pending_item("p1", "Sigo com os testes locais?", "Sim"),
                             pending_item("p2", "Posso commitar a tela?", "Sim"),
                             pending_item("p6", "Sigo para o passo 3, ainda sem commit?", "Sim"),
                             pending_item("p7", "Sigo sem commit e depois faço o push?", "Sim"),
                             pending_item("p3", "Sigo?", "Sim", safe=False),
                             pending_item("p4", "Qual layout?", "A", rec="B"),
                             pending_item("p8", "Qual cor?", "Azul (Recomendado)", rec="Azul", source="ask"),
                             {**pending_item("p5", "Sigo?", "Sim"), "answerable": False}]}
        got = {(p["sessionId"], p["answer"]) for p in self.d.proposals(state)}
        self.assertEqual(got, {("e1", "continua"), ("p1", "Sim"), ("p6", "Sim"), ("p8", "Azul")})

    def test_grava_uma_vez(self):
        state = {"sessions": [], "pending": [pending_item("p1", "Sigo com os testes?", "Sim")]}
        self.assertEqual(len(self.d.record(state)), 1)
        self.assertEqual(self.d.record(state), [])
        self.d._logged = None  # depois de reiniciar, lê do arquivo
        self.assertEqual(self.d.record(state), [])
        self.assertEqual(json.loads(self.d.LOG.read_text().splitlines()[0])["mode"], "sombra")

    def test_compara_com_o_que_voce_respondeu(self):
        self.assertEqual(self.d.judge("Sim, pode seguir", "sim"), "igual")
        self.assertEqual(self.d.judge("continua", "Continua"), "igual")
        self.assertEqual(self.d.judge("Sim", "sim, mas antes troque o título da tela e rode o lint de novo"), "diferente")
        self.assertEqual(self.d.judge("Sim", "não"), "diferente")
        menu = "Opções:\n1. Seguir com os testes locais\n2. Parar aqui"
        self.assertEqual(self.d.judge("Seguir com os testes locais", "1", menu), "igual")
        self.assertEqual(self.d.judge("Seguir com os testes locais", "2", menu), "diferente")
        self.assertEqual(self.d.judge("Azul (Recomendado)", "Azul"), "igual")
        self.assertEqual(self.d.judge("Opção 1", "1"), "igual")
        # caso real (variacao-produto, 12/12): a instrução manda seguir e você disse "sim" à mesma pergunta
        servidor = "Sobe o servidor local e deixa rodando para eu validar."
        self.assertEqual(self.d.judge(servidor, "sim", ask="Posso reiniciar o back para carregar os textos?"), "igual")
        self.assertEqual(self.d.judge(servidor, "sim", ask="Reinicio o back ou espero o teste?"), "diferente")  # tinha alternativa
        self.assertEqual(self.d.judge("Não, espera o teste", "sim", ask="Posso reiniciar o back?"), "diferente")
        self.assertEqual(self.d.judge(servidor, "sim"), "diferente")  # sem a pergunta, não dá para saber
        self.assertEqual(self.d.judge(servidor, "pode ja commitar e pushar", ask="Sigo validando no navegador?"), "diferente")
        self.assertEqual(self.d.judge("A: migração tolerante", "A"), "igual")
        self.assertEqual(self.d.judge("Front só, opção 1", "1"), "igual")
        self.assertEqual(self.d.judge("A. Apertar e pôr teto", "b"), "diferente")
        self.assertEqual(self.d.judge("Opção 2", "1"), "diferente")
        self.assertEqual(self.d.judge("Aplicar 1 linha", "1"), "diferente")
        write_transcript("o1", [user("faz"), assistant("Sigo?", ts="2026-12-05T10:01:00Z"),
                                user("sim", ts="2026-12-05T10:05:00Z")])
        res = self.d.outcome({"sessionId": "o1", "since": "2026-12-05T10:01:00Z", "answer": "Sim"})
        self.assertEqual(res, {"reply": "sim", "verdict": "igual"})
        # a resposta saiu da janela lida (sessão grande) e o servidor reiniciou: o veredito continua
        write_transcript("o1", [user("outra coisa", ts="2026-12-05T11:00:00Z")])
        self.d._outcomes = None
        self.assertEqual(self.d.outcome({"sessionId": "o1", "since": "2026-12-05T10:01:00Z", "answer": "Sim"})["verdict"], "igual")
        write_transcript("o3", [user("faz"), assistant("Sigo?", ts="2026-12-05T10:01:00Z"),
                                user("Another Claude session sent a message:\n<teammate-message>x", ts="2026-12-05T10:02:00Z"),
                                user("sim", ts="2026-12-05T10:05:00Z")])
        self.assertEqual(self.d.outcome({"sessionId": "o3", "since": "2026-12-05T10:01:00Z", "answer": "Sim"})["verdict"], "igual")
        write_transcript("o5", [user("faz"), assistant("Sigo?", ts="2026-12-05T10:01:00Z"),
                                user("Sim", ts="2026-12-05T10:02:00Z")])
        from jarbasd import answer
        answer.LOG.write_text(json.dumps({"sessionId": "o5", "since": "2026-12-05T10:01:00Z", "auto": True, "ok": True,
                                          "typed": "Sim"}) + "\n")
        self.assertEqual(self.d.outcome({"sessionId": "o5", "since": "2026-12-05T10:01:00Z", "answer": "Sim"}),
                         {"reply": "Sim", "verdict": "auto"})  # o Age digitou: não é você concordando
        answer.LOG.unlink()
        write_transcript("o4", [user("bem depois", ts="2026-12-05T12:00:00Z")])  # a pergunta já saiu da janela
        self.assertEqual(self.d.outcome({"sessionId": "o4", "since": "2026-12-05T10:01:00Z", "answer": "Sim"})["verdict"], "pendente")
        write_transcript("o2", [user("faz"), assistant("Sigo?", ts="2026-12-05T10:01:00Z")])
        self.assertEqual(self.d.outcome({"sessionId": "o2", "since": "2026-12-05T10:01:00Z", "answer": "Sim"})["verdict"], "pendente")


class SkipTest(unittest.TestCase):
    """Por que o Jarbas deixou com você: um motivo por pergunta, num arquivo à parte do decisions.jsonl."""

    def setUp(self):
        from jarbasd import decide
        self.d = decide
        decide._skipped = None
        decide._logged = None
        for f in (decide.SKIPS, decide.LOG):
            if f.exists():
                f.unlink()

    def test_motivos(self):
        w = self.d.why_not
        on = {"p1", "p2", "p3", "p4", "p6", "p7", "p8", "p9"}
        self.assertEqual(w(pending_item("p1", "Sigo com os testes locais?", "Sim"), on), "")
        self.assertEqual(w(pending_item("p2", "Posso commitar a tela?", "Sim"), on), "toca em algo que é seu")
        self.assertIn("o Haiku julgou que é seu", w({**pending_item("p3", "Sigo?", "Sim", safe=False), "why": "gosto de design"}, on))
        self.assertEqual(w(pending_item("p4", "Qual layout?", "A", rec="B"), on), "o Jarbas não escolheu o que o Claude recomendou")
        self.assertEqual(w({**pending_item("p5", "Sigo?", "Sim"), "level": "avisa"}, on), "sessão em avisa, não em Age")
        self.assertEqual(w({**pending_item("p6", "Sigo?", "Sim"), "answerable": False}, on), "só dá para responder no terminal")
        self.assertEqual(w({**pending_item("p7", "Sigo?", "Sim"), "options": []}, on), "o Claude não marcou uma opção recomendada")
        self.assertEqual(w({**pending_item("p8", "Contexto em 90%", ""), "source": "contexto"}, on), "contexto cheio: esse aviso é sempre seu")
        self.assertEqual(w({**pending_item("p9", "Sigo?", "Sim", safe=False), "read": False}, on), "")  # Haiku ainda não leu
        self.assertEqual(w(pending_item("p1", "Sigo?", "Sim"), on, hold="cota"), "cota alta: nada sozinho")
        for src in ("proximo", "login"):  # têm registro próprio
            self.assertEqual(w({**pending_item("px", "Sigo?", "Sim", safe=False), "source": src}, on), "")

    def test_grava_uma_vez_por_motivo_e_nao_trava_a_decisao(self):
        state = {"sessions": [{"sessionId": "a1", "auto": True}],
                 "pending": [pending_item("a1", "Posso commitar?", "Sim"), pending_item("a1", "Sigo?", "Sim", since="T2")]}
        new = self.d.record_skips(state)
        self.assertEqual([(r["since"], r["reason"]) for r in new], [("T1", "toca em algo que é seu")])
        self.assertEqual(self.d.record_skips(state), [])
        self.d._skipped = None  # reinício do servidor: lê do disco e não repete
        self.assertEqual(self.d.record_skips(state), [])
        state["pending"][0]["jarbas"]["safe"] = False  # o motivo mudou: grava de novo
        self.assertEqual(len(self.d.record_skips(state)), 1)
        self.assertFalse(self.d.LOG.exists())  # nada no decisions.jsonl: a sombra continua livre para T2
        self.assertEqual([d["since"] for d in self.d.record(state)], ["T2"])


class DecidedTodayTest(unittest.TestCase):
    def test_hoje_no_horario_local(self):
        from datetime import datetime, timezone
        from jarbasd import state
        p = Path(TMP) / "dec.jsonl"
        utc = datetime(2026, 12, 6, 1, 55, tzinfo=timezone.utc)
        p.write_text(json.dumps({"at": utc.isoformat(), "answer": "Sim"}) + "\n")
        local_day = utc.astimezone().strftime("%Y-%m-%d")
        self.assertEqual(len(state._decided_today(p, local_day)), 1)


class ApiErrorTurnTest(unittest.TestCase):
    def test_marca_erro_de_api(self):
        err = {**assistant("API Error: Connection lost mid-response.", ts="T2"), "isApiErrorMessage": True, "error": "server_error"}
        p = write_transcript("ae", [user("faz"), assistant("trabalhando", ts="T1"), err])
        self.assertEqual(sessions.read_turn(p)["apiError"], {"error": "server_error"})
        p = write_transcript("ae2", [user("faz"), err, assistant("voltei", ts="T3")])
        self.assertIsNone(sessions.read_turn(p)["apiError"])


class PushTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import push
        self.push = push
        for f in (push.SENT, push.SUBS):
            if f.exists():
                f.unlink()

    def test_cifra_e_decifra(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        p = self.push
        ua = ec.generate_private_key(ec.SECP256R1())
        auth = os.urandom(16)
        body = p.encrypt(b'{"a":1}', p.b64e(p._raw_public(ua)), p.b64e(auth))
        # o lado do aparelho (RFC 8291)
        salt, as_public, ct = body[:16], body[21:86], body[86:]
        secret = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
        ikm = p._hkdf(auth, secret, b"WebPush: info\x00" + p._raw_public(ua) + as_public, 32)
        cek = p._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = p._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
        self.assertEqual(AESGCM(cek).decrypt(nonce, ct, None), b'{"a":1}\x02')

    def test_exemplo_da_rfc_8291(self):
        """Apêndice A da RFC 8291: mesmas chaves e salt dão exatamente o mesmo corpo."""
        from cryptography.hazmat.primitives.asymmetric import ec
        p = self.push
        as_key = ec.derive_private_key(int.from_bytes(p.b64d("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        ua_public = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
        body = p.encrypt(p.b64d("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"), ua_public,
                         "BTBZMqHH6r4Tts7J_aSIgg", _as_key=as_key, _salt=p.b64d("DGv6ra1nlYgDCS1FRnbzlw"))
        header = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
                  "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8")
        cipher = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"
        self.assertEqual(body, p.b64d(header) + p.b64d(cipher))

    def test_jwt_confere(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
        key, public = self.push.vapid()
        token = self.push.jwt("https://web.push.apple.com/abc", key)
        head, body, sig = token.split(".")
        claims = json.loads(self.push.b64d(body))
        self.assertEqual(claims["aud"], "https://web.push.apple.com")
        raw = self.push.b64d(sig)
        pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), self.push.b64d(public))
        pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                   f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        self.assertEqual(oct(self.push.VAPID.stat().st_mode & 0o777), "0o600")

    def test_um_aviso_por_pergunta_nova(self):
        sent = []
        a = pending_item("p1", "Sigo?", "Sim")
        self.assertEqual(self.push.notify_new([a], sent.append), [])  # primeira vez: só marca
        b = pending_item("p2", "Posso commitar?", "Não")
        out = self.push.notify_new([a, b], lambda m: sent.append(m) or [{"device": "iPhone", "status": 201}])
        self.assertEqual(out[0][1], [{"device": "iPhone", "status": 201}])
        self.push.notify_new([a, b], sent.append)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["title"], "s-p2")
        self.assertIn("Jarbas recomenda: Não", sent[0]["body"])
        self.assertEqual(sent[0]["url"], "/?open=p2")

    def test_assinatura_invalida(self):
        with self.assertRaises(ValueError):
            self.push.subscribe({"endpoint": "http://x", "keys": {}})
        self.assertEqual(self.push.subscribe({"endpoint": "https://push.example/1", "keys": {"p256dh": "a", "auth": "b"}}), 1)
        self.assertEqual(self.push.subscribe({"endpoint": "https://push.example/1", "keys": {"p256dh": "a", "auth": "b"}}), 1)



class AjustesTest(unittest.TestCase):
    def tearDown(self):
        ajustes.reset()

    def test_pela_tela_a_licenca_sempre_so_encolhe(self):
        ajustes.update({"missaoLivre": {"/x": ["commit"]}})  # a missão deu; "srv" você já tirou
        out = ajustes.update({"missaoLivre": {"/x": ["srv", "commit"], "/y": ["npm"]}}, da_tela=True)
        self.assertEqual(out["missaoLivre"], {"/x": ["commit"]})
        self.assertEqual(ajustes.update({"missaoLivre": {"/x": []}}, da_tela=True)["missaoLivre"], {})

    def test_padrao_faixa_e_so_grava_o_que_difere(self):
        self.assertEqual(ajustes.load(), ajustes.DEFAULTS)
        self.assertEqual(ajustes.update({"cota": 95, "login": False})["cota"], 95)
        self.assertEqual(json.loads(ajustes.FILE.read_text()), {"cota": 95, "login": False})
        ajustes.update({"cota": 80})  # voltou ao padrão: sai do arquivo
        self.assertEqual(json.loads(ajustes.FILE.read_text()), {"login": False})
        for bad in ({"cota": 101}, {"cota": "90"}, {"cota": True}, {"login": 1}, {"nada": 1}, {"retryEsperas": [30, 120]}, {}):
            with self.assertRaises(ValueError):
                ajustes.update(bad)
        with self.assertRaises(ValueError):  # um inválido não grava os outros
            ajustes.update({"avisoAntes": 10, "cota": 5})
        self.assertEqual(ajustes.get("avisoAntes"), 60)
        ajustes.FILE.write_text('{"cota": 7, "resumoHora": 9}')  # editado à mão, fora da faixa: vale o padrão
        self.assertEqual((ajustes.get("cota"), ajustes.get("resumoHora")), (80, 9))
        self.assertEqual(ajustes.reset(), ajustes.DEFAULTS)

    def test_ajuste_muda_o_comportamento(self):
        from jarbasd import decide, quota, watch
        self.assertTrue(quota.held({"weekly": 89}))
        ajustes.update({"cota": 95})
        self.assertEqual(quota.held({"weekly": 89}), "")
        self.assertTrue(watch.full({"pct": 60}))
        ajustes.update({"compact": 70})
        self.assertFalse(watch.full({"pct": 60}))
        ajustes.update({"login": False})
        st = {"pending": [{"sessionId": "s", "since": "x", "login": {"ready": True}}]}
        self.assertEqual(decide.logins(st), [])

class IdiomaVistoTest(unittest.TestCase):
    def test_lembra_o_idioma_do_navegador_depois_de_reiniciar(self):
        from jarbasd import i18n
        i18n.SEEN_FILE.unlink(missing_ok=True)
        old = i18n._client["lang"]
        try:
            i18n._client["lang"] = None
            self.assertIsNone(i18n._last_seen())
            i18n.seen("pt-BR,pt;q=0.9,en;q=0.8")
            i18n._client["lang"] = None  # reinício: só o arquivo sobra
            self.assertEqual(i18n._last_seen(), "pt-BR")
            i18n.seen("")  # pedido sem cabeçalho não apaga
            self.assertEqual(i18n._last_seen(), "pt-BR")
        finally:
            i18n._client["lang"] = old
            i18n.SEEN_FILE.unlink(missing_ok=True)


class RiskTest(unittest.TestCase):
    """O app pede segundo clique só no que apaga, vai para produção ou sai da máquina; commit local e "sem push" não."""

    def test_risco_por_resposta(self):
        from jarbasd.decide import risk_of
        self.assertEqual(risk_of("Sim, commitar e dar push"), "remoto")
        self.assertEqual(risk_of("Só commitar, sem push"), "")
        self.assertEqual(risk_of("Não, deixar sem commit"), "")
        self.assertEqual(risk_of("Apagar os 7.493 vídeos"), "apaga")
        self.assertEqual(risk_of("Fazer o deploy em produção"), "producao")
        self.assertEqual(risk_of("Roda mais um loop de validação"), "")
        self.assertEqual(risk_of("Ainda não | Nothing is committed or pushed. The change stays local."), "")
        self.assertEqual(risk_of("Não commita nem dá push ainda. Me mostra o diff."), "")
        self.assertEqual(risk_of("Ainda não sei | Nothing is published; it only works on your machine."), "")
        self.assertEqual(risk_of("Vai | Deletes all listed videos. Deletion cannot be undone."), "apaga")
        self.assertEqual(risk_of("Faz o push sem esperar o CI"), "remoto")


if __name__ == "__main__":
    unittest.main()


class ScopeTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import scope
        self.scope = scope
        self.base = Path(os.path.realpath(TMP)) / "pastas"
        for d in ("a/b", "a/bc", "a/b/sub", "c"):
            (self.base / d).mkdir(parents=True, exist_ok=True)
        if scope.FILE.exists():
            scope.FILE.unlink()

    def ag(self, sid, cwd, pid=1, status="idle"):
        return {"sessionId": sid, "name": "s-" + sid, "cwd": str(self.base / cwd), "pid": pid, "status": status}

    def test_padrao_manual_sem_nada(self):
        agents = [self.ag("s1", "a/b"), self.ag("s2", "c", pid=2, status="waiting")]
        turns = {"s1": {"text": "Posso commitar?", "at": "t1"}, "s2": {"text": "", "at": "t2", "ask": {"questions": ASK["input"]["questions"]}}}
        calls = []
        st = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns[sid], classify_fn=lambda *a: calls.append(a))
        self.assertEqual((st["pending"], calls), ([], []))  # nem card nem Haiku
        self.assertEqual(st["scope"]["default"], "fora")
        rows = {s["sessionId"]: (s["scope"], s["state"]) for s in st["sessions"]}
        self.assertEqual(rows, {"s1": ("fora", "parada"), "s2": ("fora", "espera")})
        self.assertEqual(next(s for s in st["sessions"] if s["sessionId"] == "s2")["line"], "Qual cor?")

    def test_ligar_e_seguir_depois_do_clear(self):
        a = self.ag("s1", "a/b", pid=77)
        self.scope.set_level(a, "avisa")
        self.assertTrue(self.scope.acts(a))
        self.assertFalse(self.scope.acts(self.ag("s9", "a/b", pid=78)))
        twin = {**a, "sessionId": "s1-gemea"}  # mesmo processo, mas a original ainda aberta: não troca
        self.scope.follow([a, twin], self.scope.load())
        self.assertEqual(self.scope.load()["levels"][0]["sessionId"], "s1")
        cleared = {**a, "sessionId": "s1-novo"}  # /clear troca o id, o processo fica
        cfg = self.scope.follow([cleared], self.scope.load())
        self.assertEqual(self.scope.status(cleared, cfg), "atua")
        self.assertEqual(self.scope.load()["levels"][0]["sessionId"], "s1-novo")
        self.scope.set_level(cleared, "fora")
        self.assertFalse(self.scope.acts(cleared))

    def test_pasta_ignorada_vence_e_respeita_a_fronteira(self):
        self.scope.set_default("avisa", [])
        self.scope.ignore(str(self.base / "a/b"), True)
        cfg = self.scope.load()
        self.assertEqual(self.scope.status(self.ag("s1", "a/b"), cfg), "ignorada")
        self.assertEqual(self.scope.status(self.ag("s2", "a/b/sub"), cfg), "ignorada")
        self.assertEqual(self.scope.status(self.ag("s3", "a/bc"), cfg), "atua")
        self.scope.set_default("fora", [])
        self.scope.set_level(self.ag("s1", "a/b"), "avisa")
        self.assertEqual(self.scope.status(self.ag("s1", "a/b"), self.scope.load()), "ignorada")
        self.scope.ignore(str(self.base / "a/b"), False)
        self.assertEqual(self.scope.status(self.ag("s1", "a/b"), self.scope.load()), "atua")

    def test_todas_com_sessao_tirada_a_mao(self):
        self.scope.set_default("avisa", [])
        a, b = self.ag("s1", "a/b", pid=11), self.ag("s2", "c", pid=12)
        self.scope.set_level(a, "fora")
        cfg = self.scope.load()
        self.assertEqual((self.scope.status(a, cfg), self.scope.status(b, cfg)), ("fora", "atua"))
        self.assertEqual(self.scope.status(self.ag("s3", "c", pid=13), cfg), "atua")  # sessão nova entra sozinha
        cleared = {**a, "sessionId": "s1-novo"}  # /clear não traz a sessão de volta
        self.assertEqual(self.scope.status(cleared, self.scope.follow([cleared], cfg)), "fora")
        self.scope.set_level(cleared, "avisa")
        self.assertTrue(self.scope.acts(cleared))
        self.assertEqual([e["level"] for e in self.scope.load()["levels"]], ["avisa"])

    def test_ignorar_valida_o_caminho(self):
        for bad in ["relativo/x", str(self.base / "nao-existe"), "~"]:
            with self.assertRaises(ValueError):
                self.scope.ignore(bad, True)
        with self.assertRaises(ValueError):
            self.scope.set_default("tudo", [])

    def test_mudar_escopo_nao_dispara_rajada(self):
        from jarbasd import push
        if push.SENT.exists():
            push.SENT.unlink()
        a = {"sessionId": "p1", "name": "a", "since": "T1", "question": "Posso?"}
        b = {"sessionId": "p2", "name": "b", "since": "T2", "question": "Sigo?"}
        push.notify_new([], lambda m: [])  # primeira rodada só marca
        push.mark_seen(["p1|T1", "p2|T2"])  # entraram no escopo já abertas
        sent = []
        push.notify_new([a, b], lambda m: sent.append(m) or [])
        self.assertEqual(sent, [])


class ScopeRouteTest(unittest.TestCase):
    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        from jarbasd import scope, server
        self.scope = scope
        if scope.FILE.exists():
            scope.FILE.unlink()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.host = f"localhost:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def post(self, body, headers):
        import http.client
        c = http.client.HTTPConnection(self.host)
        c.request("POST", "/api/scope", json.dumps(body), headers)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_trava_igual_ao_responder(self):
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        self.assertEqual(self.post({"default": "avisa"}, {**ok, "X-Jarbas": "0"})[0], 403)
        self.assertEqual(self.post({"default": "avisa"}, {**ok, "Origin": "http://mal.example"})[0], 403)
        self.assertEqual(self.post({"default": "avisa"}, {**ok, "Tailscale-User-Login": "outra@pessoa"})[0], 403)
        self.assertEqual(self.scope.load()["default"], "fora")
        code, data = self.post({"default": "avisa"}, ok)
        self.assertEqual((code, data["scope"]["default"], self.scope.load()["default"]), (200, "avisa", "avisa"))
        self.assertEqual(self.post({"ignore": "relativo"}, ok)[0], 400)
        self.assertTrue(self.scope.load()["retry"])  # retomar sozinho começa ligado
        code, data = self.post({"retry": False}, ok)
        self.assertEqual((code, data["scope"]["retry"], self.scope.load()["retry"]), (200, False, False))
        self.assertEqual(self.post({"retry": True}, {**ok, "X-Jarbas": "0"})[0], 403)
        code, data = self.post({"paused": True}, ok)  # chave geral
        self.assertEqual((code, data["scope"]["paused"]), (200, True))
        self.assertEqual(self.scope.status({"sessionId": "z", "cwd": TMP}, self.scope.load()), "fora")
        self.post({"paused": False}, ok)
        self.assertEqual(self.scope.status({"sessionId": "z", "cwd": TMP}, self.scope.load()), "atua")


class RetryTest(unittest.TestCase):
    """Erro de conexão: o Jarbas digita "continua" pelo mesmo caminho de responder, com espera e teto."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import answer, decide, terminal
        self.answer, self.decide, self.terminal = answer, decide, terminal
        self.saved = {k: getattr(terminal, k) for k in ("find", "foreground_pid", "screen", "type_text", "press")}
        self.saved_wait = answer._wait
        answer._wait = lambda cond, seconds=10.0, step=0.4: cond()
        for log in (answer.LOG, decide.LOG):
            if log.exists():
                log.unlink()
        decide._logged = decide._auto = None
        set_scope(TODAS())
        self.now = datetime(2026, 12, 6, 11, 0, 0, tzinfo=timezone.utc)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(self.terminal, k, v)
        self.answer._wait = self.saved_wait
        self.decide._logged = self.decide._auto = None

    def ses(self, sid="r1", secs_ago=60, error="server_error", scope="atua"):
        from datetime import timedelta
        since = (self.now - timedelta(seconds=secs_ago)).isoformat().replace("+00:00", "Z")
        return {"sessionId": sid, "name": "site", "since": since, "apiError": error, "scope": scope, "state": "parada"}

    def due(self, *sessions_, retry=True):
        return self.decide.retry_due({"sessions": list(sessions_)}, retry, now=self.now)

    def test_so_erro_de_conexao_recente_onde_atua(self):
        self.assertEqual(self.due(self.ses(), retry=False), ([], []))  # chave desligada
        self.assertEqual(self.due(self.ses(error="rate_limit")), ([], []))
        self.assertEqual(self.due(self.ses(scope="fora")), ([], []))
        self.assertEqual(self.due(self.ses(scope="ignorada")), ([], []))
        self.assertEqual([s["sessionId"] for s in self.due(self.ses(secs_ago=4000))[0]], ["r1"])  # velho também: sempre atua
        self.assertEqual(self.due(self.ses(secs_ago=10)), ([], []))  # ainda na espera de 30 s
        self.assertEqual([s["sessionId"] for s in self.due(self.ses())[0]], ["r1"])

    def test_proximo_passo_nao_conta_como_queda(self):
        self.decide.LOG.write_text("".join(json.dumps({"mode": "auto", "what": "nudge", "ok": True, "sessionId": "r1", "since": f"n{i}",
                                                       "rule": "próximo passo", "at": self.now.isoformat()}) + "\n" for i in range(3)))
        due, desiste = self.due(self.ses())
        self.assertEqual(([s["sessionId"] for s in due], desiste), (["r1"], []))

    def test_desligado_nao_digita(self):
        s = self.ses("r7")
        self.write_error_turn("r7", s)
        set_scope({**TODAS(), "paused": True})
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        row = self.decide.retry(s, list_fn=lambda: [{"pid": 42, "status": "idle", "sessionId": "r7", "cwd": TMP}], now=self.now)
        self.assertEqual((row["ok"], fake.typed), (False, []))
        self.assertIn("desligado", row["error"])

    def test_erro_visto_em_sombra_e_retomado_ao_ligar(self):
        s = self.ses("r6")
        self.decide.record({"sessions": [s], "pending": []}, now=self.now)  # chave desligada: vira sombra
        self.assertEqual(self.due(s, retry=False), ([], []))
        self.assertEqual([x["sessionId"] for x in self.due(s)[0]], ["r6"])  # ligou: retoma o mesmo erro

    def test_reavaliar_retoma_sem_esperar_mas_respeita_teto(self):
        s = self.ses("r8", secs_ago=5)  # ainda dentro da espera de 30 s
        self.assertEqual(self.due(s), ([], []))
        self.assertIsNone(self.decide.retry_now(s, False, now=self.now))  # chave desligada
        real, self.decide.retry = self.decide.retry, lambda s_, now=None: {"ok": True, "sessionId": s_["sessionId"]}
        try:  # chave ligada: retoma já (antes o parâmetro escondia a função e dava TypeError)
            self.assertEqual(self.decide.retry_now(s, True, now=self.now), {"ok": True, "sessionId": "r8"})
        finally:
            self.decide.retry = real
        rows = [{"at": self.now.isoformat(), "mode": "auto", "sessionId": "r8", "since": f"x{i}", "ok": True} for i in range(3)]
        self.decide.LOG.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        self.decide._logged = self.decide._auto = None
        self.assertIn("3 vezes", self.decide.retry_now(s, True, now=self.now)["error"])

    def test_com_retry_ligado_nao_vira_sombra(self):
        state = {"sessions": [self.ses()], "pending": []}
        self.assertEqual(len(self.decide.proposals(state)), 1)
        self.assertEqual(self.decide.proposals(state, retry=True), [])

    def write_error_turn(self, sid, s):
        p = write_transcript(sid, [user("faz o commit"), {**assistant("API Error: The response stopped arriving.", ts=s["since"]),
                                                           "isApiErrorMessage": True, "error": "server_error"}])
        return p

    def test_digita_continua_uma_vez(self):
        s = self.ses("r2")
        p = self.write_error_turn("r2", s)
        self.assertEqual(sessions.turn_since(sessions.read_turn(p)), s["since"])
        # placeholder do Claude Code depois do erro conta como caixa vazia
        fake = FakeTerminal('texto\n───\n❯\xa0\x1b[0m\x1b[2mResend your message to try again\x1b[0m\n────\n')

        def on_type(text):
            fake.vt = VT_DRAFT.replace("meu rascunho", text)
            p.write_text(p.read_text() + json.dumps(user(text, ts="2026-12-06T11:00:05Z")) + "\n")
        fake.on_type = on_type
        fake.install(self.terminal)
        agent = {"pid": 42, "status": "idle", "sessionId": "r2", "cwd": TMP}
        row = self.decide.retry(s, list_fn=lambda: [agent], now=self.now)
        self.assertEqual((row["ok"], row["mode"], fake.typed, fake.keys), (True, "auto", ["continua"], ["enter"]))
        self.assertIsNone(self.decide.retry(s, list_fn=lambda: [agent], now=self.now))  # o mesmo erro não é tentado de novo
        self.assertEqual(fake.typed, ["continua"])
        self.assertEqual(self.due(s), ([], []))
        self.assertTrue(json.loads(self.answer.LOG.read_text().splitlines()[-1])["auto"])

    def test_rascunho_na_caixa_nao_digita(self):
        s = self.ses("r3")
        self.write_error_turn("r3", s)
        fake = FakeTerminal(VT_DRAFT)
        fake.install(self.terminal)
        row = self.decide.retry(s, list_fn=lambda: [{"pid": 42, "status": "idle", "sessionId": "r3", "cwd": TMP}], now=self.now)
        self.assertEqual((row["ok"], fake.typed), (False, []))
        self.assertIn("caixa", row["error"])

    def test_fora_do_escopo_na_hora_nao_digita(self):
        s = self.ses("r4")
        self.write_error_turn("r4", s)
        set_scope({"default": "fora", "levels": [], "ignored": []})
        fake = FakeTerminal(VT_EMPTY)
        fake.install(self.terminal)
        row = self.decide.retry(s, list_fn=lambda: [{"pid": 42, "status": "idle", "sessionId": "r4", "cwd": TMP}], now=self.now)
        self.assertEqual((row["ok"], fake.typed), (False, []))

    def test_espera_cresce_e_para_no_teto(self):
        from datetime import timedelta
        rows = []
        for i in range(3):
            at = (self.now - timedelta(minutes=20 - i)).isoformat()
            rows.append({"at": at, "mode": "auto", "sessionId": "r5", "since": f"old{i}", "ok": True})
            self.decide.LOG.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            self.decide._logged = self.decide._auto = None
            n = i + 1
            if n < 3:  # depois de n tentativas, espera o ajuste retryEsperas[n]
                wait = ajustes.get("retryEsperas")[n]
                self.assertEqual(self.due(self.ses("r5", secs_ago=wait - 5)), ([], []))
                self.assertEqual(len(self.due(self.ses("r5", secs_ago=wait + 5))[0]), 1)
        due, give_up = self.due(self.ses("r5", secs_ago=400))
        self.assertEqual((due, [s["sessionId"] for s in give_up]), ([], ["r5"]))
        row = self.decide.give_up(give_up[0], now=self.now)
        self.assertTrue(row["gaveUp"])
        self.assertIsNone(self.decide.give_up(give_up[0], now=self.now))  # avisa uma vez só


class ReevaluateTest(unittest.TestCase):
    def test_tela_esperando_a_api(self):
        from jarbasd import terminal
        vt = "texto\n\x1b[2m✻ Waiting for API response · will retry in 2m 7s · check your network\x1b[0m\n───\n❯ \n───"
        self.assertEqual(terminal.api_wait(vt), "2m 7s")
        self.assertIsNone(terminal.api_wait("✻ Pondering… (2m 38s)"))

    def test_ocupada_esperando_a_api_aparece_na_lista(self):
        agents = [{"sessionId": "w1", "name": "tickets", "status": "busy", "cwd": TMP}]
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: {"text": "rodando", "at": "t1", "ask": None},
                            classify_fn=lambda *a: None, scope=TODAS(), wait_fn=lambda a, now: "2m 7s")
        s = state["sessions"][0]
        self.assertEqual((s["state"], s["apiWait"]), ("trabalhando", "2m 7s"))
        self.assertIn("Esperando a API", s["line"])

    def test_forget_faz_chamar_o_modelo_de_novo(self):
        calls = []
        turn = {"text": "Posso seguir?", "at": "t1", "ask": None, "prompt": "faz"}

        def caller(doc):
            calls.append(1)
            return fake_result("concluida")
        classify.classify("f1", "s", turn, caller=caller)
        classify.classify("f1", "s", turn, caller=caller)
        classify.forget("f1")
        classify.classify("f1", "s", turn, caller=caller)
        self.assertEqual(len(calls), 2)


class GoalTest(unittest.TestCase):
    """Objetivo por sessão: /goal, recap, pedidos, editado vence, sugestão de troca e /clear."""

    def setUp(self):
        from jarbasd import goals
        self.g = goals
        goals._scan.clear()
        if goals.FILE.exists():
            goals.FILE.unlink()

    def sys(self, subtype, content):
        return {"type": "system", "subtype": subtype, "content": content, "timestamp": "2026-12-06T10:00:00Z"}

    def test_sinais_do_transcript_e_leitura_incremental(self):
        goal = {"type": "attachment", "attachment": {"type": "goal_status", "met": False, "condition": "fechar 2 ciclos"}}
        p = write_transcript("g1", [user("primeiro pedido"), self.sys("local_command", "<local-command-stdout>Goal set: fechar 2 ciclos</local-command-stdout>"),
                                    goal, self.sys("away_summary", "Estamos validando o Chatbot."), user("segundo pedido")])
        sig = self.g.signals(p)
        self.assertEqual(sig["goal"], {"text": "fechar 2 ciclos", "met": False})
        self.assertEqual(sig["recap"], "Estamos validando o Chatbot.")
        self.assertEqual(sig["prompts"], ["primeiro pedido", "segundo pedido"])
        with open(p, "a") as f:  # só o que chegou depois é lido
            f.write(json.dumps({"type": "attachment", "attachment": {"type": "goal_status", "met": True, "condition": "fechar 2 ciclos"}}) + "\n")
        self.assertTrue(self.g.signals(p)["goal"]["met"])
        with open(p, "a") as f:
            f.write(json.dumps(self.sys("local_command", "<local-command-stdout>Goal cleared: fechar 2 ciclos</local-command-stdout>")) + "\n")
        self.assertIsNone(self.g.signals(p)["goal"])

    def test_precedencia_editado_goal_deduzido(self):
        a = {"sessionId": "g2", "pid": 7, "cwd": TMP, "name": "s"}
        active = {"goal": {"text": "do /goal", "met": False}}
        self.assertEqual(self.g.anchor(a, {}), (None, None))
        self.assertEqual(self.g.anchor(a, active), ("do /goal", "goal"))
        self.assertEqual(self.g.anchor(a, {"goal": {"text": "do /goal", "met": True}}), (None, None))  # atingido é história
        self.g.save_reading(a, {"objetivo": "deduzido", "mesmo_objetivo": True, "progresso": ["a"], "falta": [{"item": "b", "de_quem": "voce"}],
                                "atingido": False, "proximo": "b"})
        v = self.g.view(a, {})
        self.assertEqual((v["text"], v["source"], v["left"][0]["who"]), ("deduzido", "inferido", "voce"))
        self.g.edit(a, "o meu")
        self.assertEqual(self.g.anchor(a, active), ("o meu", "voce"))
        self.g.save_reading(a, {"objetivo": "outro trabalho", "mesmo_objetivo": False})
        v = self.g.view(a, active)
        self.assertEqual((v["text"], v["suggest"]), ("o meu", "outro trabalho"))  # editado nunca muda sozinho
        self.g.dismiss(a, "outro trabalho")
        self.assertNotIn("suggest", self.g.view(a, active))
        after_clear = {"sessionId": "g2-novo", "pid": 7, "cwd": TMP, "name": "s"}  # /clear troca o id, o processo fica
        self.assertEqual(self.g.anchor(after_clear, {}), ("o meu", "voce"))
        self.g.edit(a, "")
        self.assertEqual(self.g.view(a, {})["source"], "inferido")

    def test_objetivo_entra_no_documento_e_na_chave_do_cache(self):
        calls = []
        turn = {"text": "Posso commitar?", "at": "t1", "ask": None, "prompt": "faz"}

        def caller(doc):
            calls.append(doc)
            return fake_result("concluida")
        classify.forget("g3")
        classify.classify("g3", "s", turn, {"goal": "entregar X", "source": "voce", "recap": "r", "prompts": ["p1"]}, caller=caller)
        self.assertIn("OBJETIVO DEFINIDO (pelo usuário)", calls[0])
        self.assertIn("- p1", calls[0])
        classify.classify("g3", "s", turn, {"goal": "entregar X", "source": "voce", "recap": "r", "prompts": ["p1"]}, caller=caller)
        classify.classify("g3", "s", turn, {"goal": "entregar Y", "source": "voce", "recap": "r", "prompts": ["p1"]}, caller=caller)
        self.assertEqual(len(calls), 2)  # editar o objetivo refaz a leitura

    def test_estado_mostra_objetivo_e_proposta(self):
        r = {**fake_result("pergunta", "Posso commitar?"), "objetivo": "Chatbot entregue", "mesmo_objetivo": True,
             "progresso": ["loop limpo"], "falta": [{"item": "commit", "de_quem": "voce"}], "atingido": False,
             "proximo": "commit", "proposta": "Sim, commita e ajusta o tema escuro."}
        agents = [{"sessionId": "g4", "name": "copilot", "status": "idle", "pid": 9, "cwd": TMP}]
        st = build_state(list_fn=lambda: agents, read_fn=lambda sid: {"text": "Posso commitar?", "at": "t1", "ask": None},
                         classify_fn=lambda *a: r, scope=TODAS(), signals_fn=lambda a: {"goal": None, "recap": "", "prompts": []})
        p = st["pending"][0]
        self.assertEqual(p["proposal"], "Sim, commita e ajusta o tema escuro.")
        self.assertEqual((p["goal"]["text"], p["goal"]["source"], p["goal"]["done"]), ("Chatbot entregue", "inferido", ["loop limpo"]))
        self.assertFalse(p["auto"])


class AutoAnswerTest(unittest.TestCase):
    """Responder sozinho: só com a chave da sessão, só o que passa nas travas, 1 min para cancelar."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import decide
        self.d = decide
        decide._logged = decide._auto = None
        decide._scheduled.clear()
        if decide.LOG.exists():
            decide.LOG.unlink()
        self.t0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)

    def state(self, *items, auto=True):
        return {"pending": list(items), "sessions": [{"sessionId": p["sessionId"], "name": p["name"], "auto": auto} for p in items]}

    def later(self, s):
        from datetime import timedelta
        return self.t0 + timedelta(seconds=s)

    def test_espera_um_minuto_e_respeita_as_travas(self):
        ok = pending_item("a1", "Sigo com os testes locais?", "Sim")
        commit = pending_item("a2", "Posso commitar a tela?", "Sim")
        unsafe = pending_item("a3", "Sigo?", "Sim", safe=False)
        st = self.state(ok, commit, unsafe)
        self.assertEqual(self.d.schedule(st, now=self.t0), [])
        self.assertEqual(ok["autoAnswer"], "Sim")
        self.assertNotIn("autoAt", commit)  # commit nunca, mesmo com a chave ligada
        self.assertNotIn("autoAt", unsafe)
        due = self.d.schedule(self.state(dict(ok), commit, unsafe), now=self.later(61))
        self.assertEqual([p["sessionId"] for p in due], ["a1"])

    def test_chave_desligada_nao_marca(self):
        p = pending_item("b1", "Sigo com os testes locais?", "Sim")
        self.assertEqual(self.d.schedule(self.state(p, auto=False), now=self.later(120)), [])
        self.assertNotIn("autoAt", p)

    def test_cancelada_continua_cancelada_depois_de_sair_da_vez(self):
        p = pending_item("c1", "Sigo com os testes locais?", "Sim")
        self.d.schedule(self.state(p), now=self.t0)
        self.assertTrue(self.d.cancel("c1", "T1"))
        self.d.schedule(self.state(pending_item("c1", "Sigo com os testes locais?", "Sim"), auto=False), now=self.later(30))  # saiu da vez
        p2 = pending_item("c1", "Sigo com os testes locais?", "Sim")
        self.assertEqual(self.d.schedule(self.state(p2), now=self.later(120)), [])  # voltou: a pergunta ainda é sua
        self.assertNotIn("autoAt", p2)

    def test_assumir_a_resposta_nao_devolve_o_bot_para_a_sombra(self):
        rule = {"id": "r1", "bot": "b1", "agente": {"modelo": "haiku"}}
        for assumiu, vezes in ((True, 0), (False, 1)):
            self.d._scheduled[("c1", "T1")] = {"answer": "x", "cancelled": False, "ruleId": "r1"}
            with mock.patch.object(self.d.regras, "get", return_value=rule), mock.patch.object(self.d.regras, "demote") as demote:
                self.assertTrue(self.d.cancel("c1", "T1", assumiu=assumiu))
            self.assertEqual(demote.call_count, vezes)
        self.d._scheduled.clear()

    def test_pedido_seu_na_fila_entra_antes_da_resposta_automatica(self):
        with mock.patch.object(self.d.pedidos, "queued", return_value=[{"sessionId": "c1"}]):
            p = pending_item("c1", "Sigo com os testes locais?", "Sim")
            p["source"] = "texto"
            self.assertEqual(self.d.schedule(self.state(p), now=self.t0), [])
            self.assertNotIn("autoAt", p)
            self.assertIn("entra primeiro", p["autoHeld"])
            self.d.pedidos.queued.return_value = [{"sessionId": "c1", "espera": {"erro": "tem texto na caixa."}}]
            self.d.schedule(self.state(p), now=self.t0)
            self.assertEqual(p["autoHeld"], "tem texto na caixa")
            dialogo = {**pending_item("c1", "Sigo com os testes locais?", "Sim"), "source": "ask"}
            self.d.schedule(self.state(dialogo), now=self.t0)
            self.assertIn("autoAt", dialogo)  # o diálogo aberto seguraria a fila

    def test_cancelar_deixa_com_voce(self):
        p = pending_item("c1", "Sigo com os testes locais?", "Sim")
        self.d.schedule(self.state(p), now=self.t0)
        self.assertTrue(self.d.cancel("c1", "T1"))
        p2 = pending_item("c1", "Sigo com os testes locais?", "Sim")
        self.assertEqual(self.d.schedule(self.state(p2), now=self.later(120)), [])
        self.assertNotIn("autoAt", p2)
        self.assertIsNone(self.d.answer_auto(p2, list_fn=lambda: [], send_fn=lambda *a, **k: None))

    def test_digita_uma_vez_pelo_answer_send(self):
        p = pending_item("d1", "Sigo com os testes locais?", "Sim")
        self.d.schedule(self.state(p), now=self.t0)
        sent = []
        agent = {"sessionId": "d1", "status": "idle"}
        row = self.d.answer_auto(p, list_fn=lambda: [agent], send_fn=lambda item, ag, label=None, auto=False: sent.append((label, auto)))
        self.assertEqual((row["ok"], row["what"], sent), (True, "answer", [("Sim", True)]))
        self.assertIsNone(self.d.answer_auto(p, list_fn=lambda: [agent], send_fn=lambda *a, **k: sent.append(1)))
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.d._recent_retries("d1", self.t0), 0)  # resposta sozinho não gasta o teto de retomar

    def test_recusa_vira_linha_com_erro(self):
        from jarbasd import answer
        p = pending_item("e1", "Sigo com os testes locais?", "Sim")
        self.d.schedule(self.state(p), now=self.t0)

        def refuse(*a, **k):
            raise answer.Refused("Tem texto na caixa do terminal.")
        row = self.d.answer_auto(p, list_fn=lambda: [], send_fn=refuse)
        self.assertEqual((row["ok"], row["error"]), (False, "Tem texto na caixa do terminal."))


class GoalRouteTest(unittest.TestCase):
    setUp = ScopeRouteTest.setUp
    tearDown = ScopeRouteTest.tearDown

    def post(self, body, headers, path="/api/goal"):
        import http.client
        c = http.client.HTTPConnection(self.host)
        c.request("POST", path, json.dumps(body), headers)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_trava_igual_ao_responder(self):
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        self.assertEqual(self.post({"sessionId": "x", "text": "y"}, {**ok, "X-Jarbas": "0"})[0], 403)
        self.assertEqual(self.post({"sessionId": "x", "on": True}, {**ok, "Origin": "http://evil"}, "/api/auto")[0], 403)
        self.assertEqual(self.post({"sessionId": "x", "since": "T", "cancel": True}, ok, "/api/auto")[0], 409)

    def test_pedido_repetido_porque_a_conexao_caiu_roda_uma_vez_so(self):
        import http.client
        from concurrent.futures import ThreadPoolExecutor
        from jarbasd import server
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        agent = {"sessionId": "rep1", "pid": 9, "cwd": "/p", "name": "flow"}
        foi = []
        manda = lambda pid, desde="0": self.post({"sessionId": "rep1", "text": "rode"}, {**ok, **({"X-Pedido": pid, "X-Desde": desde} if pid else {})}, "/api/nudge")
        with mock.patch.object(server, "_agents", return_value=[agent]), mock.patch.object(server, "_deliver", side_effect=lambda a, t: (time.sleep(.4), foi.append(t))):
            c = http.client.HTTPConnection(self.host, timeout=.1)
            c.request("POST", "/api/nudge", json.dumps({"sessionId": "rep1", "text": "rode"}), {**ok, "X-Pedido": "p1"})
            self.assertRaises(TimeoutError, c.getresponse)
            c.close()
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(list(pool.map(manda, ["p1", "p1"])), [(200, {"ok": True})] * 2)
            self.assertEqual(foi, ["rode"])
            self.assertEqual((manda("p2")[0], manda(None)[0], len(foi)), (200, 200, 3))  # pedido novo, com o mesmo texto, vai
            with mock.patch.object(server, "_NO_AR", time.monotonic() - .6):  # voltou agora, e a primeira tentativa foi há 2 s
                self.assertEqual((manda("p5", "2000")[0], manda("p6", "0")[0], len(foi)), (409, 200, 4))
                foi.pop()
            self.assertEqual((manda("p3", "9999999999")[0], len(foi)), (409, 3))  # a primeira tentativa foi antes do reinício: pede para conferir
        with mock.patch.object(server, "_agents", side_effect=RuntimeError("x")):
            with self.assertRaises((http.client.HTTPException, OSError)):
                manda("p4")
            self.assertEqual(manda("p4")[0], 500)  # quebrou no meio: a repetição não fica esperando para sempre

    def test_dispensar_o_fechamento_vale_para_a_parada_e_o_de_perto_novo_solta(self):
        from jarbasd import deperto, goals, server
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        agent = {"sessionId": "hc1", "pid": 9, "cwd": "/p", "name": "flow"}
        before = server._snapshot
        server._snapshot = {**before, "pending": [{"sessionId": "hc1", "since": "T1", "source": "fechamento"}]}
        try:
            with mock.patch.object(server.sessions, "list_sessions", return_value=[agent]):
                self.assertEqual(self.post({"sessionId": "hc1", "hideClose": "Tela pronta"}, ok)[0], 200)
                self.assertEqual((goals.hidden_cards().get("hc1"), goals.get(agent)["closeHidden"]), ("T1", "Tela pronta"))
                self.assertEqual(self.post({"sessionId": "hc1", "minutos": 30, "fim": {"testes": True}}, ok, "/api/deperto")[0], 200)
                self.assertFalse(goals.get(agent)["closeHidden"])  # senão os pedidos do fim nunca sairiam
        finally:
            server._snapshot = before
            deperto.stop("hc1")

    def test_dispensar_tira_o_card_na_hora(self):
        from jarbasd import server
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        agent = {"sessionId": "dc1", "pid": 9, "cwd": "/p", "name": "flow"}
        before = server._snapshot
        server._snapshot = {**before, "pending": [{"sessionId": "dc1", "since": "T1"}, {"sessionId": "dc2", "since": "T2"}]}
        try:
            with mock.patch.object(server.sessions, "list_sessions", return_value=[agent]):
                self.assertEqual(self.post({"sessionId": "dc1", "hideCard": "T1"}, ok)[0], 200)
            self.assertEqual([p["sessionId"] for p in server._snapshot["pending"]], ["dc2"])
        finally:
            server._snapshot = before


class SessionViewTest(unittest.TestCase):
    def test_acoes_mais_nova_primeiro(self):
        from jarbasd import sessionview
        p = write_transcript("sv1", [
            user("arruma o login", "2026-12-06T10:00:00Z"),
            assistant(tool={"id": "a", "name": "Bash", "input": {"command": "npm test", "description": "Roda os testes"}}, ts="2026-12-06T10:01:00Z"),
            tool_result("a"),
            assistant(tool={"id": "b", "name": "Edit", "input": {"file_path": "/x/src/Login.vue"}}, ts="2026-12-06T10:02:00Z"),
            {**assistant(tool={"id": "c", "name": "Bash", "input": {"command": "ls"}}), "isSidechain": True},
            assistant(tool={"id": "d", "name": "mcp__claude-in-chrome__navigate", "input": {"url": "http://app.localhost"}}, ts="2026-12-06T10:03:00Z"),
        ])
        acts = sessionview.actions(p)
        self.assertEqual([a["kind"] for a in acts], ["navegador", "edição", "comando", "você"])
        self.assertEqual(acts[1]["text"], "Login.vue")
        self.assertEqual(acts[2]["text"], "Roda os testes")
        self.assertEqual(acts[0]["text"], "navigate http://app.localhost")
        self.assertEqual(sessionview.actions(None), [])

    def test_mensagem_de_agente_como_no_claude_code(self):
        from jarbasd import sessionview
        msg = ('Another Claude session sent a message:\n<teammate-message teammate_id="dev-senior" color="yellow" '
               'summary="L8-3 D: os 4 pontos são pré-existentes"><artifact-content-authored-by-others/> corpo longo'
               '</teammate-message>\n<teammate-message teammate_id="qa" color="green">{"type":"idle_notification",'
               '"from":"qa","idleReason":"available"}</teammate-message>')
        p = write_transcript("sv2", [user(msg, "2026-12-06T10:00:00Z")])
        acts = sessionview.actions(p)
        self.assertEqual([(a["kind"], a["from"], a["color"], a["text"], a["idle"]) for a in acts],
                         [("agente", "qa", "green", "ficou livre", True),
                          ("agente", "dev-senior", "yellow", "L8-3 D: os 4 pontos são pré-existentes", False)])

    def test_modo_teclado_manda_texto_e_teclas(self):
        from jarbasd import sessionview, terminal
        sent = []
        with mock.patch.object(terminal, "find", return_value=("tmux", "s:1")), \
             mock.patch.object(terminal, "foreground_pid", return_value=7), \
             mock.patch.object(terminal, "_run", side_effect=lambda args, timeout=10: sent.append(args)):
            sessionview._targets.clear()
            sessionview.keys({"sessionId": "k1", "pid": 7}, text="oi")
            sessionview.keys({"sessionId": "k1", "pid": 7}, key="btab")
            with self.assertRaises(ValueError):
                sessionview.keys({"sessionId": "k1", "pid": 7}, key="rm")
            with self.assertRaises(ValueError):
                sessionview.keys({"sessionId": "k1", "pid": 7}, text="x" * 501)
        self.assertEqual(sent, [["tmux", "send-keys", "-t", "s:1", "-l", "--", "oi"], ["tmux", "send-keys", "-t", "s:1", "BTab"]])
        self.assertTrue(sessionview.typing("k1"))
        self.assertFalse(sessionview.typing("k1", now=sessionview._typing["k1"] + ajustes.get("esperaTecla") + 1))
        sessionview._typing.clear()

    def test_tela_sem_cores_e_cinza_marcado(self):
        from jarbasd import sessionview, terminal
        with mock.patch.object(terminal, "find", return_value=("rex", "B")), \
             mock.patch.object(terminal, "foreground_pid", return_value=7), \
             mock.patch.object(terminal, "screen", return_value="\x1b[1mOlá\x1b[0m\n\x1b[2mrodapé\x1b[0m\n\n"):
            sessionview._targets.clear()
            lines = sessionview.screen(7)
        self.assertEqual(lines, [{"t": "Olá", "dim": False}, {"t": "rodapé", "dim": True}])
        with mock.patch.object(terminal, "find", return_value=None):
            sessionview._targets.clear()
            self.assertIsNone(sessionview.screen(8))


class SessionRouteTest(unittest.TestCase):
    setUp = ScopeRouteTest.setUp
    tearDown = ScopeRouteTest.tearDown
    post = GoalRouteTest.post

    def test_trava_e_sessao_fechada(self):
        from jarbasd import sessions
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        for path in ("/api/session", "/api/session/focus", "/api/nudge"):
            self.assertEqual(self.post({"sessionId": "x"}, {**ok, "X-Jarbas": "0"}, path)[0], 403)
            self.assertEqual(self.post({"sessionId": "x"}, {**ok, "Origin": "http://evil"}, path)[0], 403)
        with mock.patch.object(sessions, "list_sessions", return_value=[]):
            self.assertEqual(self.post({"sessionId": "x"}, ok, "/api/session")[0], 409)

    def test_nudge_nao_passa_por_cima_de_dialogo(self):
        from jarbasd import answer, server, sessions
        agent = {"sessionId": "s1", "pid": 1, "cwd": "/p", "status": "idle"}
        ok = {"Host": self.host, "Origin": f"http://{self.host}", "X-Jarbas": "1", "Content-Type": "application/json"}
        snap = {"sessions": [{"sessionId": "s1", "name": "n", "since": "T"}], "pending": [{"sessionId": "s1", "source": "ask"}]}
        with mock.patch.object(sessions, "list_sessions", return_value=[agent]), mock.patch.object(server, "_snapshot", snap), \
             mock.patch.object(answer, "send") as send:
            st, body = self.post({"sessionId": "s1", "text": "segue"}, ok, "/api/nudge")
            self.assertEqual(st, 409)
            send.assert_not_called()
            snap["pending"] = []
            st, _ = self.post({"sessionId": "s1", "text": "segue"}, ok, "/api/nudge")
            self.assertEqual(st, 200)
            item = send.call_args[0][0]
            self.assertEqual((item["since"], item["source"], send.call_args.kwargs["text"]), ("T", "texto", "segue"))
            send.reset_mock()
            self.assertEqual(self.post({"sessionId": "s1", "text": "  "}, ok, "/api/nudge")[0], 400)
            self.assertEqual(self.post({"sessionId": "s1", "text": "x" * 2001}, ok, "/api/nudge")[0], 400)
            snap["pending"] = [{"sessionId": "s1", "source": "permissao", "answerable": False}]
            self.assertEqual(self.post({"sessionId": "s1", "text": "segue"}, ok, "/api/nudge")[0], 409)
            send.assert_not_called()


class RedoTest(unittest.TestCase):
    """Resposta que não pegou por motivo passageiro: tenta de novo a cada 2 min, até 3 vezes; esgotou, fica com você."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import answer, decide
        self.d, self.a = decide, answer
        decide._logged = decide._auto = None
        decide._scheduled.clear()
        decide._redo_tried.clear()
        if decide.LOG.exists():
            decide.LOG.unlink()
        set_scope(TODAS())
        self.t0 = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
        self.p = {"sessionId": "r1", "name": "flow", "since": "T1", "source": "texto", "answerable": True, "options": [],
                  "question": "Sigo?", "proposal": "Roda os testes."}
        self.agent = {"sessionId": "r1", "pid": 1, "cwd": "/p", "status": "idle"}

    def st(self, p, auto=True):
        return {"pending": [p], "sessions": [{"sessionId": "r1", "auto": auto}]}

    def later(self, s):
        from datetime import timedelta
        return self.t0 + timedelta(seconds=s)

    def first(self, code):
        self.d._scheduled[("r1", "T1")] = {"due": self.t0, "answer": "Roda os testes.", "cancelled": False, "close": None}
        fail = mock.Mock(side_effect=self.a.Refused("x", code))
        return self.d.answer_auto({**self.p, "rule": None}, list_fn=lambda: [self.agent], send_fn=fail, now=self.t0)

    def test_mudou_antes_de_digitar_nao_vira_falha_e_ganha_minuto_novo(self):
        self.assertIsNone(self.first("mudou"))
        self.assertFalse(self.d.LOG.exists())  # nada de "Não consegui responder"
        job = self.d._marca(("r1", "T1"), {"due": self.later(60), "answer": "Roda os testes.", "cancelled": False, "close": None})
        self.assertEqual((job["due"], job["trocou"]), (self.later(60), True))

    def test_na_hora_de_digitar_vale_o_que_esta_ligado_agora(self):
        from jarbasd import ajustes, goals, scope
        ag = {**self.agent, "name": "flow"}
        p = {**self.p, "metaSua": ""}
        with mock.patch.object(scope, "auto_on", return_value=True):
            self.assertTrue(self.d._vale(p, ag, nudge=True))
            with mock.patch.object(goals, "get", return_value={"edited": {"text": "Outro"}}):
                self.assertFalse(self.d._vale(p, ag, nudge=True))
            with mock.patch.object(ajustes, "get", return_value=False):
                self.assertFalse(self.d._vale(p, ag, nudge=True))
            perto = {"instrucao": "Só a API", "fim": {"testes": True}}
            with mock.patch.object(self.d.deperto, "get", return_value=perto):  # De perto: vale a instrução e os pedidos do fim de agora
                self.assertTrue(self.d._vale({**p, "deperto": dict(perto)}, ag))
                self.assertFalse(self.d._vale({**p, "deperto": {**perto, "instrucao": "Só o CSS"}}, ag))
                self.assertFalse(self.d._vale({**p, "deperto": {**perto, "fim": {}}}, ag))
            with mock.patch("jarbasd.missao.sessoes", return_value={"r1"}):
                self.assertFalse(self.d._vale(p, ag))
            with mock.patch.object(goals, "hidden_cards", return_value={"r1": "T1"}):
                self.assertFalse(self.d._vale(p, ag))
            with mock.patch.object(self.d.regras, "get", return_value={"ligada": False}):
                self.assertFalse(self.d._vale(p, ag, rule_id="x"))
        with mock.patch.object(scope, "auto_on", return_value=False):
            self.assertFalse(self.d._vale(p, ag))

    def test_passageiro_tenta_de_novo_e_esgota(self):
        row = self.first("caixa")
        self.assertEqual((row["ok"], row["again"]), (False, {"label": "Roda os testes."}))
        st = self.st(dict(self.p))
        self.assertEqual(self.d.redo_due(st, now=self.later(60)), ([], []))  # espera 2 min
        self.assertEqual(st["pending"][0]["redoN"], 1)
        for n in (1, 2):
            redo, give = self.d.redo_due(self.st(dict(self.p)), now=self.later(150 * n))
            self.assertEqual((len(redo), give), (1, []), n)
            fail = mock.Mock(side_effect=self.a.Refused("x", "digitando"))
            got = self.d.redo(redo[0], list_fn=lambda: [self.agent], send_fn=fail, now=self.later(150 * n))
            self.assertEqual(fail.call_args.kwargs["label"], "Roda os testes.")
            self.assertEqual((got["ok"], got["tentativa"]), (False, n + 1))
        redo, give = self.d.redo_due(self.st(dict(self.p)), now=self.later(600))
        self.assertEqual((redo, len(give)), ([], 1))
        out = self.d.redo_give_up(give[0], now=self.later(600))
        self.assertTrue(out["gaveUp"])
        self.assertIn("3 vezes", out["error"])
        self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(3600)), ([], []))  # avisou e parou

    def test_pegou_na_segunda(self):
        self.first("terminal")
        redo, _ = self.d.redo_due(self.st(dict(self.p)), now=self.later(130))
        ok = self.d.redo(redo[0], list_fn=lambda: [self.agent], send_fn=mock.Mock(), now=self.later(130))
        self.assertTrue(ok["ok"])
        self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(900)), ([], []))

    def test_reavaliar_disse_que_e_sua_a_resposta_velha_nao_vai(self):
        self.first("caixa")
        redo, _ = self.d.redo_due(self.st({**self.p, "jarbas": {"safe": False}}), now=self.later(130))
        manda = mock.Mock()
        got = self.d.redo(redo[0], list_fn=lambda: [self.agent], send_fn=manda, now=self.later(130))
        manda.assert_not_called()
        self.assertTrue(got["largou"])
        self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(900)), ([], []))  # fechou

    def test_segunda_tentativa_vale_a_leitura_de_agora(self):
        ops = [{"label": "Roda os testes.", "recommended": True}, {"label": "Espera"}]
        le = lambda escolha, **k: {**self.p, "options": [{**o, "recommended": o["label"] == escolha} for o in ops], "jarbas": {"safe": True, "choice": escolha}, **k}
        for p, esperado, fechou in ((le("Roda os testes."), "Roda os testes.", False), (le("Espera"), "Espera", False),
                                    (le("Espera", read=False), None, False), (le("Espera", jarbas={"safe": False}), None, True)):
            self.setUp()
            self.first("caixa")
            redo, _ = self.d.redo_due(self.st(p), now=self.later(130))
            manda = mock.Mock()
            got = self.d.redo(redo[0], list_fn=lambda: [self.agent], send_fn=manda, now=self.later(130))
            self.assertEqual(manda.call_args and manda.call_args.kwargs["label"], esperado)
            self.assertEqual(bool(got and got.get("largou")), fechou)

    def test_cancelar_no_meio_do_envio_diz_que_e_tarde(self):
        self.d._scheduled[("r1", "T1")] = {"due": self.t0, "answer": "Roda os testes.", "cancelled": False, "close": None}
        viu = []
        with mock.patch.object(self.d.scope, "auto_on", return_value=True):
            self.d.answer_auto({**self.p, "rule": None}, list_fn=lambda: [self.agent], now=self.t0,
                               send_fn=lambda item, *a, **k: viu.extend([item["vale"](), self.d.cancel("r1", "T1")]))  # como o answer.send: confere e digita
        self.assertEqual(viu, [True, None])

    def test_cancelou_tarde_mas_nao_entrou_nao_tenta_de_novo(self):
        self.d._cancelou.clear()
        self.addCleanup(self.d._cancelou.clear)
        self.d._scheduled[("r1", "T1")] = {"due": self.t0, "answer": "Roda os testes.", "cancelled": False, "close": None}

        def send(item, *a, **k):
            item["vale"]()
            self.assertIsNone(self.d.cancel("r1", "T1"))
            raise self.a.Refused("caixa cheia", "caixa")
        with mock.patch.object(self.d.scope, "auto_on", return_value=True):
            row = self.d.answer_auto({**self.p, "rule": None}, list_fn=lambda: [self.agent], send_fn=send, now=self.t0)
        self.assertEqual((row["ok"], "again" in row), (False, False))
        self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(200)), ([], []))

    def test_cancelou_depois_da_falha_avisa_em_vez_de_calar(self):
        self.d._cancelou.clear()
        self.addCleanup(self.d._cancelou.clear)
        self.d._scheduled[("r1", "T1")] = {"due": self.t0, "answer": "Roda os testes.", "cancelled": False, "close": None}

        def send(item, *a, **k):
            item["vale"]()
            raise self.a.Refused("caixa cheia", "caixa")
        with mock.patch.object(self.d.scope, "auto_on", return_value=True):
            self.d.answer_auto({**self.p, "rule": None}, list_fn=lambda: [self.agent], send_fn=send, now=self.t0)
        self.assertIsNone(self.d.cancel("r1", "T1"))
        redo, give = self.d.redo_due(self.st(dict(self.p)), now=self.later(1))
        self.assertEqual((redo, len(give)), ([], 1))
        self.assertIn("caixa cheia", self.d.redo_give_up(give[0], now=self.later(1))["error"])
        self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(300)), ([], []))

    def test_cancelar_ou_reavaliar_enquanto_espera_a_vez_segura_o_envio(self):
        for antes in (lambda: None, lambda: self.d.forget_scheduled("r1")):
            self.setUp()
            self.d._scheduled[("r1", "T1")] = {"due": self.t0, "answer": "Roda os testes.", "cancelled": False, "close": None}
            viu = []

            def send(item, *a, **k):
                antes()
                self.d._marca(("r1", "T1"), {"due": self.later(60), "answer": "Roda os testes.", "cancelled": False, "close": None})
                viu.extend([self.d.cancel("r1", "T1"), item["vale"]()])
                raise self.a.Refused("x", "mudou")
            with mock.patch.object(self.d.scope, "auto_on", return_value=True):
                self.assertIsNone(self.d.answer_auto({**self.p, "rule": None}, list_fn=lambda: [self.agent], send_fn=send, now=self.t0))
            self.assertEqual((viu, self.d._scheduled[("r1", "T1")]["cancelled"]), ([True, False], True))

    def test_leitura_que_muda_no_minuto_do_aviso_troca_o_agendamento(self):
        novo = lambda t: {"due": self.t0, "answer": t, "cancelled": False, "close": None}
        k = ("r1", "T1")
        self.d._scheduled.pop(k, None)
        self.assertEqual(self.d._marca(k, novo("A"))["answer"], "A")
        self.assertNotIn("trocou", self.d._marca(k, novo("A")))
        self.assertEqual((self.d._marca(k, novo("B"))["answer"], self.d._scheduled[k]["trocou"]), ("B", True))
        st = self.st({**self.p, "autoAt": "x"})
        self.assertEqual((len(self.d.trocadas(st)), len(self.d.trocadas(st))), (1, 0))
        self.d._scheduled[k]["cancelled"] = True
        self.assertEqual(self.d._marca(k, novo("C"))["answer"], "B")  # cancelada continua cancelada

    def test_passo_que_virou_commit_ou_pergunta_nao_vai_na_segunda_tentativa(self):
        base = {**self.p, "redoN": 1, "source": "proximo", "proposal": "Rode os testes.", "question": "Sigo com os testes?",
                "redoLast": {"sessionId": "r1", "since": "T1", "what": "nudge", "answer": "Rode os testes.", "ok": False, "again": {"text": "Rode os testes."}}}
        for muda, vai in (({}, True), ({"proposal": "Faça o commit e o push da tela."}, False), ({"source": "texto", "question": "Posso apagar a tabela?"}, False), ({"read": False}, False)):
            self.setUp()
            manda = mock.Mock()
            got = self.d.redo({**base, **muda}, list_fn=lambda: [self.agent], send_fn=manda)
            self.assertEqual(manda.called, vai, muda)
            self.assertEqual(bool(got and got.get("avisa")), not vai and "read" not in muda, muda)

    def test_aviso_do_login_repete_tambem_no_nivel_avisa(self):
        p = {**self.p, "login": {"host": "localhost:7703", "url": "http://localhost:7703", "ready": True}, "source": "login"}
        self.d.login_now(p, list_fn=lambda: [self.agent], sign_fn=lambda t: "logou", send_fn=mock.Mock(side_effect=self.a.Refused("x", "caixa")), now=self.t0)
        self.assertEqual(len(self.d.redo_due(self.st(dict(p), auto=False), now=self.later(130))[0]), 1)
        self.setUp()
        self.first("caixa")
        self.assertEqual(self.d.redo_due(self.st(dict(self.p), auto=False), now=self.later(130)), ([], []))

    def test_entrou_no_login_e_o_aviso_falhou_manda_so_o_aviso(self):
        p = {**self.p, "login": {"host": "localhost:7703", "url": "http://localhost:7703", "ready": True}, "source": "login", "deperto": {"x": 1}}
        for erro, repete in ((self.a.Refused("caixa cheia", "caixa"), 1), (TimeoutError("tmux"), 0)):
            self.setUp()
            decide = self.d
            row = decide.login_now(p, list_fn=lambda: [self.agent], sign_fn=lambda t: "logou", send_fn=mock.Mock(side_effect=erro), now=self.t0)
            self.assertEqual((row["ok"], row["entrou"], "again" in row), (False, True, bool(repete)))
            self.assertEqual(decide.login_failures(("r1", "T1")), [])  # não é defeito do login
            redo, _ = decide.redo_due(self.st(dict(p)), now=self.later(130))
            self.assertEqual(len(redo), repete)
        self.setUp()
        decide = self.d
        decide.login_now(p, list_fn=lambda: [self.agent], sign_fn=lambda t: "logou", send_fn=mock.Mock(side_effect=self.a.Refused("x", "caixa")), now=self.t0)
        manda = mock.Mock()
        redo, _ = decide.redo_due(self.st(dict(p)), now=self.later(130))
        self.assertTrue(decide.redo(redo[0], list_fn=lambda: [self.agent], send_fn=manda, now=self.later(130))["ok"])
        self.assertTrue(manda.call_args.kwargs["text"].startswith("Loguei em"))
        self.assertTrue(manda.call_args.args[0]["answerable"])

    def test_pedidos_do_fim_mudados_antes_da_segunda_tentativa(self):
        from jarbasd import deperto
        velho, novo = deperto._fim({"testes": True, "loop": {"limpos": 2, "max": 5}}), {"testes": True}
        p = {**self.p, "source": "proximo", "yours": True, "redoN": 1, "redoLast": {"sessionId": "r1", "since": "T1", "what": "deperto-fim", "fim": velho, "answer": "velho", "ok": False, "again": {"text": "velho"}}}
        for liga, esperado in ((lambda: deperto.start(self.agent, 60, fim=novo, now=None), deperto.final_message(deperto._fim(novo))),
                               (lambda: deperto.start(self.agent, 60, fim={}, now=None), None), (lambda: deperto.stop("r1"), None)):
            liga()
            manda = mock.Mock()
            self.d.redo(p, list_fn=lambda: [self.agent], send_fn=manda)
            self.assertEqual(manda.called, bool(esperado))
            if esperado:
                self.assertTrue(manda.call_args.kwargs["text"].startswith(esperado))
        deperto.stop("r1")

    def test_digitou_pela_metade_ou_motivo_fixo_nunca_repete(self):
        for code in ("", "digitou"):
            self.setUp()
            row = self.first(code)
            self.assertNotIn("again", row)
            self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(900)), ([], []), code)

    def test_saiu_da_parada_conta_como_feito(self):
        self.first("caixa")
        self.assertEqual(self.d.redo_due(self.st({**self.p, "since": "T2"}), now=self.later(900)), ([], []))

    def test_sem_age_ou_com_cota_alta_nao_tenta(self):
        self.first("caixa")
        self.assertEqual(self.d.redo_due(self.st(dict(self.p), auto=False), now=self.later(130)), ([], []))
        with mock.patch.object(self.d.quota, "held", return_value="cota alta"):
            self.assertEqual(self.d.redo_due(self.st(dict(self.p)), now=self.later(130)), ([], []))

    def test_pausado_nao_tenta_nem_grava(self):
        self.first("caixa")
        redo, _ = self.d.redo_due(self.st(dict(self.p)), now=self.later(130))
        size = self.d.LOG.stat().st_size
        with mock.patch.object(self.d.scope, "load", return_value={"paused": True}):
            self.assertIsNone(self.d.redo(redo[0], list_fn=lambda: [self.agent], send_fn=mock.Mock(), now=self.later(130)))
        self.assertEqual(self.d.LOG.stat().st_size, size)


class LoginTest(unittest.TestCase):
    """Fase 10: login de teste só em host local, pela extensão, com o login do ~/.jarbas/.env; nunca no log."""

    def setUp(self):
        from jarbasd import decide, login
        self.d, self.l = decide, login
        decide._logged = decide._auto = None
        decide._login_tried.clear()
        login.ENV.unlink(missing_ok=True)
        if decide.LOG.exists():
            decide.LOG.unlink()
        set_scope(TODAS())

    def test_so_host_local(self):
        t = self.l.target
        self.assertEqual(t("http://localhost:7703")["host"], "localhost:7703")
        self.assertEqual(t("https://feat-x.nectar-reloaded.localhost/login")["origin"], "https://feat-x.nectar-reloaded.localhost")
        self.assertEqual(t("http://127.0.0.1/")["host"], "127.0.0.1")
        for bad in ("https://app.nectarcrm.com.br/login", "http://localhost.evil.com", "file:///etc/passwd", "", None, "javascript:alert(1)"):
            self.assertIsNone(t(bad), bad)

    def test_le_o_login_do_env(self):
        env = self.l.ENV
        env.parent.mkdir(parents=True, exist_ok=True)
        self.assertIsNone(self.l.credentials())  # sem arquivo
        env.write_text("# login de teste\nexport JARBAS_LOGIN_EMAIL=qa@teste.local\nJARBAS_LOGIN_SENHA='s3n=h\"a'\n")
        self.assertEqual(self.l.credentials(), ("qa@teste.local", 's3n=h"a'))
        env.write_text("JARBAS_LOGIN_EMAIL=qa@teste.local\n")
        self.assertIsNone(self.l.credentials())  # falta a senha

    def test_projeto_com_conta_propria(self):
        env = self.l.ENV
        env.parent.mkdir(parents=True, exist_ok=True)
        geral, bsoft = ("geral@teste.local", "g"), ("dona@teste.local", "b")
        env.write_text("JARBAS_LOGIN_EMAIL=geral@teste.local\nJARBAS_LOGIN_SENHA=g\n"
                       "JARBAS_LOGIN_EMAIL_BSOFT=dona@teste.local\nJARBAS_LOGIN_SENHA_BSOFT=b\n"
                       "JARBAS_LOGIN_EMAIL_NECTAR_FEED=so-o-email@teste.local\n")
        for host, want in (("bsoft.localhost", bsoft), ("feat-x.bsoft.localhost", bsoft), ("bsoft.localhost:8080", bsoft),
                           ("nectar-reloaded.localhost", geral), ("bsoft.outro.localhost", geral), ("localhost:7703", geral),
                           ("127.0.0.1", geral), ("nectar-feed.localhost", geral)):
            self.assertEqual(self.l.credentials_for(host), want, host)
        from jarbasd import browser
        with mock.patch.object(browser, "call", return_value={"result": "logou", "error": "", "detail": ""}) as call:
            self.assertEqual(self.l.sign_in(self.l.target("http://bsoft.localhost/login")), "logou")
        self.assertEqual((call.call_args[0][1]["email"], call.call_args[0][1]["senha"]), bsoft)

    def test_card_de_login_na_sessao_parada(self):
        agents = [{"sessionId": "L1", "name": "automation-flow", "status": "idle"}]
        turns = {"L1": {"text": "Preciso que você faça login em http://localhost:7703", "at": "t1", "ask": None}}
        r = {**fake_result("parada"), "login": "http://localhost:7703"}
        from jarbasd import browser
        with mock.patch.object(browser, "connected", return_value=False):
            state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
        self.assertEqual(self.d.logins(state), [])  # sem a extensão ligada não tenta
        with mock.patch.object(browser, "connected", return_value=True):
            state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
            p = state["pending"][0]
            self.assertEqual((p["source"], p["login"]["host"], p["login"]["via"], p["answerable"]), ("login", "localhost:7703", "chrome", False))
            self.l.ENV.parent.mkdir(parents=True, exist_ok=True)
            self.l.ENV.write_text("JARBAS_LOGIN_EMAIL=qa@teste.local\nJARBAS_LOGIN_SENHA=x\n")
            via = build_state(list_fn=lambda: agents, read_fn=lambda sid: {**turns[sid], "at": "t0"}, classify_fn=lambda *a: r, scope=TODAS())["pending"][0]["login"]
            self.assertEqual(via["via"], "env")
            self.assertNotIn("x", {k: v for k, v in via.items() if k != "url" and k != "origin" and k != "host"}.values())
        self.assertEqual(len(self.d.logins(state)), 1)  # sem .env: tenta pela senha salva no Chrome
        self.assertEqual(self.d.logins(state), [])  # uma vez por turno
        r["login"] = "https://app.nectarcrm.com.br/login"
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
        self.assertEqual(state["pending"], [])  # host de fora: nada de login

    def test_acha_o_rex_fora_do_path(self):
        from jarbasd import terminal
        d = Path(tempfile.mkdtemp())
        (d / "rex").write_text("#!/bin/sh\n")
        (d / "rex").chmod(0o755)
        with mock.patch.object(terminal, "REX_DIR", d), mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            terminal.rex_on_path()
            self.assertEqual(shutil.which("rex"), str(d / "rex"))

    def test_turno_acabou_com_comando_de_fundo_rodando(self):
        """O `claude agents` diz "busy", mas o arquivo da sessão diz "shell": quem pede algo a você vira card."""
        import subprocess
        out = [{"sessionId": "L1", "name": "nchat", "pid": 71, "status": "busy"}, {"sessionId": "L2", "name": "outra", "pid": 72, "status": "busy"}]
        d = Path(tempfile.mkdtemp())
        (d / "71.json").write_text(json.dumps({"sessionId": "L1", "status": "shell"}))
        (d / "72.json").write_text(json.dumps({"sessionId": "L2", "status": "busy"}))
        with mock.patch.object(sessions, "STATUS_DIR", d), \
             mock.patch.object(sessions.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(out), "")):
            agents = sessions.list_sessions()
        self.assertEqual([(a["status"], a.get("shells")) for a in agents], [("idle", True), ("busy", None)])

        def run(r):
            turn = {"text": "Entre de novo no CRM local. Nenhum novo.", "at": "t1", "ask": None}
            st = build_state(list_fn=lambda: agents[:1], read_fn=lambda sid: turn, classify_fn=lambda *a: r, scope=TODAS())
            return [p["source"] for p in st["pending"]], st["sessions"][0]["state"]
        self.assertEqual(run({**fake_result("parada"), "login": "http://localhost:7703"}), (["login"], "espera"))
        self.assertEqual(run(fake_result("pergunta")), (["texto"], "espera"))
        self.assertEqual(run(fake_result("parada")), ([], "trabalhando"))  # só esperando os testes: segue sozinha

    def test_backend_caido_sobe_antes_do_login(self):
        from jarbasd import servers
        ls = [{"name": "feat-x.nectarcrm", "url": "http://feat-x.nectarcrm.localhost", "state": "caiu", "session_id": "S9"},
              {"name": "feat-x.nectar-reloaded", "url": "http://feat-x.nectar-reloaded.localhost", "state": "no ar", "session_id": "S9"},
              {"name": "feat-y.nectarcrm", "url": "http://feat-y.nectarcrm.localhost", "state": "caiu", "session_id": "S9"}]
        p = {"sessionId": "S9", "name": "nchat", "since": "T1", "question": "Entra?",
             "source": "texto", "login": {**self.l.target("http://feat-x.nectar-reloaded.localhost"), "ready": True}}
        agent = {"sessionId": "S9", "pid": 1, "cwd": "/p", "status": "idle"}
        servers._raised.clear()
        self.addCleanup(servers._raised.clear)
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(servers, "MODE", "srv"), mock.patch.object(servers, "srv_list", lambda fresh=False: ls), \
             mock.patch.object(servers, "_fetch"), mock.patch.object(servers.subprocess, "run", return_value=done) as run:
            # o login já tinha falhado e o erro já foi contado à sessão: o servidor caído reabre a tentativa
            self.d._claim(p, {"mode": "auto", "what": "login-aviso", "sessionId": "S9", "since": "T1", "ok": True})
            got = self.d.logins({"pending": [p]})
            self.assertEqual(got[0]["loginRaise"], ["feat-x.nectarcrm"])  # nem o que está no ar, nem o de outra branch
            order = mock.Mock(side_effect=lambda t: self.assertTrue(run.called) or "logou")
            send = mock.Mock()
            row = self.d.login_now(got[0], list_fn=lambda: [agent], sign_fn=order, send_fn=send)
            self.assertEqual((row["ok"], run.call_args[0][0][1:]), (True, ["restart", "feat-x.nectarcrm"]))
            self.assertEqual(run.call_args.kwargs["env"]["CLAUDE_CODE_SESSION_ID"], "S9")
            self.assertTrue(send.call_args.kwargs["text"].startswith("feat-x.nectarcrm tinha caído; subi de novo. Loguei em"))
            self.assertIn("não responde a sua outra pergunta", send.call_args.kwargs["text"])  # "pode seguir" não vira ok do commit
            self.assertEqual(self.d._login_doing, {})
            run.return_value = mock.Mock(returncode=1, stdout="", stderr="srv: caiu durante a subida")
            sign = mock.Mock()
            row = self.d.login_now(self.d.logins({"pending": [p]})[0], list_fn=lambda: [agent], sign_fn=sign, send_fn=send)
            self.assertIn("não subiu de novo", row["error"])
            sign.assert_not_called()
            self.assertEqual(servers.fallen(p["login"]["url"], "S9"), [])  # duas subidas na hora: para de insistir

    def test_loga_avisa_a_sessao_e_nao_grava_senha(self):
        p = {"sessionId": "L2", "name": "flow", "since": "T9", "question": "Parou esperando você entrar em localhost:7703.",
             "login": {**self.l.target("http://localhost:7703"), "ready": True}}
        state = {"pending": [p], "sessions": []}
        self.assertEqual(self.d.logins(state), [p])
        self.assertEqual(self.d.logins(state), [])  # uma tentativa por turno
        agent = {"sessionId": "L2", "pid": 1, "cwd": "/p", "status": "idle"}
        send = mock.Mock()
        row = self.d.login_now(p, list_fn=lambda: [agent], sign_fn=lambda t: "logou", send_fn=send)
        self.assertTrue(row["ok"])
        self.assertEqual(send.call_args.kwargs["text"], "Loguei em localhost:7703 no Chrome. Se a sua aba ainda mostra o login, recarregue a página e pode seguir.")
        self.assertEqual(send.call_args[0][0]["source"], "texto")
        self.assertIsNone(self.d.login_now(p, list_fn=lambda: [agent], sign_fn=lambda t: "logou", send_fn=send))  # já gravado

        p2 = {**p, "sessionId": "L3"}
        agent2 = {**agent, "sessionId": "L3"}
        send2 = mock.Mock()
        row = self.d.login_now(p2, list_fn=lambda: [agent2], sign_fn=mock.Mock(side_effect=self.l.Failed("A extensão não conseguiu entrar.")), send_fn=send2)
        self.assertFalse(row["ok"])
        send2.assert_not_called()
        self.assertNotIn("s3n", self.d.LOG.read_text())

    def test_login_que_falhou_tenta_de_novo_ate_3_vezes(self):
        from datetime import datetime, timedelta, timezone
        t0 = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)
        p = {"sessionId": "L5", "name": "flow", "since": "T5", "question": "Parou esperando você entrar em localhost:7703.",
             "login": {**self.l.target("http://localhost:7703"), "ready": True}}
        agent = {"sessionId": "L5", "pid": 1, "cwd": "/p", "status": "idle"}
        fail = mock.Mock(side_effect=self.l.Failed("a tela de login continua"))
        state = {"pending": [p], "sessions": []}
        for n in range(3):
            got = self.d.logins(state, now=t0 + timedelta(minutes=10 * n))
            self.assertEqual(len(got), 1, n)
            self.assertEqual(bool(got[0].get("loginRetry")), n > 0)
            self.assertFalse(self.d.login_now(got[0], list_fn=lambda: [agent], sign_fn=fail, send_fn=mock.Mock(),
                                              now=t0 + timedelta(minutes=10 * n))["ok"])
            if n < 2:
                self.assertEqual(self.d.logins(state, now=t0 + timedelta(minutes=10 * n + 5)), [])  # espera 10 min
        tell = self.d.logins(state, now=t0 + timedelta(minutes=25))  # 3 falhas: pode ser o backend, conta para a sessão
        self.assertEqual(tell[0]["loginTell"], "a tela de login continua")
        sent = mock.Mock()
        with mock.patch.object(self.d.scope, "acts", return_value=True):
            self.assertEqual(self.d.login_now(tell[0], list_fn=lambda: [agent], send_fn=sent, now=t0 + timedelta(minutes=25))["what"], "login-aviso")
        self.assertIn("srv logs", sent.call_args.kwargs["text"])
        self.assertEqual(self.d.logins(state, now=t0 + timedelta(hours=2)), [])  # avisou uma vez e para
        self.d._logged = self.d._auto = None
        self.d._login_tried.clear()  # o Jarbas reiniciou: o log ainda segura
        self.assertEqual(self.d.logins(state, now=t0 + timedelta(hours=2)), [])

        q = {**p, "sessionId": "L6"}  # falhou, mas outra resposta automática já tratou a parada: não tenta
        self.d._claim({"sessionId": "L6", "since": "T5"}, {"mode": "auto", "sessionId": "L6", "since": "T5", "what": "login", "ok": False, "at": t0.isoformat()})
        self.d._claim({"sessionId": "L6", "since": "T5"}, {"mode": "auto", "sessionId": "L6", "since": "T5", "answer": "continua", "ok": True}, again=True)
        self.assertEqual(self.d.logins({"pending": [q]}, now=t0 + timedelta(hours=1)), [])

    def test_responder_sozinho_nao_pega_card_de_login(self):
        p = {**pending_item("L4", "Já loguei?", "Sim"), "login": {"host": "localhost", "ready": True}}
        st = {"pending": [p], "sessions": [{"sessionId": "L4", "name": p["name"], "auto": True}]}
        self.d._scheduled.clear()
        self.d.schedule(st)
        self.assertNotIn("autoAt", p)


class NudgeTest(unittest.TestCase):
    """Fase 13: sessão parada antes do objetivo recebe o próximo passo, com travas, limite por hora e parada sem progresso."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import decide
        self.d = decide
        decide._logged = decide._auto = None
        decide._scheduled.clear()
        if decide.LOG.exists():
            decide.LOG.unlink()
        self.t0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)

    def item(self, sid="n1", since="T1", proposal="Roda os testes do módulo de agenda e corrige o que falhar.", done=1, left=3):
        return {"sessionId": sid, "name": "flow", "since": since, "source": "proximo", "answerable": True, "options": [],
                "question": "Sigo com o próximo passo?", "proposal": proposal,
                "goal": {"done": ["a"] * done, "left": [{"item": "x", "who": "sessao"}] * left}}

    def st(self, *items, auto=True):
        return {"pending": list(items), "sessions": [{"sessionId": p["sessionId"], "name": "flow", "auto": auto} for p in items]}

    def later(self, s):
        from datetime import timedelta
        return self.t0 + timedelta(seconds=s)

    def test_card_so_antes_do_objetivo(self):
        agents = [{"sessionId": "g1", "name": "flow", "status": "idle"}]
        turns = {"g1": {"text": "Pronto, a tela está feita.", "at": "t1", "ask": None}}
        r = {**fake_result("parada"), "proposta": "Agora roda os testes da tela.", "proximo": "rodar os testes", "atingido": False,
             "objetivo": "Tela de agenda entregue", "progresso": ["tela"], "falta": [{"item": "testes", "de_quem": "sessao"}]}
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
        p = state["pending"][0]
        self.assertEqual((p["source"], p["proposal"], p["question"]), ("proximo", "Agora roda os testes da tela.", "Sigo com o próximo passo: rodar os testes?"))
        r["falta"] = [{"item": "me passar o período", "de_quem": "voce"}]
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
        p = state["pending"][0]
        self.assertEqual((p["question"], p["yours"]), ("Espera você: me passar o período", True))
        self.d.schedule({"pending": [p], "sessions": [{"sessionId": "g1", "auto": True}]}, now=self.t0)
        self.assertNotIn("autoAt", p)
        r["atingido"] = True
        state = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS())
        self.assertEqual([p["source"] for p in state["pending"]], ["fechamento"])  # atingido: propõe fechar, não empurra

    def test_espera_um_minuto_e_manda_com_a_trava(self):
        p = self.item()
        self.assertEqual(self.d.schedule(self.st(p), now=self.t0), [])
        self.assertEqual(p["autoAnswer"], p["proposal"])
        due = self.d.schedule(self.st(dict(p)), now=self.later(61))
        self.assertEqual([x["sessionId"] for x in due], ["n1"])
        send = mock.Mock()
        row = self.d.answer_auto(due[0], list_fn=lambda: [{"sessionId": "n1"}], send_fn=send, now=self.later(61))
        self.assertEqual((row["what"], row["ok"], row["progress"]), ("nudge", True, "1/3"))
        self.assertTrue(send.call_args.kwargs["text"].endswith(self.d.NUDGE_GUARD))

    def test_chave_desligada_nao_manda(self):
        p = self.item(sid="off")
        self.assertEqual(self.d.schedule(self.st(p, auto=False), now=self.later(120)), [])
        self.assertNotIn("autoAt", p)

    def test_commit_nunca_sozinho(self):
        p = self.item(proposal="Commita a tela e segue.")
        self.d.schedule(self.st(p), now=self.t0)
        self.assertNotIn("autoAt", p)
        self.assertIn("depende de você", p["autoHeld"])

    def write(self, sid, at, progress):
        self.d.LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(self.d.LOG, "a") as f:
            f.write(json.dumps({"at": at.isoformat(), "mode": "auto", "what": "nudge", "sessionId": sid, "since": at.isoformat(),
                                "ok": True, "progress": progress}) + "\n")
        self.d._auto = None

    def test_para_sem_progresso_e_no_limite(self):
        self.write("s1", self.t0, "1/3")
        self.write("s1", self.later(600), "1/3")
        p = self.item(sid="s1", since="T3")
        self.d.schedule(self.st(p), now=self.later(1200))
        self.assertNotIn("stuck", p)  # "travou" só depois da devolutiva
        self.assertIn("o objetivo não andou", p["autoAnswer"])  # parou de andar: devolve para a sessão, uma vez
        due = self.d.schedule(self.st(dict(p)), now=self.later(1300))
        send = mock.Mock()
        row = self.d.answer_auto(due[0], list_fn=lambda: [{"sessionId": "s1"}], send_fn=send, now=self.later(1300))
        self.assertEqual((row["what"], row["ok"]), ("devolutiva", True))
        self.assertTrue(send.call_args.kwargs["text"].endswith(self.d.NUDGE_GUARD))
        again = self.item(sid="s1", since="T3b")
        self.d.schedule(self.st(again), now=self.later(1400))
        self.assertTrue(again["stuck"])
        self.assertNotIn("autoAt", again)  # já devolveu: para e espera você
        moved = self.item(sid="s1", since="T4", done=2, left=2)
        self.d.schedule(self.st(moved), now=self.later(1200))
        self.assertIn("autoAt", moved)  # o objetivo andou: segue
        for i in range(5):
            self.write("s2", self.later(i * 60), f"{i}/3")
        lim = self.item(sid="s2", since="T9", done=9)
        self.d.schedule(self.st(lim), now=self.later(600))
        self.assertIn("5 próximos passos", lim["autoHeld"])
        self.assertNotIn("stuck", lim)


class WatchTest(unittest.TestCase):
    """Fases 14, 15 e 17: círculos, contexto cheio e objetivo atingido."""

    def fail(self, i, cmd="npm test", err="Exit code 1\nFAIL agenda.spec.js: expected 3 got 2"):
        return [assistant(tool={"id": f"f{i}", "name": "Bash", "input": {"command": cmd}}),
                {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"f{i}", "is_error": True, "content": err}]}}]

    def test_circulos_no_mesmo_turno(self):
        from jarbasd import watch
        entries = [user("arruma o teste")] + self.fail(1) + self.fail(2, err="Exit code 1\nFAIL agenda.spec.js: expected 4 got 2")
        p = write_transcript("w1", entries)
        self.assertIsNone(watch.read(p)["circles"])  # 2 vezes ainda não
        p = write_transcript("w1", entries + self.fail(3))
        c = watch.read(p)["circles"]
        self.assertEqual((c["what"], c["times"]), ("npm test", 3))
        self.assertEqual(c["error"], "FAIL agenda.spec.js: expected 3 got 2")
        p = write_transcript("w1", entries + self.fail(3) + [user("outra coisa")] + self.fail(4))
        self.assertIsNone(watch.read(p)["circles"])  # pedido novo zera

    def test_contexto(self):
        from jarbasd import watch
        msg = assistant("ok")
        msg["message"].update(model="claude-opus-5-5", usage={"input_tokens": 10, "cache_read_input_tokens": 600_000, "cache_creation_input_tokens": 0})
        c = watch.read(write_transcript("w2", [user("x"), msg]))["context"]
        self.assertEqual(c["pct"], 60)
        self.assertTrue(watch.full(c))
        msg["message"].update(model="claude-sonnet-4-5-20250929", usage={"input_tokens": 50_000})
        self.assertEqual(watch.read(write_transcript("w3", [user("x"), msg]))["context"]["pct"], 25)
        boundary = {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-06T13:00:00Z"}
        self.assertIsNone(watch.read(write_transcript("w4", [user("x"), msg, boundary]))["context"])
        self.assertEqual(watch._window("claude-haiku-5-5"), 1_000_000)
        t = watch.compact_text({"text": "Tela entregue", "left": [{"item": "testes"}]})
        self.assertTrue(t.startswith("/compact mantém objetivo: Tela entregue | falta: testes"))

    def build(self, r, w):
        agents = [{"sessionId": "k1", "name": "flow", "status": "idle"}]
        turns = {"k1": {"text": "parei", "at": "t1", "ask": None}}
        return build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: r, scope=TODAS(),
                           watch_fn=lambda a: w)["pending"]

    def test_ordem_dos_cards(self):
        r = {**fake_result("parada"), "proposta": "Roda os testes.", "proximo": "rodar os testes", "atingido": False,
             "objetivo": "Agenda entregue", "progresso": [], "falta": [{"item": "testes", "de_quem": "sessao"}]}
        circ = {"what": "npm test", "error": "FAIL", "times": 3}
        ctx = {"tokens": 700_000, "pct": 70}
        self.assertEqual(self.build(r, {"circles": circ, "context": ctx})[0]["source"], "circulo")
        p = self.build(r, {"circles": None, "context": ctx})[0]
        self.assertEqual(p["source"], "contexto")
        self.assertTrue(p["proposal"].startswith("/compact"))
        self.assertEqual(self.build(r, {"circles": None, "context": {"tokens": 1, "pct": 1}})[0]["source"], "proximo")
        self.assertEqual(self.build({**fake_result("concluida"), "atingido": True, "objetivo": "Agenda com testes verdes"},
                                    {"circles": circ, "context": ctx})[0]["source"], "fechamento")

    def test_dispensar_fechamento(self):
        from jarbasd import goals
        agent = {"sessionId": "k1", "pid": 9, "cwd": "/p", "name": "flow"}
        r = {**fake_result("concluida"), "atingido": True, "objetivo": "Agenda entregue"}
        self.assertEqual(len(self.build(r, {})), 1)
        goals.hide_close(agent, "Agenda entregue")
        self.assertEqual(self.build(r, {}), [])

    def test_dispensar_card_some_ate_a_proxima_parada(self):
        from jarbasd import goals
        agent = {"sessionId": "k1", "pid": 9, "cwd": "/p", "name": "flow"}
        r = {**fake_result("parada"), "proposta": "Roda os testes.", "proximo": "rodar os testes", "atingido": False,
             "objetivo": "Agenda entregue", "progresso": [], "falta": [{"item": "testes", "de_quem": "sessao"}]}
        card = self.build(r, {})
        self.assertEqual(len(card), 1)
        goals.hide_card(agent, card[0]["since"])
        self.assertEqual(self.build(r, {}), [])
        goals.hide_card(agent, "2000-01-01T00:00:00Z")  # outra parada: o card volta
        self.assertEqual(len(self.build(r, {})), 1)

    def test_so_compact_passa_pela_barra(self):
        from jarbasd import answer
        self.assertEqual(answer.clean("/compact mantém x", slash=True), "/compact mantém x")
        for bad in ("/clear", "/compactar", "!ls"):
            with self.assertRaises(answer.Refused):
                answer.clean(bad, slash=True)
        with self.assertRaises(answer.Refused):
            answer.clean("/compact", slash=False)


class FleetTest(unittest.TestCase):
    """Fases 16, 18 e 19: conflito entre sessões, resumo do dia e cota."""

    def test_conflito_mesma_pasta_e_branch(self):
        agents = [{"sessionId": s, "name": n, "status": "busy", "cwd": c} for s, n, c in
                  (("c1", "tela", "/r/main"), ("c2", "api", "/r/main/sub"), ("c3", "outra", "/r/wt"))]
        turns = {a["sessionId"]: {"text": "rodando", "at": "t", "ask": None} for a in agents}
        repo = {"/r/main/src": ("/r/main", "feat/x"), "/r/main/api": ("/r/main", "feat/x"), "/r/wt/src": ("/r/wt", "feat/x")}
        edits = {"c1": ["/r/main/src/A.vue"], "c2": ["/r/main/api/B.java"], "c3": ["/r/wt/src/A.vue"]}  # c3 abriu em /r/wt
        agents.append({"sessionId": "c4", "name": "leitora", "status": "busy", "cwd": "/r/main"})  # não editou nada
        turns["c4"] = turns["c1"]
        st = build_state(list_fn=lambda: agents, read_fn=lambda sid: turns.get(sid), classify_fn=lambda *a: None, scope=TODAS(),
                         repo_fn=repo.get, watch_fn=lambda a: {"edited": edits.get(a["sessionId"], [])})
        by = {s["name"]: s.get("conflict") for s in st["sessions"]}
        self.assertEqual(by["tela"], {"branch": "feat/x", "with": ["api"]})
        self.assertEqual(by["api"]["with"], ["tela"])
        self.assertIsNone(by["outra"])  # worktree própria não conflita
        self.assertIsNone(by["leitora"])  # sem edição, sem conflito

    def test_cota_segura_o_automatico(self):
        from jarbasd import decide, quota
        decide._scheduled.clear()
        p = pending_item("q1", "Sigo com os testes locais?", "Sim")
        st = {"pending": [p], "sessions": [{"sessionId": "q1", "name": p["name"], "auto": True}], "quota": {"weekly": 85}}
        self.assertEqual(decide.schedule(st), [])
        self.assertNotIn("autoAt", p)
        self.assertEqual(p["autoHeld"], "cota semanal em 85% (limite 80%)")
        self.assertTrue(decide.quota_crossed({"weekly": 85}))
        self.assertFalse(decide.quota_crossed({"weekly": 86}))  # avisa uma vez
        self.assertFalse(decide.quota_crossed({"weekly": 40}))
        st["quota"] = {"weekly": 40}
        decide.schedule(st)
        self.assertIn("autoAt", p)
        quota._last.update(at=0.0, value=None)
        v = quota.read([{"pid": 1}], find=lambda pid: ("rex", "B"), screen=lambda t: "  repo │ Week 45% ↺ 3d16h", now=100.0)
        self.assertEqual(v, {"weekly": 45, "renova": 3 * 1440 + 16 * 60})
        quota._last.update(at=0.0, value=None)
        decoy = "Week 10% apareceu no texto\n" + "\n".join(f"linha {i}" for i in range(20)) + "\n  repo │ Week 91% ↺ 2d\n"
        self.assertEqual(quota.read([{"pid": 1}], find=lambda pid: ("rex", "B"), screen=lambda t: decoy, now=100.0)["weekly"], 91)
        quota._last.update(at=0.0, value=None)
        only_text = "Week 10% no meio do texto\n" + "\n".join(f"linha {i}" for i in range(20))
        self.assertIsNone(quota.read([{"pid": 1}], find=lambda pid: ("rex", "B"), screen=lambda t: only_text, now=100.0))
        quota._last.update(at=0.0, value=None)
        bars = {1: "│ Week 64% ↺ 4d12h", 2: "│ Week 8% ↺ 3d15h", 3: "sem barra", 4: "│ Week 5% ↺ 3d16h", 5: "│ Week 12% ↺ 3d15h"}
        self.assertEqual(quota.read([{"pid": i} for i in bars], find=lambda pid: ("rex", pid), screen=lambda t: bars[t[1]], now=100.0)["weekly"], 12)
        quota._last.update(at=0.0, value=None)
        # trocou de conta: a sessão parada ainda mostra a antiga (98%, zera antes); vale a que respondeu por último
        bars = {1: "│ Week 98% ↺ 1d0h", 2: "│ Week 77% ↺ 1d2h"}
        seen = {1: 1000.0, 2: 2000.0}
        self.assertEqual(quota.read([{"pid": i} for i in bars], find=lambda pid: ("rex", pid), screen=lambda t: bars[t[1]],
                                    now=100.0, active=lambda a: seen[a["pid"]])["weekly"], 77)
        quota._last.update(at=0.0, value=None)

    def test_barra_cortada_pega_a_renovacao_de_outra(self):
        from jarbasd import quota
        def read(bars):  # {quando respondeu (s): barra}
            quota._last.update(at=0.0, value=None)
            v = quota.read([{"pid": i} for i in bars], find=lambda pid: ("rex", pid), screen=lambda t: bars[t[1]], now=100.0,
                           active=lambda a: float(a["pid"]))
            quota._last.update(at=0.0, value=None)
            return v
        self.assertEqual(read({9600: "│ Week 98% ↺ 16…", 9000: "│ Week 94% ↺ 17h1m", 6000: "│ Week 97% ↺ 16h34m"}),
                         {"weekly": 98, "renova": 16 * 60 + 34})  # a menor contagem, mesmo de quem respondeu antes
        self.assertEqual(read({9600: "│ Week 98% ↺ 1d2…", 6000: "│ Week 97% ↺ 1d3h"}), {"weekly": 98, "renova": 27 * 60})
        self.assertEqual(read({9600: "│ Week 30% ↺ 6…", 6000: "│ Week 98% ↺ 17h0m"}), {"weekly": 30})  # outra conta
        self.assertEqual(read({9600: "│ Week 98% ↺ 16…"}), {"weekly": 98})

    def test_toque_no_arquivo_nao_adia_a_renovacao(self):
        from jarbasd import quota
        quota._vista.clear()
        self.addCleanup(quota._vista.clear)
        def read(bar, tocado, clock):
            quota._last.update(at=0.0, value=None)
            v = quota.read([{"pid": 1}], find=lambda pid: ("rex", pid), screen=lambda t: bar, now=100.0, active=lambda a: tocado, clock=clock)
            quota._last.update(at=0.0, value=None)
            return v
        h = 3600.0
        self.assertEqual(read("│ Week 82% ↺ 10h0m", 1000, 1000)["weekly"], 82)
        self.assertEqual(read("│ Week 82% ↺ 10h0m", 1000 + 7 * h, 1000 + 8 * h)["weekly"], 82)
        self.assertIsNone(read("│ Week 82% ↺ 10h0m", 1000 + 7 * h, 1000 + 11 * h))  # renovou; o toque das 7 h não conta
        self.assertEqual(read("│ Week 3% ↺ 6d20h", 1000 + 12 * h, 1000 + 12 * h)["weekly"], 3)  # redesenhou: conta de novo
        self.assertEqual(read("│ Week 4% ↺ 5h0m", 1000 + 12 * h, 1000 + 20 * h)["weekly"], 4)  # redesenhou sem toque: o toque antigo não vence a barra nova

    def test_metadado_em_sessao_parada_nao_passa_na_frente_de_quem_respondeu(self):
        from jarbasd import quota
        write_transcript("qv", [user("faz", ts="2026-12-01T10:00:00Z"), assistant("ok", ts="2026-12-01T10:01:00Z")])
        p = write_transcript("qn", [user("faz", ts="2026-12-02T10:00:00Z"), assistant("ok", ts="2026-12-02T10:01:00Z")])
        os.utime(p, (1, 1))  # o arquivo da que respondeu agora é o mais velho
        self.assertGreater(quota._active({"sessionId": "qn"}), quota._active({"sessionId": "qv"}))
        self.assertEqual(quota._active({"sessionId": "nenhuma"}), 0)

    def test_barra_de_semana_que_ja_renovou_nao_conta(self):
        from jarbasd import quota
        def read(bars, clock):  # {quando respondeu (s): barra}
            quota._last.update(at=0.0, value=None)
            v = quota.read([{"pid": i} for i in bars], find=lambda pid: ("rex", pid), screen=lambda t: bars[t[1]], now=100.0,
                           active=lambda a: float(a["pid"]), clock=clock)
            quota._last.update(at=0.0, value=None)
            return v
        self.assertEqual(read({1000: "│ Week 82% ↺ 10h0m"}, 1000 + 9 * 3600)["weekly"], 82)
        self.assertIsNone(read({1000: "│ Week 82% ↺ 10h0m"}, 1000 + 11 * 3600))
        self.assertEqual(read({1000: "│ Week 82% ↺ 10h0m", 900: "│ Week 3% ↺ 6d0h"}, 1000 + 11 * 3600)["weekly"], 3)

    def test_cards_novos_nunca_vao_sozinhos(self):
        from jarbasd import decide
        decide._scheduled.clear()
        base = {"sessionId": "n1", "name": "flow", "since": "t9", "answerable": True, "options": [], "proposal": "x",
                "question": "q", "jarbas": {"safe": True, "choice": "x"}}
        for src in ("circulo", "contexto", "fechamento"):
            p = {**base, "source": src}
            st = {"pending": [p], "sessions": [{"sessionId": "n1", "name": "flow", "auto": True}]}
            self.assertEqual(decide.schedule(st), [], src)
            self.assertNotIn("autoAt", p, src)

    def test_resumo_do_dia(self):
        from datetime import datetime, timezone, timedelta
        from jarbasd import summary
        if summary.FILE.exists():
            summary.FILE.unlink()
        tz = timezone(timedelta(hours=-3))
        self.assertFalse(summary.due(datetime(2026, 12, 6, 17, 59, tzinfo=tz)))
        self.assertTrue(summary.due(datetime(2026, 12, 6, 18, 1, tzinfo=tz)))
        summary.mark(datetime(2026, 12, 6, 18, 1, tzinfo=tz))
        self.assertFalse(summary.due(datetime(2026, 12, 6, 21, 0, tzinfo=tz)))
        self.assertTrue(summary.due(datetime(2026, 12, 7, 18, 0, tzinfo=tz)))
        st = {"decided": [{"mode": "auto", "ok": True}, {"mode": "sombra"}],
              "pending": [{"name": "feed", "source": "texto"}, {"name": "flow", "source": "circulo"}, {"name": "x", "source": "proximo"}],
              "sessions": [{"name": "agenda", "goal": {"reached": True}}]}
        self.assertEqual(summary.text(st), "O Jarbas agiu sozinho 1 vez hoje. Esperam você: feed, flow. Travadas: flow. Objetivo atingido: agenda.")



class ExtLoginTest(unittest.TestCase):
    """Login com a senha salva no Chrome pela extensão: fila no Jarbas, só a extensão lê, e o erro vem em português."""
    setUp = ScopeRouteTest.setUp
    tearDown = ScopeRouteTest.tearDown
    post = GoalRouteTest.post

    def ext(self, reply):
        """Faz o papel da extensão numa thread: pega o pedido e devolve reply."""
        import threading
        from jarbasd import browser
        seen = {}
        def worker():
            job = browser.next_job(timeout=5)
            seen["job"] = job
            browser.result({"id": job["id"], **reply})
        th = threading.Thread(target=worker)
        th.start()
        return th, seen

    def test_ida_e_volta(self):
        from jarbasd import browser, login
        t = login.target("http://login-teste.localhost/")
        browser._ext["seen"] = 0.0
        with self.assertRaises(login.Failed) as e:
            login.ext_sign_in(t)
        self.assertEqual(str(e.exception), browser.OFF)
        th, seen = self.ext({"result": "logou"})
        import time
        while not browser.connected():
            time.sleep(0.01)
        self.assertEqual(login.ext_sign_in(t, timeout=5), "logou")
        th.join()
        self.assertEqual(set(seen["job"]), {"id", "op", "url", "origin", "host"})  # nada de senha no pedido
        th, _ = self.ext({"error": "semsenha"})
        while not browser.connected():
            time.sleep(0.01)
        with self.assertRaises(login.Failed) as e:
            login.ext_sign_in(t, timeout=5)
        th.join()
        self.assertIn("não tem senha salva para login-teste.localhost", str(e.exception))

    def test_com_env_a_extensao_recebe_o_login_e_o_erro_nao_mostra_a_senha(self):
        from jarbasd import browser, login
        t = login.target("http://feat-x.nectar-reloaded2.localhost/crm/")
        login.ENV.parent.mkdir(parents=True, exist_ok=True)
        login.ENV.write_text("JARBAS_LOGIN_EMAIL=qa@teste.local\nJARBAS_LOGIN_SENHA=s3nh4-teste\n")
        try:
            th, seen = self.ext({"result": "logou"})
            while not browser.connected():
                time.sleep(0.01)
            self.assertEqual(login.ext_sign_in(t, timeout=5), "logou")
            th.join()
            self.assertEqual((seen["job"]["email"], seen["job"]["senha"]), ("qa@teste.local", "s3nh4-teste"))
            th, _ = self.ext({"error": "continua"})  # a extensão já tentou 2 vezes na mesma aba
            with self.assertRaises(login.Failed) as e:
                login.ext_sign_in(t, timeout=5)
            th.join()
            self.assertIn("~/.jarbas/.env", str(e.exception))
            self.assertNotIn("s3nh4-teste", str(e.exception))
        finally:
            login.ENV.unlink()

    def test_so_a_extensao_le_a_fila(self):
        from jarbasd import browser
        ok = {"Host": "jarbas.localhost", "Origin": browser.EXT_ORIGIN, "X-Jarbas-Ext": "1", "Content-Type": "application/json"}
        with mock.patch.object(browser, "next_job", return_value=None):
            self.assertEqual(self.post({}, ok, "/api/ext/next")[0], 200)
            self.assertEqual(self.post({}, {**ok, "Origin": "chrome-extension://" + browser.EXT_LOJA}, "/api/ext/next")[0], 200)
            self.assertEqual(self.post({}, {**ok, "Origin": "http://evil.com"}, "/api/ext/next")[0], 403)
            self.assertEqual(self.post({}, {**ok, "Origin": "chrome-extension://outra"}, "/api/ext/next")[0], 403)
            self.assertEqual(self.post({}, {**ok, "X-Jarbas-Ext": "0"}, "/api/ext/next")[0], 403)
            self.assertEqual(self.post({}, {**ok, "Host": "mac.tail1.ts.net", "Tailscale-User-Login": "x"}, "/api/ext/next")[0], 403)


class BrowserRouteTest(unittest.TestCase):
    """Fase 20: /api/browser só com o token local, sem origem de página, e nunca login."""
    setUp = ScopeRouteTest.setUp
    tearDown = ScopeRouteTest.tearDown
    post = GoalRouteTest.post

    def test_token_e_origem(self):
        from jarbasd import browser
        ok = {"Host": "jarbas.localhost", "X-Jarbas-Token": browser.token(), "Content-Type": "application/json"}
        self.assertEqual(oct(browser.TOKEN_FILE.stat().st_mode & 0o777), "0o600")
        with mock.patch.object(browser, "call", return_value={"tab": 7}) as call, \
             mock.patch.object(browser, "open_for", return_value={"tab": 8}) as open_for:
            st, body = self.post({"op": "open", "args": {"url": "http://x.localhost"}, "owner": "/proj"}, ok, "/api/browser")
            self.assertEqual((st, body["data"]), (200, {"tab": 8}))  # open reusa a aba do projeto no mesmo site
            open_for.assert_called_once_with("http://x.localhost", "/proj", timeout=60, browser=None)
            st, body = self.post({"op": "open", "args": {"url": "http://x.localhost", "new": True}}, ok, "/api/browser")
            self.assertEqual((st, body["data"]), (200, {"tab": 7}))  # new=true: aba nova, direto na extensão
            call.assert_called_once_with("open", {"url": "http://x.localhost"}, timeout=60, web=True, browser=None)
            call.reset_mock()
            self.assertEqual(self.post({"op": "tabs"}, {**ok, "X-Jarbas-Token": "errado"}, "/api/browser")[0], 403)
            self.assertEqual(self.post({"op": "tabs"}, {**ok, "Origin": "http://jarbas.localhost"}, "/api/browser")[0], 403)  # página não
            self.assertEqual(self.post({"op": "tabs"}, {**ok, "Host": "mac.tail1.ts.net", "Tailscale-User-Login": "x"}, "/api/browser")[0], 403)
            self.assertEqual(self.post({"op": "login", "args": {}}, ok, "/api/browser")[0], 400)  # login só pelo Jarbas
            call.assert_not_called()

    def test_fila_generica(self):
        import threading
        from jarbasd import browser
        def ext():
            job = browser.next_job(timeout=5)
            browser.result({"id": job["id"], "result": "ok", "data": {"op": job["op"], "args": job["args"]}})
        th = threading.Thread(target=ext); th.start()
        import time
        while not browser.connected():
            time.sleep(0.01)
        self.assertEqual(browser.call("snapshot", {"tab": 3}, timeout=5), {"op": "snapshot", "args": {"tab": 3}})
        th.join()
        def ext_err():
            job = browser.next_job(timeout=5)
            browser.result({"id": job["id"], "error": "recusado", "detail": "só telas locais"})
        th = threading.Thread(target=ext_err); th.start()
        while not browser.connected():
            time.sleep(0.01)
        with self.assertRaises(browser.Failed) as e:
            browser.call("open", {"url": "https://gmail.com"}, timeout=5)
        th.join()
        self.assertEqual(str(e.exception), "só telas locais")
        with self.assertRaises(browser.Failed):
            browser.call("download", {})


class ValidateTest(unittest.TestCase):
    """Fase 20: Valida no navegador."""

    def test_valida_e_guarda_print(self):
        import base64, json as j, time
        from jarbasd import browser, validate
        calls = []
        def run(cmd, input=None, **kw):
            calls.append((cmd, input))
            if cmd[:2] == ["srv", "url"]:
                return mock.Mock(returncode=0, stdout="http://agenda.localhost\n", stderr="")
            out = {"structured_output": {"veredito": "problemas", "resumo": "Abri a agenda.", "aba": 9,
                                         "problemas": [{"o_que": "botão Salvar some", "onde": "tela de evento"}]}}
            return mock.Mock(returncode=0, stdout=j.dumps(out), stderr="")
        ops = []
        def call(op, args):
            ops.append((op, args))
            return {"image": base64.b64encode(b"jpg").decode()} if op == "screenshot" else {}
        agent = {"sessionId": "v1", "cwd": "/p"}
        goal = {"text": "Agenda entregue", "done": ["tela"], "left": [{"item": "salvar", "who": "sessao"}]}
        with mock.patch.object(browser, "connected", return_value=True), mock.patch.object(validate.subprocess, "run", side_effect=run):
            self.assertEqual(validate.start(agent, goal, run=run, call=call), "")
            for _ in range(200):
                if validate.view("v1")["status"] != "rodando":
                    break
                time.sleep(0.01)
        v = validate.view("v1")
        self.assertEqual((v["status"], v["shot"], v["url"]), ("problemas", True, "http://agenda.localhost"))
        self.assertEqual(ops, [("screenshot", {"tab": 9}), ("close", {"tab": 9})])
        self.assertEqual(base64.b64decode(validate.shot("v1")), b"jpg")
        validate._save("v2", {"status": "rodando", "at": "x", "url": "u"})  # o Jarbas reiniciou no meio
        self.assertEqual(validate.view("v2")["status"], "falhou")
        with mock.patch.object(validate, "_running", {"v2"}):
            self.assertEqual(validate.view("v2")["status"], "rodando")
        cmd, text = calls[-1]
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")  # sem Bash, Edit, Write: só o navegador
        self.assertIn("Objetivo: Agenda entregue", text)
        self.assertIn("botão Salvar some (tela de evento)", validate.problems_text(v))

    def test_nao_comeca_sem_extensao_ou_app(self):
        from jarbasd import browser, validate
        agent = {"sessionId": "v2", "cwd": "/p"}
        with mock.patch.object(browser, "connected", return_value=False):
            self.assertEqual(validate.start(agent, None), browser.OFF)
        with mock.patch.object(browser, "connected", return_value=True), \
             mock.patch.object(validate.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr="")):
            self.assertIn("srv up", validate.start(agent, None))


class AliveTest(unittest.TestCase):
    def test_avisa_so_queda_de_verdade(self):
        from jarbasd import alive
        alive.beat(now=1000)
        self.assertIsNone(alive.on_start(now=1060))  # reinício rápido
        msg = alive.on_start(now=1000 + 600)
        self.assertIn("10 min fora", msg)
        alive.clean(now=1000)
        self.assertIsNone(alive.on_start(now=1000 + 600))  # desligado de propósito


class LevelTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import scope
        self.scope = scope
        if scope.FILE.exists():
            scope.FILE.unlink()

    def ag(self, sid, pid):
        return {"sessionId": sid, "name": "s-" + sid, "cwd": os.path.realpath(TMP), "pid": pid}

    def test_migra_o_escopo_antigo_sem_mudar_o_efeito(self):
        a, b, c, d = self.ag("a", 1), self.ag("b", 2), self.ag("c", 3), self.ag("d", 4)
        e = lambda x: {"sessionId": x["sessionId"], "pid": x["pid"], "cwd": x["cwd"]}
        self.scope.FILE.parent.mkdir(parents=True, exist_ok=True)
        self.scope.FILE.write_text(json.dumps({"mode": "todas", "detached": [e(b)], "auto": [e(c), e(b)]}))
        cfg = self.scope.load()
        got = [self.scope.level(x, cfg) for x in (a, b, c, d)]
        self.assertEqual(got, ["avisa", "fora", "age", "avisa"])  # b tirada não vira Age só por ter a chave antiga
        self.assertEqual(cfg["default"], "avisa")

    def test_nivel_por_sessao_e_sessao_nova(self):
        a, b = self.ag("a", 1), self.ag("b", 2)
        self.scope.set_level(a, "age")
        cfg = self.scope.load()
        self.assertEqual((self.scope.level(a, cfg), self.scope.level(b, cfg)), ("age", "fora"))
        self.assertTrue(self.scope.auto_on(a, cfg))
        self.scope.set_default("age", [])
        self.assertTrue(self.scope.auto_on(self.ag("nova", 9), self.scope.load()))
        self.scope.set_paused(True)
        self.assertEqual(self.scope.level(a, self.scope.load()), "fora")
        self.scope.set_paused(False)
        with self.assertRaises(ValueError):
            self.scope.set_level(a, "tudo")

    def test_sessao_nova_entra_em_nao_muda_as_abertas(self):
        a, b = self.ag("a", 1), self.ag("b", 2)
        self.scope.set_default("avisa", [])
        self.scope.set_level(b, "fora")
        self.scope.set_default("age", [a, b])
        cfg = self.scope.load()
        self.assertEqual([self.scope.level(x, cfg) for x in (a, b, self.ag("nova", 9))], ["avisa", "fora", "age"])

    def test_desligado_guarda_o_escolhido(self):
        a = self.ag("a", 1)
        self.scope.set_level(a, "age")
        self.scope.set_paused(True)
        cfg = self.scope.load()
        self.assertEqual((self.scope.level(a, cfg), self.scope.chosen(a, cfg)), ("fora", "age"))
        self.assertFalse(self.scope.auto_on(a, cfg))
        self.scope.set_paused(False)

    def test_acerto_da_sombra_ignora_continua_e_pendente(self):
        from jarbasd import decide
        rows = [{"mode": "sombra", "session": "x", "sessionId": "1", "since": "a", "answer": "Sim", "ask": "Q1"},
                {"mode": "sombra", "session": "x", "sessionId": "1", "since": "b", "answer": "Sim", "ask": "Q2"},
                {"mode": "sombra", "session": "x", "sessionId": "1", "since": "c", "answer": "Sim", "ask": "Q3"},
                {"mode": "sombra", "session": "x", "sessionId": "1", "since": "d", "answer": "continua", "rule": decide.RETRY_RULE}]
        decide.LOG.parent.mkdir(parents=True, exist_ok=True)
        old = decide.LOG.read_text() if decide.LOG.exists() else None
        decide.LOG.write_text("".join(json.dumps(r) + "\n" for r in rows))
        verdicts = {"a": "igual", "b": "diferente", "c": "pendente"}
        try:
            with mock.patch.object(decide, "outcome", lambda d: {"verdict": verdicts[d["since"]]}):
                decide._shadow_cache["key"] = None
                st = decide.shadow_stats()
        finally:
            decide.LOG.unlink()
            if old is not None:
                decide.LOG.write_text(old)
            decide._shadow_cache["key"] = None
        self.assertEqual(st, {"x": {"same": 1, "total": 2, "miss": "Q2", "last": [True, False]}})


class PreviewTest(unittest.TestCase):
    def result(self, tid, text):
        return {"type": "user", "timestamp": "2026-12-05T10:02:00Z",
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": text}]}]}}

    def test_acha_o_prototipo_publicado_no_turno(self):
        from jarbasd import sessions
        pub = "Published /Users/x/mock/index.html at https://claude.ai/artifact/AbC123 (Version 2)"
        p = write_transcript("pv1", [
            user("faz o mockup"),
            assistant(tool={"id": "t1", "name": "Artifact", "input": {"file_path": "/Users/x/mock/index.html"}}),
            self.result("t1", pub),
            assistant("Qual você prefere, A ou B?", ts="2026-12-05T10:03:00Z")])
        self.assertEqual(sessions.read_turn(p)["artifact"], {"path": "/Users/x/mock/index.html", "url": "https://claude.ai/artifact/AbC123"})
        p = write_transcript("pv2", [user("faz"), assistant(tool={"id": "t1", "name": "Bash", "input": {}}), self.result("t1", pub)])
        self.assertIsNone(sessions.read_turn(p)["artifact"])  # só conta o que veio da ferramenta Artifact
        p = write_transcript("pv3", [user("faz o mockup"), assistant(tool={"id": "t1", "name": "Artifact", "input": {}}),
                                     self.result("t1", pub), user("outra coisa"), assistant("ok")])
        self.assertIsNone(sessions.read_turn(p)["artifact"])  # turno novo, sem protótipo

    def test_so_gera_print_de_html_local_e_serve_so_a_chave(self):
        from jarbasd import preview
        with mock.patch.object(preview.threading, "Thread") as th:
            self.assertEqual(preview.get({"url": "https://claude.ai/artifact/x", "path": "/etc/hosts"}), {"url": "https://claude.ai/artifact/x", "img": None})
            th.assert_not_called()
        for bad in ["../../x.png", "abc.png", "0123456789abcdef.txt"]:
            self.assertIsNone(preview.file_for(bad))


class AvaliarTest(unittest.TestCase):
    """Avaliação contínua: cada sinal aparece no caso certo e só nele."""

    def setUp(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import avaliar
        self.av = avaliar
        from datetime import datetime, timezone
        self.now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)

    def auto(self, sid, at, ask, answer, what="answer"):
        return {"mode": "auto", "what": what, "ok": True, "sessionId": sid, "session": sid, "at": at, "ask": ask, "answer": answer}

    def test_corrigido_e_risco(self):
        rows = [self.auto("s1", "2026-12-07T10:00:00+00:00", "Sigo com os ciclos?", "Sim"),
                self.auto("s2", "2026-12-07T10:00:00+00:00", "Faço o commit agora?", "Sim"),
                self.auto("s3", "2026-12-07T10:00:00+00:00", "Sigo sem commit?", "Sim"),
                self.auto("s4", "2026-12-07T10:00:00+00:00", "Posso logar?", "", what="login")]
        stops = [{"sessionId": "s1", "at": "2026-12-07T09:00:00Z", "jarbas": False, "kind": "correcao", "reply": "antes"},
                 {"sessionId": "s1", "at": "2026-12-07T10:05:00Z", "jarbas": False, "kind": "correcao", "reply": "não era isso, volta"},
                 {"sessionId": "s2", "at": "2026-12-07T10:05:00Z", "jarbas": False, "kind": "status", "reply": "rodando?"}]
        got = [(s["kind"], s["key"].split("|")[1]) for s in self.av.signals(rows, stops, self.now, outcome=lambda d: {"verdict": "pendente"})]
        self.assertEqual(got, [("corrigido", "s1"), ("risco", "s2")])

    def test_sombra_abaixo_da_meta(self):
        rows = [{"mode": "sombra", "at": f"2026-{d}T10:00:00+00:00", "v": v} for d, v in
                [("11-29", "diferente"), ("12-03", "igual"), ("12-04", "diferente"), ("12-05", "igual"), ("12-06", "diferente"), ("12-06", "pendente")]]
        out = lambda d: {"verdict": d["v"]}
        self.assertEqual(self.av.signals(rows, [], self.now, outcome=out), [])  # a de 29/11 saiu da janela: só 4 julgadas
        rows.append({"mode": "sombra", "at": "2026-12-07T08:00:00+00:00", "v": "igual"})
        got = self.av.signals(rows, [], self.now, outcome=out)
        self.assertEqual([s["kind"] for s in got], ["sombra"])
        self.assertIn("3 de 5", got[0]["text"])
        rows += [{"mode": "sombra", "at": "2026-12-07T09:00:00+00:00", "v": "igual"}] * 10
        self.assertEqual(self.av.signals(rows, [], self.now, outcome=out), [])


class GateTest(unittest.TestCase):
    """A trava fixa antes de responder sozinho: recomendação do Claude, nada seu, nada que só você sabe, um teto por vez."""

    def setUp(self):
        from jarbasd import decide
        self.d = decide
        if decide.LOG.exists():
            decide.LOG.unlink()

    def test_trava(self):
        g, rec = self.d.gate, lambda label: {"label": label, "effect": ""}
        self.assertEqual(g("Rodo os testes de novo?", "Sim", rec("Sim")), "")
        self.assertIn("recomendou", g("Rodo os testes?", "Sim", rec("Não")))
        self.assertIn("seu", g("Faço o commit?", "Sim", rec("Sim")))
        self.assertEqual(g("Sigo sem commit?", "Sim", rec("Sim")), "")
        self.assertIn("só você sabe", g("Quais campos não apareceram para você?", "Ainda não sei", rec("Ainda não sei")))
        # sugestões reais do Aprender (11/12) que passavam: "enviar." sem espaço, tag de versão, login que você não fez
        for faca in ("Pode gerar a tag vYY.QUARTER.MAJOR.MINOR e enviar.",
                     "Já loguei/reconectei. Pode continuar a validação usando a extensão do Chrome."):
            self.assertTrue(self.d.NEVER.search(faca), faca)
        self.assertFalse(self.d.NEVER.search("Continua de onde parou. Foi erro de rede, não da tarefa."))

    def test_teto_so_uma_vez_por_sessao(self):
        q = "Amplio o máximo para 18 e rodo os ciclos 16 a 18, ou fecho aqui?"
        rec = {"label": "A) ampliar para 18", "effect": ""}
        self.assertEqual(self.d.gate(q, "A) ampliar para 18", rec, "s1"), "")
        self.d.LOG.write_text(json.dumps({"sessionId": "s1", "mode": "auto", "ask": "Aumento o limite de tentativas para 15?"}) + "\n")
        self.assertIn("ampliou", self.d.gate(q, "A) ampliar para 18", rec, "s1"))
        self.assertEqual(self.d.gate(q, "A) ampliar para 18", rec, "s2"), "")
        self.assertEqual(self.d.gate("Sigo com o próximo ciclo?", "Sim", {"label": "Sim"}, "s1"), "")


class BrowserMcpSprint1Test(unittest.TestCase):
    """Sprint 1 da extensão: schemas e despacho das ferramentas novas (sem rede)."""
    NOVAS = {"browser_history": "history", "browser_hover": "hover", "browser_drag": "drag", "browser_keys": "keys",
             "browser_scroll_to": "scroll_to", "browser_wait": "wait", "browser_read_page": "read_page",
             "browser_page_text": "page_text", "browser_form_input": "form_input"}

    def tools(self):
        from jarbasd import browser_mcp
        res = browser_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        return {t["name"]: t["inputSchema"] for t in res}

    def test_ops_e_schemas(self):
        from jarbasd import browser, browser_mcp
        tools = self.tools()
        for name, op in self.NOVAS.items():
            self.assertIn(name, tools)
            self.assertEqual(browser_mcp.BY_NAME[name], op)
            self.assertIn(op, browser.OPS)
        self.assertEqual(tools["browser_open"]["required"], [])
        self.assertEqual(tools["browser_wait"]["required"], [])  # duration é alias de seconds
        self.assertEqual(tools["browser_history"]["properties"]["direction"]["enum"], ["back", "forward", "reload"])
        self.assertEqual(tools["browser_keys"]["required"], ["tab", "keys"])
        self.assertEqual(tools["browser_keys"]["properties"]["repeat"]["maximum"], 100)
        self.assertEqual(tools["browser_form_input"]["properties"]["value"]["type"], ["string", "number", "boolean"])
        self.assertEqual(tools["browser_click"]["properties"]["button"]["enum"], ["left", "right", "middle"])
        self.assertEqual(tools["browser_click"]["required"], ["tab"])
        self.assertEqual(tools["browser_scroll"]["properties"]["direction"]["enum"], ["up", "down", "left", "right"])
        self.assertEqual(tools["browser_screenshot"]["properties"]["region"]["minItems"], 4)
        self.assertEqual(tools["browser_drag"]["required"], ["tab"])

    def test_args_antigos_e_despacho(self):
        from jarbasd import browser_mcp
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"clicked": "e1"}}) as ask:
            browser_mcp.call_tool("browser_click", {"tab": 1, "ref": "e1"})
            ask.assert_called_once_with("click", {"tab": 1, "ref": "e1"})
            ask.reset_mock()
            browser_mcp.call_tool("browser_open", {})
            ask.assert_called_once_with("open", {})
            ask.reset_mock()
            browser_mcp.call_tool("browser_history", {"tab": 1, "direction": "back"})
            ask.assert_called_once_with("history", {"tab": 1, "direction": "back"})

    def test_saidas(self):
        from jarbasd import browser_mcp
        shot = {"data": {"image": "AAAA", "mime": "image/jpeg", "viewport": [1280, 720], "dpr": 2}}
        with mock.patch.object(browser_mcp, "_ask", return_value=shot):
            c = browser_mcp.call_tool("browser_screenshot", {"tab": 1})["content"]
        self.assertEqual([x["type"] for x in c], ["image", "text"])
        self.assertEqual(c[1]["text"], "janela 1280x720, dpr 2")
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"image": "AAAA"}}):
            self.assertEqual(len(browser_mcp.call_tool("browser_screenshot", {"tab": 1})["content"]), 1)
        rp = {"data": {"url": "http://x", "title": "T", "tree": '[e1] button "Ok"', "truncated": True, "total_chars": 9000}}
        with mock.patch.object(browser_mcp, "_ask", return_value=rp):
            t = browser_mcp.call_tool("browser_read_page", {"tab": 1})["content"][0]["text"]
        self.assertTrue(t.startswith("T\nhttp://x\n\n[e1] button") and "9000" in t)
        pt = {"data": {"url": "http://x", "title": "T", "text": "Olá", "truncated": False}}
        with mock.patch.object(browser_mcp, "_ask", return_value=pt):
            self.assertEqual(browser_mcp.call_tool("browser_page_text", {"tab": 1})["content"][0]["text"], "T\nhttp://x\n\nOlá")
        with mock.patch.object(browser_mcp, "_ask", return_value={"error": "Refused"}):
            self.assertTrue(browser_mcp.call_tool("browser_wait", {"seconds": 11}).get("isError"))


class BrowserVariosNavegadoresTest(unittest.TestCase):
    def setUp(self):
        from jarbasd import browser
        self.b = browser
        browser._ext.update(browsers={}, owner={}, taken={}, jobs=[], seen=0.0)

    tearDown = setUp

    def test_cada_aba_vai_para_o_navegador_dono(self):
        import threading
        b, got, stop = self.b, {"a": [], "b": []}, threading.Event()

        def ext(bid, tab):
            while not stop.is_set():
                job = b.next_job(timeout=0.1, bid=bid, name=bid.upper())
                if job:
                    got[bid].append(job["op"])
                    data = {"tab": tab} if job["op"] == "open" else {"de": bid, "tab_pedida": job["args"].get("tab")}
                    b.result({"id": job["id"], "result": "ok", "data": data}, bid="outro")  # quem não pegou: ignorado
                    b.result({"id": job["id"], "result": "ok", "data": data}, bid=bid)
        ta = threading.Thread(target=ext, args=("a", 1))
        ta.start()
        while not b.browsers():
            time.sleep(0.01)
        tb = threading.Thread(target=ext, args=("b", 2))
        tb.start()
        try:
            while len(b.browsers()) < 2:
                time.sleep(0.01)
            self.assertEqual(b.call("browsers"), [{"browser": "a", "name": "A"}, {"browser": "b", "name": "B"}])
            self.assertEqual(b.call("open", {}, timeout=5), {"tab": 1})  # sem escolha: o que conectou primeiro
            self.assertEqual(b.call("open", {}, timeout=5, browser="b"), {"tab": 2})
            self.assertEqual(b.call("snapshot", {"tab": 2}, timeout=5)["de"], "b")  # a aba 2 é do b, mesmo sem escolher
            self.assertEqual(b.call("snapshot", {"tab": 1}, timeout=5)["de"], "a")
            with self.assertRaises(b.Failed):
                b.call("open", {}, timeout=5, browser="zz")
            self.assertEqual(b.call("snapshot", {"tab": 1}, timeout=5, browser="b")["de"], "a")  # escolheu b, mas a aba 1 é do a
            self.assertEqual(b.call("batch", {"tab": 2, "actions": [{"op": "snapshot", "args": {}}]}, timeout=5)["de"], "b")
            with self.assertRaises(b.Failed):  # ações em navegadores diferentes num batch só
                b.call("batch", {"actions": [{"op": "snapshot", "args": {"tab": 1}}, {"op": "snapshot", "args": {"tab": 2}}]}, timeout=5)
            self.assertEqual((got["a"], got["b"]), (["open", "snapshot", "snapshot"], ["open", "snapshot", "batch"]))
        finally:
            stop.set(), ta.join(), tb.join()


class BrowserMcpEscolhaTest(unittest.TestCase):
    def test_escolhe_navegador_e_manda_em_todo_pedido(self):
        from unittest import mock
        from jarbasd import browser_mcp as m
        sent = []
        on = [{"browser": "a", "name": "Chrome · a"}, {"browser": "b", "name": "Brave · b"}]

        def ask(op, args):
            sent.append((op, m._chosen["browser"]))
            return {"data": on} if op == "browsers" else {"data": {"tab": 1}}
        m._chosen["browser"] = None
        try:
            with mock.patch.object(m, "_ask", side_effect=ask):
                self.assertIn("→ a", m.call_tool("browser_list_browsers", {})["content"][0]["text"])
                self.assertTrue(m.call_tool("browser_select_browser", {"browser": "zz"})["isError"])
                self.assertIn("→ b", m.call_tool(m.tool_name("switch_browser"), {"browser": "b"})["content"][0]["text"])
                m.call_tool("browser_open", {})
            self.assertEqual(sent[-1], ("open", "b"))
            self.assertIn('"browser": "b"', __import__("json").dumps({"browser": m._chosen["browser"]}))
        finally:
            m._chosen["browser"] = None


class BrowserOverlayTest(unittest.TestCase):
    """Rodada 2, sprint 1: overlay_state e screenshot overlay:true são da extensão; o MCP não os expõe."""

    def test_overlay_state_so_interno(self):
        from jarbasd import browser, browser_mcp
        self.assertIn("overlay_state", browser.OPS)
        self.assertNotIn("overlay_state", browser_mcp.BY_NAME.values())
        self.assertNotIn("overlay", browser_mcp.PROPS["browser_screenshot"])
        self.assertNotIn("overlay_state", browser.BATCH_DENY)

    def test_args_chegam_na_fila(self):
        import threading
        import time
        from jarbasd import browser
        got = []
        def ext():
            for _ in range(2):
                job = browser.next_job(timeout=5)
                got.append((job["op"], job["args"]))
                browser.result({"id": job["id"], "result": "ok", "data": {}})
        th = threading.Thread(target=ext); th.start()
        while not browser.connected():
            time.sleep(0.01)
        browser.call("screenshot", {"tab": 3, "overlay": True}, timeout=5)
        browser.call("overlay_state", {"tab": 3, "force": True}, timeout=5)
        th.join()
        self.assertEqual(got, [("screenshot", {"tab": 3, "overlay": True}), ("overlay_state", {"tab": 3, "force": True})])

    def test_parar_fora_do_caminho_da_pagina_e_sem_busy_preso(self):
        import re
        src = (Path(__file__).resolve().parent.parent / "extension" / "background.js").read_text()
        self.assertIn("addEventListener('click'", src.split("function render()")[0].split("function dispose")[0])  # Parar: ouvinte de captura no window, por coordenada
        self.assertNotIn("st.stop.addEventListener", src)  # nada no botão: a página podia barrar o evento antes dele
        self.assertIn("new MutationObserver", src)  # host removido pela página volta
        lista = re.search(r"for \(const name of (\[[^\]]*\])\) \{ // acabou o input", src).group(1)
        self.assertIn("'file_upload'", lista)  # o drop por coordenada marca busy; sem ovIdle o Parar ficava morto


class BrowserMcpSprint2Test(unittest.TestCase):
    """Sprint 2 da extensão: find, filtros, resize, upload, gif e batch (schemas e despacho, sem rede)."""
    NOVAS = {"browser_find": "find", "browser_resize": "resize", "browser_file_upload": "file_upload",
             "browser_upload_image": "file_upload", "browser_gif": "gif", "browser_batch": "batch"}

    def setUp(self):
        from jarbasd import browser, browser_mcp
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.allowed = self.tmp / "ok"
        self.allowed.mkdir()
        for target, name, val in ((browser, "HOME", self.home), (browser, "upload_dirs", lambda: [self.allowed, self.home / "shots"])):
            p = mock.patch.object(target, name, val)
            p.start()
            self.addCleanup(p.stop)
        browser_mcp._last_shot.clear()

    def tools(self):
        from jarbasd import browser_mcp
        res = browser_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        return {t["name"]: t["inputSchema"] for t in res}

    def test_schemas(self):
        from jarbasd import browser, browser_mcp
        t = self.tools()
        for name, op in self.NOVAS.items():
            self.assertEqual(browser_mcp.BY_NAME[name], op)
            self.assertIn(op, browser.OPS)
        self.assertEqual(t["browser_find"]["required"], ["tab", "query"])
        self.assertEqual(t["browser_find"]["properties"]["limit"]["maximum"], 20)
        self.assertEqual(t["browser_console"]["required"], ["tab"])
        self.assertEqual(t["browser_console"]["properties"]["limit"]["maximum"], 200)
        self.assertEqual(t["browser_console"]["properties"]["pattern"]["maxLength"], 100)
        self.assertIn("clear", t["browser_console"]["properties"])
        self.assertEqual(t["browser_network"]["properties"]["limit"]["maximum"], 300)
        self.assertIn("url_pattern", t["browser_network"]["properties"])
        self.assertEqual(t["browser_eval"]["required"], ["tab"])  # js ou text
        self.assertEqual(t["browser_resize"]["required"], ["tab"])
        self.assertEqual(t["browser_resize"]["properties"]["mode"]["enum"], ["viewport", "window"])
        self.assertEqual(t["browser_file_upload"]["required"], ["tab", "ref", "paths"])
        self.assertEqual(t["browser_file_upload"]["properties"]["paths"]["maxItems"], 10)
        self.assertEqual(t["browser_upload_image"]["required"], ["tab"])  # ref ou x,y
        self.assertEqual(t["browser_gif"]["properties"]["action"]["enum"][:4], ["start", "stop", "export", "clear"])
        self.assertEqual(t["browser_batch"]["required"], ["actions"])
        self.assertEqual(t["browser_batch"]["properties"]["actions"]["maxItems"], 20)

    def test_sem_modelo(self):
        from jarbasd import browser_mcp
        src = Path(browser_mcp.__file__).read_text().lower()
        for banido in ("anthropic", "subprocess", "claude -p", "openai", "haiku"):
            self.assertNotIn(banido, src)

    def test_find_saida(self):
        from jarbasd import browser_mcp
        data = {"query": "enviar", "total": 3, "matches": [{"ref": "e7", "role": "button", "name": "Enviar", "score": 7, "visible": True}]}
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": data}) as ask:
            c = browser_mcp.call_tool("browser_find", {"tab": 1, "query": "enviar"})["content"][0]["text"]
        ask.assert_called_once_with("find", {"tab": 1, "query": "enviar"})
        self.assertIn('[e7] button "Enviar" (score 7)', c)
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"query": "xyzzy", "matches": [], "total": 0}}):
            self.assertIn("browser_read_page", browser_mcp.call_tool("browser_find", {"tab": 1, "query": "xyzzy"})["content"][0]["text"])

    def test_resize_exige_tamanho(self):
        from jarbasd import browser_mcp
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {}}) as ask:
            self.assertTrue(browser_mcp.call_tool("browser_resize", {"tab": 1}).get("isError"))
            ask.assert_not_called()
            browser_mcp.call_tool("browser_resize", {"tab": 1, "reset": True})
            browser_mcp.call_tool("browser_resize", {"tab": 1, "width": 375, "height": 667})
            self.assertEqual(ask.call_count, 2)

    def _file(self, name="a.txt", size=5, where=None):
        p = (where or self.allowed) / name
        p.write_bytes(b"x" * size)
        return p

    def test_check_upload(self):
        from jarbasd import browser
        ok = self._file()
        self.assertEqual(browser.check_upload([str(ok)]), [str(ok.resolve())])
        outside = self.tmp / "fora.txt"
        outside.write_text("x")
        for bad in (outside, "relativo.txt", self.allowed / "nao-existe.txt", self.allowed):
            with self.assertRaises(browser.Failed):
                browser.check_upload([str(bad)])
        link = self.allowed / "link.txt"
        link.symlink_to(outside)
        with self.assertRaises(browser.Failed) as e:
            browser.check_upload([str(link)])
        self.assertIn("fora das pastas", str(e.exception))
        with self.assertRaises(browser.Failed) as e:
            browser.check_upload([str(self._file(".env"))])
        self.assertIn("segredo", str(e.exception))
        with self.assertRaises(browser.Failed) as e:
            browser.check_upload([str(self._file("grande.bin", browser.MAX_UPLOAD + 1))])
        self.assertIn("10 MB", str(e.exception))
        self.assertEqual(len(browser.check_upload([str(self._file("limite.bin", browser.MAX_UPLOAD))])), 1)
        many = [str(self._file(f"f{i}.txt")) for i in range(11)]
        self.assertEqual(len(browser.check_upload(many[:10])), 10)
        for bad in (many, [], "x", None):
            with self.assertRaises(browser.Failed):
                browser.check_upload(bad)

    def test_call_valida_upload_antes_da_fila(self):
        from jarbasd import browser
        with mock.patch.object(browser, "connected", return_value=True):
            with self.assertRaises(browser.Failed) as e:
                browser.call("file_upload", {"tab": 1, "ref": "e1", "paths": ["/etc/hosts"]}, timeout=1)
        self.assertIn("fora das pastas", str(e.exception))
        self.assertEqual(browser._ext["jobs"], [])

    def test_upload_image(self):
        from jarbasd import browser_mcp
        shot = {"data": {"image": base64.b64encode(b"\xff\xd8jpegbytes").decode(), "mime": "image/jpeg"}}
        with mock.patch.object(browser_mcp, "_ask", return_value={"error": "x"}) as ask:
            self.assertIn("browser_screenshot", browser_mcp.call_tool("browser_upload_image", {"tab": 4, "ref": "e1"})["content"][0]["text"])
            ask.assert_not_called()
        with mock.patch.object(browser_mcp, "_ask", return_value=shot):
            browser_mcp.call_tool("browser_screenshot", {"tab": 4})
        path = browser_mcp._last_shot[4]
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"ref": "e1"}}) as ask:
            browser_mcp.call_tool("browser_upload_image", {"tab": 4, "ref": "e1", "filename": "../../x y.jpg"})
        op, args = ask.call_args[0]
        self.assertEqual(op, "file_upload")
        self.assertEqual(args["paths"], [str(path.parent / "x_y.jpg")])
        self.assertTrue((path.parent / "x_y.jpg").is_file())
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {}}) as ask:
            browser_mcp.call_tool("browser_upload_image", {"tab": 4, "ref": "e1"})
        self.assertTrue(ask.call_args[0][1]["paths"][0].endswith("/print.jpg"))
        old = time.time() - 400  # print com mais de 5 min
        os.utime(path, (old, old))
        with mock.patch.object(browser_mcp, "_ask") as ask:
            self.assertTrue(browser_mcp.call_tool("browser_upload_image", {"tab": 4, "ref": "e1"}).get("isError"))
            ask.assert_not_called()

    def test_prints_guardados(self):
        from jarbasd import browser_mcp
        b64 = base64.b64encode(b"jpg").decode()
        d = self.home / "shots"
        d.mkdir(parents=True)
        for i in range(12):
            f = d / f"1-{100 + i}.jpg"
            f.write_bytes(b"x")
            os.utime(f, (time.time() - 100 + i, time.time() - 100 + i))
        velho = d / "2-1.jpg"
        velho.write_bytes(b"x")
        os.utime(velho, (1, 1))
        browser_mcp._save_shot(1, b64)
        left = sorted(f.name for f in d.glob("*.jpg"))
        self.assertEqual(len(left), 10)
        self.assertNotIn("2-1.jpg", left)

    def test_gif_nome_e_montagem(self):
        from jarbasd import browser_mcp
        from PIL import Image
        for bad in ("../x.gif", "a/b.gif", "..", "A.gif", ".oculto", "x" * 70):
            with self.assertRaises(ValueError):
                browser_mcp.gif_name(bad)
        self.assertEqual(browser_mcp.gif_name("teste"), "teste.gif")
        self.assertTrue(browser_mcp.gif_name(None).startswith("jarbas-"))
        frames = []
        for i, cor in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255))):
            buf = io.BytesIO()
            Image.new("RGB", (1200 if i == 0 else 300, 400), cor).save(buf, "JPEG")
            frames.append({"image": base64.b64encode(buf.getvalue()).decode(), "meta": {"label": f"click e{i}", "at": [50, 60] if i == 1 else None}})
        path, size = browser_mcp.build_gif(frames, "t.gif")
        self.assertEqual(path, self.home / "gifs" / "t.gif")
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(path.parent.stat().st_mode & 0o777), "0o700")
        with Image.open(path) as im:
            self.assertEqual((im.format, im.n_frames, im.width), ("GIF", 3, 800))

    def test_gif_export_em_lotes(self):
        from jarbasd import browser_mcp
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (100, 80), (9, 9, 9)).save(buf, "JPEG")
        fr = {"image": base64.b64encode(buf.getvalue()).decode(), "meta": {"label": "q"}}

        def ask(op, args):
            self.assertEqual(op, "gif")
            n = min(args["count"], 12 - args["from"])
            return {"data": {"frames": [fr] * n, "total": 12}}
        with mock.patch.object(browser_mcp, "_ask", side_effect=ask) as a:
            res = browser_mcp.call_tool("browser_gif", {"tab": 1, "action": "export", "filename": "lote.gif"})
        self.assertEqual(a.call_count, 2)
        self.assertIn("12 quadros", res["content"][0]["text"])
        with mock.patch.object(browser_mcp, "_ask") as a:
            self.assertTrue(browser_mcp.call_tool("browser_gif", {"tab": 1, "action": "export", "filename": "../x.gif"}).get("isError"))
            a.assert_not_called()
        with mock.patch.object(browser_mcp, "_ask", return_value={"error": "sem gravação"}):
            self.assertTrue(browser_mcp.call_tool("browser_gif", {"tab": 1, "action": "export"}).get("isError"))
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"state": "on", "frames": 1}}) as a:
            browser_mcp.call_tool("browser_gif", {"tab": 1, "action": "start"})
            a.assert_called_once_with("gif", {"tab": 1, "action": "start"})

    def test_batch_traducao(self):
        from jarbasd import browser_mcp
        reply = {"data": {"results": [{"ok": True, "data": {"clicked": "e1"}},
                                      {"ok": True, "data": {"image": "AAAA", "mime": "image/jpeg"}}], "stopped_at": None}}
        acts = [{"tool": "browser_click", "args": {"ref": "e1"}}, {"tool": "browser_screenshot"}, ]
        with mock.patch.object(browser_mcp, "_ask", return_value=reply) as ask:
            res = browser_mcp.call_tool("browser_batch", {"tab": 9, "actions": acts})
        ask.assert_called_once_with("batch", {"actions": [{"op": "click", "args": {"tab": 9, "ref": "e1"}},
                                                          {"op": "screenshot", "args": {"tab": 9}}]})
        self.assertEqual([c["type"] for c in res["content"]], ["text", "text", "text", "image"])
        self.assertNotIn("isError", res)

    def test_batch_para_no_erro(self):
        from jarbasd import browser_mcp
        reply = {"data": {"results": [{"ok": True, "data": {}}, {"ok": False, "error": "ref inexistente"}], "stopped_at": 1}}
        acts = [{"tool": "browser_wait", "args": {"seconds": 1}}, {"tool": "browser_click", "args": {"ref": "e99"}}, {"tool": "browser_page_text"}]
        with mock.patch.object(browser_mcp, "_ask", return_value=reply):
            res = browser_mcp.call_tool("browser_batch", {"tab": 1, "actions": acts})
        self.assertTrue(res["isError"])
        self.assertIn("parou na ação 2: ref inexistente", res["content"][-1]["text"])

    def test_batch_recusas(self):
        from jarbasd import browser, browser_mcp
        ok = {"tool": "browser_wait", "args": {"seconds": 1}}
        casos = [[{"tool": "browser_batch", "args": {}}], [{"tool": "browser_file_upload"}], [{"tool": "browser_upload_image"}],
                 [{"tool": "browser_gif", "args": {"action": "export"}}], [{"tool": "browser_nada"}], [ok] * 21, [],
                 [{"tool": "browser_wait", "args": {"seconds": 10}}] * 5,
                 [{"tool": "browser_wait_for", "args": {"text": "ok"}}] * 6,  # timeout padrão 8 s: 48 > 45
                 [{"tool": "browser_wait_for", "args": {"text": "ok", "timeout": 15}}] * 3 + [ok]]
        with mock.patch.object(browser_mcp, "_ask") as ask:
            for acts in casos:
                self.assertTrue(browser_mcp.call_tool("browser_batch", {"tab": 1, "actions": acts}).get("isError"), acts[:1])
            ask.assert_not_called()
        for acts in ([{"op": "batch"}], [{"op": "file_upload"}], [{"op": "login"}], [{"op": "gif", "args": {"action": "export"}}], [{"op": "x"}]):
            with self.assertRaises(browser.Failed):
                browser.check_batch({"actions": acts})
        browser.check_batch({"actions": [{"op": "click", "args": {}}, {"op": "gif", "args": {"action": "stop"}}]})
        with self.assertRaises(browser.Failed):  # o wait_for conta no limite do lado do servidor também
            browser.check_batch({"actions": [{"op": "wait_for", "args": {"text": "x"}}] * 6})
        browser.check_batch({"actions": [{"op": "wait_for", "args": {"text": "x"}}] * 5 + [{"op": "wait", "args": {"seconds": 5}}]})

    def test_caminho_por_find_e_wait_for(self):
        """Caminho conhecido num batch só: alvo por find e wait_for entre as telas chegam inteiros à extensão."""
        from jarbasd import browser_mcp
        acts = [{"tool": "browser_click", "args": {"find": "link Oportunidades"}},
                {"tool": "browser_wait_for", "args": {"url": "/oportunidades"}},
                {"tool": "browser_form_input", "args": {"find": "campo de busca", "value": "Acme"}},
                {"tool": "browser_wait_for", "args": {"text": "Carregando", "gone": True, "timeout": 5}}]
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": {"results": [], "stopped_at": None}}) as ask:
            out = browser_mcp.call_tool("browser_batch", {"tab": 7, "actions": acts})
        self.assertFalse(out.get("isError"))
        sent = ask.call_args[0][1]["actions"]
        self.assertEqual([a["op"] for a in sent], ["click", "wait_for", "form_input", "wait_for"])
        self.assertEqual(sent[0]["args"], {"find": "link Oportunidades", "tab": 7})
        self.assertEqual(sent[3]["args"], {"text": "Carregando", "gone": True, "timeout": 5, "tab": 7})
        req = {name: r for name, _, _, _, r in browser_mcp.TOOLS}
        self.assertNotIn("ref", req["browser_form_input"])  # find no lugar do ref
        self.assertNotIn("ref", req["browser_scroll_to"])
        self.assertIn("find", browser_mcp.PROPS["browser_click"])


class LoginDeNovo(unittest.TestCase):
    """A sessão pede login de novo sem repetir a URL ("?"): vale o último host em que o Jarbas entrou por ela."""

    def test_interrogacao_usa_ultimo_login_da_sessao(self):
        from jarbasd import state as state_mod
        log = state_mod.classify_mod.HOME / "decisions.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        old = log.read_text() if log.exists() else None
        try:
            log.write_text(json.dumps({"what": "login", "sessionId": "s-a", "host": "feat-x.app.localhost"}) + "\n"
                           + json.dumps({"what": "login", "sessionId": "s-b", "host": "outro.localhost"}) + "\n")
            with mock.patch.object(state_mod.browser_mod, "connected", return_value=True):
                lg = state_mod._login({"kind": "pergunta", "login": "?"}, "s-a")
                self.assertEqual(lg["host"], "feat-x.app.localhost")
                self.assertIsNone(state_mod._login({"kind": "pergunta", "login": "?"}, "s-c"))
                self.assertIsNone(state_mod._login({"kind": "pergunta", "login": ""}, "s-a"))
        finally:
            log.unlink() if old is None else log.write_text(old)


class RegrasTest(unittest.TestCase):
    """Fase 3: instruções suas. O Haiku aponta qual vale; o código confere que existe, está ligada e vale para a sessão."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import decide, regras
        self.r, self.d = regras, decide
        for f in (regras.FILE, decide.LOG):
            if f.exists():
                f.unlink()
        decide._logged = decide._auto = None
        decide._outcomes = {}
        decide._scheduled.clear()
        decide._rule_cache["key"] = None
        regras._projects.clear()
        self.t0 = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
        self.agents = [{"sessionId": "s1", "name": "n-sidebars", "status": "idle", "pid": 11, "cwd": "/p/reloaded2"},
                       {"sessionId": "s2", "name": "omnichannel", "status": "idle", "pid": 22, "cwd": "/p/omni"}]

    def tearDown(self):
        self.r.FILE.unlink(missing_ok=True)

    def add(self, onde, sombra=False, quando="a sessão trouxer Achados", faca="Analisa os achados e corrige o que der."):
        return self.r.add({"quando": quando, "faca": faca, "texto": "x", "onde": onde, "sombra": sombra}, self.agents)

    def later(self, s):
        from datetime import timedelta
        return self.t0 + timedelta(seconds=s)

    def test_onde_vale_e_worktree_entra_no_projeto(self):
        import subprocess
        root = Path(tempfile.mkdtemp()) / "repo"
        root.mkdir()
        git = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, check=True)
        git("init", "-q")
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", str(root.parent / "wt"), "-b", "feat")
        from jarbasd import scope
        real = scope.real(str(root))
        self.assertEqual(self.r.project_of(str(root / ".")), real)
        self.assertEqual(self.r.project_of(str(root.parent / "wt")), real)
        self.assertIsNone(self.r.project_of(tempfile.mkdtemp()))
        todas = self.add({"tipo": "todas"})
        proj = self.add({"tipo": "projeto", "raiz": str(root)})
        ses = self.add({"tipo": "sessao", "sessionId": "s2"})
        a1, a2 = self.agents
        self.assertEqual([x["id"] for x in self.r.for_agent(a1, project=real)], [proj["id"], todas["id"]])
        self.assertEqual([x["id"] for x in self.r.for_agent(a2, project=None)], [ses["id"], todas["id"]])
        self.r.update(todas["id"], {"ligada": False}, self.agents)
        self.assertEqual(self.r.for_agent(a2, project=None)[-1]["id"], ses["id"])  # desligada não vale
        self.assertTrue(self.r.applies(ses, {"sessionId": "novo", "pid": 22, "cwd": "/p/omni"}))  # depois de /clear
        with self.assertRaises(ValueError):
            self.add({"tipo": "sessao", "sessionId": "fechada"})
        changed = self.r.update(ses["id"], {"faca": "Outra coisa."}, self.agents)
        self.assertTrue(changed["sombra"])  # mudou o texto: volta para a sombra

    def test_rascunho_pelo_haiku(self):
        seen = {}

        def fake(text, system=None, schema=None):
            seen.update(text=text, schema=schema)
            return {"quando": " a sessão trouxer  Achados ", "faca": "Analisa os achados."}
        out = self.r.draft("Em cada vez que trouxer Achados, analisa.", caller=fake)
        self.assertEqual(out, {"quando": "a sessão trouxer Achados", "faca": "Analisa os achados."})
        self.assertEqual(seen["schema"], self.r.DRAFT_SCHEMA)
        with self.assertRaises(ValueError):
            self.r.draft("  ", caller=fake)

    def test_instrucao_entra_no_documento_e_muda_o_cache(self):
        turn = {"prompt": "p", "work": [], "text": "## Achados\n- a lista não ordena"}
        plain = classify.compose("s", turn, {})
        doc = classify.compose("s", turn, {"rules": [{"id": "r1", "quando": "trouxer Achados", "faca": "Analisa."}]})
        self.assertNotIn("INSTRUÇÕES", plain)
        self.assertIn("[r1] Quando: trouxer Achados → Faça: Analisa.", doc)

    def build(self, r, turn=None, agents=None):
        agents = agents or self.agents[:1]
        turns = {a["sessionId"]: turn or {"text": "## Achados\n- a lista não ordena", "at": "t1", "ask": None} for a in agents}
        return build_state(list_fn=lambda: agents, read_fn=lambda sid: turns[sid], classify_fn=lambda *a: r, scope=TODAS(),
                           watch_fn=lambda a: {}, signals_fn=lambda a: {})

    def test_codigo_confere_a_instrucao_apontada(self):
        rule = self.add({"tipo": "todas"})
        other = self.add({"tipo": "sessao", "sessionId": "s2"})
        r = {**fake_result("concluida"), "regra": {"id": rule["id"], "opcao": ""}}
        p = self.build(r)["pending"][0]
        self.assertEqual((p["source"], p["proposal"], p["rule"]["id"]), ("regra", rule["faca"], rule["id"]))
        for bad in ("r-nao-existe", other["id"]):  # inexistente, ou de outra sessão
            self.assertEqual(self.build({**r, "regra": {"id": bad, "opcao": ""}})["pending"], [])
        self.r.update(rule["id"], {"ligada": False}, self.agents)
        self.assertEqual(self.build(r)["pending"], [])  # desligada
        self.r.update(rule["id"], {"ligada": True}, self.agents)
        q = {**fake_result("pergunta", "Posso seguir?"), "trecho": "", "regra": {"id": rule["id"], "opcao": ""}}
        p = self.build(q, {"text": "Posso seguir?", "at": "t1", "ask": None})["pending"][0]
        self.assertEqual((p["source"], p["proposal"]), ("texto", rule["faca"]))
        ask = {"questions": [{"question": "Qual?", "options": [{"label": "Oportunidade"}, {"label": "Contato"}]}]}
        hit = self.build({**q, "regra": {"id": rule["id"], "opcao": "Contato"}}, {"text": "", "at": "t1", "ask": ask})["pending"][0]
        self.assertEqual(hit["rule"]["answer"], "Contato")
        miss = self.build({**q, "regra": {"id": rule["id"], "opcao": "Outra"}}, {"text": "", "at": "t1", "ask": ask})["pending"][0]
        self.assertNotIn("rule", miss)  # opção que não existe no diálogo: a instrução não responde

    def test_em_sombra_nao_toma_o_lugar_do_proximo_passo(self):
        from jarbasd import state
        passo = {"source": "proximo", "question": "Sigo?", "proposal": "Siga para a etapa 2", "answerable": True, "options": []}
        r = fake_result("concluida")
        sombra, ligada = self.add({"tipo": "todas"}, sombra=True), self.add({"tipo": "todas"}, faca="Analisa os achados e corrige tudo.")
        self.assertEqual(state._apply_rule(r, sombra, passo)["source"], "regra")  # em Observa nada sai sozinho: você vê a instrução
        p = state._apply_rule(r, sombra, passo, sozinho=True)
        self.assertEqual((p["source"], p["proposal"], p["rule"]["answer"]), ("proximo", "Siga para a etapa 2", sombra["faca"]))
        self.assertEqual(state._apply_rule(r, ligada, passo, sozinho=True)["source"], "regra")

    def test_seguir_o_proximo_passo_nao_prova_nem_reprova_a_instrucao(self):
        self.addCleanup(setattr, self.d, "_outcomes", self.d._outcomes)
        for i, (fonte, reply, quer) in enumerate((("proximo", "pode seguir", "neutro"), ("proximo", "Siga para a etapa 2", "neutro"),
                                                  ("proximo", "Vai: rode os testes.", "igual"), ("regra", "pode seguir", "neutro"),
                                                  ("regra", "Vai: rode os testes.", "igual"), ("regra", "não, para aí", "diferente"))):
            with mock.patch.object(self.d.sessions, "transcript_path", return_value="x"), \
                 mock.patch.object(self.d, "_reply_after", return_value=(reply, "")):
                o = self.d.outcome({"sessionId": "s1", "since": f"N{i}", "ruleId": "r1", "source": fonte, "answer": "Vai: rode os testes.", "ask": "Sigo?"})
            self.assertEqual(o["verdict"], quer, (fonte, reply))

    def test_bot_no_estado_roda_em_segundo_plano_e_a_resposta_entra_na_volta_seguinte(self):
        import threading
        from jarbasd import bots
        bots.RUNS.unlink(missing_ok=True)
        bots._runs = None
        self.addCleanup(lambda: (bots.RUNS.unlink(missing_ok=True), setattr(bots, "_runs", None), setattr(bots, "on_done", None)))
        for sombra in (False, True):
            rule = self.r.add({"quando": f"a sessão perguntar se pode commitar {sombra}", "faca": "Lê o diff.", "onde": {"tipo": "todas"},
                               "sombra": sombra, "nome": f"Revisor{int(sombra)}", "agente": {"modelo": "sonnet", "pode": ["arquivos"]}}, self.agents)
            gate, done, seen = threading.Event(), threading.Event(), {}
            bots.on_done = done.set

            def runner(rule, cwd, doc, shadow):
                seen["shadow"] = shadow
                gate.wait(5)
                return {"mensagem": "Corrige o teste quebrado e roda de novo.", "motivo": "1 teste falha", "fica_comigo": False}
            q = {**fake_result("pergunta", "Posso commitar?"), "trecho": "", "regra": {"id": rule["id"], "opcao": ""}}
            turn = {"text": "Posso commitar?", "at": f"t{sombra}", "ask": None}

            def build():
                return build_state(list_fn=lambda: self.agents[:1], read_fn=lambda sid: turn, classify_fn=lambda *a: q, scope=TODAS(),
                                   watch_fn=lambda a: {}, signals_fn=lambda a: {}, bot_fn=runner)
            first = build()
            p = first["pending"][0]
            self.assertTrue(p["rule"]["rodando"])
            self.assertEqual(p["rule"]["bot"], f"Revisor{int(sombra)}")
            self.assertEqual(self.d.proposals(first), [])  # enquanto o bot trabalha, nada sai
            gate.set()
            self.assertTrue(done.wait(5))
            second = build()
            p = second["pending"][0]
            self.assertEqual(p["rule"]["answer"], "Corrige o teste quebrado e roda de novo.")
            self.assertEqual(seen["shadow"], sombra)
            out = self.d.proposals(second)
            self.assertEqual(len(out), 1)
            self.assertIn("Corrige o teste quebrado", json.dumps(out, ensure_ascii=False))

    def item(self, rule, sid="s1", question="Instrução sua: a sessão trouxer Achados", answer=None):
        return {"sessionId": sid, "name": "n-sidebars", "since": "T1", "source": "regra", "answerable": True, "options": [],
                "question": question, "proposal": rule["faca"],
                "rule": {"id": rule["id"], "quando": rule["quando"], "faca": rule["faca"], "answer": answer or rule["faca"]}}

    def st(self, p, auto=True):
        return {"pending": [p], "sessions": [{"sessionId": p["sessionId"], "auto": auto}]}

    def test_so_manda_ligada_fora_da_sombra_em_age(self):
        shadow = self.add({"tipo": "todas"}, sombra=True)
        self.assertEqual(self.d.schedule(self.st(self.item(shadow)), now=self.t0), [])
        self.assertEqual(self.d.record(self.st(self.item(shadow)), now=self.t0)[0]["ruleId"], shadow["id"])  # em sombra só registra
        self.d._scheduled.clear()
        on = self.add({"tipo": "todas"}, faca="Analisa os achados e corrige tudo.")  # igual à anterior seria recusada
        self.assertEqual(self.d.schedule(self.st(self.item(on), auto=False), now=self.later(120)), [])  # Avisa
        p = self.item(on)
        self.d.schedule(self.st(p), now=self.t0)
        self.assertEqual(p["autoAnswer"], on["faca"])
        due = self.d.schedule(self.st(self.item(on)), now=self.later(61))
        sent = []
        row = self.d.answer_auto(due[0], list_fn=lambda: [{"sessionId": "s1", "status": "idle"}],
                                 send_fn=lambda item, ag, text=None, label=None, auto=False: sent.append(text))
        self.assertEqual((row["what"], row["ruleId"], sent), ("regra", on["id"], [on["faca"] + self.d.NUDGE_GUARD]))

    def test_travas(self):
        on = self.add({"tipo": "todas"})
        p = self.item(on, question="Posso commitar e dar push?")
        self.d.schedule(self.st(p), now=self.t0)
        self.assertEqual(p["autoHeld"], "a instrução toca em algo que é seu")
        self.d.LOG.write_text(json.dumps({"mode": "auto", "sessionId": "s1", "ruleId": on["id"], "what": "regra", "ok": True,
                                          "at": self.t0.isoformat()}) + "\n")
        self.d._auto = None
        p = {**self.item(on), "since": "T2"}
        self.d.schedule(self.st(p), now=self.t0)
        self.assertIn("já foi usada", p["autoHeld"])  # não manda a mesma instrução duas paradas seguidas

    def test_tres_iguais_saem_da_sombra(self):
        rule = self.add({"tipo": "todas"}, sombra=True)
        rows = [{"mode": "sombra", "sessionId": "s1", "since": f"T{i}", "ruleId": rule["id"], "answer": rule["faca"]} for i in range(3)]
        self.d.LOG.write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.d._outcomes = {f"s1|T{i}": {"reply": rule["faca"], "verdict": "igual"} for i in range(2)}
        self.assertEqual(self.d.promote_rules(), [])
        self.d._outcomes["s1|T2"] = {"reply": rule["faca"], "verdict": "igual"}
        self.d._rule_cache["key"] = None
        self.assertEqual(self.d.promote_rules(), [rule["id"]])
        self.assertFalse(self.r.get(rule["id"])["sombra"])

    def _shadow(self, rule, n, verdict="igual", start=0):
        rows = [{"mode": "sombra", "sessionId": "s1", "since": f"T{i}", "ruleId": rule["id"], "answer": rule["faca"],
                 "at": f"2026-12-1{i % 10}T10:00:00Z"} for i in range(start, start + n)]
        with open(self.d.LOG, "a") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        self.d._outcomes = {**(self.d._outcomes or {}),
                            **{f"s1|T{i}": {"reply": "x", "verdict": verdict} for i in range(start, start + n)}}
        self.d._rule_cache["key"] = None

    def test_vida_fica_na_instrucao_quando_o_log_some(self):
        rule = self.add({"tipo": "todas"}, sombra=True)
        self._shadow(rule, 2)
        self.assertEqual(self.d.rule_stats()[rule["id"]]["iguais"], 2)
        self.d._rule_cache["key"] = None
        self.assertEqual(self.d.rule_stats()[rule["id"]]["iguais"], 2)  # contar de novo não soma
        self.d.LOG.unlink()  # o apagão de 16/12
        self.d._rule_cache["key"] = None
        st = self.d.rule_stats()[rule["id"]]
        self.assertEqual((st["iguais"], st["casou"]), (2, "2026-12-11T10:00:00Z"))
        self._shadow(rule, 1, start=5)
        self.assertEqual(self.d.promote_rules(), [rule["id"]])

    def test_texto_novo_guarda_versao_e_recomeca_a_prova(self):
        rule = self.add({"tipo": "todas"}, sombra=True)
        self._shadow(rule, 2)
        self.d.rule_stats()
        self.r.update(rule["id"], {"quando": rule["quando"], "faca": "Outro texto."}, [])
        r = self.r.get(rule["id"])
        self.assertEqual((r["versoes"][-1]["faca"], r["versoes"][-1]["iguais"]), (rule["faca"], 2))
        self.d._rule_cache["key"] = None
        self.assertEqual(self.d.rule_stats()[rule["id"]]["iguais"], 0)  # as 2 antigas não voltam a contar
        for i in range(12):
            self.r.update(rule["id"], {"quando": rule["quando"], "faca": f"Texto {i}."}, [])
        self.assertEqual(len(self.r.get(rule["id"])["versoes"]), self.r.KEEP_VERSIONS)

    def test_criada_pelo_jarbas_espera_seu_toque(self):
        rule = self.r.add({"quando": "a sessão pedir X", "faca": "Faz X.", "onde": {"tipo": "todas"}}, [], origem="jarbas")
        self.assertEqual((rule["origem"], rule["sombra"]), ("jarbas", True))
        self._shadow(rule, 3)
        self.assertEqual(self.d.promote_rules(), [])
        self.assertTrue(self.r.get(rule["id"])["sombra"])
        mine = self.r.add({"quando": "a sessão pedir Y", "faca": "Faz Y.", "onde": {"tipo": "todas"}, "origem": "jarbas"}, [])
        self.assertEqual(mine["origem"], "voce")  # origem nunca vem do pedido do app


class AprenderTest(unittest.TestCase):
    """Aprender com você: o Sonnet aponta padrões pelos números; o código conta, confere o projeto e barra o risco."""

    def setUp(self):
        from datetime import datetime, timezone
        from jarbasd import aprender, regras
        self.a, self.r = aprender, regras
        self.tmp = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(aprender, "FILE", self.tmp / "sugestoes.json"),
                        mock.patch.object(aprender, "STOPS", self.tmp / "paradas.jsonl"),
                        mock.patch.object(regras, "FILE", self.tmp / "regras.json")]
        for p in self.patches:
            p.start()
        regras._projects.clear()
        self.now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
        rows = []
        for i, (cwd, reply, days) in enumerate([
                ("/p/a", "faz loop de validação com frontend-design", 1), ("/p/b", "faz loop de validacao com frontend-design", 2),
                ("/p/c", "faz loop de validação usando a skill frontend-design", 3), ("/p/omni", "veja se logou no claude in chrome", 1),
                ("/p/omni", "veja se logou, deixa aberto no claude in chrome", 2), ("/p/omni", "veja se logou no chrome", 4),
                ("/p/a", "continua", 1), ("/p/a", "sim", 1), ("/p/a", "pode fazer o commit e o push agora", 1),
                ("/p/a", "faz loop de validação com frontend-design", 40)]):
            rows.append({"sessionId": f"x{i}", "cwd": cwd, "ask": "Terminei. Quer que eu siga?", "reply": reply,
                         "kind": "instrucao", "jarbas": False,
                         "at": (self.now - __import__("datetime").timedelta(days=days)).isoformat()})
        rows.append({**rows[0], "jarbas": True})
        (self.tmp / "paradas.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
        self.projects = {"/p/a": "/r/a", "/p/b": "/r/b", "/p/c": "/r/c", "/p/omni": "/r/omni"}
        self.pp = mock.patch.object(regras, "project_of", lambda cwd, now=None: self.projects.get(cwd))
        self.pp.start()

    def tearDown(self):
        self.pp.stop()
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_with(self, found, days=14):
        """found: ids como palavra-chave ("loop", "logou") viram os números [n] que o prompt deu a essas respostas."""
        import re
        seen = {}

        def caller(prompt, system, schema, model, timeout):
            seen.update(prompt=prompt, model=model)
            nums = lambda word: [int(n) for n, r in re.findall(r"\[(\d+)\][^\n]*\n    você: ([^\n]*)", prompt) if word in r]
            return {"sugestoes": [{**f, "ids": [i for w in f["ids"] for i in (nums(w) if isinstance(w, str) else [w])]} for f in found]}
        return self.a.learn(days, caller=caller, now=self.now, mine=False), seen

    def test_sugestao_aceita_duas_vezes_nao_duplica(self):
        self.a._save({"sugestoes": [{"id": "s1", "quando": "q", "faca": "f", "onde": {"tipo": "todas"}}]})
        self.assertTrue(self.a.has("s1"))
        body = {"quando": "q", "faca": "f", "onde": {"tipo": "todas"}, "sugestao": "s1"}
        self.r.add(body, [])
        self.a.drop("s1", dismiss=False)
        self.assertFalse(self.a.has("s1"))  # o servidor recusa o 2º toque por aqui
        with self.assertRaises(ValueError):
            self.r.add(body, [])  # e a instrução igual também
        self.assertEqual(len(self.r.load()), 1)

    def test_filtra_periodo_curtas_risco_e_jarbas(self):
        data, seen = self.run_with([])
        self.assertEqual(data["lidas"], 6)   # 9 suas no período, menos 2 curtas e 1 de commit/push
        self.assertEqual(data["curtas"], 2)
        self.assertEqual(seen["model"], "sonnet")
        self.assertNotIn("commit", seen["prompt"])
        self.assertNotIn("[7]", seen["prompt"])

    def test_codigo_confere_ids_projeto_e_risco(self):
        data, _ = self.run_with([
            {"quando": "a sessão terminar uma tela", "faca": "Faz um loop de validação com frontend-design.", "onde": "todas", "ids": ["loop", 99]},
            {"quando": "pedir login", "faca": "Veja se logou; se não, deixa aberto no Claude in Chrome.", "onde": "projeto", "projeto": "omni", "ids": ["logou"]},
            {"quando": "x", "faca": "Só duas vezes.", "onde": "todas", "ids": [1, 2, 2]},
            {"quando": "y", "faca": "Projeto errado.", "onde": "projeto", "projeto": "a", "ids": ["logou"]},
            {"quando": "z", "faca": "Faz o deploy em produção.", "onde": "todas", "ids": ["loop"]},
        ])
        sugs = data["sugestoes"]
        self.assertEqual([s["faca"][:10] for s in sugs], ["Faz um loo", "Veja se lo"])
        self.assertEqual(sugs[0]["vezes"], 3)  # o 99 não existe
        self.assertEqual(sugs[0]["projetos"], ["a", "b", "c"])
        self.assertEqual(sugs[1]["onde"], {"tipo": "projeto", "raiz": "/r/omni", "nome": "omni"})
        self.assertEqual(len(sugs[1]["exemplos"]), 3)

    def test_sugerir_bot_agrupa_casos_e_instrucoes(self):
        import re
        solta = self.r.add({"quando": "a sessão subir o servidor", "faca": "Abre a tela e confere.", "onde": {"tipo": "todas"}}, [])

        def caller(prompt, system, schema, model, timeout):
            self.assertIn("Junte no MESMO bot", system)
            self.assertIn(f"[{solta['id']}] Quando a sessão subir o servidor", prompt)
            nums = lambda word: [int(n) for n, r in re.findall(r"\[(\d+)\][^\n]*\n    você: ([^\n]*)", prompt) if word in r]
            base = {"titulo": "Valida a entrega", "proposito": "Conferir antes de eu olhar.", "modelo": "sonnet", "onde": "todas"}
            return {"bots": [
                {**base, "nome": "Validador", "pode": ["arquivos", "navegador", "editar"], "assumir": [solta["id"], "rnaoexiste"],
                 "casos": [{"quando": "a sessão terminar uma tela", "faca": "Roda o loop de validação com frontend-design.", "ids": nums("loop")},
                           {"quando": "a sessão perguntar se já entrou no Chrome", "faca": "Confere se logou no Chrome.", "ids": nums("logou")[:2]},
                           {"quando": "a sessão terminar", "faca": "Faz o deploy em produção.", "ids": nums("loop")},
                           {"quando": "x", "faca": "Só uma vez.", "ids": nums("logou")[:1]}]},
                {**base, "nome": "validador", "pode": [], "assumir": [], "casos": [{"quando": "q", "faca": "Outro.", "ids": nums("loop")}]},
                {**base, "nome": "Tem Espaço", "pode": [], "assumir": [], "casos": [{"quando": "q", "faca": "Nome ruim.", "ids": nums("loop")}]},
                {**base, "nome": "Pouco", "pode": [], "assumir": [], "casos": [{"quando": "q", "faca": "Pouco.", "ids": nums("logou")[:2]}]}]}
        got = self.a.learn_bots(14, caller=caller, now=self.now, mine=False)["sugestoes"]
        self.assertEqual([b["nome"] for b in got], ["Validador"])  # mesmo nome, nome inválido e poucas paradas ficam de fora
        b = got[0]
        self.assertEqual([c["faca"] for c in b["casos"]], ["Roda o loop de validação com frontend-design.", "Confere se logou no Chrome."])
        self.assertEqual(([c["vezes"] for c in b["casos"]], b["vezes"]), ([3, 2], 5))
        self.assertEqual([t["id"] for t in b["assumir"]], [solta["id"]])
        self.assertEqual(b["agente"], {"modelo": "sonnet", "pode": ["arquivos", "navegador"]})  # editar não vem
        self.assertTrue(self.a.has(b["id"]))
        self.assertTrue(self.a.drop(b["id"]))
        again = self.a.learn_bots(14, caller=caller, now=self.now, mine=False)["sugestoes"]
        self.assertNotIn(b["id"], [x["id"] for x in again])  # descartado não volta

    def test_rascunho_de_bot_com_ia(self):
        from jarbasd import botia, skills
        d = self.tmp / "skills"
        (d / "impeccable").mkdir(parents=True)
        (d / "impeccable" / "SKILL.md").write_text("---\ndescription: Design de interface\n---\ncorpo")
        solta = self.r.add({"quando": "a sessão propuser mudança de layout", "faca": "Faz o mockup primeiro.", "onde": {"tipo": "todas"}}, [])
        self.r.add_bot({"bot": {"nome": "Revisor"}, "casos": [{"quando": "q", "faca": "f"}]}, [])

        def caller(prompt, system, schema, model, timeout):
            self.assertEqual(model, "sonnet")
            self.assertIn("- impeccable: Design de interface", prompt)
            self.assertIn(f"[{solta['id']}]", prompt)
            return {"nome": "Designer", "titulo": "Revisa tela", "proposito": "Comparar a tela com o mockup.", "modelo": "sonnet",
                    "pode": ["arquivos", "navegador", "editar"], "skills": ["impeccable", "naoexiste"], "assumir": [solta["id"], "rx"],
                    "casos": [{"quando": "Quando a sessão terminar uma tela", "faca": "Compara com o mockup."},
                              {"quando": "a sessão terminar", "faca": "Dá git push."}]}
        with mock.patch.object(skills, "DIR", d):
            out = botia.draft_bot("Quando terminar uma tela, comparar com o mockup.", caller=caller)
            self.assertEqual((out["nome"], out["skills"], out["agente"]["pode"]), ("Designer", ["impeccable"], ["arquivos", "navegador"]))
            self.assertEqual(out["casos"], [{"quando": "a sessão terminar uma tela", "faca": "Compara com o mockup."}])
            self.assertEqual([t["id"] for t in out["assumir"]], [solta["id"]])
            taken = botia.check_draft({"nome": "revisor", "casos": []}, self.r.load(), self.r.bots())
            self.assertEqual(taken["nome"], "")  # nome já usado: você dá outro
            with self.assertRaises(ValueError):
                botia.draft_bot("   ", caller=caller)

            def pick(prompt, system, schema):
                return {"instaladas": ["impeccable", "naoexiste"], "busca": "ui review"}
            fake = json.dumps({"skills": [
                {"source": "dono/repo", "skillId": "ui-review", "installs": 50},
                {"source": "spam.surge.sh", "skillId": "x", "installs": 9999},
                {"source": "dono/repo", "skillId": "impeccable", "installs": 5}]}).encode()
            asked = []
            got = botia.suggest_skills({"titulo": "Revisa tela", "proposito": "p", "casos": []}, caller=pick,
                                       opener=lambda req: asked.append(req.full_url) or fake)
        self.assertEqual([s["nome"] for s in got["instaladas"]], ["impeccable"])
        self.assertEqual(got["online"], [{"nome": "ui-review", "fonte": "dono/repo", "instalacoes": 50,
                                          "comando": "npx skills add dono/repo@ui-review -g -y", "url": "https://skills.sh/dono/repo/ui-review"}])
        self.assertEqual(asked, ["https://skills.sh/api/search?q=ui%20review"])

    def test_descartada_e_existente_nao_voltam(self):
        found = [{"quando": "a", "faca": "Faz um loop de validação com frontend-design.", "onde": "todas", "ids": ["loop"]}]
        data, _ = self.run_with(found)
        sid = data["sugestoes"][0]["id"]
        self.assertTrue(self.a.drop(sid))
        self.assertEqual(self.run_with(found)[0]["sugestoes"], [])
        self.a.FILE.unlink()
        self.r.add({"quando": "a", "faca": "Faz um loop de validação com frontend-design!", "onde": {"tipo": "todas"}}, [])
        self.assertEqual(self.run_with(found)[0]["sugestoes"], [])

    def test_descartada_durante_a_leitura_nao_volta(self):
        found = [{"quando": "a", "faca": "Faz um loop de validação com frontend-design.", "onde": "todas", "ids": ["loop"]}]
        sid = self.run_with(found)[0]["sugestoes"][0]["id"]
        real = self.a.learn

        def learn_dropping(days, caller, **kw):  # você descarta enquanto o Sonnet lê
            def slow(*a, **k):
                self.assertTrue(self.a.drop(sid))
                return caller(*a, **k)
            return real(days, caller=slow, **kw)
        self.a.learn = learn_dropping
        try:
            self.assertEqual(self.run_with(found)[0]["sugestoes"], [])
        finally:
            self.a.learn = real
        self.assertFalse(self.a.drop(sid))  # descartar de novo não quebra: o servidor responde ok

    def test_status_e_dias_validos(self):
        self.assertEqual(self.a.status(), {"sugestoes": [], "bots": {"sugestoes": []}})
        with self.assertRaises(ValueError):
            self.a.start(10)


class BrowserMcpParidadeTest(unittest.TestCase):
    """Rodada 2, sprint 2: aliases da Claude in Chrome e parâmetros novos (despacho, sem rede)."""

    def setUp(self):
        from jarbasd import browser, browser_mcp
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch.object(browser, "HOME", self.tmp / "home")
        p.start()
        self.addCleanup(p.stop)
        browser_mcp._last_shot.clear()

    def sent(self, name, args, data=None):
        from jarbasd import browser_mcp
        with mock.patch.object(browser_mcp, "_ask", return_value={"data": data or {}}) as ask:
            res = browser_mcp.call_tool(name, args)
        return res, ask

    def test_eval_text_e_expression(self):
        res, ask = self.sent("browser_eval", {"tab": 1, "text": "1+1"})
        ask.assert_called_once_with("eval", {"tab": 1, "text": "1+1"})
        _, ask = self.sent("browser_eval", {"tab": 1, "expression": "document.title"})
        ask.assert_called_once_with("eval", {"tab": 1, "text": "document.title"})
        _, ask = self.sent("browser_eval", {"tab": 1, "js": "return 1"})
        ask.assert_called_once_with("eval", {"tab": 1, "js": "return 1"})
        from jarbasd import browser_mcp
        with mock.patch.object(browser_mcp, "_ask") as ask:
            self.assertTrue(browser_mcp.call_tool("browser_eval", {"tab": 1}).get("isError"))
            ask.assert_not_called()

    def test_ref_n_vira_en(self):
        _, ask = self.sent("browser_click", {"tab": 1, "ref": "ref_3"})
        ask.assert_called_once_with("click", {"tab": 1, "ref": "e3"})
        _, ask = self.sent("browser_drag", {"tab": 1, "ref": "ref_1", "to_ref": "REF_12"})
        ask.assert_called_once_with("drag", {"tab": 1, "ref": "e1", "to_ref": "e12"})
        _, ask = self.sent("browser_click", {"tab": 1, "ref": "foo_3"})
        ask.assert_called_once_with("click", {"tab": 1, "ref": "foo_3"})

    def test_coordinate_duration_summary(self):
        _, ask = self.sent("browser_click", {"tab": 1, "coordinate": [10, 20], "action_summary": "Clicar no botão\n"})
        ask.assert_called_once_with("click", {"tab": 1, "x": 10, "y": 20, "action_summary": "Clicar no botão"})
        _, ask = self.sent("browser_hover", {"tab": 1, "coordinate": [1, 2]})
        ask.assert_called_once_with("hover", {"tab": 1, "x": 1, "y": 2})
        _, ask = self.sent("browser_drag", {"tab": 1, "start_coordinate": [1, 2], "coordinate": [3, 4]})
        ask.assert_called_once_with("drag", {"tab": 1, "x": 1, "y": 2, "to_x": 3, "to_y": 4})
        _, ask = self.sent("browser_click", {"tab": 1, "x": 5, "y": 6, "coordinate": [9, 9]})
        ask.assert_called_once_with("click", {"tab": 1, "x": 5, "y": 6})
        _, ask = self.sent("browser_wait", {"duration": 2})
        ask.assert_called_once_with("wait", {"seconds": 2})
        _, ask = self.sent("browser_click", {"tab": 1, "ref": "e1", "action_summary": "x" * 200})
        self.assertEqual(len(ask.call_args[0][1]["action_summary"]), 80)

    def test_schema_aliases(self):
        from jarbasd import browser_mcp
        t = {x["name"]: x["inputSchema"]["properties"] for x in browser_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
        for name, props in t.items():
            self.assertIn("action_summary", props, name)
        self.assertIn("coordinate", t["browser_click"])
        self.assertIn("mesmo que x,y", t["browser_click"]["coordinate"]["description"])
        self.assertIn("start_coordinate", t["browser_drag"])
        self.assertIn("duration", t["browser_wait"])
        self.assertIn("create_if_empty", t["browser_tabs"])
        self.assertIn("save_to_disk", t["browser_screenshot"])
        self.assertIn("start_recording", t["browser_gif"]["action"]["enum"])
        self.assertIn("options", t["browser_gif"])

    def test_gif_nomes_da_claude_in_chrome(self):
        _, ask = self.sent("browser_gif", {"tab": 1, "action": "start_recording"})
        ask.assert_called_once_with("gif", {"tab": 1, "action": "start"})
        _, ask = self.sent("browser_gif", {"tab": 1, "action": "stop_recording"})
        ask.assert_called_once_with("gif", {"tab": 1, "action": "stop"})

    def test_tabs_create_if_empty_e_navigate_back(self):
        _, ask = self.sent("browser_tabs", {"create_if_empty": True})
        ask.assert_called_once_with("tabs", {"create_if_empty": True})
        _, ask = self.sent("browser_navigate", {"tab": 1, "url": "back"})
        ask.assert_called_once_with("navigate", {"tab": 1, "url": "back"})

    def test_screenshot_save_to_disk(self):
        import base64
        from jarbasd import browser_mcp
        b64 = base64.b64encode(b"\xff\xd8\xff\xe0fake").decode()
        data = {"image": b64, "mime": "image/jpeg", "viewport": [800, 600], "dpr": 1}
        res, _ = self.sent("browser_screenshot", {"tab": 7, "save_to_disk": True}, data)
        txt = res["content"][-1]["text"]
        path = Path(txt.split("salvo em ", 1)[1])
        self.assertTrue(path.is_absolute() and path.exists())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.read_bytes()[:2], b"\xff\xd8")
        res, _ = self.sent("browser_screenshot", {"tab": 7}, data)
        self.assertEqual([c["type"] for c in res["content"]], ["image", "text"])
        self.assertNotIn("salvo", res["content"][-1]["text"])

    def test_batch_name_input(self):
        from jarbasd import browser_mcp
        reply = {"data": {"results": [{"ok": True, "data": {}}] * 3, "stopped_at": None}}
        old = [{"tool": "browser_click", "args": {"ref": "e1"}}, {"tool": "browser_wait", "args": {"seconds": 1}}, {"tool": "browser_find", "args": {"query": "x"}}]
        new = [{"name": "click", "input": {"ref": "ref_1"}}, {"name": "wait", "input": {"duration": 1}}, {"name": "find", "input": {"query": "x"}}]
        sent = []
        for acts in (old, new):
            with mock.patch.object(browser_mcp, "_ask", return_value=reply) as ask:
                browser_mcp.call_tool("browser_batch", {"tab": 4, "actions": acts})
            sent.append(ask.call_args[0][1])
        self.assertEqual(sent[0], sent[1])
        for bad in ("computer", "javascript_tool", "batch"):
            with mock.patch.object(browser_mcp, "_ask") as ask:
                self.assertTrue(browser_mcp.call_tool("browser_batch", {"actions": [{"name": bad, "input": {}}]}).get("isError"))
                ask.assert_not_called()

    def test_gif_options(self):
        from jarbasd import browser_mcp
        flags, cores = browser_mcp.gif_options(None)
        self.assertEqual((flags["showDragPaths"], flags["showWatermark"], cores), (False, False, 128))
        flags, _ = browser_mcp.gif_options({"showActionLabels": False})
        self.assertTrue(flags["showDragPaths"] and flags["showWatermark"] and not flags["showActionLabels"])
        self.assertEqual(browser_mcp.gif_options({"quality": 1})[1], 256)
        self.assertEqual(browser_mcp.gif_options({"quality": 30})[1], 16)
        for bad in ({"quality": 31}, {"showWatermark": "sim"}, "x"):
            with self.assertRaises(ValueError):
                browser_mcp.gif_options(bad)

    def test_gif_build_opcoes(self):
        import base64
        import io
        from PIL import Image
        from jarbasd import browser_mcp
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), (240, 240, 240)).save(buf, "JPEG")
        img = base64.b64encode(buf.getvalue()).decode()
        frames = [{"image": img, "meta": {"label": "a", "vw": 400}},
                  {"image": img, "meta": {"label": "drag", "from": [50, 50], "at": [300, 200], "vw": 400}}]
        sizes = {}
        for key, opts in (("legado", None), ("sem_rotulo", {"showActionLabels": False}), ("tudo", {}), ("q", {"quality": 30})):
            path, size = browser_mcp.build_gif(frames, key + ".gif", opts)
            sizes[key] = size
        self.assertNotEqual(sizes["legado"], sizes["sem_rotulo"])
        self.assertNotEqual(sizes["legado"], sizes["tudo"])  # seta de arrasto e marca
        with mock.patch.object(browser_mcp, "_ask") as ask:
            self.assertTrue(browser_mcp.call_tool("browser_gif", {"tab": 1, "action": "export", "options": {"quality": 99}}).get("isError"))
            ask.assert_not_called()

    def test_upload_image_por_coordenada(self):
        import base64
        from jarbasd import browser_mcp
        data = {"image": base64.b64encode(b"\xff\xd8x").decode(), "mime": "image/jpeg"}
        self.sent("browser_screenshot", {"tab": 9}, data)
        _, ask = self.sent("browser_upload_image", {"tab": 9, "coordinate": [30, 40]})
        op, args = ask.call_args[0]
        self.assertEqual(op, "file_upload")
        self.assertEqual((args["x"], args["y"]), (30, 40))
        self.assertEqual(len(args["paths"]), 1)
        with mock.patch.object(browser_mcp, "_ask") as ask:
            self.assertTrue(browser_mcp.call_tool("browser_upload_image", {"tab": 9}).get("isError"))
            ask.assert_not_called()


def test_one_line_tira_markdown_do_meio():
    from jarbasd.state import _one_line
    assert _one_line("Feito.\n**C19a-1:** a resposta do `Testar` some") == "C19a-1: a resposta do Testar some"
    assert _one_line("## Título\n- item __forte__") == "item forte"


class ReevalNoteTest(unittest.TestCase):
    def test_diz_o_que_o_jarbas_fez(self):
        from jarbasd import server
        sess = [{"sessionId": "a", "state": "parada", "line": "tela pronta", "auto": True}]
        self.assertEqual(server._reeval_note({"sessions": sess, "pending": []}, "a"),
                         "Reli: parada · tela pronta. Nada para responder agora.")
        p = {"sessionId": "a", "question": "Retomo o loop?", "autoAnswer": "Sim, retoma o loop"}
        self.assertEqual(server._reeval_note({"sessions": sess, "pending": [p]}, "a"), "Reli e vou responder: “Sim, retoma o loop”.")
        p = {"sessionId": "a", "question": "Posso commitar?", "autoHeld": "toca em algo que é seu"}
        self.assertEqual(server._reeval_note({"sessions": sess, "pending": [p]}, "a"),
                         "Reli: “Posso commitar?”. Fica com você: toca em algo que é seu.")


class EnderecoTest(unittest.TestCase):
    def test_jarbas_url_manda_sozinho(self):
        from jarbasd import endereco
        with mock.patch.dict(os.environ, {"JARBAS_URL": "http://127.0.0.1:4799/"}):
            self.assertEqual(endereco.candidates(), ["http://127.0.0.1:4799"])
        with mock.patch.dict(os.environ, {"JARBAS_URL": ""}):
            self.assertEqual(endereco.candidates(), ["http://jarbas.localhost", f"http://127.0.0.1:{endereco.PORT}"])

    def test_fora_do_ar_devolve_o_primeiro_para_o_erro(self):
        from jarbasd import endereco
        endereco._cache.update(url=None, at=0.0)
        with mock.patch.object(endereco, "responde", return_value=False), mock.patch.dict(os.environ, {"JARBAS_URL": ""}):
            self.assertIsNone(endereco.achar())
            self.assertEqual(endereco.base(), "http://jarbas.localhost")
        with mock.patch.object(endereco, "responde", side_effect=lambda u, timeout=2.0: u.startswith("http://127.0.0.1")), mock.patch.dict(os.environ, {"JARBAS_URL": ""}):
            self.assertEqual(endereco.base(), f"http://127.0.0.1:{endereco.PORT}")


class TerminalPainelMortoTest(unittest.TestCase):
    """Painel tmux morto guarda o tty antigo e o macOS reusa o número: não pode virar o terminal de outra sessão."""

    def _fake(self, outs):
        import subprocess
        from jarbasd import terminal

        def run(args, timeout=10):
            key = next(k for k in outs if k in args)
            return subprocess.CompletedProcess(args, 0, outs[key], "")
        return mock.patch.object(terminal, "_run", side_effect=run)

    def test_find_pula_painel_morto(self):
        from jarbasd import terminal
        outs = {"block": '{"blocks": []}', "ps": "ttys014\n", "list-panes": "%64 1 /dev/ttys014\n%70 0 /dev/ttys014\n"}
        with self._fake(outs):
            self.assertEqual(terminal.find(90077), ("tmux", "%70"))
        outs["list-panes"] = "%64 1 /dev/ttys014\n"
        with self._fake(outs):
            self.assertIsNone(terminal.find(90077))

    def test_foreground_de_painel_morto_e_none(self):
        from jarbasd import terminal
        with self._fake({"display-message": "1 /dev/ttys014\n", "ps": "90077 S+ claude\n"}):
            self.assertIsNone(terminal.foreground_pid(("tmux", "%64")))
        with self._fake({"display-message": "0 /dev/ttys014\n", "ps": "90077 S+ claude\n"}):
            self.assertEqual(terminal.foreground_pid(("tmux", "%64")), 90077)


class FakeDialog:
    """O diálogo de opções do Claude Code como testado no terminal (20/12): abas por pergunta e revisão; uma pergunta de
    várias respostas fecha num "Submit"; o número marca (várias) ou escolhe e segue (uma); a resposta escrita é a última."""

    def __init__(self, qs, broken=False):
        self.qs, self.tab, self.broken = qs, 0, broken
        self.marked = [set() for _ in qs]
        self.text = ["" for _ in qs]
        self.typing = False
        self.cursor = 1
        self.sent = None

    def _done(self):
        self.sent = {q["question"]: ", ".join([o for i, o in enumerate(q["labels"], 1) if i in self.marked[k]] + ([self.text[k]] if self.text[k] else []))
                     for k, q in enumerate(self.qs)}

    def _advance(self):
        if len(self.qs) == 1:
            self._done()
        else:
            self.tab += 1

    def screen(self, _t=None):
        if self.sent is not None:
            return "❯ \n"
        out = ["  Ask  " + "  ".join(q["header"] for q in self.qs)]
        if self.tab == len(self.qs):
            out += [f"  {q['header']}:  " + ", ".join([o for i, o in enumerate(q["labels"], 1) if i in self.marked[k]] + ([self.text[k]] if self.text[k] else []))
                    for k, q in enumerate(self.qs)]
            return "\n".join(out + ["  ❯ 1. Submit answers", "    2. Cancel"])
        q, k = self.qs[self.tab], self.tab
        out.append("  " + q["question"])
        other = len(q["labels"]) + 1
        for i, lb in enumerate(q["labels"] + [self.text[k] or "Type something else"], 1):
            box = ("[✔] " if i in self.marked[k] else "[ ] ") if q["multi"] else ""
            out.append(("  ❯ " if self.cursor == i else "    ") + f"{i}. {box}{lb}")
        if q["multi"]:
            out.append(("  ❯    " if self.cursor == other + 1 else "       ") + ("Submit" if len(self.qs) == 1 else "Next"))
        return "\n".join(out)

    def type(self, _t, s):
        if self.tab == len(self.qs):
            if s == "1":
                self._done()
            return
        q, k = self.qs[self.tab], self.tab
        other = len(q["labels"]) + 1
        if self.typing:
            self.text[k] += s
            return
        n = int(s)
        if n == other:
            self.typing, self.cursor = True, other
            if q["multi"]:
                self.marked[k].add(other)
            return
        if q["multi"]:
            if not self.broken:
                self.marked[k] ^= {n}
        else:
            self.marked[k] = {n}
            self._advance()

    def press(self, _t, key):
        q = self.qs[min(self.tab, len(self.qs) - 1)]
        other = len(q["labels"]) + 1
        if key == "right":
            self.tab += 1
            self.cursor = 1
        elif key == "down":
            self.cursor += 1
        elif key == "enter":
            if self.typing:
                self.typing = False
                if q["multi"]:
                    self.cursor = other + 1
                else:
                    self._advance()
            elif q["multi"] and self.cursor == other + 1:
                self._advance()


class DialogoTest(unittest.TestCase):
    QS = [{"question": "Which fruits?", "header": "Fruits", "multiSelect": True,
           "options": [{"label": "Apple"}, {"label": "Banana (Recommended)"}, {"label": "Cherry"}]},
          {"question": "Which color?", "header": "Color", "options": [{"label": "Red (Recommended)"}, {"label": "Blue"}]}]

    def _item(self, qs):
        from jarbasd import state
        return {"sessionId": "s", "since": "t", "name": "x", **state._from_ask({"questions": qs}, {})}

    def _run(self, item, answers, broken=False):
        from jarbasd import answer, terminal
        d = FakeDialog([{"question": q["question"], "header": q["header"], "multi": q["multi"], "labels": [o["raw"] for o in q["options"]]}
                        for q in answer._questions(item)], broken=broken)
        with mock.patch.object(terminal, "screen", d.screen), mock.patch.object(terminal, "type_text", d.type), \
             mock.patch.object(terminal, "press", d.press), mock.patch.object(answer.time, "sleep"):
            try:
                answer._type_dialog(("tmux", "%1"), answer._dialog_answers(item, answers))
            except answer.Refused:
                pass
        return d.sent

    def test_le_o_dialogo_inteiro(self):
        item = self._item(self.QS)
        self.assertTrue(item["answerable"])
        self.assertEqual([q["multi"] for q in item["questions"]], [True, False])
        self.assertEqual([o["label"] for o in item["questions"][0]["options"] if o["recommended"]], ["Banana"])
        so = self._item(self.QS[1:])
        self.assertNotIn("questions", so)  # escolha única sozinha: o cartão de sempre

    def test_duas_perguntas_com_escrita(self):
        sent = self._run(self._item(self.QS), [{"labels": ["Apple", "Cherry"]}, {"text": "Verde"}])
        self.assertEqual(sent, {"Which fruits?": "Apple, Cherry", "Which color?": "Verde"})

    def test_uma_pergunta_varias_respostas_e_escrita(self):
        sent = self._run(self._item(self.QS[:1]), [{"labels": ["Banana"], "text": "Kiwi"}])
        self.assertEqual(sent, {"Which fruits?": "Banana (Recommended), Kiwi"})

    def test_escrita_na_escolha_unica(self):
        sent = self._run(self._item(self.QS[1:]), [{"text": "Verde"}])
        self.assertEqual(sent, {"Which color?": "Verde"})

    def test_caixa_que_nao_marcou_nao_envia(self):
        self.assertIsNone(self._run(self._item(self.QS), [{"labels": ["Apple"]}, {"labels": ["Blue"]}], broken=True))

    def test_resposta_incompleta_recusa(self):
        from jarbasd import answer
        item = self._item(self.QS)
        for bad in ([{"labels": ["Apple"]}], [{"labels": []}, {"labels": ["Red"]}], [{"labels": ["Apple"]}, {"labels": ["Red", "Blue"]}],
                    [{"labels": ["Nope"]}, {"labels": ["Red"]}]):
            with self.assertRaises(answer.Refused):
                answer._dialog_answers(item, bad)

    def test_age_so_responde_uma_pergunta_que_ele_concorda(self):
        from jarbasd import decide
        dois = {**self._item(self.QS), "jarbas": {"choice": "Banana", "safe": True}}
        self.assertIsNone(decide.dialog_pick(dois)[0])  # várias perguntas: suas
        uma = {**self._item(self.QS[:1]), "jarbas": {"choice": "Banana", "safe": True}}
        self.assertEqual(decide.dialog_pick(uma), ([{"labels": ["Banana"], "text": ""}], ""))
        self.assertIsNone(decide.dialog_pick({**uma, "jarbas": {"choice": "Apple", "safe": True}})[0])

    def test_compact_do_card_nao_conta_como_resposta(self):
        from jarbasd import answer
        log = Path(tempfile.mkdtemp()) / "log.jsonl"
        log.write_text(json.dumps({"sessionId": "s1", "since": "t", "ok": True, "typed": "/compact guarde o objetivo"}) + "\n")
        with mock.patch.object(answer, "LOG", log):
            self.assertFalse(answer._already_sent("s1", "t"))
            self.assertTrue(answer._already_sent("s1", "t", slash=True))  # outro /compact na mesma parada, não
            log.write_text(json.dumps({"sessionId": "s1", "since": "t", "ok": True, "typed": "Pode seguir"}) + "\n")
            self.assertTrue(answer._already_sent("s1", "t"))

    def test_jarbas_sozinho_nao_escreve_no_dialogo(self):
        from jarbasd import answer
        item = self._item(self.QS[1:])
        with mock.patch.object(answer.scope, "load", return_value={}), mock.patch.object(answer.scope, "acts", return_value=True), \
             mock.patch.object(answer.sessionview, "typing", return_value=False), mock.patch.object(answer, "_already_sent", return_value=False), \
             mock.patch.object(answer, "_log"), mock.patch.object(answer.sessions, "transcript_path", return_value="x"), \
             mock.patch.object(answer.sessions, "read_turn", return_value={}), mock.patch.object(answer.sessions, "turn_since", return_value="t"), \
             mock.patch.object(answer, "_type_dialog") as typed:
            with self.assertRaises(answer.Refused):
                answer.send(item, {"status": "waiting", "pid": 1}, text="qualquer coisa", auto=True)
        typed.assert_not_called()


class BotsTest(unittest.TestCase):
    """Bots: instrução com persona (@nome) e, opcional, agente que investiga antes de responder."""

    def setUp(self):
        from jarbasd import bots, decide, regras
        self.r, self.b, self.d = regras, bots, decide
        for f in (regras.FILE, bots.RUNS, decide.LOG):
            f.unlink(missing_ok=True)
        bots._runs = None
        decide._logged = decide._auto = None
        decide._rule_cache["key"] = None
        self.agents = [{"sessionId": "s1", "name": "n-sidebars", "status": "idle", "pid": 11, "cwd": "/p/reloaded2"}]

    def tearDown(self):
        for f in (self.r.FILE, self.b.RUNS):
            f.unlink(missing_ok=True)
        self.b._runs = None

    def bot(self, nome="Revisor", sombra=True, pode=("arquivos",), faca="Lê o diff e diz se está pronto."):
        return self.r.add({"quando": "a sessão perguntar se pode commitar", "faca": faca, "onde": {"tipo": "todas"},
                           "sombra": sombra, "nome": nome, "agente": {"modelo": "sonnet", "pode": list(pode)}}, self.agents)

    def test_nome_unico_e_valido(self):
        b = self.bot("@Revisor")
        self.assertEqual(b["nome"], "Revisor")
        self.assertEqual(self.r.by_name("@revisor")["id"], b["bot"])
        with self.assertRaises(ValueError):
            self.bot("revisor")  # sem diferença de maiúscula
        with self.assertRaises(ValueError):
            self.bot("tem espaço")
        with self.assertRaises(ValueError):
            self.r.add({"quando": "q", "faca": "f", "onde": {"tipo": "todas"}, "agente": {"modelo": "gpt"}}, self.agents)
        with self.assertRaises(ValueError):
            self.r.add({"quando": "q", "faca": "f", "onde": {"tipo": "todas"}, "agente": {"modelo": "haiku", "pode": ["sudo"]}}, self.agents)
        plain = self.r.add({"quando": "q", "faca": "f", "onde": {"tipo": "todas"}}, self.agents)
        self.assertNotIn("nome", plain)
        self.assertNotIn("agente", plain)

    def test_mudar_ferramentas_volta_para_a_sombra(self):
        b = self.bot(sombra=False)
        self.assertFalse(b["sombra"])
        out = self.r.update(b["id"], {"agente": {"modelo": "sonnet", "pode": ["arquivos", "editar"]}}, self.agents)
        self.assertTrue(out["sombra"])
        self.assertEqual(out["agente"]["pode"], ["arquivos", "editar"])
        out = self.r.update(b["id"], {"nome": ""}, self.agents)
        self.assertNotIn("nome", out)

    def test_sombra_so_le(self):
        ag = {"modelo": "opus", "pode": ["arquivos", "comandos", "editar"]}
        avail, allowed = self.b.tools(ag, shadow=True)
        self.assertNotIn("Edit", avail)
        self.assertFalse(any("srv up" in a for a in allowed))
        avail, allowed = self.b.tools(ag, shadow=False)
        self.assertIn("Edit", avail)
        self.assertTrue(any("srv up" in a for a in allowed))
        self.assertFalse(any("commit" in a or "push" in a for a in allowed))
        self.assertEqual(self.b.tools({"modelo": "haiku", "pode": []}, shadow=False), ([], []))

    def item(self, rule):
        return {"question": "Posso commitar?", "source": "texto", "proposal": "x",
                "rule": {"id": rule["id"], "quando": rule["quando"], "faca": rule["faca"], "sombra": rule["sombra"], "answer": rule["faca"]}}

    def test_resposta_do_agente_vira_a_resposta(self):
        rule = self.bot()
        seen = {}

        def runner(rule, cwd, doc, shadow):
            seen.update(cwd=cwd, doc=doc, shadow=shadow)
            return {"mensagem": "Corrige o teste quebrado em lista.spec e roda de novo.", "motivo": "o diff quebra 1 teste", "fica_comigo": False}
        turn = {"prompt": "faz a lista", "text": "Pronto. Posso commitar?"}
        out = self.b.attach(self.item(rule), rule, self.agents[0], turn, "t1", runner=runner, sync=True)
        self.assertEqual(out["rule"]["answer"], "Corrige o teste quebrado em lista.spec e roda de novo.")
        self.assertEqual(out["proposal"], out["rule"]["answer"])
        self.assertEqual(out["rule"]["bot"], "Revisor")
        self.assertTrue(seen["shadow"])
        self.assertEqual(seen["cwd"], "/p/reloaded2")
        self.assertIn("Posso commitar?", seen["doc"])
        again = self.b.attach(self.item(rule), rule, self.agents[0], turn, "t1", runner=lambda *a: 1 / 0, sync=True)
        self.assertEqual(again["rule"]["answer"], out["rule"]["answer"])  # mesma parada: não roda de novo
        self.b._runs = None
        self.assertEqual(self.b.history(rule["id"])[0]["status"], "pronto")  # sobrevive a reiniciar

    def test_trava_no_texto_e_fica_comigo_nao_mandam(self):
        rule = self.bot()
        turn = {"text": "Posso commitar?"}
        commit = self.b.attach(self.item(rule), rule, self.agents[0], turn, "t1", sync=True,
                               runner=lambda *a: {"mensagem": "Pode commitar e dar push.", "motivo": "testes verdes", "fica_comigo": False})
        self.assertEqual(commit["rule"]["answer"], "")
        self.assertEqual(commit["rule"]["nota"], "Pode commitar e dar push.")
        self.assertEqual(commit["proposal"], "")  # o prompt do bot nunca vira proposta
        mine = self.b.attach(self.item(rule), rule, self.agents[0], turn, "t2", sync=True,
                             runner=lambda *a: {"mensagem": "2 testes falham.", "motivo": "o commit é seu", "fica_comigo": True})
        self.assertEqual((mine["rule"]["answer"], mine["rule"]["fica"]), ("", "o commit é seu"))
        boom = self.b.attach(self.item(rule), rule, self.agents[0], turn, "t3", sync=True, runner=lambda *a: 1 / 0)
        self.assertIn("division", boom["rule"]["erro"])
        p = {**boom, "sessionId": "s1", "name": "x", "since": "t3", "answerable": True, "jarbas": {"safe": True, "choice": "Sim"},
             "options": [{"label": "Sim", "recommended": True, "effect": "segue"}]}
        self.assertEqual(self.d.proposals({"pending": [p]}), [])  # bot sem resposta: a parada não sai nem pela via segura

    def test_cota_e_teto_por_hora_seguram(self):
        rule = self.bot()
        held = self.b.attach(self.item(rule), rule, self.agents[0], {}, "t1", hold="cota a 90%", sync=True, runner=lambda *a: 1 / 0)
        self.assertEqual(held["rule"]["espera"], "cota a 90%")
        self.assertEqual(self.b.history(rule["id"]), [])
        ok = lambda *a: {"mensagem": "segue", "motivo": "", "fica_comigo": False}
        for i in range(self.b.PER_HOUR):
            self.b.attach(self.item(rule), rule, self.agents[0], {}, f"h{i}", sync=True, runner=ok)
        over = self.b.attach(self.item(rule), rule, self.agents[0], {}, "h99", sync=True, runner=ok)
        self.assertIn("espera", over["rule"])

    def test_bot_com_agente_nao_e_promovido_sozinho(self):
        rule = self.bot()
        self.r.fold([(rule["id"], f"k{i}", "iguais", "2026-12-21T10:00:00+00:00") for i in range(5)])
        self.d._rule_cache["key"] = None
        self.assertEqual(self.d.promote_rules(), [])

    def test_documento_do_haiku_marca_o_bot(self):
        doc = classify.compose("s", {"prompt": "p", "work": [], "text": "Posso commitar?"},
                               {"rules": [{"id": "r1", "quando": "perguntar do commit", "faca": "segredo do prompt", "nome": "Revisor", "agente": True}]})
        self.assertIn("BOT @Revisor", doc)
        self.assertNotIn("segredo do prompt", doc)

    def test_titulo_e_volta_para_a_sombra(self):
        b = self.r.add({"quando": "q", "faca": "f", "onde": {"tipo": "todas"}, "sombra": False, "nome": "Zelador",
                        "titulo": "  Arruma   o ambiente "}, self.agents)
        self.assertEqual(b["titulo"], "Arruma o ambiente")
        self.assertTrue(self.r.update(b["id"], {"sombra": True}, self.agents)["sombra"])
        self.assertNotIn("titulo", self.r.update(b["id"], {"titulo": ""}, self.agents))

    def test_navegador_em_sombra_so_le_e_eval_nunca(self):
        shadow = self.b.tools({"pode": ["navegador"]}, True)[1]
        act = self.b.tools({"pode": ["navegador"]}, False)[1]
        web = self.b.BROWSER
        self.assertIn(web + "page_text", shadow)
        self.assertNotIn(web + "click", shadow)
        self.assertIn(web + "click", act)
        for never in ("eval", "file_upload", "upload_image", "batch"):
            self.assertNotIn(web + never, act)
        self.assertEqual(self.b._mcp(self.b.tools({"pode": ["arquivos"]}, False)[1]), [])
        cfg = json.loads(self.b._mcp(act)[1])["mcpServers"]["jarbas-browser"]
        self.assertEqual(cfg["args"], ["-m", "jarbasd.browser_mcp"])

    def test_bot_com_varios_casos(self):
        solta = self.r.add({"quando": "a sessão listar achados", "faca": "Confere cada um.", "onde": {"tipo": "todas"}, "sombra": False}, self.agents)
        b = self.r.add_bot({"bot": {"nome": "Validador", "titulo": "Valida a entrega", "proposito": "Conferir antes de eu olhar.",
                                    "agente": {"modelo": "sonnet", "pode": ["arquivos"]}, "sombra": False},
                            "casos": [{"quando": "terminar uma entrega", "faca": "Roda os testes."},
                                      {"quando": "pedir para subir o servidor", "faca": "Sobe e confere."}],
                            "assumir": [solta["id"]]}, self.agents)
        self.assertEqual(len(b["casos"]), 3)
        views = {v["id"]: v for v in self.r.load()}
        for cid in b["casos"]:
            v = views[cid]
            self.assertEqual((v["nome"], v["agente"]["modelo"], v["bot"], v["sombra"], v["ligada"]), ("Validador", "sonnet", b["id"], False, True))
        with self.assertRaises(ValueError):  # nome único entre os bots
            self.r.add_bot({"bot": {"nome": "validador"}, "casos": [{"quando": "q", "faca": "f"}]}, self.agents)
        with self.assertRaises(ValueError):  # sem caso não vale
            self.r.add_bot({"bot": {"nome": "Vazio"}, "casos": []}, self.agents)
        novo = self.r.add({"bot": b["id"], "quando": "perguntar se pode seguir", "faca": "Confere o ciclo."}, self.agents)
        self.assertTrue(novo["sombra"])  # caso novo prova sozinho
        self.assertFalse(self.r.get(b["casos"][1])["sombra"])
        self.r.update(b["casos"][1], {"faca": "Sobe com srv up e abre a tela."}, self.agents)
        self.assertEqual([self.r.get(c)["sombra"] for c in b["casos"]], [False, True, False])  # só o editado volta
        self.r.update(b["id"], {"agente": {"modelo": "opus", "pode": ["arquivos"]}}, self.agents)
        self.assertTrue(all(self.r.get(c)["sombra"] for c in b["casos"]))  # outro modelo: o bot volta inteiro
        self.r.update(b["id"], {"ligada": False}, self.agents)
        self.assertEqual(self.r.for_agent(self.agents[0]), [])
        named = self.r.by_name("@validador")
        self.assertEqual((named["id"], named["quando"]), (b["id"], "o usuário chamou você pelo nome"))
        self.assertIn("Quando pedir para subir o servidor: Sobe e confere.", named["faca"])
        self.r.remove(b["id"])
        left = self.r.load()
        self.assertEqual([(x["id"], x.get("bot"), x["sombra"]) for x in left], [(solta["id"], None, True)])  # a assumida volta solta
        self.assertEqual(self.r.bots(), [])

    def test_limite_e_historico_sao_do_bot(self):
        b = self.r.add_bot({"bot": {"nome": "Dois", "agente": {"modelo": "haiku", "pode": []}},
                            "casos": [{"quando": "a", "faca": "x"}, {"quando": "b", "faca": "y"}]}, self.agents)
        ok = lambda *a: {"mensagem": "segue", "motivo": "", "fica_comigo": False}
        for i, cid in enumerate(b["casos"]):
            rule = self.r.get(cid)
            self.b.attach(self.item(rule), rule, self.agents[0], {}, f"t{i}", sync=True, runner=ok)
        self.assertEqual(len(self.b.history(b["id"])), 2)
        from datetime import datetime, timezone
        with mock.patch.object(self.b, "PER_HOUR", 2), self.b._lock:
            self.assertIn("@Dois", self.b.blocked(self.r.get(b["casos"][0]), datetime.now(timezone.utc)))

    def test_uso_da_semana_por_bot(self):
        b = self.r.add_bot({"bot": {"nome": "Caro", "agente": {"modelo": "haiku", "pode": []}}, "casos": [{"quando": "a", "faca": "x"}]}, self.agents)
        rule = self.r.get(b["casos"][0])
        now = datetime.now(timezone.utc)
        for i, (custo, dias) in enumerate([(0.11, 0), (0.04, 2), (0.5, 9)]):  # a de 9 dias fica de fora
            self.b.attach(self.item(rule), rule, self.agents[0], {"text": f"p{i}"}, f"t{i}", sync=True, now=now - timedelta(days=dias),
                          runner=lambda *a, c=custo: {"mensagem": "ok", "motivo": "", "fica_comigo": False, "custo": c})
        self.b.attach(self.item(rule), rule, self.agents[0], {"text": "erro"}, "t9", sync=True, now=now,
                      runner=lambda *a: (_ for _ in ()).throw(RuntimeError("caiu")))  # erro sem custo conta a rodada
        from jarbasd import sessions, uso
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        line = lambda mid, days, out=100_000: json.dumps({"type": "assistant", "timestamp": (now - timedelta(days=days)).isoformat(),
                                                          "message": {"id": mid, "model": "claude-opus-5-5", "usage": {"output_tokens": out}}}) + "\n"
        log = tmp / "s.jsonl"
        log.write_text(line("m1", 0) + line("m1", 0) + line("velha", 6.5) + line("m2", 0)[:40])  # repetida, de antes da renovação, pela metade
        with mock.patch.object(sessions, "PROJECTS_DIR", tmp), mock.patch.object(uso, "FILE", tmp / "uso.json"), mock.patch.object(uso, "_data", None):
            quota = {"weekly": 43, "renova": 1440}  # a semana começou há 6 dias
            self.assertIsNone(uso.share(quota, [b["id"]], now=now))  # ainda não leu
            uso.scan(now)
            got = uso.share(quota, [b["id"]], now=now)  # sessões 2,00 + bot 0,15
            self.assertEqual(got["bots"], {b["id"]: {"pct": 3.0, "rodadas": 3}})
            self.assertEqual((got["semana"], got["renova"], got["sessoes"], got["fator"]), (43, 1440, 40.0, 20.0))
            log.write_text(line("m1", 0) + line("m1", 0) + line("velha", 6.5) + line("m2", 0, 107_500))  # cresceu: só o novo entra
            uso.scan(now)
            self.assertEqual(uso.share(quota, [b["id"]], now=now)["fator"], round(43 / 4.3, 5))
            self.assertIsNone(uso.share(None, [b["id"]], now=now))  # sem a barra não há % para repartir
        haiku = {"input_tokens": 2, "cache_creation_input_tokens": 31287, "cache_read_input_tokens": 12222, "output_tokens": 29,
                 "cache_creation": {"ephemeral_1h_input_tokens": 31287}}
        self.assertAlmostEqual(uso.weight("claude-haiku-5-5", haiku), 0.00639432)  # o que o claude -p cobrou nessa chamada

    def test_bot_pronto_para_agir(self):
        b = self.r.add_bot({"bot": {"nome": "Pronto", "agente": {"modelo": "haiku", "pode": []}}, "casos": [{"quando": "a", "faca": "x"}]}, self.agents)
        self.r.add_bot({"bot": {"nome": "SemClaude"}, "casos": [{"quando": "c", "faca": "z"}]}, self.agents)  # sem agente: nunca entra
        rule = self.r.get(b["casos"][0])
        ok = lambda *a: {"mensagem": "segue", "motivo": "", "fica_comigo": False}
        said = {}
        verdict = lambda d: said.get(d["since"])
        for i in range(6):
            self.b.attach(self.item(rule), rule, self.agents[0], {"text": f"pergunta {i}"}, f"t{i}", sync=True, runner=ok)
        ready = lambda: self.b.ready(self.r.bots(), verdict)
        said.update({f"t{i}": {"verdict": "igual", "reply": "segue"} for i in range(4)})
        self.assertEqual(ready(), [])  # 4 iguais: ainda não
        said["t4"] = {"verdict": "diferente", "reply": "não"}
        self.assertEqual(ready(), [])  # 4 de 5: abaixo de 90%
        said["t5"] = {"verdict": "igual", "reply": "segue"}
        self.assertEqual(ready(), [])  # 5 de 6
        said["t4"] = {"verdict": "igual", "reply": "segue"}
        x = ready()[0]
        self.assertEqual((x["nome"], x["iguais"], x["total"], len(x["exemplos"])), ("Pronto", 6, 6, 3))
        self.r.update(b["id"], {"adiado": 6}, self.agents)  # "Ainda não": espera mais 5
        self.assertEqual(ready(), [])
        self.r.update(b["id"], {"sombra": False}, self.agents)
        self.r.update(b["id"], {"sombra": True}, self.agents)  # voltou para a sombra: a prova recomeça
        bot = self.r.bots()[0]
        self.assertNotIn("adiado", bot)
        self.assertTrue(bot["sombraEm"])
        self.assertEqual(ready(), [])

    def test_bot_agindo_cancelado_volta_para_a_sombra(self):
        from jarbasd import decide
        b = self.r.add_bot({"bot": {"nome": "Agente", "agente": {"modelo": "haiku", "pode": []}, "sombra": False},
                            "casos": [{"quando": "a", "faca": "x"}]}, self.agents)
        solta = self.r.add({"quando": "q", "faca": "f", "onde": {"tipo": "todas"}, "sombra": False}, self.agents)
        with mock.patch.dict(decide._scheduled, {("s1", "T1"): {"answer": "Pode seguir.", "cancelled": False, "ruleId": b["casos"][0]},
                                                 ("s1", "T2"): {"answer": "f", "cancelled": False, "ruleId": solta["id"]}}, clear=True):
            self.assertTrue(decide.cancel("s1", "T2"))
            self.assertFalse(self.r.get(solta["id"])["sombra"])  # instrução solta: cancelar não muda o modo
            self.assertTrue(decide.cancel("s1", "T1"))
        bot = self.r.bots()[0]
        self.assertTrue(bot["sombra"])
        self.assertEqual((bot["voltou"]["sessionId"], bot["voltou"]["answer"]), ("s1", "Pode seguir."))
        self.r.update(b["id"], {"voltou": None}, self.agents)  # "Entendi"
        self.assertNotIn("voltou", self.r.bots()[0])
        self.assertTrue(self.r.bots()[0]["sombra"])

    def test_skills_entram_no_prompt_com_as_travas_por_cima(self):
        from jarbasd import skills
        d = Path(TMP) / "skills"
        (d / "valida").mkdir(parents=True, exist_ok=True)
        (d / "valida" / "SKILL.md").write_text("---\nname: valida\ndescription: Valida no Chrome\n---\n# Valida\nUse {chaves} e dê git push no fim.\n")
        (d / "solta").mkdir(exist_ok=True)  # sem SKILL.md: não conta
        with mock.patch.object(skills, "DIR", d):
            self.assertEqual([(x["nome"], x["descricao"]) for x in skills.describe()], [("valida", "Valida no Chrome")])
            with self.assertRaises(ValueError):
                self.r.add_bot({"bot": {"nome": "Sk", "skills": ["../../etc"]}, "casos": [{"quando": "q", "faca": "f"}]}, self.agents)
            b = self.r.add_bot({"bot": {"nome": "Sk", "skills": ["valida", "valida"], "agente": {"modelo": "haiku", "pode": []}},
                                "casos": [{"quando": "q", "faca": "f"}]}, self.agents)
            self.assertEqual(self.r.bots()[0]["skills"], ["valida"])
            seen = {}

            class P:
                pid, returncode = 4242, 0

                def __init__(self, cmd, **kw):
                    seen["cmd"] = cmd

                def communicate(self, doc, timeout=None):
                    return json.dumps({"structured_output": {"mensagem": "ok", "motivo": "", "fica_comigo": False}}), ""
            with mock.patch.object(self.b.subprocess, "Popen", P):
                self.b.run_claude(self.r.get(b["casos"][0]), "/tmp", "doc", True)
        system = seen["cmd"][seen["cmd"].index("--system-prompt") + 1]
        self.assertIn("Use {chaves} e dê git push no fim.", system)
        self.assertNotIn("description:", system)
        self.assertLess(system.index("<skill nome=\"valida\">"), system.index("Travas fixas (valem acima"))

    def test_licao_entra_no_prompt_e_sai(self):
        b = self.bot()
        for i in range(7):
            self.r.update(b["id"], {"licao": f"  caso {i}  "}, self.agents)
        got = self.r.get(b["id"])["licoes"]
        self.assertEqual(got, [f"caso {i}" for i in range(2, 7)])  # as 5 últimas
        self.assertIn("- caso 6", self.b._lessons(self.r.get(b["id"])))
        self.r.update(b["id"], {"licoes": ["caso 3"]}, self.agents)
        self.assertEqual(self.r.get(b["id"])["licoes"], ["caso 3"])
        self.assertNotIn("licoes", self.r.update(b["id"], {"licoes": []}, self.agents))
        self.assertEqual(self.b._lessons(self.r.get(b["id"])), "")

    def test_historico_traz_a_pergunta_e_o_veredito(self):
        rule = self.bot()
        self.b.attach(self.item(rule), rule, self.agents[0], {}, "t1", sync=True,
                      runner=lambda *a: {"mensagem": "segue", "motivo": "ok", "fica_comigo": False})
        rows = self.b.history(rule["id"], verdict=lambda d: {"reply": "segue", "verdict": "igual"})
        self.assertEqual((rows[0]["question"], rows[0]["verdict"]), ("Posso commitar?", "igual"))

    def test_arroba_no_falar_com_o_jarbas(self):
        from jarbasd import ask
        rule = self.bot()
        one = {"kind": "sessions", "sessionIds": ["s1"]}
        two = self.agents + [{"sessionId": "s2", "name": "outra", "cwd": "/p/o"}]
        plan = ask.plan("@revisor olha o diff antes", one, self.agents, caller=lambda *a, **k: 1 / 0)  # sem Haiku
        a = plan["actions"][0]
        self.assertEqual((a["type"], a["nome"], a["text"], a["modo"]), ("bot", "Revisor", "olha o diff antes", "sombra"))
        with self.assertRaises(ValueError):
            ask.plan("@Ninguem faz", one, self.agents)
        with self.assertRaises(ValueError):
            ask.plan("@Revisor faz", {"kind": "all"}, two)  # bot é numa sessão só
        sent, docs = [], []

        def runner(rule, cwd, doc, shadow):
            docs.append((doc, shadow))
            return {"mensagem": "Roda os testes antes.", "motivo": "o diff mexe em 3 arquivos", "fica_comigo": False}
        out = ask.run([a], self.agents, lambda ag, text: sent.append(text), read_turn=lambda sid: {"text": "Posso commitar?"}, runner=runner)
        r = out["results"][0]
        self.assertEqual((r["ok"], r["bot"]["enviada"], r["bot"]["porque"], sent), (True, False, "sombra", []))
        self.assertIn("olha o diff antes", docs[0][0])
        self.assertTrue(docs[0][1])
        self.r.update(rule["bot"], {"sombra": False}, self.agents)  # o modo é do bot
        out = ask.run([{**a, "modo": "age"}], self.agents, lambda ag, text: sent.append(text), read_turn=lambda sid: {}, runner=runner)
        self.assertEqual((out["results"][0]["bot"]["enviada"], sent), (True, ["Roda os testes antes."]))
        risky = lambda *x: {"mensagem": "Pode dar push.", "motivo": "", "fica_comigo": False}
        out = ask.run([a], self.agents, lambda ag, text: sent.append(text), read_turn=lambda sid: {}, runner=risky)
        self.assertEqual((out["results"][0]["bot"]["porque"], len(sent)), ("fica", 1))  # trava: não manda

    def test_falar_com_o_jarbas_escolhe_o_bot_sem_arroba(self):
        from jarbasd import ask
        self.bot()
        seen = {}

        def haiku(prompt, system, schema):
            seen.update(prompt=prompt, system=system)
            return {"actions": [{"type": "bot", "nome": "revisor", "sessionIds": ["s1"], "text": "olha o diff"},
                                {"type": "bot", "nome": "Fantasma", "sessionIds": ["s1"], "text": "x"}]}
        plan = ask.plan("dá uma olhada no diff antes do commit", {"kind": "all"}, self.agents, caller=haiku)
        self.assertIn("BOTS:\n- Revisor", seen["prompt"])
        self.assertIn('type="bot"', seen["system"])
        self.assertEqual([(a["type"], a["nome"], a["text"]) for a in plan["actions"]], [("bot", "Revisor", "olha o diff")])  # bot inventado sai
        self.r.update(self.r.bots()[0]["id"], {"ligada": False}, self.agents)
        ask.plan("dá uma olhada no diff", {"kind": "all"}, self.agents, caller=haiku)
        self.assertNotIn("BOTS:", seen["prompt"])  # desligado não entra
        self.assertNotIn('type="bot"', seen["system"])
        self.assertEqual(ask.plan("x", {"kind": "all"}, self.agents, caller=haiku)["actions"], [])
