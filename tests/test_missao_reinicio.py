"""O servidor do Jarbas morre e volta: durante a conferência e durante o push. O remoto é um repositório git temporário."""
import unittest
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import missao
from tests import test_missao as tm  # o módulo, não a classe: importar a classe rodaria tudo dela de novo

OK = {"aprovado": True, "achados": [], "resumo": "Tela pronta."}


class Morreu(BaseException):
    """O processo acabou: nenhum except do jarbasd pode tratar isto."""


class ReinicioTest(unittest.TestCase):
    setUp = tm.MissaoTest.setUp
    git = tm.MissaoTest.git
    commit = tm.MissaoTest.commit
    pensa = tm.MissaoTest.pensa
    rodando = tm.MissaoTest.rodando
    para = tm.MissaoTest.para

    def voltar(self):
        missao._busy.clear()  # só existia na memória do processo que morreu
        missao.retomar()

    def remoto(self):
        return self.git(self.repo, "ls-remote", "origin", "refs/heads/feat/*")

    def test_morre_durante_a_conferencia_ela_recomeca_uma_vez_e_entrega(self):
        mid = self.rodando()
        self.commit(missao.get(mid)["pasta"], "b.txt")
        with self.assertRaises(Morreu):
            self.para(mid, [tm.gerente("conferir", ""), Morreu()], "t1")
        m = missao.get(mid)
        self.assertEqual((m["estado"], m.get("conferindo"), m["falhas"], m["reprovas"]), ("trabalhando", "t1", 0, 0))
        self.spawned.clear()
        self.voltar()
        self.assertEqual(self.spawned, [])  # a sessão não é reaberta: a volta do servidor cuida
        m, ask = self.para(mid, [OK], "t1")
        self.assertEqual(([c.args[2] for c in ask.call_args_list], m["estado"]), ([missao.CONFERE_SCHEMA], "pronta"))
        self.assertEqual(self.para(mid, [], "t1")[1].call_count, 0)
        self.assertEqual((self.sent, self.remoto()), ([], ""))  # entregue, e nada subiu sem o OK

    def morre_no_push(self, depois_de_subir):
        mid = self.rodando()
        self.commit(missao.get(mid)["pasta"], "b.txt")
        m, _ = self.para(mid, [tm.gerente("conferir", ""), OK], "t1")
        subidas = self.tmp / "subidas"  # uma linha por ref que o remoto de fato atualizou
        hook = self.tmp / "origem.git" / "hooks" / "post-receive"
        hook.write_text(f"#!/bin/sh\ncat >> '{subidas}'\n")
        hook.chmod(0o755)
        git, pushes = missao._git, []

        def cai(cwd, *args, **k):
            if args[0] != "push":
                return git(cwd, *args, **k)
            pushes.append(args)
            if depois_de_subir:
                git(cwd, *args, **k)
            raise Morreu()
        with mock.patch.object(missao, "_git", cai), self.assertRaises(Morreu):
            missao.push(mid, m["pronta"])
        self.voltar()

        def vigia(cwd, *args, **k):
            if args[0] == "push":
                pushes.append(args)
            return git(cwd, *args, **k)
        with mock.patch.object(missao, "_git", vigia):
            for at in ("t1", "t2", "t3"):
                self.assertEqual(self.para(mid, [], at)[1].call_count, 0)
        now = missao.get(mid)
        self.assertEqual((now["estado"], now.get("push"), len(pushes)), ("pronta", None, 1))  # sozinho, nada sobe
        self.assertEqual(bool(self.remoto()), depois_de_subir)
        self.assertTrue(missao.push(mid, now["pronta"])["push"])  # o seu OK de novo: não ficou preso
        self.assertEqual(self.remoto().split(), [m["aprovado"], f"refs/heads/{m['branch']}"])
        self.assertEqual(len(subidas.read_text().splitlines()), 1)  # o remoto só andou uma vez
        with self.assertRaises(missao.Fora):
            missao.push(mid)

    def test_morre_no_push_antes_de_subir(self):
        self.morre_no_push(depois_de_subir=False)

    def test_morre_no_push_depois_de_subir_e_antes_de_anotar(self):
        self.morre_no_push(depois_de_subir=True)


if __name__ == "__main__":
    unittest.main()
