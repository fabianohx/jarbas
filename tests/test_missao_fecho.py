"""O fim da missão sem te chamar: commit, rebase, ciclos na tela, testes e build, até a pergunta do push (jarbasd/fecho.py)."""
import json
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import fecho, missao
from jarbasd import missao_trava as trava
from tests import test_missao as base

OK = {"aprovado": True, "achados": [], "resumo": "Quadros prontos.", "prova": "Li o diff."}
NAO = {"aprovado": False, "achados": ["falta o botão"], "resumo": "Falta o botão."}
TODOS = {**fecho.PADRAO, "raiz": "main"}


def g(acao="conferir", msg="", limpo=False, resumo="Andou.", pular=(), etapa=3, **k):
    return {**base.gerente(acao, msg, etapa), "resumo": resumo, "limpo": limpo, "pular": list(pular), **k}


class Base(unittest.TestCase):
    git, commit, para = (getattr(base.MissaoTest, n) for n in ("git", "commit", "para"))

    def setUp(self):
        base.MissaoTest.setUp(self)
        self.log, self.at = self.tmp / "s.jsonl", 0
        self.log.write_text("")
        for p in (mock.patch.object(missao.sessions, "transcript_path", lambda sid: self.log), mock.patch.object(missao.servers, "srv_list", lambda **k: [])):
            p.start()
            self.addCleanup(p.stop)

    def pensa(self, mid, **plano):
        missao.pensar(mid, ask=lambda *a, **k: {"duvidas": [], "plano": {**base.PLANO, **plano}})
        return missao.get(mid)

    def aberta(self, fechar=(), **plano):
        """Missão de pasta própria, aprovada com a linha "Pronto", com um commit dela."""
        mid = missao.criar("Quero ver o uso", str(self.repo))["id"]
        self.pensa(mid, **plano)
        missao.aprovar(mid, fechar={**TODOS, **dict(fechar)})
        missao.iniciar(mid, abrir=lambda m, volta: None)
        self.calls.clear()
        self.pasta = Path(missao.get(mid)["pasta"])
        self.commit(self.pasta, "quadro.vue")
        return mid

    def alguem(self, arquivo="outro.txt", texto="de outra pessoa", branch="main", de="origem.git"):
        """Outra pessoa manda um commit para o servidor."""
        outro = self.tmp / ("outro-" + de)
        if not outro.exists():
            self.git(self.tmp, "clone", "-q", de, outro.name)
        self.git(outro, "fetch", "-q")
        self.git(outro, "checkout", "-q", "-B", branch, f"origin/{branch}")
        (outro / arquivo).write_text(texto)
        self.git(outro, "add", arquivo)
        self.git(outro, "commit", "-q", "--author=Outra <outra@t>", "-m", "de outra pessoa: " + arquivo)
        self.git(outro, "push", "-q", "origin", branch)
        return self.git(outro, "rev-parse", "HEAD")

    def parou(self, mid, *got, text="Pronto, fiz este passo.", **k):
        """A sessão termina um turno; got: o que o gerente (e a conferência) respondem."""
        self.at += 1
        return self.para(mid, list(got), f"t{self.at}", text=text, **k)[0]

    def dito(self, k=-1):
        """O que foi para a sessão, já aberto quando vai por arquivo."""
        txt = self.sent[k]
        achou = re.match(r"Leia (\S+recado\.md) inteiro", txt)
        return Path(achou.group(1)).read_text() if achou else txt

    def usa_a_tela(self, mid, linha="click http://uso.localhost Salvar"):
        missao._registra(mid, linha)

    def anota(self, **e):
        """Uma linha na transcrição da sessão."""
        with self.log.open("a") as f:
            f.write(json.dumps({"timestamp": "2099-01-01T00:00:00Z", **e}) + "\n")

    def roda(self, cmd="npx vitest run", saida="ok", erro=False):
        """A sessão rodou um comando neste passo; saida: o que o Claude Code guardou da resposta. Devolve o id do pedido."""
        self.pedidos = getattr(self, "pedidos", 0) + 1
        ref = f"toolu_{self.pedidos}"
        self.anota(type="assistant", message={"content": [{"type": "tool_use", "id": ref, "name": "Bash", "input": {"command": cmd}}]})
        self.anota(type="user", message={"content": [{"type": "tool_result", "tool_use_id": ref, "content": saida, "is_error": erro}]})
        return ref

    def falas(self, mid):
        return [c["txt"] for c in missao.get(mid)["conversa"] if c["quem"] == "jarbas"]

    def pend(self, mid):
        return {p["passo"]: p["txt"] for p in missao.get(mid)["fecho"]["pend"]}

    def ate(self, mid, passo, rebase=True):
        """Leva o fechamento até este passo, tudo dando certo."""
        m = self.parou(mid, g(), OK)
        while m["fecho"]["passo"] != passo:
            aqui = m["fecho"]["passo"]
            if aqui == "rebase":
                self.git(m["fecho"].get("onde") or self.pasta, "rebase", "-q", "origin/main")
            if aqui == "validar":
                self.usa_a_tela(mid)
            if aqui == "testes":
                self.roda()
            antes = (aqui, m["fecho"]["ciclo"])
            m = self.parou(mid, g(limpo=True), OK)
            self.assertNotEqual((m["fecho"]["passo"], m["fecho"]["ciclo"]), antes, "o passo não andou")
        return m


