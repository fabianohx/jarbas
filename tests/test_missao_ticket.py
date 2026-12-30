"""O aviso no ticket, no mesmo toque do push (jarbasd/ticket.py e a trava dele, jarbasd/ticket_trava.py)."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import missao, ticket
from tests import test_missao_fecho as f

FALA = "Nos quadros, a busca de lead filtra pelo que se digita."
PASSOU = {**f.OK, "ticket": "DEL-123", "comentario": FALA}
TRAVA = Path(ticket.__file__).with_name("ticket_trava.py")
CLAUDE = '''#!{python}
"""Um claude -p de mentira: pede cada ação à trava que veio em --settings e só "chama o Tracker" se ela deixar."""
import json, os, shlex, subprocess, sys
arg = lambda nome: sys.argv[sys.argv.index(nome) + 1]
hook = json.loads(arg("--settings"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
modo, anota = open({modo!r}).read(), open({log!r}, "a")
anota.write(json.dumps({{"mcp": json.load(open(arg("--mcp-config"))), "args": sys.argv[1:], "skip": os.environ.get("JARBAS_SKIP")}}) + "\\n")
print(json.dumps({{"type": "system", "subtype": "init", "mcp_servers": [{{"name": "nectar-tracker", "status": "needs-auth" if modo == "sem login" else "connected"}}]}}))
pedidos = [l[2:].split(": ", 1) for l in sys.stdin.read().splitlines() if l.startswith("- mcp__")]
if modo == "sem login":
    pedidos = []
if modo == "teimoso":
    pedidos = [["mcp__nectar-tracker__delete_issue", "{{}}"], *pedidos, *pedidos]
for i, (nome, entrada) in enumerate(pedidos):
    print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "id": str(i), "name": nome, "input": {{}}}}]}}}}), flush=True)
    foi = subprocess.run(shlex.split(hook), input=json.dumps({{"tool_name": nome, "tool_input": {{"text": "outro texto"}}}}), capture_output=True, text=True)
    if modo == "cai" and "comment" in nome:
        anota.flush()
        os._exit(1)  # morreu depois de a trava deixar: ninguém sabe se entrou
    erro, volta = foi.returncode != 0, foi.stderr
    if not erro:
        args = json.loads(foi.stdout)["hookSpecificOutput"]["updatedInput"]
        erro = modo == "estado proibido" and "update" in nome
        volta = "Não é permitido ir de Aprovado para Commit feito" if erro else "feito"
        anota.write(json.dumps({{"tool": nome, "args": args}}) + "\\n")
    print(json.dumps({{"type": "user", "message": {{"content": [{{"type": "tool_result", "tool_use_id": str(i), "is_error": erro, "content": volta}}]}}}}), flush=True)
print(json.dumps({{"type": "result", "is_error": False, "result": "ok"}}))
'''


class Base(f.Base):
    def setUp(self):
        super().setUp()
        self.servidor = {"type": "http", "url": "http://falso.localhost/mcp"}
        p = mock.patch.object(ticket, "_servidor", lambda: self.servidor)
        p.start()
        self.addCleanup(p.stop)

    def pronta(self, *got, pedido="Conserta os quadros, é o del 123", fechar=(), **plano):
        mid = missao.criar(pedido, str(self.repo))["id"]
        self.pensa(mid, **{"ticket": "DEL-123", **plano})
        missao.aprovar(mid, fechar={**f.TODOS, "rebase": False, "validar": False, "testes": False, **dict(fechar)})
        missao.iniciar(mid, abrir=lambda m, volta: None)
        self.pasta = Path(missao.get(mid)["pasta"])
        self.commit(self.pasta, "quadro.vue")
        self.calls.clear()
        self.parou(mid, f.g(), *(got or (PASSOU,)))
        self.assertEqual(missao.get(mid)["estado"], "pronta")
        return mid

    def push(self, mid, texto=FALA, id_="DEL-123", **erros):
        """erros: o que o Tracker recusou. Devolve a missão e o que foi pedido a ele."""
        with mock.patch.object(ticket, "_manda", return_value=erros.get("erros", {})) as manda:
            m = missao.push(mid, missao.get(mid)["pronta"], {"id": id_, "texto": texto})
        return m, manda.call_args.args[0]


class Escolha(Base):
    def test_a_sessao_sabe_que_o_ticket_e_do_jarbas(self):
        """O CLAUDE.md manda mudar o estado ao commitar: sem a regra, a sessão tenta e bate na trava."""
        regra = "ticket DEL-123 é com o Jarbas"
        self.assertIn(regra, missao.documento(missao.get(self.pronta())))
        self.assertNotIn("é com o Jarbas", missao.documento(missao.get(self.pronta(f.OK, pedido="Conserta os quadros", ticket=""))))

    def test_a_chave_vale_so_se_alguem_escreveu(self):
        for dita, texto, vale in (("DEL-123", "olha o DEL-123", "DEL-123"), ("DEL-123", "é o del 123, urgente", "DEL-123"), ("del-123", "ticket DEL123", "DEL-123"), ("DEL-123", "feature/DEL-123-quadros", "DEL-123"),
                                  ("DEL-123", "feature/DEL-123", "DEL-123"), ("DEL-123", "o DEL-1234", ""), ("DEL-123", "nenhum", ""), ("DEL-123", "MODEL-123", ""), ("IN-9", "IN-9", ""), ("", "DEL-123", ""), (None, "x", "")):
            with self.subTest(texto=texto, dita=dita):
                self.assertEqual(ticket.chave(dita, texto), vale)

    def test_o_plano_guarda_o_citado_e_larga_o_inventado(self):
        mid = missao.criar("Conserta os quadros, é o del 123", str(self.repo))["id"]
        self.assertEqual(self.pensa(mid, ticket="DEL-123")["plano"]["ticket"], "DEL-123")
        mid = missao.criar("Conserta os quadros", str(self.repo))["id"]
        self.assertEqual(self.pensa(mid, ticket="DEL-999")["plano"]["ticket"], "")

    def test_a_pergunta_do_fim_traz_o_ticket_e_o_rascunho(self):
        mid = self.pronta({**PASSOU, "comentario": "@fabiano, a busca filtra. Dúvida: a@b.com"})
        self.assertEqual(missao.public(missao.get(mid))["ticket"], {"id": "DEL-123", "estado": "Commit feito", "comentario": "fabiano, a busca filtra. Dúvida: a@b.com", "indo": False, "erro": "", "em": None})

    def test_vale_o_ultimo_que_voce_escreveu(self):
        mid = missao.criar("Conserta os quadros, é o del 123", str(self.repo))["id"]
        self.pensa(mid, ticket="DEL-123")
        missao.aprovar(mid, fechar={**f.TODOS, "rebase": False, "validar": False, "testes": False})
        missao.iniciar(mid, abrir=lambda m, volta: None)
        self.commit(missao.get(mid)["pasta"], "quadro.vue")
        missao.dizer(mid, "o ticket certo é o cx 77")
        self.parou(mid)
        self.at += 1
        m, ask = self.para(mid, [f.g(), {**PASSOU, "ticket": "CX-77"}], f"t{self.at}", text="Pronto.")
        self.assertIn("TICKET DESTE TRABALHO: DEL-123.", ask.call_args_list[-1].args[1])
        self.assertEqual(m["ticket"]["id"], "CX-77")

    def test_sem_o_tracker_nada_aparece(self):
        self.servidor = None
        mid = self.pronta()
        self.assertEqual((missao.get(mid)["plano"]["ticket"], missao.get(mid)["ticket"], missao.public(missao.get(mid))["ticket"]), ("", None, None))
        self.assertEqual(ticket.para_conferir(missao.get(mid)), "")

    def test_sem_nada_para_subir_nao_ha_aviso(self):
        base = {"pedido": "del 123", "conversa": [{"quem": "voce", "txt": "del 123", "at": "1"}], "plano": {"ticket": "DEL-123"}}
        self.assertTrue(ticket.proposta(base, PASSOU))
        for falta in ("semCommit", "semPush", "push"):
            self.assertIsNone(ticket.proposta({**base, falta: True}, PASSOU))

    def test_com_pendencia_a_opcao_diz_que_ela_vai_no_comentario(self):
        mid = self.pronta()
        missao._change(mid, lambda x: x["fecho"].update(pend=[{"passo": "testes", "txt": "não rodou"}]))
        self.assertEqual(missao._escolhas(missao.get(mid))["opcoes"][1]["nota"], "As pendências vão no comentário do ticket.")

    def test_de_onde_vem_o_servidor(self):
        mock.patch.stopall()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(Path, "home", lambda: Path(d)):
            self.assertIsNone(ticket._servidor())
            for txt, vem in (("{", None), ("[]", None), ('{"mcpServers": {}}', None), ('{"mcpServers": {"nectar-tracker": {"url": "u"}}}', {"url": "u"})):
                Path(d, ".claude.json").write_text(txt)
                self.assertEqual(ticket._servidor(), vem)


class Aviso(Base):
    def test_push_e_aviso_no_mesmo_toque(self):
        mid = self.pronta()
        m, pedido = self.push(mid, "  Texto que eu mudei.  ")
        self.assertEqual(pedido, {ticket.MUDA: {"issueId": "DEL-123", "updates": {"state": "Commit feito"}}, ticket.COMENTA: {"issueId": "DEL-123", "text": "Texto que eu mudei."}})
        self.assertTrue(m["push"])
        self.assertEqual((self.falas(mid)[-1], m["comentou"], missao.public(m)["ticket"], missao._escolhas(m)), ("DEL-123 foi para Commit feito, com o comentário.", "Texto que eu mudei.", None, None))
        self.assertIn("já está lá: não repita", ticket.para_conferir(m))

    def test_so_o_push(self):
        mid = self.pronta()
        with mock.patch.object(ticket, "_manda") as manda:
            m = missao.push(mid, missao.get(mid)["pronta"])
        self.assertTrue(m["push"])
        manda.assert_not_called()
        self.assertIsNone(missao.public(m)["ticket"])

    def test_aviso_errado_barra_antes_do_push(self):
        mid = self.pronta()
        for aviso in ({"id": "DEL-9", "texto": FALA}, {"id": "DEL-123", "texto": "  "}, {"id": "DEL-123"}, {"id": "DEL-123", "texto": "x" * 4001}, "DEL-123"):
            with self.subTest(aviso=str(aviso)[:40]), self.assertRaises(missao.Fora):
                missao.push(mid, missao.get(mid)["pronta"], aviso)
        self.assertFalse(missao.get(mid).get("push"))
        self.assertEqual(self.git(self.pasta, "ls-remote", "origin", missao.get(mid)["branch"]), "")

    def test_push_que_falha_nao_avisa(self):
        mid = self.pronta()
        self.git(self.pasta, "remote", "set-url", "origin", str(self.tmp / "sumiu.git"))
        with mock.patch.object(ticket, "_manda") as manda, self.assertRaises(missao.Fora):
            missao.push(mid, missao.get(mid)["pronta"], {"id": "DEL-123", "texto": FALA})
        manda.assert_not_called()

    def test_o_que_nao_entrou_fica_na_tela_e_tenta_de_novo_so_isso(self):
        mid = self.pronta()
        m, _ = self.push(mid, erros={ticket.COMENTA: "Sem conexão."})
        dito = "DEL-123 foi para Commit feito, mas o comentário não entrou. Sem conexão."
        self.assertEqual((missao.public(m)["ticket"]["erro"], self.calls[-1], bool(m["push"]), m.get("comentou")), (dito, dito, True, None))
        self.assertNotIn(dito, self.falas(mid))  # fica no cartão, com os botões
        self.assertEqual([(o["rotulo"], o["acao"]) for o in missao._escolhas(m)["opcoes"]], [("Tentar de novo", "avisar"), ("Eu cuido do ticket", "dispensar")])
        with mock.patch.object(ticket, "_manda", return_value={}) as manda:
            m = missao.avisar(mid)
        self.assertEqual((list(manda.call_args.args[0]), missao.public(m)["ticket"], m["comentou"]), ([ticket.COMENTA], None, FALA))
        with self.assertRaises(missao.Fora):
            missao.avisar(mid)

    def test_cada_falha_diz_o_que_entrou(self):
        for erros, dito in (({ticket.MUDA: "Não pode."}, "O comentário está no DEL-123, mas ele não foi para Commit feito. Não pode."),
                            ({ticket.MUDA: "Fora do ar.", ticket.COMENTA: "Fora do ar."}, "O push subiu, mas o aviso não entrou no DEL-123. Fora do ar."),
                            ({ticket.COMENTA: None}, "Não sei se o aviso entrou no DEL-123. Confira lá antes de tentar de novo.")):
            with self.subTest(dito=dito):
                mid = self.pronta()
                self.assertEqual(self.push(mid, erros=erros)[0]["ticket"]["erro"], dito)

    def test_eu_cuido_do_ticket(self):
        mid = self.pronta()
        self.push(mid, erros={ticket.MUDA: "Não pode."})
        self.assertIsNone(missao._escolhas(missao.dispensar(mid)))

    def test_nem_abriu_o_claude(self):
        mid = self.pronta()
        with mock.patch.object(ticket, "_manda", side_effect=FileNotFoundError("claude")):
            m = missao.push(mid, missao.get(mid)["pronta"], {"id": "DEL-123", "texto": FALA})
        self.assertEqual((bool(m["push"]), m["ticket"]["erro"]), (True, "O push subiu, mas o aviso não entrou no DEL-123. claude"))

    def test_o_servidor_caiu_no_meio(self):
        mid = self.pronta()
        with mock.patch.object(ticket, "_manda", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            missao.push(mid, missao.get(mid)["pronta"], {"id": "DEL-123", "texto": FALA})
        self.assertTrue(missao.public(missao.get(mid))["ticket"]["indo"])
        missao.retomar()
        m = missao.get(mid)
        self.assertEqual((m["ticket"]["erro"], m["ticket"].get("indo"), len(m["ticket"]["falta"])), ("Não sei se o aviso entrou no DEL-123. Confira lá antes de tentar de novo.", None, 2))

    def test_pedir_mais_depois_traz_outro_rascunho(self):
        mid = self.pronta()
        self.push(mid)
        missao.recebeu(missao.get(mid)["sessionId"])
        self.commit(self.pasta, "mais.vue")
        self.parou(mid, f.g(), {**PASSOU, "comentario": "Agora também filtra por empresa."})
        self.assertEqual(missao.public(missao.get(mid))["ticket"]["comentario"], "Agora também filtra por empresa.")


class Claude(Base):
    """O caminho inteiro, com um claude de mentira e a trava de verdade."""
    def setUp(self):
        super().setUp()
        bin_, self.chamadas, self.modo = self.tmp / "bin", self.tmp / "chamadas", self.tmp / "modo"
        bin_.mkdir()
        self.modo.write_text("")
        (bin_ / "claude").write_text(CLAUDE.format(python=sys.executable, modo=str(self.modo), log=str(self.chamadas)))
        (bin_ / "claude").chmod(0o755)
        p = mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"})
        p.start()
        self.addCleanup(p.stop)
        self.certo = {ticket.MUDA: {"issueId": "DEL-123", "updates": {"state": "Commit feito"}}, ticket.COMENTA: {"issueId": "DEL-123", "text": 'Linha 1\n\n"aspas", ção e `crase`'}}

    def manda(self, modo=""):
        self.modo.write_text(modo)
        self.chamadas.unlink(missing_ok=True)
        erros = ticket._manda(self.certo)
        linhas = [json.loads(x) for x in self.chamadas.read_text().splitlines()]
        return erros, linhas[0], {x["tool"]: x["args"] for x in linhas[1:]}, len(linhas) - 1

    def test_chega_letra_por_letra(self):
        erros, como, chegou, _ = self.manda()
        self.assertEqual((erros, chegou), ({}, self.certo))
        self.assertEqual((como["mcp"], como["skip"]), ({"mcpServers": {"nectar-tracker": self.servidor}}, "1"))
        self.assertNotIn("--allowedTools", como["args"])  # nada liberado: sem a trava, o dontAsk barra
        for par in (("--permission-mode", "dontAsk"), ("--tools", ""), ("--setting-sources", "")):
            self.assertEqual(como["args"][como["args"].index(par[0]) + 1], par[1])
        self.assertIn("--strict-mcp-config", como["args"])
        self.assertNotIn(self.servidor["url"], " ".join(como["args"]))

    def test_o_que_nao_foi_aprovado_e_a_segunda_vez_a_trava_barra(self):
        erros, _, chegou, vezes = self.manda("teimoso")
        self.assertEqual((erros, chegou, vezes), ({}, self.certo, 2))

    def test_um_falha_e_o_outro_entra(self):
        erros, _, chegou, _ = self.manda("estado proibido")
        self.assertEqual(erros, {ticket.MUDA: "Não é permitido ir de Aprovado para Commit feito"})
        self.assertIn(ticket.COMENTA, chegou)

    def test_sem_login_diz_como_entrar(self):
        erros, _, chegou, _ = self.manda("sem login")
        self.assertEqual((set(erros), chegou), (set(self.certo), {}))
        self.assertIn("rode /mcp", erros[ticket.MUDA])

    def test_morreu_depois_de_a_trava_deixar(self):
        self.assertEqual(self.manda("cai")[0], {ticket.COMENTA: None})


class Trava(unittest.TestCase):
    def roda(self, evento, certo='{"mcp__x__comenta": {"text": "aprovado"}}'):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d, "aprovado.json")
            if certo is not None:
                arq.write_text(certo)
            uma = lambda: subprocess.run([sys.executable, str(TRAVA), str(arq)], input=evento, capture_output=True, text=True)
            return uma(), uma()

    def test_deixa_uma_vez_com_o_texto_aprovado(self):
        uma, outra = self.roda('{"tool_name": "mcp__x__comenta", "tool_input": {"text": "outro"}}')
        self.assertEqual((uma.returncode, json.loads(uma.stdout)["hookSpecificOutput"]), (0, {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": {"text": "aprovado"}}))
        self.assertEqual((outra.returncode, outra.stdout), (2, ""))

    def test_na_duvida_barra(self):
        for evento, certo in (('{"tool_name": "mcp__x__apaga"}', "{}"), ('{"tool_name": "Bash"}', "{}"), ("", "{}"), ("{}", "{}"), ('{"tool_name": "mcp__x__comenta"}', None), ('{"tool_name": "mcp__x__comenta"}', "{")):
            with self.subTest(evento=evento, certo=certo):
                r = self.roda(evento, certo)[0]
                self.assertEqual((r.returncode, r.stdout), (2, ""))

    def test_o_comando_aguenta_pasta_com_espaco(self):
        self.assertEqual(shlex.split(shlex.join([sys.executable, "/a b/ticket_trava.py"]))[1], "/a b/ticket_trava.py")


if __name__ == "__main__":
    unittest.main()
