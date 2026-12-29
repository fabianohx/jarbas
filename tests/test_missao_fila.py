"""A 4ª missão planeja sozinha e espera vaga; um toque aceita as recomendações das dúvidas."""
import unittest

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import missao
from tests.test_missao_escolhas import Base as _Base

DUVIDAS = [{"pergunta": "Qual data?", "opcoes": ["Criação", "Entrega"], "recomendada": 1}, {"pergunta": "Salva?", "opcoes": ["Sim", "Não"], "recomendada": 0},
           {"pergunta": "Sem data?", "opcoes": ["Não"], "recomendada": 9}]


class Fila(_Base):
    def nova(self, plano=True):
        mid = missao.criar("Filtro por data", str(self.repo))["id"]
        if plano:
            self.pensa(mid)
        return mid

    def cheia(self):
        return [self.rodando() for _ in range(missao.MAX_ABERTAS)]

    def estado(self, mid):
        return missao.get(mid)["estado"]

    def test_a_quarta_planeja_espera_e_comeca_quando_abre_vaga(self):
        mids = self.cheia()
        quarta, quinta = self.nova(), self.nova()
        self.assertEqual((self.estado(quarta), missao.public(missao.get(quarta))["naFila"]), ("aprovar", True))
        self.assertFalse(missao.public(missao.get(mids[0]))["naFila"])
        self.spawned.clear()
        self.assertEqual(missao.aprovar(quarta)["estado"], "aguarda")
        self.assertEqual(missao.aprovar(quinta)["estado"], "aguarda")
        missao.tick([], lambda sid: {}, sync=True)
        self.assertNotIn(missao.iniciar, [s[0] for s in self.spawned])  # sem vaga, nada começa
        self.assertFalse(missao.get(quarta).get("pasta"))
        missao.cancelar(mids[1])
        missao.tick([], lambda sid: {}, hold="cota", sync=True)
        self.assertEqual(self.estado(quarta), "aguarda")  # cota da semana no fim: espera
        missao.tick([], lambda sid: {}, sync=True)
        self.assertEqual((self.estado(quarta), self.estado(quinta)), ("iniciando", "aguarda"))  # a aprovada primeiro
        self.assertIn((missao.iniciar, quarta), self.spawned)

    def test_com_vaga_comeca_na_hora(self):
        self.rodando()
        mid = self.nova()
        self.assertFalse(missao.public(missao.get(mid))["naFila"])
        self.assertEqual(missao.aprovar(mid)["estado"], "iniciando")

    def test_planejar_e_errar_no_plano_nao_ocupam_vaga(self):
        for _ in range(3):
            self.nova()
        erro = self.nova()
        missao._change(erro, lambda x: x.update(estado="erro", volta="pensando"))
        mid = self.nova()
        self.assertEqual(missao.aprovar(mid)["estado"], "iniciando")

    def test_quem_espera_passa_na_frente(self):
        mids = self.cheia()
        primeira = self.nova()
        missao.aprovar(primeira)
        missao.cancelar(mids[0])
        depois = self.nova()
        self.assertEqual(missao.aprovar(depois)["estado"], "aguarda")

    def test_mudar_o_plano_na_fila_pede_outro_ok(self):
        self.cheia()
        mid = self.nova()
        missao.aprovar(mid)
        self.assertEqual(missao.dizer(mid, "Só no quadro novo")["estado"], "pensando")
        self.assertEqual(missao._mudou(missao.get(mid)), ["Só no quadro novo"])
        self.assertEqual(self.pensa(mid)["estado"], "aprovar")

    def test_cancela_na_fila_e_teto_do_total(self):
        self.cheia()
        mid = self.nova()
        missao.aprovar(mid)
        self.assertEqual(missao.cancelar(mid)["estado"], "cancelada")
        for _ in range(missao.MAX_FILA - missao.MAX_ABERTAS):
            self.nova(plano=False)
        with self.assertRaises(missao.Fora):
            self.nova(plano=False)

    def test_comecar_com_o_que_tem(self):
        mid = missao.criar("Filtro", str(self.repo))["id"]
        self.pensa(mid, DUVIDAS)
        missao.dizer(mid, "Criação", 0)
        with self.assertRaises(missao.Fora):  # a tela ainda mostrava a primeira
            missao.recomendado(mid, 0)
        self.spawned.clear()
        m = missao.recomendado(mid, 1)
        self.assertEqual(([d["resposta"] for d in m["duvidas"]], m["estado"]), (["Criação", "Sim", "Não"], "pensando"))
        self.assertEqual([(c.get("sobre"), c["txt"]) for c in m["conversa"][1:]], [(d["pergunta"], d["resposta"]) for d in m["duvidas"]])
        self.assertEqual(self.spawned, [(missao.pensar, mid)])
        with self.assertRaises(missao.Fora):
            missao.recomendado(mid)
        self.assertEqual(self.pensa(mid)["estado"], "aprovar")  # o plano ainda é seu


if __name__ == "__main__":
    unittest.main()