class Fluxo(Base):
    def test_fecha_sozinha_e_so_chama_no_fim(self):
        mid = self.aberta()
        self.alguem()
        m = self.parou(mid, g(), text="Etapas prontas. Mudei o quadro.")
        self.assertEqual((m["fecho"]["passo"], m["estado"]), ("rebase", "trabalhando"))  # está tudo em commit: nem gasta a mensagem
        self.assertIn(f"git -C {self.pasta} rebase origin/main", self.dito())
        self.git(self.pasta, "rebase", "-q", "origin/main")
        m = self.parou(mid, g())
        self.assertIn("Rebase com a main feito: 1 commit novo.", self.falas(mid))
        self.assertIn("ciclo 1 de validação na tela", self.dito())
        self.usa_a_tela(mid)
        m = self.parou(mid, g(limpo=True))
        self.assertEqual(self.falas(mid)[-1], "Ciclo 1 limpo. Falta mais um.")
        self.assertIn("ciclo 2 de validação na tela, com foco em estado vazio", self.dito())
        self.usa_a_tela(mid)
        self.parou(mid, g(limpo=True))
        self.assertIn("testes e build", self.dito())
        self.roda()
        self.assertEqual(self.calls, [])
        self.at += 1
        m, ask = self.para(mid, [g(resumo="214 testes passaram."), OK], f"t{self.at}", text="Rodei tudo.")
        self.assertEqual((m["estado"], m["fecho"]["passo"], m["fecho"]["pend"], len(self.calls)), ("pronta", "", [], 1))
        self.assertIn("seu OK para o push", self.calls[0])
        doc = ask.call_args_list[-1].args[1]
        for tem in ("rebase com a main: feito", "2 ciclos limpos seguidos", "`npx vitest run`", "Mudei o quadro.", "Rodei tudo."):
            self.assertIn(tem, doc)
        self.assertEqual(missao.public(m)["entrega"]["prova"], "2 ciclos limpos seguidos na tela. Li o diff.")
        self.assertTrue(missao.push(mid, m["pronta"])["push"])
        self.assertEqual(self.git(self.pasta, "for-each-ref", "refs/jarbas"), "")  # subiu: os pontos de volta saem

    def test_sem_a_linha_pronto_segue_como_era(self):
        mid = missao.criar("Quero ver o uso", str(self.repo))["id"]
        self.pensa(mid)
        missao.aprovar(mid)
        missao.iniciar(mid, abrir=lambda m, volta: None)
        self.commit(missao.get(mid)["pasta"], "b.txt")
        m, ask = self.para(mid, [base.gerente("conferir", ""), OK], "t1")
        self.assertEqual((m["estado"], m.get("fecho"), ask.call_args_list[0].args[2] is missao.GERENTE_SCHEMA), ("pronta", None, True))
        self.assertNotIn("Jarbas fecha a missão", (missao.DIR / mid / "missao.md").read_text())

    def test_pasta_propria_sem_mudanca_entrega_a_resposta(self):
        mid = missao.criar("Por que está lento?", str(self.repo))["id"]
        self.pensa(mid, tipo="outro")
        missao.aprovar(mid, fechar=TODOS)
        missao.iniciar(mid, abrir=lambda m, volta: None)
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], self.sent, m.get("fecho")), ("pronta", [], None))

    def test_a_sessao_le_que_o_fim_e_do_jarbas_e_onde_parou(self):
        mid = self.aberta()
        self.assertIn("rebase com a raiz, ciclos de validação na tela, testes e build", (missao.DIR / mid / "missao.md").read_text())
        m = self.ate(mid, "validar")
        self.assertIn("ciclo 1 de validação", missao.documento(m).split("## Onde a missão está")[1])

    def test_o_que_voce_escreve_no_meio_vai_antes(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        missao.dizer(mid, "Troca o azul por verde")
        self.parou(mid)
        self.assertEqual(self.sent[-1], "Troca o azul por verde")
        (self.pasta / "quadro.vue").write_text("verde")
        self.git(self.pasta, "commit", "-qam", "verde")
        self.usa_a_tela(mid)
        m = self.parou(mid, g(limpo=True))
        self.assertEqual((m["fecho"]["limpos"], m["fecho"]["ciclo"]), (0, 2))  # o código mudou no meio do ciclo: não conta como limpo

    def test_pular_o_que_voce_mandou_nao_fazer(self):
        mid = self.aberta()
        self.alguem()
        m = self.parou(mid, g(pular=["rebase", "validar"]))
        self.assertEqual((m["fecho"]["passo"], [p["estado"] for p in missao.public(m)["fecho"]["passos"]]), ("testes", ["ok", "pulou", "pulou", "now"]))

    def test_erro_no_meio_continua_do_ponto_sem_perguntar_de_novo(self):
        mid = self.aberta()
        self.at += 1
        with mock.patch.object(fecho, "_faltam", side_effect=RuntimeError("index.lock existe")):
            m, ask = self.para(mid, g(), "t1")
        self.assertEqual((m["estado"], m["espera"], self.sent, ask.call_count), ("trabalhando", "index.lock existe", [], 1))
        missao._change(mid, lambda x: x.pop("depois"))  # o tempo entre tentativas passou
        m, ask = self.para(mid, [], "t1")
        self.assertEqual((m["fecho"]["passo"], ask.call_count, len(self.sent)), ("validar", 0, 1))


class Commit(Base):
    def test_pede_o_commit_do_que_sobrou(self):
        mid = self.aberta()
        (self.pasta / "quadro.vue").write_text("mudou")
        (self.pasta / "novo.vue").write_text("novo")
        m = self.parou(mid, g())
        self.assertEqual(m["fecho"]["passo"], "commit")
        self.assertIn("- quadro.vue\n- novo.vue", self.dito())
        m = self.parou(mid, g())  # diz que fez, e não fez
        self.assertEqual((m["fecho"]["passo"], m["fecho"]["voltas"]), ("commit", 1))
        self.assertIn("Ainda falta commit", self.dito())
        self.git(self.pasta, "add", "-A")
        self.git(self.pasta, "commit", "-qm", "tudo")
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "validar")

    def test_arquivo_solto_que_ela_diz_que_nao_e_do_trabalho_fica_de_fora(self):
        mid = self.aberta()
        (self.pasta / "rascunho.md").write_text("x")
        self.parou(mid, g())
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "commit")
        m = self.parou(mid, g(resumo="O rascunho não é do trabalho."))
        self.assertEqual((m["fecho"]["passo"], m["soltos"], m["fecho"]["pend"]), ("validar", {str(self.pasta): ["rascunho.md"]}, []))
        self.usa_a_tela(mid)
        self.assertEqual(self.parou(mid, g(limpo=True))["fecho"]["limpos"], 1)

    def test_mudanca_que_nao_entra_em_commit_vira_pendencia_e_leva_o_rebase(self):
        mid = self.aberta()
        self.alguem()
        (self.pasta / "quadro.vue").write_text("mudou")
        m = self.parou(mid, g())
        for _ in range(fecho.VOLTAS + 1):
            self.assertEqual(m["fecho"]["passo"], "commit")
            m = self.parou(mid, g())
        self.assertEqual((m["fecho"]["passo"], self.calls), ("validar", []))
        self.assertEqual(self.pend(mid), {"commit": "ficaram sem commit: quadro.vue.", "rebase": "o git só faz com tudo em commit."})


