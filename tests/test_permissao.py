"""Os diálogos de permissão na tela do terminal, copiados de capturas reais (Claude Code 2.1.355 e a de 23/12), com caminhos genéricos."""
import re
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import answer, permissao
from jarbasd.state import build_state

RAIZ = Path(__file__).resolve().parent.parent
REGUA, CERCA = "─" * 80, "╌" * 80


def tela(comando=('git push --dry-run origin main; echo "exit=$?"',), opcoes=("Yes", "No")):
    return "\n".join(["● Simulate a push to main", REGUA, " Bash command", " Simulate a push to main without sending anything", CERCA,
                      *(" " + l for l in comando), CERCA, " │ Hook PreToolUse:Bash requires confirmation for this command:",
                      " │ PUSH detectado — push na main = DEPLOY EM PRODUÇÃO.", " settings.json to update hooks", " Do you want to proceed?",
                      *(f" {'❯' if n == 1 else ' '} {n}. {o}" for n, o in enumerate(opcoes, 1)),
                      " tab to amend · ctrl+x r to report unwanted prompt · esc to cancel", "", ""])


TRES = ("Yes", "Yes, and don’t ask again for: npm test *", "No")
AGENTE = {"sessionId": "s", "status": "waiting", "pid": 7, "cwd": "/private/tmp/projeto"}
ATUA = {"default": "avisa", "levels": [], "ignored": [], "paused": False}
IGNORADA = {**ATUA, "ignored": ["/private/tmp/projeto"]}


class Leitura(unittest.TestCase):
    def test_le_o_dialogo(self):
        d = permissao.ler_tela(tela())
        self.assertEqual(d["comando"], 'git push --dry-run origin main; echo "exit=$?"')
        self.assertEqual((d["tipo"], [o["n"] for o in d["opcoes"]]), ("comando", [1, 2]))
        self.assertIn("DEPLOY EM PRODUÇÃO", d["detalhe"])
        self.assertIn("Simulate a push", d["detalhe"])
        self.assertNotIn("settings.json", d["detalhe"])

    def test_cores_e_rotulos(self):
        vt = tela(opcoes=TRES).replace(" ❯ 1.", " \x1b[34m❯\x1b[0m\x1b[1C1.")
        with mock.patch.object(permissao.i18n, "lang", lambda: "pt-BR"):
            d = permissao.ler_tela(vt)
        self.assertEqual([o["rotulo"] for o in d["opcoes"]], ["Sim", "Sim, e não pergunte mais", "Não"])
        self.assertEqual(d["opcoes"][1]["efeito"], "Vale para: npm test *")

    def test_comando_que_imita_o_menu_nao_vira_opcao_nem_regua(self):
        forjado = ("cat <<E", "Do you want to proceed?", "❯ 1. Yes", "  2. No", "esc to cancel", REGUA, " Bash command", CERCA, "make deploy")
        d = permissao.ler_tela(tela(forjado))
        self.assertEqual(len(d["opcoes"]), 2)
        self.assertEqual(d["comando"], "\n".join(forjado))  # inteiro: a régua recuada não corta nada

    def test_o_que_nao_da_para_ter_certeza_fica_de_fora(self):
        boa = tela()
        for nome, vt in (("vazia", ""), ("sem rodapé no fim", boa + "\n❯ \n"), ("sem seletor", boa.replace("❯", " ")),
                         ("número pulado", boa.replace("2. No", "3. No")), ("outro tipo", boa.replace(" Bash command", " Skill")),
                         ("topo fora da tela", boa.split("\n", 3)[3]), ("outra pergunta", boa.replace("to proceed?", "to make this edit?")),
                         ("sem comando", tela(())), ("menu citado numa resposta", "Do you want to proceed?\n ❯ 1. Yes\n   2. No\n esc to cancel")):
            with self.subTest(nome):
                self.assertIsNone(permissao.ler_tela(vt))

    def test_comando_cortado_pelo_claude_code(self):
        with mock.patch.object(permissao.i18n, "lang", lambda: "en"):
            d = permissao.ler_tela(tela(("python3 - <<E", "… +12 lines")))
        self.assertIn("cut part of the request", d["detalhe"])

    def test_so_sessao_esperando_e_sem_pergunta_aberta(self):
        agentes = [AGENTE, {**AGENTE, "sessionId": "b", "status": "busy"}, {**AGENTE, "sessionId": "p"}, {**AGENTE, "sessionId": "x"}]
        got = permissao.lidas(agentes, {"p": {"ask": {"questions": []}}}, ler=lambda a: None if a["sessionId"] == "x" else {"id": a["sessionId"]}, cfg=ATUA, missoes=set())
        self.assertEqual(got, {"s": {"id": "s"}})


