"""Extensão em qualquer site: só a rota do MCP liga web, e o upload sobe uma cópia validada."""
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import test_jarbasd as base  # antes de jarbasd: põe JARBAS_HOME num tmp (nunca o ~/.jarbas de verdade)
from jarbasd import browser, login  # noqa: E402


def fake_ext(seen, reply=None):
    """Faz o papel da extensão numa thread: guarda o job e responde."""
    def worker():
        job = browser.next_job(timeout=5)
        seen["job"] = job
        browser.result({"id": job["id"], **(reply or {"result": "ok", "data": {}})})
    th = threading.Thread(target=worker)
    th.start()
    while not browser.connected():
        time.sleep(0.01)
    return th


class WebFlagTest(unittest.TestCase):
    setUp = base.ScopeRouteTest.setUp
    tearDown = base.ScopeRouteTest.tearDown
    post = base.GoalRouteTest.post

    def test_rota_do_mcp_liga_web_no_topo(self):
        ok = {"Host": "jarbas.localhost", "X-Jarbas-Token": browser.token(), "Content-Type": "application/json"}
        seen = {}
        th = fake_ext(seen)
        st, _ = self.post({"op": "open", "args": {"url": "example.com", "new": True}, "web": False}, ok, "/api/browser")  # new: um job só
        th.join()
        self.assertEqual(st, 200)
        self.assertIs(seen["job"]["web"], True)
        self.assertEqual(seen["job"]["args"], {"url": "example.com"})

    def test_sem_web_por_padrao_e_nunca_dos_args(self):
        for args, web in (({"url": "http://x.localhost"}, False), ({"url": "https://a.com", "web": True}, False)):
            seen = {}
            th = fake_ext(seen)
            browser.call("open", args, timeout=5, web=web)
            th.join()
            self.assertNotIn("web", seen["job"])
            self.assertEqual(seen["job"]["args"], args)  # web dentro de args não sobe para o topo

    def test_login_nunca_web(self):
        t = login.target("http://login-teste.localhost/")
        seen = {}
        th = fake_ext(seen, {"result": "logou"})
        self.assertEqual(login.ext_sign_in(t, timeout=5), "logou")
        th.join()
        self.assertEqual(set(seen["job"]), {"id", "op", "url", "origin", "host"})
        seen = {}
        th = fake_ext(seen, {"result": "logou"})  # mesmo pedindo web e com web nos args, login não leva
        browser.call("login", {"url": t["url"], "origin": t["origin"], "host": t["host"], "web": True}, timeout=5, flat=True, web=True)
        th.join()
        self.assertNotIn("web", seen["job"])

    def test_age_e_validacao_nao_passam_web(self):
        from jarbasd import validate
        for mod in (validate, login):
            self.assertNotIn("web=", Path(mod.__file__).read_text(), mod.__name__)


class UploadCopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.allowed = self.tmp / "ok"
        self.allowed.mkdir()
        for name, val in (("HOME", self.home), ("upload_dirs", lambda: [self.allowed])):
            p = mock.patch.object(browser, name, val)
            p.start()
            self.addCleanup(p.stop)

    def _file(self, name="a.txt", data=b"conteudo", where=None):
        p = (where or self.allowed) / name
        p.write_bytes(data)
        return p

    def refused(self, path, why):
        with self.assertRaises(browser.Failed) as e:
            browser.check_upload([str(path)], copy=True)
        self.assertIn(why, str(e.exception))

    def test_recusas(self):
        outside = self._file("fora.txt", where=self.tmp)
        self.refused(outside, "fora das pastas")
        link = self.allowed / "link.txt"
        link.symlink_to(outside)
        self.refused(link, "fora das pastas")
        inner = self._file("dentro.txt")
        link2 = self.allowed / "link2.txt"
        link2.symlink_to(inner)  # symlink para dentro: sobe o arquivo real, nunca o link
        self.assertEqual(Path(browser.check_upload([str(link2)], copy=True)[0]).read_bytes(), b"conteudo")
        hard = self.allowed / "hard.txt"
        os.link(self._file("orig.txt"), hard)
        self.refused(hard, "hardlink")
        self.refused(self._file(".env"), "segredo")
        self.refused(self._file("grande.bin", b"x" * (browser.MAX_UPLOAD + 1)), "10 MB")
        self.refused(self.allowed, "não é um arquivo")

    def test_sobe_copia_e_nao_o_original(self):
        src = self._file("relatorio.txt", b"v1")
        [copy] = browser.check_upload([str(src)], copy=True)
        copy = Path(copy)
        self.assertEqual(copy.parent.parent, self.home / "upload")
        self.assertEqual((copy.name, copy.read_bytes()), ("relatorio.txt", b"v1"))
        self.assertEqual(oct(copy.stat().st_mode & 0o777), "0o600")
        src.write_bytes(b"trocado")  # trocar o original depois da validação não muda o que sobe
        self.assertEqual(copy.read_bytes(), b"v1")
        self.assertEqual(browser.check_upload([str(src)]), [str(src.resolve())])  # sem copy, só valida

    def test_copias_velhas_somem(self):
        old = self.home / "upload" / "velha"
        old.mkdir(parents=True)
        os.utime(old, (1, 1))
        browser.check_upload([str(self._file())], copy=True)
        self.assertFalse(old.exists())

    def test_call_manda_a_copia_para_a_extensao(self):
        src = self._file("x.txt")
        seen = {}
        th = fake_ext(seen)
        browser.call("file_upload", {"tab": 1, "ref": "e1", "paths": [str(src)]}, timeout=5, web=True)
        th.join()
        [sent] = seen["job"]["args"]["paths"]
        self.assertTrue(sent.startswith(str(self.home / "upload") + "/"))
        self.assertEqual(Path(sent).read_bytes(), b"conteudo")