class Rebase(Base):
    def conflito(self):
        mid = self.aberta()
        (self.pasta / "a.txt").write_text("da missão")
        self.git(self.pasta, "commit", "-qam", "a da missão")
        self.alguem("a.txt")
        self.antes = self.git(self.pasta, "rev-parse", "HEAD")
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "rebase")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.pasta, "rebase", "-q", "origin/main")
        return mid

    def resolve(self, texto="os dois"):
        (self.pasta / "a.txt").write_text(texto)
        self.git(self.pasta, "add", "a.txt")
        self.git(self.pasta, "-c", "core.editor=true", "rebase", "--continue")

    def test_conflito_resolvido(self):
        mid = self.conflito()
        m = self.parou(mid, g())  # diz que acabou, com o rebase no meio
        self.assertEqual(m["fecho"]["passo"], "rebase")
        self.assertIn("O rebase ainda está no meio", self.dito())
        self.resolve()
        m = self.parou(mid, g())
        self.assertEqual((m["fecho"]["passo"], m["fecho"]["rebase"]), ("validar", {"novos": 1, "conflitos": 1}))
        self.assertIn("Rebase com a main feito: 1 commit novo, 1 conflito resolvido.", self.falas(mid))

    def test_sem_saber_qual_lado_vale_volta_tudo_e_segue(self):
        mid = self.conflito()
        m = self.parou(mid, g("chamar", "os dois lados mudaram a regra do a.txt, e não sei qual vale."))
        self.assertEqual((self.git(self.pasta, "rev-parse", "HEAD"), self.git(self.pasta, "rev-parse", "--abbrev-ref", "HEAD"), self.git(self.pasta, "status", "--porcelain")), (self.antes, m["branch"], ""))
        self.assertEqual(self.pend(mid), {"rebase": "os dois lados mudaram a regra do a.txt, e não sei qual vale. Voltei a branch para o ponto de antes."})
        self.assertEqual((m["fecho"]["passo"], m["estado"], self.calls, m["fecho"].get("pontos")), ("validar", "trabalhando", [], None))

    def test_volta_mesmo_se_ela_ja_tinha_terminado_o_rebase(self):
        mid = self.conflito()
        self.resolve()
        self.parou(mid, g("chamar", "não sei se a regra ficou certa."))
        self.assertEqual(self.git(self.pasta, "rev-parse", "HEAD"), self.antes)

    def test_arquivo_que_nao_ficou_como_a_soma_e_conferido_uma_vez(self):
        mid = self.aberta()
        self.alguem()
        self.parou(mid, g())
        self.git(self.pasta, "rebase", "-q", "origin/main")
        (self.pasta / "outro.txt").unlink()  # o que a outra pessoa fez sumiu no caminho
        self.git(self.pasta, "commit", "-qam", "tirei")
        m = self.parou(mid, g())
        self.assertEqual(m["fecho"]["passo"], "rebase")
        self.assertIn("não ficaram como a soma dos dois lados", self.dito())
        self.assertIn("- outro.txt", self.dito())
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "validar")

    def test_servidor_fora_do_ar_vira_pendencia(self):
        mid = self.aberta()
        self.git(self.pasta, "remote", "set-url", "origin", str(self.tmp / "nao-existe.git"))
        m = self.parou(mid, g())
        self.assertEqual(m["fecho"]["passo"], "validar")
        self.assertIn("não consegui falar com o servidor", self.pend(mid)["rebase"])

    def test_em_dia_nao_gasta_mensagem(self):
        mid = self.aberta()
        self.assertEqual((self.parou(mid, g())["fecho"]["passo"], len(self.sent)), ("validar", 1))


class Validar(Base):
    def test_sem_usar_a_tela_nao_conta(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        self.usa_a_tela(mid, "leu a tela http://uso.localhost: Salvar")
        self.usa_a_tela(mid, "open http://uso.localhost")
        m = self.parou(mid, g(limpo=True))
        self.assertEqual((m["fecho"]["passo"], m["fecho"]["ciclo"], m["fecho"]["limpos"]), ("validar", 1, 0))
        self.assertIn("Não vi nenhuma ação no navegador", self.dito())
        m = self.parou(mid, g(limpo=True))
        self.assertEqual((m["fecho"]["passo"], self.pend(mid)), ("testes", {"validar": "no ciclo 1 não vi a tela ser usada, então não conto como validado."}))

    def test_defeito_corrigido_recomeca_a_conta_e_o_maximo_vira_pendencia(self):
        mid = self.aberta({"max": 5})
        m = self.ate(mid, "validar")
        for ciclo, limpo in ((1, True), (2, False), (3, True), (4, False), (5, True)):
            self.assertEqual(m["fecho"]["ciclo"], ciclo)
            self.usa_a_tela(mid)
            if not limpo:
                (self.pasta / "quadro.vue").write_text(f"v{ciclo}")
                self.git(self.pasta, "commit", "-qam", f"v{ciclo}")
            m = self.parou(mid, g(limpo=limpo, resumo="o rascunho ainda some ao recarregar."))
        self.assertIn("Ciclo 2: o rascunho ainda some ao recarregar.", self.falas(mid))
        self.assertEqual((m["fecho"]["passo"], self.pend(mid)), ("testes", {"validar": "5 ciclos sem 2 limpos seguidos. O rascunho ainda some ao recarregar."}))

    def test_diz_limpo_mas_mudou_o_codigo(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        self.usa_a_tela(mid)
        (self.pasta / "quadro.vue").write_text("outro")
        self.git(self.pasta, "commit", "-qam", "outro")
        self.assertEqual(self.parou(mid, g(limpo=True))["fecho"]["limpos"], 0)

    def test_arquivo_de_teste_nao_zera_a_conta(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        self.usa_a_tela(mid)
        self.commit(self.pasta, "quadro.spec.js")
        self.assertEqual(self.parou(mid, g(limpo=True))["fecho"]["limpos"], 1)

    def test_conserto_dos_testes_valida_de_novo_mesmo_no_maximo(self):
        mid = self.aberta({"limpos": 1, "max": 5})
        self.ate(mid, "testes")
        missao._change(mid, lambda x: x["fecho"].update(ciclo=5))  # já tinha usado todos
        self.roda()
        (self.pasta / "quadro.vue").write_text("conserto")
        self.git(self.pasta, "commit", "-qam", "conserto")
        m = self.parou(mid, g())
        self.assertEqual((m["fecho"]["passo"], m["fecho"]["ciclo"], m["fecho"]["max"]), ("validar", 6, 6))
        self.usa_a_tela(mid)
        m = self.parou(mid, g(limpo=True), OK)
        self.assertEqual((m["estado"], m["fecho"]["pend"]), ("pronta", []))  # os testes valem: rodaram neste mesmo código

    def test_codigo_que_nunca_para_de_mudar_tem_fim(self):
        mid = self.aberta({"limpos": 3, "max": 5})
        m = self.ate(mid, "testes")
        for n in range(40):
            if m["estado"] == "pronta":
                break
            if m["fecho"]["passo"] == "validar":
                self.usa_a_tela(mid)
            else:  # os testes e a conferência sempre pedem mais um conserto
                (self.pasta / "quadro.vue").write_text(f"v{n}")
                self.git(self.pasta, "commit", "-qam", f"v{n}")
                self.roda()
            m = self.parou(mid, g(limpo=True), NAO)
        self.assertEqual((m["estado"], m["fecho"]["ciclo"]), ("pronta", 14))
        self.assertIn("14 ciclos", self.pend(mid)["validar"])


class Testes(Base):
    def test_diz_que_rodou_e_nao_rodou(self):
        mid = self.aberta()
        (self.pasta / "package.json").write_text('{"scripts": {"test": "vitest"}}')
        self.git(self.pasta, "add", "-A")
        self.git(self.pasta, "commit", "-qm", "package")
        self.ate(mid, "testes")
        self.roda("cat vitest.config.ts && git commit -m 'npm test'")  # ler não é rodar
        m = self.parou(mid, g())
        self.assertEqual(m["fecho"]["passo"], "testes")
        self.assertIn("Não vi nenhum comando de teste", self.dito())
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], self.pend(mid)), ("pronta", {"testes": "não vi nenhum comando de teste nem de build rodar."}))

    def test_build_numa_subpasta_tambem_e_cobrado(self):
        mid = self.aberta()
        (self.pasta / "app").mkdir()
        (self.pasta / "app" / "package.json").write_text('{"scripts": {"build": "vite build"}}')
        self.git(self.pasta, "add", "-A")
        self.git(self.pasta, "commit", "-qm", "app")
        self.ate(mid, "testes")
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "testes")
        self.assertIn("Não vi nenhum comando de teste", self.dito())
        self.roda("cd app && PORTLESS=0 npm run build 2>&1 | tail -3")
        self.assertEqual((self.parou(mid, g(), OK)["estado"], self.pend(mid)), ("pronta", {}))

    def test_projeto_sem_teste_nem_build_passa(self):
        mid = self.aberta()
        self.ate(mid, "testes")
        self.assertEqual((self.parou(mid, g(), OK)["estado"], self.pend(mid)), ("pronta", {}))

    def test_o_que_rodou_num_subagente_conta(self):
        mid = self.aberta()
        self.ate(mid, "testes")
        pasta = self.log.with_suffix("") / "subagents"
        pasta.mkdir(parents=True)
        self.roda("cd app && PORTLESS=0 npm run build | tail -5")
        self.log.rename(pasta / "agent-1.jsonl")
        self.log.write_text("")
        self.assertEqual(fecho.rodou(missao.get(mid)), [{"cmds": ["PORTLESS=0 npm run build"], "codigo": "0", "saida": "ok"}])

    def test_a_conferencia_le_o_que_os_testes_responderam(self):
        """A sessão diz "passou"; quem prova é a saída que o Claude Code guardou, e a da última vez é a que vale."""
        mid = self.aberta()
        self.ate(mid, "testes")
        self.roda("npm test 2>&1 | tail -5", "x" * 5000 + "Tests 2 failed")
        self.roda("npm test 2>&1 | tail -5", [{"type": "text", "text": "\x1b[32mTests 11 passed\x1b[0m\nShell cwd was reset to /tmp/uso"}])
        self.roda("npm run type-check && npm run build", "Exit code 2\n" + "y" * 5000 + "error TS2304", erro=True)
        self.at += 1
        doc = self.para(mid, [g(), OK], f"t{self.at}")[1].call_args_list[-1].args[1]
        self.assertIn("`npm test 2>&1`:\n  Tests 11 passed", doc)
        self.assertIn("`npm run type-check`, `npm run build` (saiu com código 2):\n  yyy", doc)
        self.assertIn("error TS2304", doc)
        self.assertNotIn("2 failed", doc)
        self.assertNotIn("Shell cwd", doc)

    def test_barrado_nao_rodou(self):
        mid = self.aberta()
        self.ate(mid, "testes")
        self.roda("npx vitest run", "PreToolUse:Bash hook error: [trava]: Isto fica fora da missão.", erro=True)
        self.roda("npm run build", "Permission for this action was denied", erro=True)
        self.assertEqual(fecho.rodou(missao.get(mid)), [])

    def test_em_segundo_plano_so_conta_quando_acaba(self):
        mid = self.aberta()
        self.ate(mid, "testes")
        arq = self.tmp / "tasks" / "b1.output"
        arq.parent.mkdir()
        arq.write_text("a\n" * 9000 + "Tests 3 failed")
        ref = self.roda("npx vitest run", f"Command running in background with ID: b1. Output is being written to: {arq}. You will be notified when it completes.")
        self.assertEqual(fecho.rodou(missao.get(mid)), [])
        self.anota(type="queue-operation", operation="enqueue", content=f"<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>{ref}</tool-use-id>\n<output-file>{arq}</output-file>\n"
                   '<status>failed</status>\n<summary>Background command "Testes" failed with exit code 1</summary>\n</task-notification>')
        got, = fecho.rodou(missao.get(mid))
        self.assertEqual((got["cmds"], got["codigo"], got["saida"][-14:]), (["npx vitest run"], "1", "Tests 3 failed"))
        self.assertLessEqual(len(got["saida"]), fecho.SAIDA_MAX)

    def test_saida_grande_demais_vem_do_arquivo(self):
        mid = self.aberta()
        self.ate(mid, "testes")
        arq = self.tmp / "grande.txt"
        arq.write_text("a\n" * 9000 + "Tests 214 passed")
        self.roda("npx vitest run", f"<persisted-output>\nOutput too large (18KB). Full output saved to: {arq}\n\nPreview (first 2KB):\na\na\n...\n</persisted-output>")
        self.assertTrue(fecho.rodou(missao.get(mid))[0]["saida"].endswith("Tests 214 passed"))


