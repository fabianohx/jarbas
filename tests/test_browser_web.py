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


if __name__ == "__main__":
    unittest.main()