class FilaParalelaTest(unittest.TestCase):
    """Abas diferentes andam juntas; na mesma aba, um por vez e em ordem; extensão que reinicia repete só leitura."""

    def setUp(self):
        browser._ext.update(browsers={}, owner={}, taken={}, jobs=[], done={}, seen=0.0)
        self.addCleanup(lambda: browser._ext.update(browsers={}, owner={}, taken={}, jobs=[], done={}, seen=0.0))
        self.assertIsNone(self.pega())  # a extensão se apresenta
        self.fim = {}

    def pega(self, boot="b1"):
        return browser.next_job(timeout=0.05, bid="um", boot=boot)

    def pede(self, nome, op, **args):
        def vai():
            try:
                self.fim[nome] = browser.call(op, args, timeout=5)
            except browser.Failed as exc:
                self.fim[nome] = str(exc)
        t = threading.Thread(target=vai, daemon=True)
        n = len(browser._ext["jobs"])
        t.start()
        for _ in range(200):
            if len(browser._ext["jobs"]) > n:
                break
            time.sleep(0.005)
        return t

    def responde(self, job, data=None):
        browser.result({"id": job["id"], "result": "ok", "data": data or {}}, bid="um")

    def test_abas_diferentes_juntas_e_a_mesma_em_ordem(self):
        a1, a2 = self.pede("a1", "click", tab=1), self.pede("a2", "eval", tab=1)
        lt = self.pede("lote", "batch", actions=[{"op": "click", "args": {"tab": 2}}, {"op": "click", "args": {"tab": 1}}])
        b = self.pede("b", "click", tab=2)
        c = self.pede("c", "click", tab=3)
        j1, j3 = self.pega(), self.pega()
        self.assertEqual([(j["op"], j["args"]["tab"]) for j in (j1, j3)], [("click", 1), ("click", 3)])
        self.assertIsNone(self.pega())  # a aba 2 espera o lote, que chegou antes e espera a 1
        self.responde(j1)
        a1.join(2)
        j2 = self.pega()
        self.assertEqual(j2["op"], "eval")
        self.assertIsNone(self.pega())
        self.responde(j2)
        self.responde(j3)
        lote = self.pega()
        self.assertEqual(lote["op"], "batch")
        self.assertIsNone(self.pega())
        self.responde(lote)
        ultimo = self.pega()
        self.assertEqual(ultimo["args"], {"tab": 2})
        self.responde(ultimo)
        for t in (a2, c, lt, b):
            t.join(2)
        self.assertEqual(self.fim, dict.fromkeys(("a1", "a2", "lote", "b", "c"), {}))

    def test_reinicio_repete_a_leitura_uma_vez_e_avisa_no_resto(self):
        ts = {n: self.pede(n, n, tab=i) for i, n in enumerate(("screenshot", "click", "console"), 1)}
        antes = [self.pega() for _ in range(3)]
        t0 = time.monotonic()
        de_novo = self.pega("b2")
        self.assertEqual((de_novo["id"], de_novo["op"]), (antes[0]["id"], "screenshot"))
        self.assertIsNone(self.pega("b2"))  # clique e console não voltam
        for n in ("click", "console"):
            ts[n].join(2)
            self.assertEqual(self.fim[n], browser.PERDIDO)
        self.assertLess(time.monotonic() - t0, 2)  # sem esperar o prazo
        self.assertIsNone(self.pega("b3"))  # reiniciou outra vez: não repete para sempre
        ts["screenshot"].join(2)
        self.assertEqual(self.fim["screenshot"], browser.PERDIDO)

    def test_quem_desistiu_solta_a_aba(self):
        with self.assertRaises(browser.Failed):
            t = threading.Thread(target=self.pega)
            t.start()
            browser.call("click", {"tab": 1}, timeout=0.2)
        self.assertEqual((browser._ext["taken"], browser._ext["jobs"]), ({}, []))


if __name__ == "__main__":
    unittest.main()