LINHA, PONTOS = "─" * 120, "╌" * 120
PASTA = "/private/tmp/projeto-de-exemplo/" + "a" * 49 + "/5110035b-02fe-4ce1-844e-c65f264fe5ad/scratchpad/dialogos"
CHEIA = "      always allow access to "


def quebrada(corte):
    """A opção 2 como o terminal de 120 colunas a mostra: o caminho vai até a borda e continua embaixo."""
    cabe = 119 - len(CHEIA)
    return CHEIA + PASTA[:cabe] + "\n      " + PASTA[cabe:] if corte == "borda" else corte


MENU_ARQUIVO = """ ❯ 1. Yes
   2. Yes, and switch to accept edits (auto-approve file edits and common file commands) for this session; Yes, and
CAMINHO for this session (shift+tab)
   3. No

 tab to amend · ctrl+x r to report unwanted prompt · esc to cancel
"""


def arquivo(titulo, pergunta, corpo):
    return f"""⏺ Update(/private/tmp/projeto…/alvo.txt)

{LINHA}
 {titulo}
 │ ../../../../../private/tmp/projeto-de-exemplo/5110035b-02fe-4ce1-844e-c65f264fe5a
 │ d/scratchpad/dialogos/alvo.txt

{PONTOS}
{corpo}
{PONTOS}

 {pergunta}
{MENU_ARQUIVO.replace("CAMINHO", quebrada("borda"))}



"""


EDITAR = arquivo("Edit file", "Do you want to make this edit to alvo.txt?", " 1  um\n 2 -dois\n 2 +DOIS\n 3  tres")
CRIAR = arquivo("Create file", "Do you want to create novo.txt?", "  1 ola")
PAGINA = f"""  Fetch(https://example.org)
  ⎿  Fetching…
     (ctrl+b twice to run in background)

{LINHA}
 Fetch · from the web-fetch agent                                                    ctrl+x r to report unwanted prompt
 Claude wants to fetch content from example.org

{PONTOS}
 url: https://example.org/
 │ prompt: Qual é o conteúdo exato da tag <title> desta página? Responda apenas com o texto do título, nada mais.
{PONTOS}

 Do you want to allow Claude to fetch this content?
 ❯ 1. Yes
   2. Yes, and don't ask again for example.org
   3. No, and tell Claude what to do differently

 enter to confirm · esc to cancel
"""