class Trava(Base):
    """O que hoje te chama no meio, no fechamento vira pendência."""

    def test_pergunta(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        m = self.parou(mid, g("chamar", "falta o acesso ao ambiente de homologação."))
        self.assertEqual((m["estado"], m["fecho"]["passo"], self.calls), ("trabalhando", "testes", []))
        self.assertEqual(self.falas(mid)[-1], "Deixo isto para o fim. Validação: falta o acesso ao ambiente de homologação.")

    def test_login_que_nao_entra(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        url = "http://uso.projeto.localhost"
        srv = [{"name": "uso", "url": url, "dir": str(self.pasta)}]
        with mock.patch.object(missao.servers, "srv_list", lambda **k: srv), mock.patch.object(missao.login, "sign_in", side_effect=missao.login.Failed("a extensão não está ligada")):
            m = self.parou(mid, g("chamar", "Pode entrar?", login=url))
            self.assertEqual((m["estado"], self.calls), ("trabalhando", []))
            self.assertIn("a extensão não está ligada", self.pend(mid)["validar"])
            n, m, ask = len(self.sent), *self.para(mid, [], f"t{self.at}")  # a volta seguinte continua daqui, sem outra parada
        self.assertEqual((m["fecho"]["passo"], len(self.sent), ask.call_count), ("testes", n + 1, 0))

    def test_sem_avanco(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        for _ in range(fecho.VOLTAS):
            self.assertEqual(self.parou(mid, g("responder", "Tente de outro jeito."))["fecho"]["passo"], "validar")
        m = self.parou(mid, g("responder", "Tente de outro jeito.", resumo="A tela não sobe."))
        self.assertEqual((m["fecho"]["passo"], self.pend(mid), self.calls), ("testes", {"validar": "A tela não sobe."}, []))

    def test_autorizacao(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        m = self.parou(mid, g("responder", "Pode dar push e fazer o deploy."))
        self.assertEqual((m["estado"], self.calls), ("trabalhando", []))
        self.assertIn("ficam com o usuário", self.sent[-1])

    def test_reprovou_tres_vezes(self):
        mid = self.aberta({"validar": False, "testes": False})
        m = self.parou(mid, g(), NAO)
        for n in (1, 2):
            self.assertEqual((m["estado"], m["fecho"]["passo"], m["reprovas"]), ("trabalhando", "conferir", n))
            self.assertIn("falta o botão", self.dito())
            m = self.parou(mid, g(), NAO)
        self.assertEqual((m["estado"], self.pend(mid)), ("pronta", {"conferir": "falta o botão"}))
        self.assertEqual(self.calls, ["Fechei com 1 pendência. Como sigo?"])

    def test_limite_da_semana(self):
        mid = self.aberta()
        self.alguem()
        (self.pasta / "quadro.vue").write_text("mudou")
        missao._change(mid, lambda x: x.update(gasto=10.4, etapa=3))
        m = self.parou(mid, g())
        self.assertEqual((m["estado"], m["fecho"]["passo"], self.calls), ("trabalhando", "commit", []))  # o commit ainda vai
        self.assertEqual(self.para(mid, [], "ocupada", status="busy")[0]["fecho"]["passo"], "commit")
        self.assertEqual(self.calls, [])  # nem no meio do passo ele avisa
        self.git(self.pasta, "commit", "-qam", "mudou")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], self.pend(mid)), ("pronta", {"limite": "a missão usou 10,4% da semana, e o limite era 10%. Ficou sem fazer: Rebase com a main, Validação, Testes e build."}))
        self.assertEqual(missao.public(m)["escolhas"]["opcoes"][0]["nota"], "Mais até 8 ciclos. Usou 10,4% da semana, e o limite sobe para 20%.")

    def test_o_que_continua_te_chamando(self):
        mid = self.aberta()
        self.ate(mid, "validar")
        self.assertEqual(self.parou(mid, status="waiting")["estado"], "voce")  # permissão no terminal
        missao.dizer(mid, "Liberei")
        self.parou(mid)
        missao._change(mid, lambda x: x.update(licencas=[{"id": "a", "tipo": "srv", "o_que": "srv restart", "motivo": "", "resposta": ""}]))
        m = self.parou(mid, g("esperar"))
        self.assertEqual((m["estado"], m["esperaLicenca"]), ("voce", True))


class Fim(Base):
    def com_pendencia(self):
        mid = self.aberta({"testes": False})
        self.ate(mid, "validar")
        self.parou(mid, g("chamar", "falta um acesso."), OK)
        return mid

    def test_pergunta_do_fim_com_pendencia(self):
        mid = self.com_pendencia()
        m = missao.public(missao.get(mid))
        self.assertEqual((m["estado"], m["fecho"]["pend"]), ("pronta", [{"passo": "Validação", "txt": "falta um acesso."}]))
        self.assertEqual([(o["rotulo"], o["acao"], o.get("nota")) for o in m["escolhas"]["opcoes"]], [
            ("Resolver e validar de novo", "resolver", "Mais até 8 ciclos. Usou 0% de 10% da semana."), ("Dar push assim", "push", "O que ficou pendente fica com você."),
            ("Parar aqui", "dispensar", "Fica em commit local, sem push.")])
        self.assertIn(m["escolhas"]["at"], [c["at"] for c in m["conversa"]])
        missao.dispensar(mid)
        self.assertIsNone(missao.public(missao.get(mid))["escolhas"])

    def test_resolver_manda_a_lista_e_fecha_de_novo(self):
        mid = self.com_pendencia()
        with self.assertRaisesRegex(missao.Fora, "tela estava velha"):
            missao.resolver(mid, "2020-01-01")
        m = missao.resolver(mid, missao.get(mid)["pronta"])
        self.assertEqual((m["estado"], m["conversa"][-1]["txt"]), ("trabalhando", "Resolve o que ficou pendente e valida de novo."))
        with self.assertRaises(missao.Fora):
            missao.resolver(mid)
        self.parou(mid)
        self.assertIn("- Validação: falta um acesso.", self.dito())
        m = self.parou(mid, g())
        self.assertEqual((m["fecho"]["passo"], m["fecho"]["ciclo"], m["fecho"]["max"], m["fecho"]["pend"], m["fecho"]["decida"]), ("validar", 2, 9, [], True))
        for _ in range(2):
            self.usa_a_tela(mid)
            m = self.parou(mid, g(limpo=True), OK)
        self.assertEqual((m["estado"], missao.public(m)["escolhas"]), ("pronta", None))

    def test_ajuste_depois_de_pronta_so_refaz_o_que_mudou(self):
        mid = self.aberta({"limpos": 1})
        self.ate(mid, "testes")
        self.roda()
        self.assertEqual(self.parou(mid, g(), OK)["estado"], "pronta")
        missao.dizer(mid, "Explica o que você fez")
        self.parou(mid)
        n = len(self.sent)
        self.assertEqual((self.parou(mid, g(), OK)["estado"], len(self.sent)), ("pronta", n))  # nada mudou: direto para a conferência

    def test_push_que_troca_a_versao_do_servidor(self):
        mid = self.aberta({"validar": False, "testes": False})
        branch = missao.get(mid)["branch"]
        self.git(self.pasta, "push", "-q", "origin", branch)
        self.alguem()
        self.parou(mid, g())
        self.git(self.pasta, "rebase", "-q", "origin/main")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], m["troca"], missao.public(m)["fecho"]["troca"]), ("pronta", True, True))
        self.assertEqual(missao.public(m)["fecho"]["deles"], 0)
        self.assertTrue(missao.push(mid, m["pronta"])["push"])
        self.assertEqual(self.git(self.repo, "ls-remote", "origin", f"refs/heads/{branch}").split()[0], self.git(self.pasta, "rev-parse", "HEAD"))

    def test_push_nao_apaga_o_que_outra_pessoa_mandou(self):
        mid = self.aberta({"validar": False, "testes": False})
        branch = missao.get(mid)["branch"]
        self.git(self.pasta, "push", "-q", "origin", branch)
        self.commit(self.pasta, "depois.vue")  # da missão, e ainda não subiu
        self.alguem()
        self.parou(mid, g())
        self.git(self.pasta, "rebase", "-q", "origin/main")
        m = self.parou(mid, g(), OK)
        dela = self.alguem("dela.txt", branch=branch)  # alguém mandou commit para a mesma branch depois
        with self.assertRaisesRegex(missao.Fora, "commits novos no servidor. Peça “confira de novo”"):
            missao.push(mid, m["pronta"])
        no_servidor = lambda: self.git(self.repo, "ls-remote", "origin", f"refs/heads/{branch}").split()[0]
        self.assertEqual(no_servidor(), dela)
        self.assertFalse(missao.public(missao.get(mid))["fecho"]["troca"])  # "ninguém mais mexeu" deixou de ser verdade
        missao.dizer(mid, "confira de novo")
        self.parou(mid)
        self.assertTrue(self.dito().endswith("confira de novo"))
        self.git(self.pasta, *re.search(rf"`git (rebase --onto origin/{branch} \w+)`", self.dito())[1].split())
        self.assertEqual(self.git(self.pasta, "log", "--format=%s", f"origin/{branch}..HEAD"), "depois.vue")  # e não os commits da raiz, que são de outras pessoas
        self.assertEqual(self.parou(mid, g())["fecho"]["passo"], "rebase")
        self.git(self.pasta, "rebase", "-q", "origin/main")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], m["troca"]), ("pronta", True))
        self.assertEqual(missao.public(m)["fecho"]["deles"], 1)  # o commit dela continua, com outro hash: o cartão avisa antes do toque
        self.assertTrue(missao.push(mid, m["pronta"])["push"])
        self.assertEqual(no_servidor(), self.git(self.pasta, "rev-parse", "HEAD"))
        self.assertEqual(self.git(self.pasta, "log", "--format=%s", "origin/main..HEAD").splitlines(), ["depois.vue", "de outra pessoa: dela.txt", "quadro.vue"])
        missao.dizer(mid, "Muda o título")
        self.parou(mid)
        self.assertEqual(self.dito(), "Muda o título")  # uma vez só

    def test_recusa_resolvida_por_fora_nao_sobra_para_a_proxima_fala(self):
        mid = self.aberta({"validar": False, "testes": False, "rebase": False})
        branch = missao.get(mid)["branch"]
        self.git(self.pasta, "push", "-q", "origin", branch)
        antes = self.git(self.pasta, "rev-parse", "HEAD")
        self.commit(self.pasta, "depois.vue")
        m = self.parou(mid, g(), OK)
        self.alguem("dela.txt", branch=branch)
        with self.assertRaisesRegex(missao.Fora, "commits novos no servidor"):
            missao.push(mid, m["pronta"])
        self.git(self.tmp / "origem.git", "update-ref", f"refs/heads/{branch}", antes)  # a outra pessoa tirou o commit de lá
        self.assertTrue(missao.push(mid, m["pronta"])["push"])
        missao.dizer(mid, "Muda o título")
        self.parou(mid)
        self.assertEqual(self.dito(), "Muda o título")

    def test_troca_que_voce_nao_viu_na_tela_pede_outro_toque(self):
        mid = self.aberta({"validar": False, "testes": False})
        branch = missao.get(mid)["branch"]
        self.alguem()
        antigo = self.git(self.pasta, "rev-parse", "HEAD")
        self.parou(mid, g())
        self.git(self.pasta, "rebase", "-q", "origin/main")
        m = self.parou(mid, g(), OK)
        self.assertFalse(m["troca"])
        self.git(self.pasta, "push", "-q", "origin", f"{antigo}:refs/heads/{branch}")  # a versão de antes do rebase apareceu no servidor
        with self.assertRaisesRegex(missao.Fora, "tela estava velha"):
            missao.push(mid, m["pronta"])
        m = missao.get(mid)
        self.assertEqual((m["troca"], missao.public(m)["fecho"]["deles"]), (True, 0))
        self.assertTrue(missao.push(mid, m["pronta"])["push"])

    def test_cancelar_no_meio_do_rebase_diz_como_voltar(self):
        mid = self.aberta()
        self.alguem()
        self.parou(mid, g())
        m = missao.cancelar(mid)
        self.assertIn(f"git -C {self.pasta} reset --keep refs/jarbas/{mid}/1", m["conversa"][-1]["txt"])


