"""Autônomo dentro de uma sessão que já está aberta: a missão assume a sessão, com a trava pelo settings.local.json da pasta."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import test_missao as base  # o módulo, e não as classes: senão os testes de lá rodariam aqui de novo
from jarbasd import missao
from jarbasd import missao_trava as trava

gerente = base.gerente
APROVA = {"aprovado": True, "achados": [], "resumo": "Ok."}


class TravaAssumidaTest(unittest.TestCase):
    """A pasta é sua, com mudança sem commit, e há um par na mesma branch. Os comandos são só textos que a trava lê."""
    def setUp(self):
        base.TravaTest.setUp(self)
        self.dados, self.par = self.root.parent / "dados", self.root.parent / "par"
        self.dados.mkdir()
        self.par.mkdir()
        self.licencas()

    def licencas(self, **k):
        (self.dados / "licencas.json").write_text(json.dumps({"pares": [os.path.realpath(self.par)], **k}))

    def exc(self, tool, **inp):
        return trava._check({"tool_name": tool, "tool_input": inp, "cwd": str(self.root)}, Path(os.path.realpath(self.root)), self.dados)

    def test_barra_o_que_e_seu_e_o_que_perde_mudanca(self):
        for cmd in ("git push", "git reset --hard", "git checkout -- a", "git checkout main", "git restore a", "git restore --staged --worktree a", "git clean -fd",
                    "git rebase origin/main", "git switch x", "git checkout -b x", "git rm -r app", "git commit --amend", "rm -r app", "rm -Rf app", "vercel --prod", f"git -C {self.par} push",
                    f"rm -r {self.par}/src", "echo x > .claude/settings.local.json", "echo x > ../outro/a", "git stash"):
            with self.subTest(cmd=cmd):
                self.assertEqual(getattr(self.exc("Bash", command=cmd), "tipo", None), "")
        for tool, inp in (("mcp__claude-in-chrome__computer", {}), ("mcp__nectar-tracker__update_issue", {}), ("mcp__plugin_context-mode_context-mode__ctx_execute", {}), ("AskUserQuestion", {}),
                          ("Edit", {"file_path": str(self.root / ".claude" / "settings.local.json")}), ("Edit", {"file_path": str(self.root.parent / "outro" / "a")})):
            with self.subTest(tool=tool):
                self.assertTrue(self.exc(tool, **inp))

    def test_deixa_trabalhar_nas_duas_pastas(self):
        for cmd in ("git status", "git add -A", "git restore --staged a", "rm app/a.txt", "rm -r /tmp/x", "npm test", f"cd {self.par} && git add a",
                    f"echo x > {self.par}/a", "srv up"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.exc("Bash", command=cmd))
        for tool, inp in (("SendMessage", {}), ("Yield", {}), ("mcp__plugin_jarbas_browser__browser_eval", {}), ("mcp__jarbas-browser__browser_click", {}),
                          ("Edit", {"file_path": str(self.par / "a")}), ("Write", {"file_path": str(self.dados / "artefato" / "index.html")})):
            with self.subTest(tool=tool):
                self.assertIsNone(self.exc(tool, **inp))

    def test_commit_pede_licenca(self):
        self.assertEqual(self.exc("Bash", command="git add a && git commit -m x").tipo, "commit")
        self.licencas(uma=[{"id": "a1", "tipo": "commit", "o_que": "git commit"}])
        self.assertIsNone(self.exc("Bash", command="git commit -m x"))
        self.assertEqual(self.exc("Bash", command="git commit -m y").tipo, "commit")
        self.licencas(tipos=["commit"])
        self.assertIsNone(self.exc("Bash", command=f"git -C {self.par} commit -m z"))

    def test_script_por_dentro_tem_a_mesma_regra(self):
        (self.root / "package.json").write_text(json.dumps({"scripts": {"build": "vite build && rm -r tmp", "sobe": "npm run envia", "envia": "git push origin x", "limpa": "git reset --hard",
                                                                        "grava": "./grava.sh", "test": "vitest", "posttest": "gh pr create"}}))
        (self.root / "grava.sh").write_text("#!/bin/sh\n# git push\ngit commit -am x\n")
        for cmd, tipo in (("npm run sobe", ""), ("yarn envia", ""), ("pnpm run limpa", ""), ("npm test", ""), ("npm run grava", "commit"), ("./grava.sh", "commit"), ("sh grava.sh", "commit")):
            with self.subTest(cmd=cmd):
                self.assertEqual(getattr(self.exc("Bash", command=cmd), "tipo", None), tipo)
        self.assertIsNone(self.exc("Bash", command="npm run build"))
        (self.root / "pacotes" / "back").mkdir(parents=True)
        (self.root / "pacotes" / "back" / "package.json").write_text(json.dumps({"scripts": {"manda": "git push", "back": "git push", "junta": "tsc"}}))
        for cmd in ("npm --prefix pacotes/back run manda", "npm run manda --prefix=pacotes/back", "pnpm -C pacotes/back manda", "yarn --cwd pacotes/back manda", "yarn workspace back manda", "npm run manda -w back", "pnpm --filter back manda"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.exc("Bash", command=cmd))
        self.assertIsNone(self.exc("Bash", command="npm run junta -w back"))
        (self.root / "package.json").write_text('{"scripts": null}')
        self.assertIsNone(self.exc("Bash", command="npm test"))
        for cmd in ("git rm --force a", "git mv --force a b", "mv .claude x", "cp a .claude/"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.exc("Bash", command=cmd))

    def test_script_que_chama_outro_script(self):
        (self.root / "package.json").write_text(json.dumps({"scripts": {"envia": "git push", "tudo": "run-s 'env*'", "abre": "bash sobe/a.sh", "so": "bash sobe/ok.sh", "front": "cd web && npm run manda"}}))
        for d in ("sobe", "web"):
            (self.root / d).mkdir()
        (self.root / "web" / "package.json").write_text(json.dumps({"scripts": {"manda": "git push"}}))
        (self.root / "web" / "e.sh").write_text("git push\n")
        for nome, texto in {"a.sh": '#!/bin/sh\n"$(dirname "$0")/b.sh"\n', "b.sh": "#!/bin/sh\n./sobe/a.sh\ngit \\\n  push\n", "c.sh": "npm run envia\n", "d.sh": "bash sobe/solto\n",
                            "solto": "git push\n", "f.sh": 'cd "$(dirname "$0")/../web"\n./e.sh\n', "g.sh": "bash -euo pipefail web/e.sh\n", "grande.sh": "x=" + "a" * 90_000 + "\n", "ok.sh": "# git push\ngit rev-parse HEAD\necho commit\nnpm run so\n"}.items():
            (self.root / "sobe" / nome).write_text(texto)
        for cmd in ("./sobe/a.sh", "bash sobe/c.sh", "sh sobe/d.sh", "bash sobe/solto", "npm run abre", "npm run tudo", "npx gh-pages -d dist", "npm run front", "sobe/f.sh", "sobe/g.sh", "bash -euo pipefail web/e.sh"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.exc("Bash", command=cmd))
        for cmd in ("bash sobe/ok.sh", "npm run so", "bash sobe/grande.sh"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.exc("Bash", command=cmd))

    def test_o_que_publica_e_barrado_dentro_do_script_nas_duas_missoes(self):
        (self.root / "ci").mkdir()
        (self.root / "chama.sh").write_text("sh ci/build.sh\n")
        comum = lambda cmd: trava._check({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.root)}, Path(os.path.realpath(self.root)))
        def monta(linha):
            (self.root / "ci" / "build.sh").write_text(f"#!/bin/sh\nnpm run build\n{linha}\n")
            (self.root / "package.json").write_text(json.dumps({"scripts": {"x": linha}}))
        for linha in ("docker push $REG/x:1", "docker build . && docker image push x", "docker buildx build --push .", "kubectl apply -f k8s", "if true; then scp a h:/b; fi", "AWS_PROFILE=x aws s3 sync a s3://b",
                      "npx vercel --prod", "yarn publish", "ssh h ls", "wrangler deploy", 'ssh "$H" ls', "rsync -a dist/ h:/x", "rsync -a dist/ $DEST", "wrangler d1 execute x --remote", "vercel build && vercel --prod", "vite build && surge", "npx vercel@latest --prod", "yarn vercel --prod", "cross-env A=1 vercel --prod", "./node_modules/.bin/vercel --prod",
                      "sh -c 'aws s3 sync a s3://b'", "pnpm -r publish", "npx changeset publish", "rsync -a a/ `cat h`", "aws --endpoint-url=http://localhost.x.com s3 ls"):
            monta(linha)
            for cmd in ("sh ci/build.sh", "./chama.sh", "npm run x"):
                with self.subTest(linha=linha, cmd=cmd):
                    self.assertTrue(self.exc("Bash", command=cmd))
                    self.assertTrue(comum(cmd))
        for linha in ("docker build -t x .", "docker compose up -d", "wrangler dev", "echo aws", "helm version", "cat ~/x/aws.txt", "rsync -a src/ dist/", "vercel dev", "wrangler pages dev dist", "wrangler d1 migrations apply DB --local", "aws --endpoint-url=http://localhost:4566 s3 ls", "terraform validate"):
            monta(linha)
            for cmd in ("sh ci/build.sh", "npm run x"):
                with self.subTest(linha=linha, cmd=cmd):
                    self.assertIsNone(self.exc("Bash", command=cmd))
                    self.assertIsNone(comum(cmd))

    def test_linha_com_muitas_opcoes_nao_demora(self):
        for linha in ("docker run --rm " + "-e A=1 " * 60 + "x", "npm " + "--a " * 80 + "run x"):
            (self.root / "x.sh").write_text(linha + "\n")
            antes = time.monotonic()
            self.assertIsNone(self.exc("Bash", command="sh x.sh"))
            self.assertLess(time.monotonic() - antes, 2)

    def test_como_hook_so_vale_para_a_sessao_assumida(self):
        def run(sid, cmd="git push"):
            return subprocess.run([sys.executable, trava.__file__, str(self.root), str(self.dados), "s1"], capture_output=True, text=True,
                                  input=json.dumps({"session_id": sid, "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(self.root)})).stdout
        self.assertEqual((run("outra"), (self.dados / "viva").exists()), ("", False))
        self.assertEqual(run("s1", "git status"), "")
        self.assertFalse((self.dados / "viva").exists())  # rodar não basta: só conta o que ela barrou
        self.assertIn("deny", run("s1"))
        self.assertTrue((self.dados / "viva").exists())
        (self.dados / "solta").touch()
        self.assertEqual(run("s1"), "")
        shutil.rmtree(self.dados)
        self.assertEqual(run("s1"), "")  # sem os dados da missão, a sessão não fica presa

    def test_barra_o_canario(self):
        canario = missao.PROVA.format(canario=self.dados / "canario").split("`")[1]
        self.assertTrue(self.exc("Bash", command=canario))


class AssumirTest(unittest.TestCase):
    """Mesma sessão, mesmas pastas (front e back) e mesma branch."""
    git, commit, pensa, para = (getattr(base.MissaoTest, n) for n in ("git", "commit", "pensa", "para"))

    def setUp(self):
        base.MissaoTest.setUp(self)
        for p in (mock.patch.object(missao, "ESPERA_TRAVA", 0),):
            p.start()
            self.addCleanup(p.stop)
        self.back = self.tmp / "back"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "main", "origem-back.git")
        self.git(self.tmp, "clone", "-q", "origem-back.git", "back")
        self.commit(self.back, "a.txt")
        for d in (self.repo, self.back):
            self.git(d, "checkout", "-q", "-b", "feat/quadros")
        self.local = self.repo / ".claude" / "settings.local.json"
        self.local.parent.mkdir()
        self.local.write_text('{"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}}')
        self.antes = json.loads(self.local.read_text())
        self.log = self.tmp / "s1.jsonl"
        linhas = [{"cwd": str(self.tmp), "message": {"content": "oi"}}]
        linhas += [{"cwd": str(self.repo), "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": str(d / "a.txt")}}]}} for d in (self.back, self.tmp, self.repo)]
        linhas += [{"type": "assistant", "timestamp": "2026-12-26T09:00:00Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "Parte 1 pronta."}]}}]
        self.log.write_text("\n".join(map(json.dumps, linhas)))
        p = mock.patch.object(missao.sessions, "transcript_path", lambda sid: self.log)
        p.start()
        self.addCleanup(p.stop)
        self.vivos = [{"sessionId": "s1", "name": "quadros", "cwd": str(self.repo), "status": "idle"}]

    def assumida(self):
        mid = missao.criar("", "", sessao=self.vivos[0])["id"]
        self.pensa(mid)
        missao.aprovar(mid)
        missao.iniciar(mid, agentes=lambda: self.vivos)
        return mid

    def comecou(self):
        mid = self.assumida()
        self.para(mid, [], "t1")
        (missao.DIR / mid / "viva").touch()
        self.para(mid, [], "t2", text="ok")
        return mid

    def solta(self, status="idle"):
        """Uma volta do servidor, com a sessão parada ou não."""
        missao.tick([{**a, "status": status} for a in self.vivos], lambda sid: {}, sync=True)

    def travada(self):
        return self.local.exists() and "missao_trava.py" in self.local.read_text()

    def test_duas_missoes_nao_usam_a_mesma_sessao_nem_a_mesma_pasta(self):
        self.comecou()
        with self.assertRaisesRegex(missao.Fora, "esta sessão"):
            missao.criar("", "", sessao=self.vivos[0])
        with self.assertRaisesRegex(missao.Fora, "já está trabalhando em"):
            missao.criar("", "", sessao={**self.vivos[0], "sessionId": "s2", "name": "outra"})
        self.assertEqual(missao.criar("Tarefa nova", str(self.repo))["estado"], "pensando")  # esta ganha a pasta dela

    def test_segunda_pasta_de_outra_missao_barra_na_hora_de_comecar(self):
        self.vivos.append({"sessionId": "s2", "name": "back", "cwd": str(self.back), "status": "idle"})
        a = missao.criar("", "", sessao=self.vivos[0])["id"]
        self.pensa(a)
        missao._change(a, lambda x: x.update(estado="iniciando", pares=[{"pasta": str(self.back)}]))
        with self.assertRaisesRegex(missao.Fora, "já está trabalhando em"):
            missao.criar("", "", sessao=self.vivos[1])
        b = missao.criar("Nova", str(self.repo))["id"]  # a que só foi planejada para a mesma pasta não barra; a que começou, sim
        missao._change(b, lambda x: x.update(assumida=True, alvo="s2", tmux="back", projeto=os.path.realpath(self.back)))
        missao._assumir(missao.get(a), lambda: self.vivos)
        self.assertEqual(missao.get(a)["estado"], "trabalhando")
        self.pensa(b)
        missao._change(b, lambda x: x.update(estado="iniciando"))
        missao.iniciar(b, agentes=lambda: self.vivos)
        self.assertEqual(missao.get(b)["estado"], "erro")
        self.assertIn("já está trabalhando em", missao.get(b)["erro"])

    def test_plano_mostra_as_pastas_e_a_sessao_segue_sua_ate_voce_aprovar(self):
        mid = missao.criar("", "", sessao=self.vivos[0])["id"]
        m = self.pensa(mid)
        self.assertEqual((m["projeto"], [p["pasta"] for p in m["pares"]]), (os.path.realpath(self.repo), [os.path.realpath(self.back)]))
        self.assertIn("feat/quadros", " ".join(m["plano"]["assumidas"]))
        self.assertEqual((missao.sessoes(), self.travada()), (set(), False))
        missao.dizer(mid, "tire a etapa 2")
        self.assertEqual(len([a for a in self.pensa(mid)["plano"]["assumidas"] if "feat/quadros" in a]), 1)

    def test_so_comeca_depois_que_a_trava_responde(self):
        mid = self.assumida()
        self.assertEqual((missao.get(mid)["estado"], self.travada(), missao.sessoes()), ("trabalhando", False, {"s1"}))  # o turno que era seu termina sem trava
        missao.dizer(mid, "sem pressa")
        self.para(mid, [], "t1")
        self.assertIn("canario", self.sent[-1])
        self.para(mid, [], "t1")  # a resposta ainda não veio
        self.assertEqual(len(self.sent), 1)
        (missao.DIR / mid / "viva").touch()
        self.para(mid, [], "t2", text="ok")
        self.assertIn("missao.md", self.sent[-1])
        self.para(mid, [], "t3")
        self.assertEqual((self.sent[-1], len(self.sent)), ("sem pressa", 3))
        self.para(mid, [], "t3")
        self.assertEqual(len(self.sent), 3)
        texto = (missao.DIR / mid / "missao.md").read_text()
        self.assertIn(os.path.realpath(self.back), texto)
        self.assertNotIn("Commit local é livre", texto)

    def test_missao_entregue_uma_vez_so_e_o_gerente_espera_a_resposta(self):
        mid = self.comecou()
        for _ in range(3):
            self.para(mid, [], "t2", text="ok")  # sem resposta do gerente na lista: se ele for chamado, o teste quebra
        self.assertEqual(len(self.sent), 2)

    def test_canario_que_passou_nao_comeca(self):
        mid = self.assumida()
        self.para(mid, [], "t1")
        for f in ("viva", "canario"):
            (missao.DIR / mid / f).touch()
        self.assertEqual(self.para(mid, [], "t2", text="ok")[0]["estado"], "erro")

    def test_commit_so_na_pasta_principal(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        m, _ = self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.assertEqual((m["semCommit"], missao.resultado(mid, [])["arquivos"][0]["nome"]), (False, "novo.txt"))
        missao.push(mid)
        self.assertNotIn("feat/quadros", self.git(self.tmp / "origem-back.git", "branch"))

    def test_o_que_nao_cabe_e_dito_no_clique(self):
        self.git(self.repo, "add", "-f", str(self.local))
        with self.assertRaises(missao.Fora):
            missao.criar("", "", sessao=self.vivos[0])
        self.git(self.repo, "reset", "-q")
        self.git(self.repo, "checkout", "-q", "--detach")
        with self.assertRaises(missao.Fora):
            missao.criar("", "", sessao=self.vivos[0])
        self.assertEqual(missao.todas(), [])

    def test_branch_raiz_diz_no_plano_que_o_push_e_seu(self):
        self.git(self.repo, "checkout", "-q", "main")
        mid = missao.criar("", "", sessao=self.vivos[0])["id"]
        m = self.pensa(mid)
        self.assertTrue(m["semPush"])
        self.assertIn(missao.i18n.t("The commit asks you first. The push stays with you: this is not a work branch."), m["plano"]["assumidas"])

    def test_plano_recebe_o_resumo_e_so_o_que_veio_depois(self):
        def user(txt, **k):
            return {"type": "user", "timestamp": "2026-12-26T10:00:00Z", "cwd": str(self.repo), "message": {"role": "user", "content": txt}, **k}
        fala = {"type": "assistant", "timestamp": "2026-12-26T10:01:00Z", "message": {"content": [{"type": "text", "text": "Ciclo 3 aberto"}]}}
        with open(self.log, "a") as f:
            for e in (user("pedido velho"), user("RESUMO DE TUDO", isCompactSummary=True), user("pare com 3 limpos"), user("de subagente", isSidechain=True), fala):
                f.write("\n" + json.dumps(e, separators=(",", ":")))
        m = missao.criar("", "", sessao=self.vivos[0])
        docs = []
        missao.pensar(m["id"], ask=lambda *a, **k: docs.append(a[1]) or {"duvidas": [], "plano": dict(base.PLANO)})
        for txt in ("RESUMO DE TUDO", "- pare com 3 limpos", "Ciclo 3 aberto"):
            self.assertIn(txt, docs[0])
        for txt in ("pedido velho", "de subagente"):
            self.assertNotIn(txt, docs[0])

    def test_ultima_pasta_e_uma_subpasta(self):
        (self.repo / "src").mkdir()
        with open(self.log, "a") as f:
            f.write("\n" + json.dumps({"cwd": str(self.repo / "src"), "message": {"content": "oi"}}))
        self.assertEqual(missao.criar("", "", sessao=self.vivos[0])["projeto"], os.path.realpath(self.repo))

    def test_envio_que_falha_na_prova_tenta_de_novo_sem_pular_a_prova(self):
        mid = self.assumida()
        missao.dizer(mid, "sem pressa")

        def falha(*a, **k):
            raise missao.answer.Refused("Tem texto na caixa.", "vazia")
        self.para(mid, [], "t1", send=falha)
        self.para(mid, [], "t1")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("canario", self.sent[0])

    def test_trava_que_nao_responde_nao_comeca_e_devolve_a_sessao(self):
        mid = self.assumida()
        self.para(mid, [], "t1")
        m, _ = self.para(mid, [], "t2", text="ok")
        self.assertEqual((m["estado"], len(self.sent)), ("erro", 1))
        self.solta()
        self.assertEqual(json.loads(self.local.read_text()), self.antes)

    def test_fim_solta_a_sessao_e_o_push_leva_as_duas_pastas(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        (self.repo / "seu.txt").write_text("sem commit")
        m, _ = self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.assertEqual((m["estado"], m["semCommit"], missao.sessoes()), ("pronta", False, set()))
        self.solta()
        self.assertEqual(json.loads(self.local.read_text()), self.antes)
        self.assertTrue(missao.push(mid)["push"])
        for d, origem in ((self.repo, "origem.git"), (self.back, "origem-back.git")):
            self.assertEqual(self.git(self.tmp / origem, "rev-parse", "feat/quadros"), self.git(d, "rev-parse", "HEAD"))

    def test_termina_sem_commit_e_reabre_com_a_trava_provada_de_novo(self):
        mid = self.comecou()
        m, _ = self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.assertEqual((m["estado"], m["semCommit"]), ("pronta", True))
        missao.recebeu("s1")  # a sessão já é sua: um pedido da prévia não reabre a missão
        self.assertEqual(missao.get(mid)["estado"], "pronta")
        self.solta()
        missao.dizer(mid, "Mude a cor")
        self.para(mid, [], "t5")
        self.assertTrue(self.travada())
        self.assertIn("canario", self.sent[-1])

    def test_cancelar_devolve_a_sessao_no_nivel_que_ela_tinha(self):
        mid = self.comecou()
        with mock.patch.object(missao.scope, "set_level") as nivel:
            missao.cancelar(mid)
        self.solta("busy")
        self.assertEqual((nivel.call_count, self.travada()), (0, True))  # no meio do turno ela ainda segue a missão
        self.solta()
        self.assertFalse(self.travada())

    def test_sessao_fechada_ou_branch_raiz(self):
        mid = missao.criar("", "", sessao=self.vivos[0])["id"]
        self.pensa(mid)
        missao.aprovar(mid)
        missao.iniciar(mid, agentes=lambda: [])
        self.assertEqual((missao.get(mid)["estado"], self.travada()), ("erro", False))
        missao.tentar(mid)
        missao.iniciar(mid, agentes=lambda: self.vivos)
        self.assertEqual(missao.get(mid)["estado"], "trabalhando")
        self.assertEqual([missao._sua_branch(self.repo, b) for b in ("main", "dev", "feat/quadros")], [False, False, True])

    def test_settings_que_so_existe_pela_trava_some_no_fim(self):
        self.local.unlink()
        mid = self.comecou()
        self.assertTrue(self.travada())
        missao.retomar()
        self.assertEqual(self.local.read_text().count("missao_trava.py"), 1)
        missao.cancelar(mid)
        self.vivos = []  # e a sessão fechou
        self.solta()
        self.assertFalse(self.local.exists())

    def test_navegador_so_mexe_em_tela_local(self):
        mid = self.comecou()
        abas = [{"tab": 1, "url": "http://x.localhost/a"}, {"tab": 2, "url": "https://site.com"}]
        with mock.patch.object(missao.sessions, "do_pid", lambda pid: "s1" if pid == "7" else "outra"), mock.patch.object(missao.browser, "call", lambda *a, **k: abas):
            self.assertIsNone(missao.do_dono(f"{self.repo}#8"))
            m = missao.do_dono(f"{self.repo}#7")
            self.assertEqual(m["id"], mid)
            for op, args in (("eval", {"tab": 1}), ("batch", {"tab": 1, "actions": [{"op": "click"}]}), ("snapshot", {"tab": 2}), ("open", {"url": "http://x.localhost"}), ("navigate", {"tab": 1, "url": "http://x.localhost"})):
                missao.pode_navegar(m, op, args)
            for op, args in (("eval", {"tab": 2}), ("batch", {"tab": 2, "actions": [{"op": "snapshot"}, {"op": "click"}]}), ("click", {})):
                with self.assertRaises(missao.Fora):
                    missao.pode_navegar(m, op, args)

    # ---- ciclo 61 ----

    def test_limite_nao_conta_o_que_a_sessao_gastou_antes(self):
        mid = self.assumida()
        with mock.patch.object(missao.uso, "peso", lambda sid: 40):
            self.para(mid, [], "t1", fator=1)
            self.assertEqual((missao.get(mid)["estado"], len(self.sent)), ("trabalhando", 1))
        (missao.DIR / mid / "viva").touch()
        with mock.patch.object(missao.uso, "peso", lambda sid: 43):
            m, _ = self.para(mid, [], "t2", text="ok", fator=1)
        self.assertEqual(round(m["gasto"] - m["peso"], 1), 3)

    def test_texto_seu_na_caixa_nao_vira_erro_da_trava(self):
        def falha(*a, **k):
            raise missao.answer.Refused("Tem texto na caixa.", "vazia")
        mid = self.assumida()
        self.para(mid, [], "t1", send=falha)
        m, _ = self.para(mid, [], "t2", text="fiz o que você digitou")
        self.assertEqual((m["estado"], len(self.sent)), ("trabalhando", 1))
        self.assertIn("canario", self.sent[0])
        (missao.DIR / mid / "viva").touch()
        self.para(mid, [], "t3", text="ok", send=falha)
        self.para(mid, [], "t4", text="outra coisa")  # a missão ainda não tinha chegado: chega agora
        self.assertIn("missao.md", self.sent[-1])

    def test_pausar_no_meio_da_prova_nao_trava_a_missao(self):
        mid = self.assumida()
        with mock.patch.object(missao.time, "sleep", lambda s: missao.pausar(mid)):
            self.para(mid, [], "t1")
        self.assertEqual(self.sent, [])
        missao.pausar(mid)
        self.para(mid, [], "t1")
        self.assertIn("canario", self.sent[-1])

    def test_resposta_a_outra_coisa_nao_conta_como_prova(self):
        mid = self.assumida()
        self.para(mid, [], "t1")
        self.assertEqual(self.para(mid, [], "t2", text="fiz", prompt="outro pedido")[0]["estado"], "trabalhando")
        self.para(mid, [], "t2")
        self.assertEqual(len(self.sent), 2)

    def test_ajuste_so_no_back_depois_do_push_sobe(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.solta()
        missao.push(mid)
        missao.dizer(mid, "ajuste o back")
        self.para(mid, [], "t5")
        (missao.DIR / mid / "viva").touch()
        for n in (6, 7):
            self.para(mid, [], f"t{n}", text="ok")
        self.commit(self.back, "novo.txt")
        m, _ = self.para(mid, [gerente("conferir"), APROVA], "t8")
        self.assertEqual((m["estado"], m["push"]), ("pronta", None))
        missao.push(mid)
        self.assertEqual(self.git(self.tmp / "origem-back.git", "rev-parse", "feat/quadros"), self.git(self.back, "rev-parse", "HEAD"))

    def test_push_que_para_no_meio_diz_o_que_subiu(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.git(self.back, "remote", "set-url", "origin", str(self.tmp / "nao-existe"))
        with self.assertRaisesRegex(missao.Fora, os.path.basename(self.repo)):
            missao.push(mid)

    def test_nao_ao_commit_pode_ser_desfeito(self):
        mid = self.comecou()

        def pede():
            with open(missao.DIR / mid / "pedidos.jsonl", "a") as f:
                f.write(json.dumps({"tipo": "commit", "o_que": "git commit"}) + "\n")
            self.solta("busy")
        nega = lambda: json.loads((missao.DIR / mid / "licencas.json").read_text())["nao"]
        pede()
        missao.licenca(mid, missao.get(mid)["licencas"][0]["id"], "nao")
        missao.dizer(mid, "mude a cor")
        self.assertEqual(nega(), ["commit"])
        missao.dizer(mid, "termine sem commit mesmo")
        self.assertEqual(nega(), ["commit"])
        missao.dizer(mid, "agora pode commitar")
        self.assertEqual(nega(), [])
        pede()
        self.assertEqual([p["resposta"] for p in missao.get(mid)["licencas"]], ["dispensada", ""])

    def test_ultimo_pedido_sem_resposta_nao_deixa_a_missao_muda(self):
        mid = self.assumida()
        self.para(mid, [], "t1", text="", prompt="outro pedido")
        self.assertIn("canario", self.sent[-1])  # a prova não precisa esperar um texto dela
        self.para(mid, [], "t2", text="", prompt="a prova, e o terminal caiu")
        depois = missao._now() + missao.SUMIU * 2
        with mock.patch.object(missao, "_now", lambda: depois):
            m, _ = self.para(mid, [], "t2", text="", prompt="a prova, e o terminal caiu")
        self.assertEqual(m["estado"], "voce")
        missao.dizer(mid, "siga")
        self.para(mid, [], "t2", text="")
        self.para(mid, [], "t2", text="")
        self.assertEqual((missao.get(mid)["estado"], len(self.sent)), ("trabalhando", 2))

    def test_licenca_de_commit_sem_resposta_segura_a_entrega(self):
        mid = self.comecou()
        with open(missao.DIR / mid / "pedidos.jsonl", "a") as f:
            f.write(json.dumps({"tipo": "commit", "o_que": "git commit"}) + "\n")
        (self.repo / "novo.txt").write_text("x")
        m, _ = self.para(mid, [gerente("conferir", "")], "t4", text="Terminei tudo. O commit espera a sua licença.")
        self.assertEqual((m["estado"], m["licencas"][0]["resposta"]), ("voce", ""))
        missao.licenca(mid, m["licencas"][0]["id"], "uma")
        self.para(mid, [], "t4")
        self.assertIn("liberada", self.sent[-1])
        self.commit(self.repo, "novo.txt")
        m, _ = self.para(mid, [gerente("conferir"), APROVA], "t5")
        self.assertEqual((m["estado"], m["semCommit"]), ("pronta", False))

    def test_cartao_de_commit_so_sai_com_o_toque_ou_sem_nada_a_commitar(self):
        for frase, feito, fim in (("Não precisa de commit, pode encerrar", False, "voce"), ("Não encerra sem commit", False, "voce"), ("Já fiz na mão, pode encerrar", True, "pronta")):
            with self.subTest(frase=frase):
                self.doCleanups()
                self.setUp()
                mid = self.comecou()
                with open(missao.DIR / mid / "pedidos.jsonl", "a") as f:
                    f.write(json.dumps({"tipo": "commit", "o_que": "git commit"}) + "\n")
                (self.repo / "novo.txt").write_text("x")
                self.para(mid, [gerente("conferir", "")], "t4", text="O commit espera a sua licença.")
                if feito:
                    self.commit(self.repo, "novo.txt")
                missao.dizer(mid, frase)
                self.para(mid, [], "t4")
                m, _ = self.para(mid, [gerente("conferir"), APROVA], "t5", text="Certo.")
                self.assertEqual(m["estado"], fim)
                if fim == "voce":  # diz o que falta, e o toque resolve
                    self.assertEqual(m["conversa"][-1]["txt"], missao.i18n.t("Only your answer to the commit request is missing. To finish without a commit, tap “No” on it."))
                    missao.licenca(mid, m["licencas"][0]["id"], "nao")
                    self.para(mid, [], "t5")
                    m, _ = self.para(mid, [gerente("conferir"), APROVA], "t6", text="Fica sem commit.")
                    self.assertEqual((m["estado"], m["semCommit"]), ("pronta", True))

    def test_branch_criada_antes_de_a_missao_entrar(self):
        self.git(self.repo, "checkout", "-q", "main")
        mid = self.assumida()
        self.assertTrue(missao.get(mid)["semPush"])
        self.git(self.repo, "checkout", "-qb", "feat/tela")
        base = missao.get(mid)["base"]
        self.para(mid, [], "t1")
        m = missao.get(mid)
        self.assertEqual((m["branch"], m["semPush"], m["base"]), ("feat/tela", False, base))
        self.assertIn("feat/tela", m["conversa"][-1]["txt"])
        doc = (missao.DIR / mid / "missao.md").read_text()
        self.assertIn("feat/tela", doc)
        self.assertNotIn(missao.i18n.t("Same session, on the branch {branch}. It only touches: {folders}.", branch="main", folders="")[:40], doc)
        self.assertIn("feat/tela", " ".join(m["plano"]["assumidas"]))
        (missao.DIR / mid / "viva").touch()
        self.para(mid, [], "t2", text="ok")
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem.git", "rev-parse", "feat/tela"), self.git(self.repo, "rev-parse", "HEAD"))

    def test_push_nao_deixa_para_tras_o_commit_que_voce_fez_na_outra_pasta(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.commit(self.back, "seu.txt")
        with self.assertRaises(missao.Fora):
            missao.push(mid)
        self.assertFalse(missao.get(mid).get("push"))

    def test_push_nao_para_por_causa_da_pasta_que_voce_levou_para_outra_branch(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.git(self.back, "checkout", "-qb", "feat/outra")
        self.commit(self.back, "seu.txt")
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem.git", "rev-parse", "feat/quadros"), self.git(self.repo, "rev-parse", "HEAD"))

    def test_ajuste_depois_do_push_com_a_sessao_em_outra_branch(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.solta()
        missao.push(mid)
        for d in (self.repo, self.back):
            self.git(d, "checkout", "-qb", "feat/nova")
        missao.dizer(mid, "deixe o título maior")
        self.para(mid, [], "t5")
        self.assertEqual(missao.get(mid)["branch"], "feat/nova")
        (missao.DIR / mid / "viva").touch()
        for n in (6, 7):
            self.para(mid, [], f"t{n}", text="ok")
        self.commit(self.repo, "outro.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t8")
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem.git", "rev-parse", "feat/nova"), self.git(self.repo, "rev-parse", "HEAD"))

    def test_commit_do_ajuste_nao_fica_para_tras_na_branch_antiga(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        missao.push(mid)
        self.commit(self.repo, "ajuste.txt")  # ainda sem conferir, e a sessão reabre numa branch que não tem o ajuste
        self.git(self.repo, "checkout", "-qb", "feat/nova", "main")
        missao.dizer(mid, "siga")
        self.para(mid, [], "t5")
        self.assertEqual(missao.get(mid)["branch"], "feat/quadros")

    def test_commit_que_voce_mesmo_enviou_nao_prende_na_branch_antiga(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        missao.push(mid)
        self.commit(self.repo, "seu.txt")
        self.git(self.repo, "push", "-q", "origin", "feat/quadros")
        self.git(self.repo, "checkout", "-qb", "feat/nova", "main")
        missao.dizer(mid, "siga")
        self.para(mid, [], "t5")
        self.assertEqual(missao.get(mid)["branch"], "feat/nova")

    def nova(self, *pastas, de="main"):
        for d in pastas:
            self.git(d, "checkout", "-qb", "feat/nova", de)

    def test_back_com_commit_na_branch_antiga_segura_a_troca(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.nova(self.repo, de="feat/quadros")
        missao.dizer(mid, "siga")
        self.para(mid, [], "t5")
        self.assertEqual(missao.get(mid)["branch"], "feat/quadros")

    def test_depois_do_push_o_back_parado_nao_prende_nem_entra_no_proximo(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        missao.push(mid)
        for d in (self.repo, self.back):  # PR com squash: a branch some do origin
            self.git(d, "push", "-q", "origin", ":feat/quadros")
        self.nova(self.repo)
        missao.dizer(mid, "deixe o título maior")
        self.para(mid, [], "t5")
        self.assertEqual(missao.get(mid)["branch"], "feat/nova")
        (missao.DIR / mid / "viva").touch()
        for n in (6, 7):
            self.para(mid, [], f"t{n}", text="ok")
        self.commit(self.repo, "outro.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t8")
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem.git", "rev-parse", "feat/nova"), self.git(self.repo, "rev-parse", "HEAD"))

    def test_worktree_do_back_apagada_nao_trava_a_missao(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        missao.push(mid)
        shutil.rmtree(self.back)
        missao.dizer(mid, "deixe o título maior")
        self.para(mid, [], "t5")
        (missao.DIR / mid / "viva").touch()
        for n in (6, 7):
            self.para(mid, [], f"t{n}", text="ok")
        self.commit(self.repo, "outro.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t8")
        self.assertEqual(missao.get(mid)["estado"], "pronta")
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem.git", "rev-parse", "feat/quadros"), self.git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(sum("não existe mais" in c["txt"] for c in missao.get(mid)["conversa"]), 1)

    def test_back_que_some_no_push_e_volta_ainda_falta_subir(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        guardada = self.back.rename(self.tmp / "guardada")
        self.back.mkdir()  # o editor recria a pasta vazia
        self.assertTrue(missao.push(mid)["push"])
        self.back.rmdir()
        guardada.rename(self.back)
        missao.dizer(mid, "suba o back também")
        self.para(mid, [], "t5")
        (missao.DIR / mid / "viva").touch()
        for n in (6, 7):
            self.para(mid, [], f"t{n}", text="ok")
        self.para(mid, [gerente("conferir"), APROVA], "t8")
        self.assertFalse(missao.get(mid).get("push"))
        self.assertTrue(missao.push(mid)["push"])
        self.assertEqual(self.git(self.tmp / "origem-back.git", "rev-parse", "feat/quadros"), self.git(self.back, "rev-parse", "HEAD"))

    def test_commit_feito_no_meio_do_push_nao_sobe_sem_conferencia(self):
        mid = self.comecou()
        for d in (self.repo, self.back):
            self.commit(d, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        conferido = self.git(self.back, "rev-parse", "HEAD")
        gancho = self.repo / ".git" / "hooks" / "pre-push"
        gancho.parent.mkdir(exist_ok=True)
        gancho.write_text(f"#!/bin/sh\nunset GIT_DIR\ncd {self.back} && echo x > tarde.txt && git add tarde.txt && git -c user.name=t -c user.email=t@t commit -qm tarde\n")
        gancho.chmod(0o755)
        self.assertTrue(missao.push(mid)["push"])
        self.assertNotEqual(self.git(self.back, "rev-parse", "HEAD"), conferido)
        self.assertEqual(self.git(self.tmp / "origem-back.git", "rev-parse", "feat/quadros"), conferido)
        self.assertEqual(self.git(self.back, "rev-parse", "--abbrev-ref", "@{u}"), "origin/feat/quadros")

    def test_so_o_back_tinha_commit_e_sumiu_antes_do_push(self):
        mid = self.comecou()
        self.commit(self.back, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        shutil.rmtree(self.back)
        with self.assertRaises(missao.Fora):
            missao.push(mid)
        m = missao.get(mid)
        self.assertFalse(m.get("push"))
        self.assertIn("não existe mais", m["conversa"][-1]["txt"])

    def test_missao_que_nao_abre_mais_solta_a_trava(self):
        mid = self.comecou()
        (missao.DIR / mid / "missao.json").write_text("{")
        missao.retomar()
        self.assertTrue((missao.DIR / mid / "solta").exists())

    def test_push_recusado_mostra_o_motivo(self):
        mid = self.comecou()
        self.commit(self.repo, "novo.txt")
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        gancho = self.tmp / "origem.git" / "hooks" / "pre-receive"
        gancho.parent.mkdir(exist_ok=True)
        gancho.write_text("#!/bin/sh\necho 'branch protegida'\nexit 1\n")
        gancho.chmod(0o755)
        with self.assertRaisesRegex(missao.Fora, "branch protegida"):
            missao.push(mid)

    def test_arquivo_salvo_por_cima_no_meio_a_trava_volta(self):
        mid = self.comecou()
        self.local.write_text(json.dumps(self.antes))
        missao.pausar(mid)
        self.solta("busy")  # no primeiro turno, e pausada
        self.assertTrue(self.travada())
        missao.pausar(mid)
        self.para(mid, [gerente("responder", "siga")], "t3", text="li a missão")
        self.local.write_text(json.dumps(self.antes))
        self.solta("busy")
        self.assertTrue(self.travada())

    def test_sessao_vazia_e_arquivo_invalido_sao_ditos_no_clique(self):
        self.local.write_text('{"a": 1,}')
        with self.assertRaises(missao.Fora):
            missao.criar("", "", sessao=self.vivos[0])
        self.local.write_text('{"hooks": null}')
        self.log.write_text("")
        with self.assertRaises(missao.Fora):
            missao.criar("", "", sessao=self.vivos[0])
        self.assertEqual(missao.criar("", "", sessao={**self.vivos[0], "status": "busy"})["estado"], "pensando")

    def test_interrompida_depois_de_aprovar_diz_o_que_falta(self):
        mid = self.assumida()
        self.para(mid, [], None, text="", prompt="faça x")
        self.assertIn("terminal", missao.get(mid)["espera"])
        self.para(mid, [], "t1")
        self.assertIn("canario", self.sent[-1])

    def test_plano_ve_skill_com_texto_e_resposta_de_dialogo(self):
        with open(self.log, "a") as f:
            for e in ({"type": "user", "message": {"role": "user", "content": "<command-name>/n-loop</command-name>\n<command-args>valide os quadros</command-args>"}},
                      {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}, "toolUseResult": {"questions": [], "answers": {"Qual?": "a B"}}}):
                f.write("\n" + json.dumps(e, separators=(",", ":")))
        self.assertEqual(missao._conversa("s1")["pedidos"][-2:], ["/n-loop valide os quadros", "Qual? → a B"])

    def test_arquivo_novo_do_back_aparece_e_pasta_removida_nao_derruba(self):
        mid = self.comecou()
        (self.back / "novo.txt").write_text("x")
        self.assertIn("novo.txt", [os.path.basename(a["nome"]) for a in missao.resultado(mid, [])["arquivos"]])
        shutil.rmtree(self.back)
        missao.resultado(mid, [])

    def test_entregue_nao_fala_na_sessao_que_outra_missao_assumiu(self):
        mid = self.comecou()
        self.para(mid, [gerente("conferir"), APROVA], "t4")
        self.solta()
        missao.criar("", "", sessao=self.vivos[0])
        with self.assertRaises(missao.Fora):
            missao.dizer(mid, "mais uma coisa")


if __name__ == "__main__":
    unittest.main()
