"""Artefato em pasta (como o Claude Design): canvas.json + um .html por quadro."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

if "jarbasd.classify" not in __import__("sys").modules:
    os.environ["JARBAS_HOME"] = str(Path(tempfile.mkdtemp()) / "home")

import tests  # noqa: F401,E402  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import ajustes, artifacts, canvas, public  # noqa: E402

ROOT = Path(os.path.realpath(f"/tmp/claude-{os.getuid()}"))
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")
CLAUDE = {"v": 3, "title": "Fatia 2 · Onde atende", "launch": {"view": "canvas"}, "pages": [],
          "boards": {"Main.html": {"x": 0, "y": 0, "w": 1280, "h": 1060, "title": "A · Ficha"},
                     "B.html": {"x": 1360, "y": 0, "w": 1280, "h": 980, "title": "B · Lista", "is_interactive": True, "frameless": True},
                     "Fantasma.html": {"x": 0, "y": 2000}},
          "order": ["B.html", "Main.html"], "notes": {"t1": {"x": 0, "y": -260, "text": "A · Dois blocos", "kind": "title1", "maxW": 2640},
                                                     "s1": {"x": 0, "y": 0, "text": "sticky", "w": 200}},
          "designSystems": []}


class CanvasTest(unittest.TestCase):
    def test_normalize_segue_o_claude(self):
        cv = canvas.normalize(CLAUDE, {"Main.html", "B.html"})
        self.assertEqual([b["file"] for b in cv["boards"]], ["B.html", "Main.html"])  # a ordem do order; o que não existe some
        self.assertEqual((cv["boards"][0]["interactive"], cv["boards"][1]["h"]), (True, 1060))
        self.assertNotIn("frameless", cv["boards"][0])
        self.assertEqual([n["text"] for n in cv["notes"]], ["A · Dois blocos"])  # sticky fica de fora
        self.assertEqual(cv["title"], "Fatia 2 · Onde atende")

    def test_limites_e_padroes(self):
        cv = canvas.normalize({"boards": {"a.html": {"w": 99999, "h": "x", "x": 1e12, "title": "a\nb"}},
                               "launch": {"view": "focused", "file": "nada.html"}}, {"a.html"})
        b = cv["boards"][0]
        self.assertEqual((b["w"], b["h"], b["x"], b["title"]), (8000, 600, 1_000_000, "a b"))
        self.assertEqual(cv["launch"], {"view": "canvas"})

    def test_sem_indice_vira_linha(self):
        cv = canvas.normalize(None, {"b.html", "a.html", "x.css", "sub/c.html"}, {"a.html": "Tela A"})
        self.assertEqual([(b["file"], b["x"], b["title"]) for b in cv["boards"]], [("a.html", 0, "Tela A"), ("b.html", 1360, "b")])


class PastaTest(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(exist_ok=True)
        self.src = Path(tempfile.mkdtemp(dir=ROOT))
        shutil.rmtree(artifacts.DIR, ignore_errors=True)
        artifacts._cache.clear()
        ajustes.update({"artefatos": True})

    def tearDown(self):
        shutil.rmtree(self.src, ignore_errors=True)
        shutil.rmtree(artifacts.DIR, ignore_errors=True)
        ajustes.reset()

    def pasta(self, extra=None):
        (self.src / "img").mkdir(exist_ok=True)
        (self.src / "img" / "logo.png").write_bytes(PNG)
        (self.src / "app.css").write_text("body{background:url(img/logo.png)} </style><b>x")
        (self.src / "app.js").write_text("window.ok=1;'</script>'")
        (self.src / "Main.html").write_text('<title>Ficha</title><link rel="stylesheet" href="app.css"><script src="app.js"></script>'
                                            '<img src="img/logo.png" srcset="img/logo.png 2x"><a href="B.html">B</a></body>')
        (self.src / "B.html").write_text("<title>Lista</title><p>b</p>")
        (self.src / "canvas.json").write_text(json.dumps(CLAUDE))
        for k, v in (extra or {}).items():
            (self.src / k).write_text(v)
        return str(self.src)

    def test_publica_versiona_e_serve(self):
        a = artifacts.publish(self.pasta())
        self.assertEqual((a["new"], a["kind"], a["title"]), (True, "dir", "Fatia 2 · Onde atende"))
        self.assertEqual([b["id"] for b in a["canvas"]["boards"]], ["B.html", "Main.html"])
        self.assertEqual(a["versions"][0]["nBoards"], 2)
        self.assertNotIn("files", json.dumps(a))  # o app não vê os shas
        self.assertFalse(artifacts.publish(str(self.src))["new"])  # nada mudou
        page = artifacts.serve(a["id"], 1, "Main.html").decode()
        self.assertIn("<style>body{background:url(\"data:image/png;base64,", page)
        self.assertIn("<\\/style><b>x", page)  # o CSS não fecha a tag antes da hora
        self.assertIn("window.ok=1;'<\\/script>'", page)
        self.assertIn('<img src="data:image/png;base64,', page)
        self.assertIn('srcset="data:image/png;base64,', page)
        self.assertIn('<a href="B.html">', page)  # link entre quadros fica (o play navega)
        self.assertIn("window.__jarbas", page)  # a ponte dos comentários
        self.assertNotIn("window.__jarbas", artifacts.serve(a["id"], 1, "Main.html", bridge=False).decode())
        self.assertIsNone(artifacts.serve(a["id"], 1, "app.css"))  # só quadro
        self.assertIsNone(artifacts.serve(a["id"], 1, "Fantasma.html"))
        (self.src / "B.html").write_text("<title>Lista</title><p>b2</p>")
        b = artifacts.publish(str(self.src))
        self.assertEqual([v["n"] for v in b["versions"]], [1, 2])
        self.assertEqual(len(list((artifacts.DIR / a["id"] / "blobs").iterdir())), 6)  # só o B novo entrou
        self.assertIn(b"b2", artifacts.serve(a["id"], 2, "B.html"))
        self.assertIn(b"<p>b</p>", artifacts.serve(a["id"], 1, "B.html"))

    def test_recusa_dc_html_e_pasta_sensivel(self):
        with self.assertRaisesRegex(ValueError, "dc.html"):
            artifacts.publish(self.pasta({"X.dc.html": "<x-dc></x-dc>"}))
        with self.assertRaises(ValueError):
            artifacts.publish(os.path.expanduser("~"))
        hidden = self.src / ".escondida"
        hidden.mkdir()
        (hidden / "a.html").write_text("a")
        with self.assertRaises(ValueError):
            artifacts.publish(str(hidden))

    def test_ignora_link_e_dotfile(self):
        self.pasta({".env": "SENHA=1"})
        os.symlink("/etc/hosts", self.src / "hosts.html")
        a = artifacts.publish(str(self.src))
        self.assertEqual([i["path"] for i in a["ignored"]], ["hosts.html"])
        self.assertNotIn("hosts.html", [b["file"] for b in a["canvas"]["boards"]])

    def test_comentario_no_quadro(self):
        a = artifacts.publish(self.pasta())
        items = artifacts.comment(a["id"], {"op": "add", "body": "oi", "version": 1, "board": "B.html", "selector": "body"}, "eu", True)
        self.assertEqual(items[0]["board"], "B.html")
        with self.assertRaisesRegex(ValueError, "Quadro"):
            artifacts.comment(a["id"], {"op": "add", "body": "oi", "version": 1, "board": "Z.html"}, "eu", True)

    def test_legado_vira_desktop_e_mobile(self):
        f = self.src / "um.html"
        f.write_text("<title>Velho</title><p>x</p>")
        a = artifacts.publish(str(f))
        self.assertEqual([b["id"] for b in a["canvas"]["boards"]], ["desktop", "mobile"])
        self.assertEqual(a["file"], "um.html")  # a extensão lê este campo
        self.assertIn(b"<p>x</p>", artifacts.serve(a["id"], 1, "index.html"))
        self.assertIsNotNone(artifacts.served(a["id"], "1.html"))  # o link antigo continua
        status, data, ctype, extra = artifacts.board_response(a["id"], "1", "index.html", {"download": ["html"]})
        self.assertEqual((status, ctype), (200, "text/html; charset=utf-8"))
        self.assertNotIn(b"__jarbas", data)
        self.assertIn("attachment", extra[0][1])
        self.assertEqual(artifacts.board_response(a["id"], "1", "../meta.json", {})[0], 404)

    def test_meta_misto(self):
        """O MCP de uma sessão antiga (cópia do plugin) ainda grava v<N>.html: cada versão é lida pelo formato dela."""
        a = artifacts.publish(self.pasta())
        meta = artifacts._meta(a["id"])
        (artifacts.DIR / a["id"] / "v2.html").write_text("<p>solto</p>")
        meta["versions"].append({"n": 2, "at": 1, "sha": "x", "bytes": 3})
        artifacts._write(artifacts.DIR / a["id"] / "meta.json", json.dumps(meta).encode())
        self.assertEqual([b["id"] for b in artifacts.get(a["id"], 1)["canvas"]["boards"]], ["B.html", "Main.html"])
        self.assertEqual([b["id"] for b in artifacts.get(a["id"])["canvas"]["boards"]], ["desktop", "mobile"])
        self.assertIn(b"solto", artifacts.serve(a["id"], 2, "index.html"))

    def test_link_publico_ve_o_canvas(self):
        a = artifacts.publish(self.pasta())
        v = public.view(artifacts._meta(a["id"]))
        self.assertEqual(len(v["canvas"]["boards"]), 2)
        self.assertNotIn("cwd", v)

    def test_guarda_as_ultimas_versoes(self):
        self.pasta()
        with mock.patch.object(artifacts, "KEEP_VERSIONS", 2):
            for i in range(4):
                (self.src / "B.html").write_text(f"<p>b{i}</p>")
                a = artifacts.publish(str(self.src))
        self.assertEqual([v["n"] for v in a["versions"]], [3, 4])
        self.assertEqual(len(list((artifacts.DIR / a["id"] / "blobs").iterdir())), 6)  # Main, css, js, png + o B da v3 e da v4
        self.assertIsNone(artifacts.serve(a["id"], 1, "B.html"))
        self.assertIn(b"b3", artifacts.serve(a["id"], 4, "B.html"))

    def test_comentario_de_versao_apagada(self):
        a = artifacts.publish(self.pasta())
        c = artifacts.comment(a["id"], {"op": "add", "body": "oi", "version": 1, "board": "B.html", "selector": "body"}, "eu", True)[0]
        with mock.patch.object(artifacts, "KEEP_VERSIONS", 1):
            (self.src / "B.html").write_text("<p>nova</p>")
            artifacts.publish(str(self.src))
        self.assertEqual([v["n"] for v in artifacts.get(a["id"])["versions"]], [2])
        self.assertIsNotNone(artifacts.get(a["id"], 1))  # link antigo com ?v=1 não quebra
        self.assertEqual(len(public.view(artifacts._meta(a["id"]))["comments"]), 1)
        items = artifacts.comment(a["id"], {"op": "sent", "cids": [c["cid"]]}, "eu", True)
        self.assertEqual(items[0]["sent"], 2)

    def test_avisa_disco_cheio(self):
        with mock.patch.object(artifacts, "WARN_DISK", 10):
            a = artifacts.publish(self.pasta())
        self.assertTrue(any("ocupam" in w for w in a["warnings"]))

    def test_quadro_no_link_publico_so_se_compartilhado(self):
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        a = artifacts.publish(self.pasta())
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), public.PublicHandler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api/artifacts/{a['id']}/1/B.html"
        try:
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url)
            self.assertEqual(e.exception.code, 404)
            artifacts.set_shared(a["id"], True)
            with urllib.request.urlopen(url) as r:
                self.assertIn("sandbox", r.headers["Content-Security-Policy"])
                self.assertIn(b"<p>b</p>", r.read())
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_png_sem_arquivo_local_nem_rede(self):
        from jarbasd import preview
        out = preview._locked(b"<!DOCTYPE html><p>x</p>")
        self.assertTrue(out.startswith(b"<!DOCTYPE html><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'"))
        self.assertIn(b"img-src data: blob:", out)
        self.assertNotIn(b"sandbox", out)
        self.assertIn("cdn.tailwindcss.com", preview._hosts())
        with preview._png_lock:  # Chrome ocupado: não entra na fila
            self.assertIsNone(preview.render_png(b"<p>x</p>", 100, 100, 1))
        self.assertTrue(preview._locked(b"<p>x</p>").startswith(b"<meta http-equiv"))
        self.assertIsNone(preview.render_png(b"<p>x</p>", 8000, 8000, 2))  # grande demais: nem abre o Chrome

    def test_recusa_library_em_qualquer_caixa(self):
        lib = Path(artifacts._roots()[0]) / "library"
        with mock.patch("os.path.isdir", return_value=True):
            self.assertIsNone(artifacts._allowed_dir(str(lib / "Keychains")))

    def test_main_path(self):
        self.pasta()
        self.assertEqual(artifacts.main_path(str(self.src)), str(Path(os.path.realpath(self.src)) / "B.html"))


if __name__ == "__main__":
    unittest.main()