class Plano(Base):
    def pronto(self, **plano):
        mid = missao.criar("Quero ver o uso", str(self.repo))["id"]
        return mid, self.pensa(mid, **plano)["pronto"]

    def test_o_que_a_linha_oferece(self):
        self.assertEqual(self.pronto()[1]["opcoes"], fecho.PADRAO)
        self.assertEqual(self.pronto(tem_tela=False)[1]["opcoes"], {**fecho.PADRAO, "validar": False})
        self.assertEqual(self.pronto(sem=["rebase", "testes"])[1]["opcoes"], {**fecho.PADRAO, "rebase": False, "testes": False})
        self.assertIsNone(self.pronto(tipo="pesquisa")[1])
        mid, _ = self.pronto()
        self.assertEqual({k: v for k, v in missao.public(missao.get(mid))["pronto"].items() if k != "opcoes"}, {"sujos": 0, "tela": True, "branch": "", "raiz": "main"})

    def test_lembra_do_que_valeu_na_ultima_do_projeto(self):
        mid, _ = self.pronto(tem_tela=False)
        missao.aprovar(mid, fechar={**TODOS, "simples": True, "validar": False, "limpos": 3, "max": 15})
        self.assertEqual(self.pronto()[1]["opcoes"], {**fecho.PADRAO, "simples": True, "limpos": 3, "max": 15})  # sem tela, validar não foi escolha

    def test_so_aceita_o_que_a_tela_oferece(self):
        mid, _ = self.pronto()
        for errado in ({"limpos": 4}, {"max": True}, {"commit": "sim"}, {"max": 500}, {"testes": None}):
            with self.subTest(errado=errado), self.assertRaises(missao.Fora):
                missao.aprovar(mid, fechar={**TODOS, **errado})
        with self.assertRaisesRegex(missao.Fora, "tela estava velha"):  # você viu outra raiz
            missao.aprovar(mid, fechar={**TODOS, "raiz": "dev"})
        self.assertEqual(missao.get(mid)["estado"], "aprovar")
        fechar = missao.aprovar(mid, fechar={**TODOS, "commit": False})["fechar"]
        self.assertEqual((fechar["commit"], fechar["rebase"]), (True, True))  # na pasta própria o commit é a entrega

    def test_raiz_de_onde_a_branch_saiu(self):
        self.git(self.repo, "push", "-q", "origin", "main:alpha", "main:dev")
        for quer, de in (("dev", "dev"), ("main", "main")):
            with self.subTest(de=de):
                self.alguem(f"{de}.txt", branch=de)
                self.git(self.repo, "fetch", "-q")
                self.git(self.repo, "checkout", "-q", "-b", f"feat/de-{de}", f"origin/{de}")
                self.commit(self.repo, f"meu-{de}.txt")
                self.assertEqual(fecho._raiz(self.repo), f"origin/{quer}")
        self.assertEqual(fecho._raiz(self.repo, "dev"), "origin/dev")  # você disse qual
        self.git(self.repo, "checkout", "-q", "main")
        self.assertEqual(fecho._raiz(self.repo), "")

    def test_raiz_no_empate_vale_o_que_o_git_anotou(self):
        self.git(self.repo, "push", "-q", "origin", "main:alpha", "main:dev")
        self.git(self.repo, "fetch", "-q")
        self.git(self.repo, "checkout", "-q", "-b", "feat/a", "origin/dev")
        self.commit(self.repo, "b.txt")
        self.assertEqual(fecho._raiz(self.repo), "origin/dev")
        self.git(self.repo, "checkout", "-q", "main")
        self.git(self.repo, "checkout", "-q", "-b", "feat/b")
        self.commit(self.repo, "c.txt")
        self.assertEqual(fecho._raiz(self.repo), "origin/alpha")  # nada anotado: a regra de sempre
        self.git(self.repo, "rebase", "-q", "--force-rebase", "origin/main")
        self.assertEqual(fecho._raiz(self.repo), "origin/main")


