"""As paradas viram botões, o teto se ajusta, a pronta traz a entrega e as mudanças saem linha a linha."""
import os
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import missao
from tests import test_missao as base
from tests.test_missao import gerente

OK = {"aprovado": True, "achados": [], "resumo": "Pronto."}


class Base(unittest.TestCase):
    git, commit, pensa, rodando, para = (getattr(base.MissaoTest, n) for n in ("git", "commit", "pensa", "rodando", "para"))

    def setUp(self):
        base.MissaoTest.setUp(self)
        p = mock.patch.object(missao.i18n, "lang", lambda: "pt-BR")
        p.start()
        self.addCleanup(p.stop)

    def escolhas(self, mid):
        m = missao.public(missao.get(mid))
        e = m["escolhas"]
        if e:
            self.assertIn(e["at"], [c["at"] for c in m["conversa"]])
            self.assertGreaterEqual(len(e["opcoes"]), 2)
            self.assertEqual([bool(o.get("principal")) for o in e["opcoes"]][:2], [True, False])
        return e

    def rotulos(self, mid):
        return [o["rotulo"] for o in self.escolhas(mid)["opcoes"]]

    def gasta(self, mid, gasto=13.7):
        missao._change(mid, lambda x: x.update(gasto=gasto))


class Teto(Base):
    def aviso(self):
        mid = self.rodando()
        self.gasta(mid)
        self.para(mid, gerente(), "t1", status="busy")
        return mid

    def test_aviso_no_meio_da_etapa(self):
        mid = self.aviso()
        self.assertEqual(self.escolhas(mid)["opcoes"], [{"rotulo": "Aumentar para 23%", "acao": "limite", "valor": 23, "principal": True},
                                                        {"rotulo": "Tirar o limite", "acao": "limite", "valor": 0}, {"rotulo": "Deixar parar", "acao": "deixar"}])

    def test_deixar_so_tira_os_botoes(self):
        mid = self.aviso()
        antes = len(missao.get(mid)["conversa"])
        missao.deixar(mid)
        missao.deixar(mid)
        m, _ = self.para(mid, gerente(), "t1", status="busy")
        self.assertEqual((self.escolhas(mid), len(m["conversa"]), m["teto"], m["estado"]), (None, antes, 10, "trabalhando"))

    def test_parada_no_teto_volta_com_limite_maior(self):
        mid = self.aviso()
        m, _ = self.para(mid, gerente(), "t2")
        self.assertEqual((m["estado"], self.rotulos(mid)[0]), ("voce", "Aumentar para 23%"))
        with self.assertRaises(missao.Fora):
            missao.limite(mid, 12)
        for ruim in (-1, 101, "20", True, None):
            with self.assertRaises(missao.Fora):
                missao.limite(mid, ruim)
        missao._change(mid, lambda x: x.update(gasto=15))
        with self.assertRaises(missao.Fora):  # igual ao que já gastou nasceria estourado
            missao.limite(mid, 15)
        missao.limite(mid, 23)
        missao.limite(mid, 23)
        m = missao.get(mid)
        self.assertEqual((m["estado"], m["teto"], [c["txt"] for c in m["conversa"] if c.get("limite")]), ("trabalhando", 23, ["Aumentar o limite para 23% da semana."]))
        _, ask = self.para(mid, gerente(msg="Siga daqui."), "t2")  # a mesma parada volta a ser olhada
        self.assertEqual((ask.call_count, self.sent[-1]), (1, "Siga daqui."))

    def test_gasto_no_maximo_so_oferece_tirar(self):
        mid = self.aviso()
        self.gasta(mid, 100)
        self.assertEqual(self.rotulos(mid), ["Tirar o limite", "Deixar parar"])

    def test_sem_limite(self):
        mid = self.aviso()
        missao.limite(mid, 0)
        self.gasta(mid, 80)
        m, _ = self.para(mid, gerente(), "t3")
        self.assertEqual((m["teto"], m["estado"], self.escolhas(mid), missao.public(m)["teto"]), (None, "trabalhando", None, None))
        missao.dizer(mid, "Use azul")
        self.assertIsNone(missao.get(mid)["teto"])

    def test_limite_nao_atrapalha_o_recado_na_fila(self):
        mid = self.rodando()
        missao.dizer(mid, "Use azul")
        missao.limite(mid, 30)
        m = missao.get(mid)
        self.assertEqual(missao._fila(m), "Use azul")
        self.assertNotIn("limite", missao._suas(m, 100))