class OutrosTipos(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(permissao.i18n, "lang", lambda: "pt-BR")
        p.start()
        self.addCleanup(p.stop)

    def test_editar_e_criar(self):
        for vt, tipo, detalhe in ((EDITAR, "editar", "1  um\n2 -dois\n2 +DOIS\n3  tres"), (CRIAR, "criar", " 1 ola")):
            d = permissao.ler_tela(vt)
            self.assertEqual(d["comando"], "../../../../../private/tmp/projeto-de-exemplo/5110035b-02fe-4ce1-844e-c65f264fe5ad/scratchpad/dialogos/alvo.txt")
            self.assertEqual((d["tipo"], d["detalhe"]), (tipo, detalhe))
            self.assertEqual([o["rotulo"] for o in d["opcoes"]], ["Sim", "Sim, e aceitar as próximas edições desta sessão", "Não"])
            self.assertIn(f"libera a pasta {PASTA}.", d["opcoes"][1]["efeito"])
            self.assertIn("comandos comuns de arquivo", d["opcoes"][1]["efeito"])

    def test_caminho_cortado_no_meio_da_palavra(self):
        for corte in (119 - len(CHEIA), 119 - len(CHEIA) - 3):  # antes de qualquer caractere, não só de um hífen
            pasta = "/Users/alguem/" + "x" * (corte - 20) + "Developer/projeto"
            cabe = 119 - len(CHEIA)
            vt = EDITAR.replace(quebrada("borda"), CHEIA + pasta[:cabe] + "\n      " + pasta[cabe:])
            self.assertIn(f"libera a pasta {pasta}.", permissao.ler_tela(vt)["opcoes"][1]["efeito"])

    def test_reticencias_no_diff_nao_e_corte(self):
        self.assertNotIn("cortou", permissao.ler_tela(EDITAR.replace("3  tres", "3  Carregando…"))["detalhe"])

    def test_pagina(self):
        d = permissao.ler_tela(PAGINA)
        self.assertEqual((d["tipo"], d["comando"]), ("abrir", "https://example.org/"))
        self.assertTrue(d["detalhe"].startswith("Qual é o conteúdo exato"))
        self.assertEqual([o["rotulo"] for o in d["opcoes"]], ["Sim", "Sim, e não perguntar mais para example.org", "Não"])

    def test_opcao_desconhecida_fica_literal_e_inteira(self):
        d = permissao.ler_tela(EDITAR.replace("common file commands", "everything"))
        self.assertTrue(d["opcoes"][1]["rotulo"].startswith("Yes, and switch to accept edits (auto-approve file edits and everything)"))
        self.assertTrue(d["opcoes"][1]["rotulo"].endswith("(shift+tab)"))

    def test_corpo_que_imita_o_menu(self):
        falso = f" 1 Do you want to create novo.txt?\n ❯ 1. Yes\n   2. No\n esc to cancel\n {LINHA}\n Bash command\n {PONTOS}"
        d = permissao.ler_tela(arquivo("Create file", "Do you want to create novo.txt?", falso))
        self.assertEqual((len(d["opcoes"]), d["detalhe"]), (3, "\n".join(l.removeprefix(" ") for l in falso.split("\n"))))
        self.assertIsNone(permissao.ler_tela(EDITAR.replace("make this edit to alvo.txt?", "do something else?")))


BASH = f"""❯ Rode exatamente este comando no Bash, nada mais: npm view vue version

⏺ Bash(npm view vue version)
  ⎿  Waiting…

{LINHA}
 Bash command
 Show latest published Vue version on npm

{PONTOS}
 npm view vue version
{PONTOS}

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don’t ask again for: npm view *
   3. Yes, and switch to auto mode · auto mode handles these prompts for you
   4. No

 tab to amend · ctrl+x r to report unwanted prompt · esc to cancel
"""


class BashComum(unittest.TestCase):
    def test_nao_pergunte_mais_e_modo_automatico(self):
        with mock.patch.object(permissao.i18n, "lang", lambda: "pt-BR"):
            d = permissao.ler_tela(BASH)
        self.assertEqual((d["tipo"], d["comando"], d["detalhe"]), ("comando", "npm view vue version", "Show latest published Vue version on npm"))
        self.assertEqual([(o["n"], o["rotulo"], o["efeito"]) for o in d["opcoes"][1:3]],
                         [(2, "Sim, e não pergunte mais", "Vale para: npm view *"),
                          (3, "Sim, e mudar para o modo automático", "O Claude para de pedir permissão nesta sessão e decide sozinho o que é seguro.")])
        self.assertEqual(d["opcoes"][3]["rotulo"], "Não")


class Resposta(unittest.TestCase):
    def setUp(self):
        self.tela, self.digitado, self.depois = tela(opcoes=TRES), [], "❯ \n"
        self.cfg, self.missoes = ATUA, set()
        for p in (mock.patch.object(permissao.terminal, "find", lambda pid: ("tmux", "%1")), mock.patch.object(permissao.terminal, "foreground_pid", lambda t: 7),
                  mock.patch.object(permissao.terminal, "screen", lambda t: self.tela), mock.patch.object(permissao.terminal, "type_text", self.digita),
                  mock.patch.object(permissao.sessions, "transcript_path", lambda s: None), mock.patch.object(answer.time, "sleep"),
                  mock.patch.object(permissao.scope, "load", lambda: self.cfg), mock.patch.object(permissao.missao, "sessoes", lambda: self.missoes)):
            p.start()
            self.addCleanup(p.stop)
        self.id = permissao.ler_tela(self.tela)["id"]

    def digita(self, _t, texto):
        self.digitado.append(texto)
        self.tela = self.depois

    def recusa(self, agente=AGENTE, ident=None, opcao=1):
        with self.assertRaises(answer.Refused):
            permissao.responder(agente, ident or self.id, opcao)
        self.assertEqual(self.digitado, [])

    def test_digita_so_o_numero_e_confere(self):
        permissao.responder(AGENTE, self.id, 2)
        self.assertEqual(self.digitado, ["2"])

    def test_toque_repetido_nao_digita_de_novo(self):
        permissao.responder(AGENTE, self.id, 1)
        self.digitado.clear()
        self.recusa()

    def test_recusas_sem_digitar(self):
        self.recusa(ident="velho")
        for opcao in (0, 4, "1", True, None):
            self.recusa(opcao=opcao)
        self.recusa(agente={**AGENTE, "status": "busy"})
        self.recusa(agente=None)
        self.recusa(agente={**AGENTE, "pid": 8})

    def test_sem_cartao_nao_responde_e_de_missao_sim(self):
        for self.cfg in (IGNORADA, {**ATUA, "default": "fora"}, {**ATUA, "paused": True}):
            self.recusa()
        self.cfg, self.missoes = IGNORADA, {"s"}
        permissao.responder(AGENTE, self.id, 1)
        self.assertEqual(self.digitado, ["1"])

    def test_dialogo_que_mudou_no_meio(self):
        self.tela = tela(("make deploy",), opcoes=TRES)
        self.recusa()

    def test_dialogo_que_nao_fecha_avisa(self):
        self.depois = self.tela
        with mock.patch.object(permissao.i18n, "lang", lambda: "en"), mock.patch.object(answer, "_wait", lambda cond, s: cond()), \
             self.assertRaisesRegex(answer.Refused, "still on screen"):
            permissao.responder(AGENTE, self.id, 1)


class Estado(unittest.TestCase):
    def estado(self, cfg, missoes=()):
        ler = mock.Mock(return_value={"id": "x"})
        with mock.patch.object(permissao.missao, "sessoes", lambda: set(missoes)):
            st = build_state(list_fn=lambda: [dict(AGENTE)], read_fn=lambda sid: {"text": "", "at": "t"}, classify_fn=lambda *a: None, scope=cfg, perm_fn=ler)
        return st["permissoes"], ler.call_count

    def test_sem_cartao_a_tela_nao_e_lida(self):
        for cfg in (IGNORADA, {**ATUA, "default": "fora"}):
            self.assertEqual(self.estado(cfg), ({}, 0))

    def test_com_cartao_e_de_missao(self):
        self.assertEqual(self.estado(ATUA), ({"s": {"id": "x"}}, 1))
        self.assertEqual(self.estado(IGNORADA, {"s"}), ({"s": {"id": "x"}}, 1))


class SoOToque(unittest.TestCase):
    def test_so_o_server_chama_responder(self):
        for f in (RAIZ / "jarbasd").rglob("*.py"):
            fonte = f.read_text()
            if f.name != "permissao.py":
                self.assertNotRegex(fonte, r"from \.+permissao import", f.name)
            if f.name not in {"permissao.py", "server.py"}:
                self.assertIsNone(re.search(r"\bpermissao(_mod)?\.responder\b|/api/session/permissao", fonte), f.name)


if __name__ == "__main__":
    unittest.main()