class SessaoAssumida(Base):
    """Dentro de uma sessão sua, com front e back na mesma branch."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(missao, "ESPERA_TRAVA", 0)
        p.start()
        self.addCleanup(p.stop)
        self.pasta, self.back = self.repo, self.tmp / "back"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", "origem-back.git")
        self.git(self.tmp, "clone", "-q", "origem-back.git", "back")
        self.commit(self.back, "a.txt")
        self.git(self.back, "push", "-q", "origin", "main")
        for d in (self.repo, self.back):
            self.git(d, "checkout", "-q", "-b", "feat/quadros")
            self.commit(d, "antes.txt")  # já era da branch antes de a missão entrar
        linhas = [{"cwd": str(self.repo), "message": {"content": "oi"}}]
        linhas += [{"cwd": str(self.repo), "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": str(d / "a.txt")}}]}} for d in (self.back, self.repo)]
        linhas += [{"type": "assistant", "timestamp": "2026-12-26T09:00:00Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Parte 1 pronta."}]}}]
        self.log.write_text("\n".join(map(json.dumps, linhas)) + "\n")
        self.vivos = [{"sessionId": "s1", "name": "quadros", "cwd": str(self.repo), "status": "idle"}]

    def planeja(self, **plano):
        mid = missao.criar("", "", sessao=self.vivos[0])["id"]
        self.pensa(mid, **plano)
        return mid

    def comecou(self, fechar=(), mid=None):
        mid = mid or self.planeja()
        missao.aprovar(mid, fechar={**TODOS, **dict(fechar)})
        missao.iniciar(mid, agentes=lambda: self.vivos)
        self.prova(mid)
        self.calls.clear()
        return mid

    def prova(self, mid):
        self.parou(mid)
        (missao.DIR / mid / "viva").touch()
        self.parou(mid, text="ok")

    def licencas(self, mid):
        return json.loads((missao.DIR / mid / "licencas.json").read_text())

    def test_o_plano_mostra_a_raiz_e_o_que_ja_estava_mudado(self):
        (self.repo / "a.txt").write_text("mudei")
        (self.repo / "solto.txt").write_text("novo")
        m = missao.get(self.planeja())
        self.assertEqual((m["pronto"]["raizes"], m["pronto"]["sujos"], m["pronto"]["branch"]), ({str(d.resolve()): "origin/main" for d in (self.repo, self.back)}, 1, "feat/quadros"))
        self.assertIn("O push é só com o seu OK e leva a branch inteira.", m["plano"]["assumidas"])
        missao.cancelar(m["id"])
        m = missao.get(self.planeja(tipo="pesquisa"))  # nada a fechar: o commit segue pedindo licença
        self.assertIn("O commit pede a sua licença. O push é só com o seu OK e leva a branch inteira.", m["plano"]["assumidas"])

    def test_commit_liberado_so_com_a_missao_aberta(self):
        (self.repo / "a.txt").write_text("mudei")
        (self.repo / "solto.txt").write_text("novo")
        mid = self.comecou({"rebase": False, "validar": False, "testes": False})
        self.assertEqual((self.licencas(mid)["commit"], self.licencas(mid).get("rebase")), ("feat/quadros", None))
        self.assertIn("Commit nesta branch já está liberado", (missao.DIR / mid / "missao.md").read_text())
        self.parou(mid, g())
        self.assertIn("a.txt\n", self.dito())
        self.assertIn("solto.txt (já estava aqui, sem commit, quando a missão entrou)", self.dito())
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-qm", "tudo")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], self.licencas(mid).get("commit")), ("pronta", None))

    def test_sem_commit_no_plano_a_trava_nem_pergunta(self):
        with mock.patch.object(missao.ajustes, "get", lambda k, _get=missao.ajustes.get: {str(self.repo): ["commit"]} if k == "missaoLivre" else _get(k)):  # nem com "sempre" no projeto
            mid = self.comecou({"commit": False, "validar": False, "testes": False})
            lic = self.licencas(mid)
        self.assertEqual((lic.get("commit"), lic["tipos"], lic["nao"]), (None, [], ["commit"]))
        self.assertIn("Não faça commit", (missao.DIR / mid / "missao.md").read_text())
        (self.repo / "a.txt").write_text("mudei")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], m["semCommit"], m["fecho"]["pend"]), ("pronta", True, []))

    def test_licenca_de_commit_nao_acompanha_para_uma_raiz(self):
        mid = self.planeja()
        for d in (self.repo, self.back):
            self.git(d, "checkout", "-q", "main")
        self.comecou(mid=mid)
        self.assertEqual((missao.get(mid)["branch"], self.licencas(mid).get("commit")), ("main", None))
        for d in (self.repo, self.back):
            self.git(d, "checkout", "-q", "-b", "feat/outra")
        missao._change(mid, lambda x: x.update(prova="falta", pendente=None))
        self.prova(mid)
        self.assertEqual(self.licencas(mid)["commit"], "feat/outra")  # de trabalho, e foi você quem levou a sessão para ela

    def test_rebase_nas_duas_pastas_so_no_passo_dele(self):
        mid = self.comecou({"validar": False, "testes": False})
        self.commit(self.repo, "da-missao.txt")
        self.alguem()
        self.alguem(de="origem-back.git")
        m = self.parou(mid, g())
        self.assertEqual((m["fecho"]["passo"], self.licencas(mid)["rebase"]), ("rebase", {str(d.resolve()): "origin/main" for d in (self.repo, self.back)}))
        for d in (self.repo, self.back):
            self.git(d, "rebase", "-q", "origin/main")
        m = self.parou(mid, g(), OK)
        self.assertEqual((m["estado"], m["fecho"]["rebase"], self.licencas(mid).get("rebase")), ("pronta", {"novos": 2, "conflitos": 0}, None))
        self.assertEqual(self.git(self.repo, "log", "--format=%s", f"{m['base']}..HEAD"), "da-missao.txt")  # o que já era da branch não vira da missão
        self.assertEqual(m["pares"][0]["base"], self.git(self.back, "rev-parse", "HEAD"))
        self.assertEqual([a["nome"] for a in missao.resultado(mid, srvs=[])["arquivos"]], ["da-missao.txt"])
        missao.push(mid, m["pronta"])  # o back não teve commit da missão, mas foi refeito: sobe também
        for d in (self.repo, self.back):
            self.assertEqual(self.git(d, "rev-parse", "origin/feat/quadros"), self.git(d, "rev-parse", "HEAD"))

    def test_conflito_numa_pasta_volta_as_duas(self):
        mid = self.comecou({"validar": False, "testes": False})
        self.commit(self.repo, "da-missao.txt")
        self.git(self.back, "rm", "-q", "a.txt")
        self.git(self.back, "commit", "-qm", "tira a")
        self.alguem()
        self.alguem("a.txt", de="origem-back.git")
        antes = [self.git(d, "rev-parse", "HEAD") for d in (self.repo, self.back)]
        self.parou(mid, g())
        self.git(self.repo, "rebase", "-q", "origin/main")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.back, "rebase", "-q", "origin/main")
        m = self.parou(mid, g("chamar", "o a.txt mudou na raiz e saiu daqui."), OK)
        self.assertEqual([self.git(d, "rev-parse", "HEAD") for d in (self.repo, self.back)], antes)
        self.assertEqual((m["estado"], m["troca"], list(self.pend(mid))), ("pronta", False, ["rebase"]))

    def test_trava_que_volta_no_meio_do_rebase(self):
        mid = self.comecou({"validar": False, "testes": False})
        (self.repo / "a.txt").write_text("da missão")
        self.git(self.repo, "commit", "-qam", "a")
        self.alguem("a.txt")
        self.parou(mid, g())
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.repo, "rebase", "-q", "origin/main")
        missao._change(mid, lambda x: x.update(prova="falta", pendente=None))  # alguém salvou o settings.local.json por cima
        self.prova(mid)
        m = missao.get(mid)
        self.assertEqual((m["estado"], m["branch"]), ("trabalhando", "feat/quadros"))
        self.assertIn("rebase com a raiz", (missao.DIR / mid / "missao.md").read_text().split("## Onde a missão está")[1])


class TravaNoFechamento(unittest.TestCase):
    """Os comandos são só textos que a trava lê; o .git das pastas é de mentira."""

    def setUp(self):
        base.TravaTest.setUp(self)
        self.dados, self.par, self.gitpar = (self.root.parent / n for n in ("dados", "par", "gitpar"))
        for d in (self.dados, self.par, self.gitpar, self.root / ".git"):
            d.mkdir()
        (self.par / ".git").write_text(f"gitdir: {self.gitpar}\n")
        self.na_branch("feat/quadros")

    def na_branch(self, nome):
        for d in (self.root / ".git", self.gitpar):
            (d / "HEAD").write_text(f"ref: refs/heads/{nome}\n")

    def tipo(self, cmd, **lic):
        (self.dados / "licencas.json").write_text(json.dumps({"pares": [str(self.par.resolve())], **lic}))
        return getattr(trava._check({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.root)}, self.root.resolve(), self.dados), "tipo", None)

    def confere(self, lic, passa=(), barra=(), pede=()):
        for lista, quer in ((passa, None), (barra, ""), (pede, "commit")):
            for cmd in lista:
                with self.subTest(cmd=cmd, quer=quer):
                    self.assertEqual(self.tipo(cmd, **lic), quer)

    def test_commit_na_branch_do_plano(self):
        commits = ("git commit -m x", "git add -A && git commit -m 'Quadros' 2>&1 | tail -3", f"git -C {self.par} commit -m x", f"cd {self.par} && git commit -m x", "cd app && git commit -m x")
        self.confere({}, pede=commits)
        self.confere({"commit": "feat/quadros"}, passa=commits, barra=("git commit --amend", "git commit --amen --no-edit", "git commit -m x && git push", "git rebase origin/alpha", "GIT_EDITOR=true git rebase --continue",
                                                                      "git reset --hard", "git checkout --ours -- a", "git switch main", "git stash"))
        self.confere({"commit": "feat/quadros"}, passa=('git commit -qm "$MSG"', 'git commit -m "$A" -m x -- $ARQUIVOS', "git commit -F - <<'E'\nQuadros\nE", "EDITOR=true git commit"),
                     pede=("X=--amend; git commit $X -m x", "git commit -m x $(echo --amend)", "git commit $X"),
                     barra=("EDITOR='git push' git commit", "export VISUAL='git push'; git commit", "env EDITOR='git push' git commit"))
        self.na_branch("main")
        self.confere({"commit": "feat/quadros"}, pede=commits)
        (self.root / ".git" / "HEAD").write_text("0123456789012345678901234567890123456789\n")
        self.confere({"commit": "feat/quadros"}, pede=("git commit -m x",))

    def test_rebase_so_com_a_raiz_de_cada_pasta(self):
        lic = {"commit": "feat/quadros", "rebase": {str(self.root): "origin/alpha", str(self.par): "origin/dev"}}
        r, p = self.root, self.par
        self.confere(lic, passa=(f"git -C {r} rebase origin/alpha", f"git -C {r} rebase origin/alpha 2>&1 | tail -20", f"git -C {p} rebase -q origin/dev", f"GIT_EDITOR=true git -C {p} rebase --continue",
                                 "HUSKY=0 GIT_EDITOR=true git rebase --continue 2>&1", f"out=$(GIT_EDITOR=: git -C {r} rebase --continue 2>&1); echo \"$out\" | tail -5", "git rebase --abort", "git rebase --show-current-patch",
                                 "git add a.txt && GIT_EDITOR=true git rebase --continue", "git status && git diff origin/alpha...HEAD"),
                     barra=("git rebase origin/dev", f"git -C {p} rebase origin/alpha", "git rebase -i origin/alpha", "git rebase --onto main origin/alpha", "git rebase origin/alpha main", "git rebase", "git rebase --skip",
                            "git rebase --autostash origin/alpha", "git rebase origin/alpha --exec 'git push'", "git -c core.hooksPath=/dev/null rebase origin/alpha", "GIT_EDITOR='git push' git rebase --continue",
                            "GIT_EDITOR=true git push", "GIT_EDITOR=true git commit -m x", "GIT_EDITOR=true GIT_DIR=/x git rebase --continue", "GIT_SEQUENCE_EDITOR=true git rebase origin/alpha", "GIT_EDITOR=true git rebase --continue && git push",
                            "export GIT_EDITOR=true", "git checkout --ours -- a.txt", "git checkout -- a.txt", "git reset --hard origin/alpha", "git merge origin/alpha", "git cherry-pick abc"))
        self.na_branch("main")
        self.confere(lic, barra=("git rebase origin/alpha", "GIT_EDITOR=true git rebase --continue"))

    def test_o_que_o_sorteio_achou(self):
        lic = {"commit": "feat/quadros", "rebase": {str(self.root): "origin/alpha"}}
        self.confere(lic, barra=("EDITOR+='git push' git commit", "echo main | xargs git rebase origin/alpha", "echo push | xargs git", "cd /tmp && sh <<'X'\ngit commit -m x\nX", 'cd /tmp && echo "$(git commit -m x)"',
                                 "cd /tmp && cat <<X\n$(git commit -m x)\nX"),
                     pede=("echo --amend | xargs git commit -m x",), passa=("git diff --name-only | xargs git add", "echo a | xargs -I{} git add {}", "git diff --name-only | xargs git diff --"))

    def test_um_lado_do_conflito_so_no_meio_do_rebase(self):
        lic = {"commit": "feat/quadros", "rebase": {str(self.root): "origin/alpha"}}
        meio = self.root / ".git" / "rebase-merge"
        meio.mkdir()
        (self.root / ".git" / "HEAD").write_text("0123456789012345678901234567890123456789\n")
        (meio / "head-name").write_text("refs/heads/feat/quadros\n")
        self.confere(lic, passa=("git checkout --ours -- a.txt", "git checkout --theirs a.txt b.txt", "git commit -m x", "GIT_EDITOR=true git rebase --continue"), barra=("git checkout -- a.txt", "git checkout --ours -f a.txt", "git checkout main", "git checkout --ours"))
        self.confere({"commit": "feat/quadros"}, barra=("git checkout --ours -- a.txt", "git rebase --abort"))  # sem o passo do rebase, não
        (meio / "head-name").write_text("refs/heads/outra\n")
        self.confere(lic, barra=("git checkout --ours -- a.txt", "git rebase --abort"), pede=("git commit -m x",))

    def test_na_missao_de_pasta_propria_o_continue_tambem_passa(self):
        def why(cmd):
            return trava.check({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.root)}, self.root)
        for cmd in ("GIT_EDITOR=true git rebase --continue", f"GIT_EDITOR=true git -C {self.root} rebase --continue 2>&1 | tail -3", "git checkout --theirs -- a.txt"):
            with self.subTest(passa=cmd):
                self.assertEqual(why(cmd), "")
        for cmd in ("GIT_EDITOR=true git push", "GIT_EDITOR=vim git rebase --continue", "GIT_EDITOR=true sh -c 'git push'"):
            with self.subTest(barra=cmd):
                self.assertTrue(why(cmd))

    def test_build_com_prod_so_no_nome_da_configuracao(self):
        self.confere({}, passa=("npx vite build --config vite.prod.config.ts", "npx vite build --config=vite.prod.config.ts 2>&1 | tail -5", "npm run build -- --config vite.prod.config.ts"),
                     barra=("npx vite build --mode production", "npx vite deploy --config vite.prod.config.ts", "npm run build:prod", "npx vite build --config a.ts && npm publish", "npx wrangler deploy --config build",
                            "npm run release -- --config a.ts build"))


if __name__ == "__main__":
    unittest.main()
