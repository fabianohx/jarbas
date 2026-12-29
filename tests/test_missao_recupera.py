"""A missão tenta se recuperar sozinha antes de te chamar, o teto vale durante a etapa e cada parada leva um motivo."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import answer, missao
from tests import test_missao as base
from tests.test_missao import gerente

OK = {"aprovado": True, "achados": [], "resumo": "Pronto."}
RUIM = {"aprovado": False, "achados": ["falta teste"], "resumo": ""}


def motivos(m):
    return [p["motivo"] for p in m.get("paradas") or []]


class Base(unittest.TestCase):
    git, commit, pensa, rodando = (getattr(base.MissaoTest, n) for n in ("git", "commit", "pensa", "rodando"))

    def setUp(self):
        base.MissaoTest.setUp(self)
        self.agora = missao._now()
        p = mock.patch.object(missao, "_now", lambda: self.agora)
        p.start()
        self.addCleanup(p.stop)
        self.pensar, self.iniciar = missao.pensar, missao.iniciar

    def passa(self, segundos):
        self.agora += timedelta(seconds=segundos)

    def volta(self, mid, got=(), at="t1", status="idle", hold="", send=None, erro=None, text="Terminei a parte 1.", fator=None, agentes=None):
        m = missao.get(mid)
        ask = mock.Mock(side_effect=got if isinstance(got, (list, tuple)) else [got])
        turn = {"text": text, "at": at, "apiError": None if erro is None else {"error": erro}}
        missao.tick([{"sessionId": m.get("sessionId"), "status": status, "pid": 1}] if agentes is None else agentes, lambda sid: turn, hold=hold, fator=fator,
                    send=send or (lambda item, agent, text, **k: self.sent.append(text)), ask=ask, sync=True)
        return missao.get(mid), ask

    def falha(self, item, agent, text, **k):
        self.sent.append(text)
        raise RuntimeError("não digitou")


class Tentativas(Base):
    def test_espera_crescente_antes_de_chamar(self):
        mid = self.rodando()
        self.calls.clear()
        m, _ = self.volta(mid, gerente(), send=self.falha)
        for n, espera in enumerate((15, 60, 180, 300), 1):
            self.passa(espera - 1)
            m, ask = self.volta(mid, gerente(), send=self.falha)
            self.assertEqual((len(self.sent), ask.call_count, m["estado"]), (n, 0, "trabalhando"))  # ainda não é hora
            self.passa(1)
            m, _ = self.volta(mid, gerente(), send=self.falha)
            self.assertEqual(len(self.sent), n + 1)
        self.assertEqual((m["estado"], len(self.calls), motivos(m)[-1]), ("voce", 1, "falhou"))

    def test_sua_mensagem_zera_a_espera(self):
        mid = self.rodando()
        self.volta(mid, gerente(), send=self.falha)
        missao.dizer(mid, "Use azul")
        self.volta(mid)
        self.assertIn("Use azul", self.sent[-1])

    def test_texto_digitado_sem_certeza_chama_na_hora_e_nunca_repete(self):
        mid = self.rodando()
        self.calls.clear()

        def incerto(item, agent, text, **k):
            self.sent.append(text)
            raise answer.Refused("Confira no terminal.", "digitado")
        m, _ = self.volta(mid, gerente(), send=incerto)
        self.assertEqual((m["estado"], len(self.calls), motivos(m)[-1]), ("voce", 1, "texto_incerto"))
        for _ in range(3):
            self.passa(600)
            self.volta(mid)
        self.assertEqual(len(self.sent), 1)


def tmux_falso(rc=0, stdout="", stderr="", comandos=None):
    def tmux(*args):
        if comandos is not None:
            comandos.append(args[0])
        if args[0] != "list-panes":
            return mock.Mock(returncode=1, stdout="", stderr="")
        return mock.Mock(returncode=rc, stdout=stdout, stderr=stderr)
    return tmux


class SessaoFechou(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(missao, "_tmux", lambda *a: mock.Mock(returncode=1, stdout="", stderr="can't find session"))
        p.start()
        self.addCleanup(p.stop)

    def fecha(self, mid, **k):
        self.volta(mid, agentes=[], **k)
        self.passa(180)
        return self.volta(mid, agentes=[], **k)[0]

    def test_reabre_uma_vez_e_depois_chama(self):
        mid = self.rodando()
        self.calls.clear()
        m = self.fecha(mid)
        self.assertEqual((m["estado"], self.calls, self.spawned[-1]), ("iniciando", [], (missao.iniciar, mid)))
        abertas = []
        missao.iniciar(mid, abrir=lambda x, volta: abertas.append(volta))
        self.assertEqual(abertas, [True])
        m = self.fecha(mid)  # fechou de novo sem andar
        self.assertEqual((m["estado"], len(self.calls), motivos(m)), ("erro", 1, ["plano", "sessao_fechou"]))

    CASOS = (  # (o tmux responde, o processo do painel, reabre?)
        ({"stdout": "0 9 zsh\n"}, "zsh -c claude --session-id x; exec zsh -l", False),  # Claude vivo, a lista é que falhou
        ({"stdout": "0 9 claude\n"}, "zsh -l", False),  # você abriu o Claude de novo naquele shell
        ({"stdout": "0 9 zsh\n"}, "zsh -l", True),
        ({"stdout": "0 9 zsh\n0 8 node\n"}, "zsh -l", False),
        ({"rc": 1, "stderr": "no server running on /tmp/x"}, "", True),
        ({"rc": 1, "stderr": "lost server"}, "", False),
    )

    def test_so_reabre_com_prova_de_que_fechou(self):
        for resposta, processo, reabre in self.CASOS:
            with self.subTest(resposta=resposta, processo=processo):
                mid = self.rodando()
                self.calls.clear()
                comandos = []
                with mock.patch.object(missao, "_tmux", tmux_falso(comandos=comandos, **resposta)), mock.patch.object(missao, "_processo", lambda pid: processo):
                    m = self.fecha(mid)
                self.assertEqual((m["estado"], len(self.calls)), ("iniciando", 0) if reabre else ("erro", 1))
                self.assertNotIn("kill-session", comandos)
                if not reabre:
                    self.assertEqual(motivos(m)[-1], "sessao_fechou")
                missao.cancelar(mid)

    def test_voltou_a_viver_antes_do_kill(self):
        mid = self.rodando()
        self.fecha(mid)
        self.calls.clear()
        comandos = []
        with mock.patch.object(missao, "_tmux", tmux_falso(stdout="0 9 claude\n", comandos=comandos)):
            missao.iniciar(mid)
        m = missao.get(mid)
        self.assertEqual((comandos, m["estado"], len(self.calls), motivos(m)[-1]), (["list-panes"], "erro", 1, "sessao_fechou"))
        comandos.clear()
        missao.tentar(mid)  # o seu "tentar de novo" continua como antes
        with mock.patch.object(missao, "_tmux", tmux_falso(stdout="0 9 claude\n", comandos=comandos)), mock.patch.object(missao, "ABRIR_S", 0):
            missao.iniciar(mid)
        self.assertEqual(comandos[0], "kill-session")

    def test_a_conta_zera_quando_volta_a_andar(self):
        mid = self.rodando()
        self.fecha(mid)
        missao.iniciar(mid, abrir=lambda x, volta: None)
        self.volta(mid, gerente(), at="t2")
        self.assertEqual(self.fecha(mid)["estado"], "iniciando")

    def test_assumida_nao_reabre(self):
        mid = self.rodando()
        missao._change(mid, lambda x: x.update(assumida=True, alvo="x"))
        n = len(self.spawned)
        m = self.fecha(mid)
        self.assertEqual((m["estado"], len(self.spawned)), ("erro", n))

    def test_desligado_ou_na_cota_espera_para_reabrir(self):
        mid = self.rodando()
        self.calls.clear()
        n = len(self.spawned)
        with mock.patch.object(missao.scope, "load", return_value={"paused": True}):
            self.assertEqual(self.fecha(mid)["estado"], "trabalhando")
        self.assertEqual(self.volta(mid, agentes=[], hold="cota em 97%")[0]["espera"], "cota em 97%")
        self.assertEqual((len(self.spawned), self.calls), (n, []))
        self.assertEqual(self.volta(mid, agentes=[])[0]["estado"], "iniciando")


class Erros(Base):
    def test_pensar_tenta_de_novo_antes_de_parar(self):
        mid = missao.criar("Quero ver o uso", str(self.repo))["id"]
        self.spawned.clear()
        quebra = mock.Mock(side_effect=RuntimeError("sem rede"))
        missao.pensar(mid, ask=quebra)
        self.assertEqual((missao.get(mid)["estado"], self.calls), ("pensando", []))
        with mock.patch.object(missao, "_spawn") as spawn:
            missao.retomar()  # o servidor reiniciado não dispara em dobro
            spawn.assert_not_called()
        self.volta(mid, agentes=[])
        self.assertEqual(self.spawned, [])
        self.passa(61)
        self.volta(mid, agentes=[])
        self.volta(mid, agentes=[])
        self.assertEqual(self.spawned, [(missao.pensar, mid)])
        missao.pensar(mid, ask=quebra)
        m = missao.get(mid)
        self.assertEqual((m["estado"], len(self.calls), motivos(m), m["espera"]), ("erro", 1, ["erro_pensar"], ""))
        missao.tentar(mid)
        missao.pensar(mid, ask=quebra)
        self.assertEqual(missao.get(mid)["estado"], "pensando")  # tentar de novo ganha outra chance sozinho

    def planejada(self):
        mid = missao.criar("Quero ver o uso", str(self.repo))["id"]
        self.pensa(mid)
        missao.aprovar(mid)
        self.calls.clear()
        return mid

    def test_iniciar_refeito_depois_de_parar_na_metade(self):
        mid = self.planejada()
        comandos, aberta, abre = [], set(), [False]

        def tmux(*args):
            comandos.append(args[0])
            if args[0] == "new-session":
                aberta.add("tmux")
            if args[0] == "kill-session":
                aberta.clear()
            return mock.Mock(returncode=0 if args[0] != "has-session" or aberta else 1, stdout="", stderr="")
        lista = lambda: [{"sessionId": missao.get(mid)["sessionId"]}] if abre[0] else []
        with mock.patch.object(missao, "_tmux", tmux), mock.patch.object(missao.sessions, "list_sessions", lista), mock.patch.object(missao, "ABRIR_S", 0):
            missao.iniciar(mid)
            m = missao.get(mid)
            self.assertEqual((m["estado"], m["abriu"], self.calls, aberta), ("iniciando", True, [], set()))  # a que abriu pela metade fecha
            abre[0] = True
            comandos.clear()
            missao.ABRIR_S = 5
            missao.iniciar(mid)
        depois = missao.get(mid)
        self.assertEqual((depois["estado"], depois["pasta"], depois["branch"], depois.get("repetiu")), ("trabalhando", m["pasta"], m["branch"], None))
        self.assertEqual(comandos[:3], ["kill-session", "has-session", "new-session"])
        self.assertEqual(self.git(self.repo, "worktree", "list").count("\n"), 1)

    def test_iniciar_na_segunda_falha_chama(self):
        mid = self.planejada()
        quebra = mock.Mock(side_effect=RuntimeError("não abriu"))
        missao.iniciar(mid, abrir=quebra)
        missao.iniciar(mid, abrir=quebra)
        m = missao.get(mid)
        self.assertEqual((m["estado"], len(self.calls), motivos(m)[-1]), ("erro", 1, "erro_iniciar"))

    def test_erro_definitivo_nao_repete(self):
        self.git(self.repo, "config", "remote.origin.pushurl", "x")
        mid = self.planejada()
        missao.iniciar(mid, abrir=lambda *a: None)
        self.assertEqual((missao.get(mid)["estado"], len(self.calls)), ("erro", 1))


class Api(Base):
    def cai(self, mid, at, erro="server_error", **k):
        return self.volta(mid, at=at, erro=erro, text="API Error: 500", **k)

    def test_continua_com_espera_crescente_e_teto(self):
        mid = self.rodando()
        self.calls.clear()
        for i, espera in enumerate((30, 120, 300)):
            m, ask = self.cai(mid, f"e{i}")
            self.passa(espera - 1)
            self.cai(mid, f"e{i}")
            self.assertEqual((len(self.sent), m["estado"], ask.call_count), (i, "trabalhando", 0))
            self.passa(1)
            m, _ = self.cai(mid, f"e{i}")
            self.assertEqual((self.sent[-1], len(self.sent)), ("continua", i + 1))
        m, ask = self.cai(mid, "e3")
        self.assertEqual((m["estado"], len(self.calls), ask.call_count, motivos(m)[-1]), ("voce", 1, 0, "api"))

    def test_outro_erro_chama_direto(self):
        for erro in ("authentication_failed", "billing_error"):
            mid = self.rodando()
            m, ask = self.cai(mid, "e0", erro=erro)
            self.assertEqual((m["estado"], ask.call_count, self.sent, motivos(m)[-1]), ("voce", 0, [], "api"))
            missao.cancelar(mid)

    def test_desligado_cota_e_fila(self):
        mid = self.rodando()
        with mock.patch.object(missao.scope, "load", return_value={"paused": True}):
            self.cai(mid, "e0")
            self.passa(600)
            self.cai(mid, "e0")
        self.cai(mid, "e0", hold="cota em 97%")
        self.assertEqual(self.sent, [])
        self.cai(mid, "e0")  # marca a espera
        missao.dizer(mid, "Use azul")
        self.cai(mid, "e0")
        self.assertEqual(self.sent, ["Use azul"])

    def test_continue_que_nao_entra_segue_a_espera_das_tentativas(self):
        mid = self.rodando()
        self.cai(mid, "e0")
        self.passa(30)
        self.cai(mid, "e0", send=self.falha)
        self.cai(mid, "e0")
        self.assertEqual(len(self.sent), 1)
        self.passa(15)
        m, _ = self.cai(mid, "e0")
        self.assertEqual((self.sent, m["quedas"]), (["continua", "continua"], 1))


class Login(Base):
    URL = "http://uso.projeto.localhost"

    def pede(self):
        return {**gerente("chamar", "Pode entrar?"), "login": self.URL}

    def test_servidor_caido_a_sessao_sobe_uma_vez(self):
        mid = self.rodando()
        self.calls.clear()
        srv = [{"name": "uso", "url": self.URL, "dir": missao.get(mid)["pasta"], "state": "caiu"}]
        falhou = missao.login.Failed("sem resposta")
        with mock.patch.object(missao.servers, "srv_list", lambda **k: srv), mock.patch.object(missao.servers, "raise_again") as sobe, \
                mock.patch.object(missao.login, "sign_in", side_effect=falhou) as entrar:
            m, _ = self.volta(mid, self.pede(), at="t1")
            self.assertEqual((m["estado"], self.calls, entrar.call_count), ("trabalhando", [], 0))
            self.assertIn("srv up", self.sent[-1])
            m, _ = self.volta(mid, self.pede(), at="t2")  # continua caído: agora é com você
            self.assertEqual((m["estado"], len(self.sent), motivos(m)[-1]), ("voce", 1, "login"))
            sobe.assert_not_called()

    def test_servidor_no_ar_entra_como_antes(self):
        mid = self.rodando()
        srv = [{"name": "uso", "url": self.URL, "dir": missao.get(mid)["pasta"], "state": "no ar"}]
        with mock.patch.object(missao.servers, "srv_list", lambda **k: srv), mock.patch.object(missao.login, "sign_in", return_value="logou") as entrar:
            self.volta(mid, self.pede())
        self.assertEqual(entrar.call_count, 1)
        self.assertNotIn("srv up", self.sent[-1])


class Teto(Base):
    def gasta(self, mid, status="busy", got=(), at="t1", peso=5.0, **k):
        with mock.patch.object(missao.uso, "peso", lambda sid: peso):
            return self.volta(mid, got, at=at, status=status, fator=2.1, **k)

    def test_avisa_uma_vez_durante_a_etapa_sem_parar(self):
        mid = self.rodando()
        self.calls.clear()
        for _ in range(3):
            m, ask = self.gasta(mid)
        self.assertEqual((m["estado"], len(self.calls), ask.call_count, motivos(m)[-1]), ("trabalhando", 1, 0, "teto_aviso"))
        missao.dizer(mid, "Pode seguir")  # responder ao aviso vale mais uma parcela
        self.assertEqual(missao.get(mid)["teto"], 20)
        m, _ = self.gasta(mid, peso=10.0)  # cruzou o novo limite
        self.assertEqual(len(self.calls), 2)

    def test_na_parada_seguinte_para(self):
        mid = self.rodando()
        self.gasta(mid)
        self.calls.clear()
        m, ask = self.gasta(mid, "idle", gerente("responder", "Siga."))  # o gerente olha uma vez: não terminou
        self.assertEqual((m["estado"], ask.call_count, self.sent, len(self.calls), motivos(m)[-1]), ("voce", 1, [], 1, "teto"))
        self.assertEqual(self.gasta(mid, "idle", at="t2")[1].call_count, 0)

    def test_queda_de_conexao_acima_do_limite_nao_manda_continue(self):
        mid = self.rodando()
        self.gasta(mid)
        for _ in range(3):
            m, ask = self.gasta(mid, "idle", erro="server_error")
            self.passa(600)
        self.assertEqual((m["estado"], self.sent, motivos(m)[-1]), ("voce", [], "teto"))

    def test_se_ja_terminou_confere_e_entrega(self):
        mid = self.rodando()
        self.commit(missao.get(mid)["pasta"], "b.txt")
        self.gasta(mid)
        m, _ = self.gasta(mid, "idle", [gerente("conferir", ""), OK])
        self.assertEqual((m["estado"], motivos(m)[-1]), ("pronta", "pronta"))

    def test_reprovada_acima_do_limite_nao_abre_outra_rodada(self):
        mid = self.rodando()
        self.commit(missao.get(mid)["pasta"], "b.txt")
        self.gasta(mid)
        m, _ = self.gasta(mid, "idle", [gerente("conferir", ""), RUIM])
        self.assertEqual((m["estado"], self.sent, motivos(m)[-1]), ("voce", [], "teto"))
        self.assertIn("falta teste", m["pendente"][1])

    def test_gerente_que_quebra_nao_e_perguntado_duas_vezes_no_mesmo_teto(self):
        mid = self.rodando()
        self.gasta(mid)
        self.gasta(mid, "idle", RuntimeError("sem rede"))
        self.passa(20)
        m, ask = self.gasta(mid, "idle")
        self.assertEqual((m["estado"], ask.call_count, motivos(m)[-1]), ("voce", 0, "teto"))


class Motivos(Base):
    def test_motivo_de_quem_chama_e_no_maximo_sessenta(self):
        mid = self.rodando()
        m, _ = self.volta(mid, status="waiting")
        self.assertEqual((motivos(m)[-1], m["chamadas"]), ("permissao", 1))
        missao._change(mid, lambda x: [missao._anota(x, "x") for _ in range(70)])
        self.assertEqual(len(missao.get(mid)["paradas"]), 60)

    def test_missao_antiga_sem_os_campos_novos(self):
        mid = self.rodando()
        missao._change(mid, lambda x: [x.pop(k, None) for k in ("paradas", "depois", "quedas", "reaberta")])
        m, _ = self.volta(mid, gerente("chamar", "A ou B?"))
        self.assertEqual(motivos(m), ["pergunta"])

    def test_script_resume_sem_gravar(self):
        with tempfile.TemporaryDirectory() as home:
            arquivo = Path(home) / "missoes" / "abc" / "missao.json"
            arquivo.parent.mkdir(parents=True)
            doc = json.dumps({"id": "abc", "nome": "Uso", "paradas": [{"motivo": "teto"}, {"motivo": "teto"}, {"motivo": "api"}]})
            arquivo.write_text(doc)
            script = Path(__file__).resolve().parent.parent / "scripts" / "paradas-missao.py"
            out = subprocess.run([sys.executable, str(script)], env={**os.environ, "JARBAS_HOME": home}, capture_output=True, text=True, check=True).stdout
            self.assertIn("2  teto", out)
            self.assertIn("1  api", out)
            self.assertEqual((arquivo.read_text(), [p.name for p in Path(home).rglob("*")]), (doc, ["missoes", "abc", "missao.json"]))


if __name__ == "__main__":
    unittest.main()