class Paradas(Base):
    def test_pergunta_do_gerente(self):
        mid = self.rodando()
        self.para(mid, {**gerente("chamar", "Azul ou verde?"), "opcoes": ["Azul", "Verde"]}, "t1")
        self.assertEqual(self.rotulos(mid), ["Azul", "Verde"])
        missao.dizer(mid, "Azul")
        self.assertIsNone(self.escolhas(mid))

    def test_pergunta_sem_opcoes_e_com_uma_so(self):
        for opcoes in ([], ["Azul"]):
            mid = self.rodando()
            self.para(mid, {**gerente("chamar", "Que cor?"), "opcoes": opcoes}, "t1")
            self.assertEqual(len(self.rotulos(mid)), 2)
            missao.cancelar(mid)

    def test_demais_motivos(self):
        mid = self.rodando()
        for motivo in ("interrompida", "sem_avanco", "reprovou", "texto_incerto", "falhou", "autorizacao", "api", "login"):
            with self.subTest(motivo):
                missao._change(mid, lambda x: (x.update(estado="trabalhando"), missao._call(x, "Parei.", motivo)))
                self.assertEqual(len(self.escolhas(mid)["opcoes"]), 2)

    def test_permissao_nao_tem_botao_aqui(self):
        mid = self.rodando()
        self.para(mid, gerente(), "t1", status="waiting")
        self.assertIsNone(self.escolhas(mid))

    def test_cota(self):
        mid = self.rodando()
        self.para(mid, gerente(), "t1", hold="a cota da semana passou")
        self.assertEqual([(o["rotulo"], o["acao"]) for o in self.escolhas(mid)["opcoes"]], [("Pode seguir", "dizer"), ("Pausar", "pausar")])
        missao.dizer(mid, "Pode seguir")
        self.assertIsNone(self.escolhas(mid))

    def test_erro_e_sessao_fechada(self):
        mid = self.rodando()
        missao._change(mid, lambda x: missao._erro(x, "quebrou", "iniciando", "erro_iniciar"))
        self.assertEqual([o["acao"] for o in self.escolhas(mid)["opcoes"]], ["tentar", "deixar"])
        missao.deixar(mid)
        self.assertIsNone(self.escolhas(mid))
        self.assertTrue(missao.public(missao.get(mid))["deixada"])  # sai de Para você
        missao._change(mid, lambda x: missao._erro(x, "quebrou de novo", "iniciando", "erro_iniciar"))  # outra parada: os botões voltam
        self.assertIsNotNone(self.escolhas(mid))
        self.assertFalse(missao.public(missao.get(mid))["deixada"])
        missao._change(mid, lambda x: (x.update(estado="trabalhando"), missao._fechada(x, "Fechou.")))
        self.assertEqual(self.rotulos(mid), ["Reabrir a sessão", "Deixar parada"])


class Vida(Base):
    def test_a_ultima_coisa_em_palavras_simples(self):
        for nome, inp, txt in (("Bash", {"command": "TOKEN=segredo npx vitest run x"}, "Rodando os testes"), ("Edit", {"file_path": "/a/b/BoardColumn.vue"}, "Editando BoardColumn.vue"),
                               ("Bash", {"command": "curl -H 'x: segredo' http://a"}, "Rodando um comando"), ("mcp__plugin_jarbas_browser__browser_click", {}, "Conferindo a tela no navegador"), ("Outra", {}, "Trabalhando")):
            self.assertEqual(missao._vida_de({"tool": {"name": nome, "input": inp, "at": "t"}}), {"txt": txt, "at": "t"})
        self.assertIsNone(missao._vida_de({"tool": None}))

    def test_so_trabalhando(self):
        mid = self.rodando()
        m = missao.get(mid)
        turn = {"text": "", "at": "t1", "tool": {"name": "Grep", "input": {}, "at": "t1"}}
        missao.tick([{"sessionId": m["sessionId"], "status": "busy", "pid": 1}], lambda s: turn, sync=True)
        p = missao.public(missao.get(mid))
        self.assertEqual((p["vida"]["txt"], p["inicio"], p["dispensada"], p["entrega"]), ("Procurando no projeto", m["inicio"], False, None))
        missao.pausar(mid)
        self.assertIsNone(missao.public(missao.get(mid))["vida"])


class Entrega(Base):
    def pronta(self, confere=OK):
        mid = self.rodando()
        self.commit(missao.get(mid)["pasta"], "novo.txt")
        m, _ = self.para(mid, [gerente("conferir", ""), confere], "t1")
        self.assertEqual(m["estado"], "pronta")
        return mid

    def test_entrega_e_dispensa(self):
        mid = self.pronta({**OK, "prova": "Os testes passaram.", "fora": ["Celular"]})
        self.assertEqual(missao.public(missao.get(mid))["entrega"], {"resultado": "Pronto.", "prova": "Os testes passaram.", "decidi": [], "fora": ["Celular"]})
        missao.dispensar(mid)
        primeira = missao.get(mid)["dispensada"]
        missao.dispensar(mid)
        self.assertEqual((missao.get(mid)["dispensada"], missao.public(missao.get(mid))["dispensada"]), (primeira, True))
        missao.dizer(mid, "Mude a cor")
        self.assertFalse(missao.public(missao.get(mid))["dispensada"])
        with self.assertRaises(missao.Fora):
            missao.dispensar(mid)

    def test_missao_antiga_cai_no_plano(self):
        mid = self.pronta()
        missao._change(mid, lambda x: x.pop("entrega"))
        self.assertEqual(missao.public(missao.get(mid))["entrega"], {"resultado": "Tela com o uso", "prova": "Soma bate", "decidi": [], "fora": []})


class Diff(Base):
    def test_linhas_novo_binario_e_fora_da_lista(self):
        mid = self.rodando()
        pasta = Path(missao.get(mid)["pasta"])
        (pasta / "a.txt").write_text("y\n")
        (pasta / "grande.txt").write_text("l\n" * 500)
        (pasta / "foto.bin").write_bytes(b"a\0b")
        os.symlink("/etc/hosts", pasta / "atalho")
        self.assertEqual([a["nome"] for a in missao.resultado(mid, [])["arquivos"] if a.get("link")], ["atalho"])  # aparece, sem abrir
        linhas = missao.diff(mid, "a.txt")["linhas"]
        self.assertEqual([(l["t"], l["txt"]) for l in linhas if l["t"] in "+-"], [("-", "x"), ("+", "y")])
        self.assertEqual(linhas[0]["t"], "@")
        grande = missao.diff(mid, "grande.txt")
        self.assertEqual((len(grande["linhas"]), grande["cortado"], grande["linhas"][0]), (400, True, {"t": "+", "txt": "l"}))
        self.assertEqual(missao.diff(mid, "foto.bin"), {"linhas": [], "cortado": False})
        for ruim in ("atalho", "../a.txt", "/etc/hosts", "nada.txt", ""):
            with self.subTest(ruim), self.assertRaises(missao.Fora):
                missao.diff(mid, ruim)


if __name__ == "__main__":
    unittest.main()
