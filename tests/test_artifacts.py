import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

if "jarbasd.classify" not in __import__("sys").modules:  # nunca a pasta real: test_jarbasd já pode ter fixado a dele
    os.environ["JARBAS_HOME"] = str(Path(tempfile.mkdtemp()) / "home")

import tests  # noqa: F401,E402  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import ajustes, artifacts, artifacts_mcp  # noqa: E402

ROOT = Path(os.path.realpath(f"/tmp/claude-{os.getuid()}"))


class ArtifactsTest(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(exist_ok=True)
        self.src = Path(tempfile.mkdtemp(dir=ROOT))
        shutil.rmtree(artifacts.DIR, ignore_errors=True)
        ajustes.update({"artefatos": True})

    def tearDown(self):
        shutil.rmtree(self.src, ignore_errors=True)
        shutil.rmtree(artifacts.DIR, ignore_errors=True)
        ajustes.reset()

    def html(self, body, name="mock.html"):
        f = self.src / name
        f.write_text(f"<title>Orçamento &amp; cia</title><p>{body}</p>")
        return str(f)

    def test_versions(self):
        path = self.html("um")
        a = artifacts.publish(path)
        self.assertTrue(a["new"])
        self.assertEqual(a["title"], "Orçamento & cia")
        self.assertEqual([v["n"] for v in a["versions"]], [1])
        again = artifacts.publish(path)  # sem mudança: não cria versão
        self.assertFalse(again["new"])
        self.html("dois")
        b = artifacts.publish(path, title="Proposta")
        self.assertEqual(b["id"], a["id"])
        self.assertEqual([v["n"] for v in b["versions"]], [1, 2])
        self.assertEqual(b["title"], "Proposta")
        self.html("três")
        self.assertEqual(artifacts.publish(path)["title"], "Proposta")  # sem título novo, fica o que foi dado
        self.assertIn(b"dois", artifacts.file_for(a["id"], "2.html").read_bytes())
        self.assertIn(b"um", artifacts.file_for(a["id"], "1.html").read_bytes())
        self.assertEqual([x["id"] for x in artifacts.listing()], [a["id"]])
        self.assertNotIn("source", artifacts.get(a["id"]))  # o caminho inteiro não vai para o app

    def test_refuses(self):
        with self.assertRaises(ValueError):
            artifacts.publish("/etc/hosts")
        txt = self.src / "x.txt"
        txt.write_text("oi")
        with self.assertRaises(ValueError):
            artifacts.publish(str(txt))
        ajustes.update({"artefatos": False})
        with self.assertRaises(artifacts.Off):
            artifacts.publish(self.html("um"))

    def test_file_for_rejects_bad_names(self):
        a = artifacts.publish(self.html("um"))
        for aid, name in ((a["id"], "../meta.json"), (a["id"], "meta.json"), (a["id"], "0.html"), ("../../x", "1.html"), (a["id"], "9.html")):
            self.assertIsNone(artifacts.file_for(aid, name), (aid, name))

    def test_mcp(self):
        out = artifacts_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                    "params": {"name": "artifact_publish", "arguments": {"path": self.html("um")}}})
        text = out["result"]["content"][0]["text"]
        self.assertIn("Publicado como v1", text)
        self.assertIn("/a/", text)
        out = artifacts_mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",  # o nome do Artifact do Claude também vale
                                    "params": {"name": "artifact_publish", "arguments": {"file_path": self.html("um 2")}}})
        self.assertIn("Publicado como v2", out["result"]["content"][0]["text"])
        ajustes.update({"artefatos": False})
        out = artifacts_mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                    "params": {"name": "artifact_publish", "arguments": {"path": self.html("dois")}}})
        self.assertTrue(out["result"]["content"][0]["text"].startswith("DESLIGADO"))

    def test_turn_sees_jarbas_artifact(self, tool="mcp__jarbas-artifacts__artifact_publish"):
        from jarbasd import sessions
        path = self.html("um")
        t = self.src / "t.jsonl"
        lines = [
            {"type": "user", "timestamp": "2026-12-09T10:00:00Z", "message": {"role": "user", "content": "faz o mockup"}},
            {"type": "assistant", "timestamp": "2026-12-09T10:01:00Z", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": tool, "input": {"path": path}}]}},
            {"type": "user", "timestamp": "2026-12-09T10:01:01Z", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "Publicado como v1. Link: http://jarbas.localhost/a/AbCdEfGh12"}]}]}},
        ]
        t.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        self.assertEqual(sessions.read_turn(t)["artifact"], {"path": path, "url": "/a/AbCdEfGh12"})

    def test_turn_sees_jarbas_artifact_do_plugin(self):
        self.test_turn_sees_jarbas_artifact(tool="mcp__plugin_jarbas_artifacts__artifact_publish")

    def test_comments(self):
        a = artifacts.publish(self.html("um"))
        aid = a["id"]
        with self.assertRaises(ValueError):
            artifacts.comment(aid, {"op": "add", "version": 9, "body": "x"}, "dono", True)
        items = artifacts.comment(aid, {"op": "add", "version": 1, "selector": "body > p\n:nth-of-type(1)", "text": "um\x1b[31m",
                                        "body": "maior\npor favor", "author": "forjado"}, "joao@x.com", False)
        c = items[0]
        self.assertEqual((c["n"], c["author"], c["owner"]), (1, "joao@x.com", False))  # autor vem do servidor
        self.assertNotIn("\n", c["selector"] + c["body"])
        self.assertNotIn("\x1b", c["text"])
        with self.assertRaises(PermissionError):
            artifacts.comment(aid, {"op": "resolve", "cid": c["cid"]}, "joao@x.com", False)
        with self.assertRaises(PermissionError):
            artifacts.comment(aid, {"op": "sent", "cids": [c["cid"]]}, "joao@x.com", False)
        artifacts.comment(aid, {"op": "reply", "cid": c["cid"], "body": "ok"}, "dono", True)
        self.assertEqual(artifacts.open_count(aid), 1)
        items = artifacts.comment(aid, {"op": "sent", "cids": [c["cid"]]}, "dono", True)
        self.assertEqual(items[0]["sent"], 1)
        artifacts.comment(aid, {"op": "resolve", "cid": c["cid"]}, "dono", True)
        self.assertEqual(artifacts.open_count(aid), 0)
        items = artifacts.comment(aid, {"op": "add", "version": 1, "body": "dois", "fx": 0.5, "fy": 2, "claude": False}, "maria@x.com", False)
        self.assertEqual((items[1]["fx"], items[1]["fy"], items[1]["claude"], items[0]["claude"]), (0.5, None, False, True))
        with self.assertRaises(PermissionError):  # visita não apaga o comentário de outra pessoa
            artifacts.comment(aid, {"op": "delete", "cid": artifacts.comments(aid)[1]["cid"]}, "joao@x.com", False)
        self.assertEqual(len(artifacts.comment(aid, {"op": "delete", "cid": artifacts.comments(aid)[1]["cid"]}, "maria@x.com", False)), 1)

    def test_sync_picks_up_edits(self):
        path = self.html("um")
        a = artifacts.publish(path, session="s1")
        self.assertEqual(artifacts.sync(), [])  # nada mudou
        with open(path, "w") as f:
            f.write("<p>dois</p>")
        t = time.time()
        os.utime(path, (t, t))
        self.assertEqual(artifacts.sync(settle=60), [])  # escrito agora: pode estar no meio, espera
        artifacts._seen.clear()
        self.assertEqual(artifacts.sync(settle=0), [a["id"]])
        meta = artifacts.get(a["id"])
        self.assertEqual((len(meta["versions"]), meta["session"]), (2, "s1"))
        artifacts._seen.clear()
        t = time.time()
        os.utime(path, (t, t))  # tocou sem mudar o conteúdo
        self.assertEqual(artifacts.sync(settle=0), [])
        ajustes.update({"artefatos": False})
        self.assertEqual(artifacts.sync(settle=0), [])

    def test_card_counts_open_comments(self):
        from jarbasd import preview
        a = artifacts.publish(self.html("um"))
        artifacts.comment(a["id"], {"op": "add", "version": 1, "body": "x"}, "dono", True)
        out = preview.get({"url": f"/a/{a['id']}", "path": None})
        self.assertEqual((out["url"], out["comments"]), (f"/a/{a['id']}", 1))
        self.assertNotIn("comments", preview.get({"url": "https://claude.ai/artifact/x", "path": None}))

    def test_bridge_injected(self):
        a = artifacts.publish(self.html("um"))
        out = artifacts.served(a["id"], "1.html")
        self.assertIn(b"window.__jarbas", out)
        f = self.src / "b.html"
        f.write_text("<html><body><p>oi</p></body></html>")
        b = artifacts.publish(str(f))
        out = artifacts.served(b["id"], "1.html")
        self.assertTrue(out.endswith(b"</script></body></html>"))

    def test_guest_and_comment_routes(self):
        from http.server import ThreadingHTTPServer
        from unittest import mock
        from jarbasd import server
        a = artifacts.publish(self.html("um"), cwd="/x/projeto", session="s1")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"

        def req(path, body=None, headers=None):
            r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers or {})
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, json.loads(resp.read() or b"{}")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        guest = {"Host": "mac.tail.ts.net", "Tailscale-User-Login": "joao@x.com"}
        app = {"Origin": "https://mac.tail.ts.net", "X-Jarbas": "1", "Content-Type": "application/json"}
        try:
            with mock.patch.object(server, "owner_login", return_value="dono@x.com"):
                self.assertEqual(req("/api/state", headers=guest)[0], 403)
                self.assertEqual(req("/api/events", headers=guest)[0], 403)
                self.assertEqual(req("/api/artifacts", headers=guest)[0], 403)  # a lista não: o link é o segredo
                code, meta = req(f"/api/artifacts/{a['id']}", headers=guest)
                self.assertEqual(code, 200)
                self.assertNotIn("cwd", meta)
                self.assertNotIn("session", meta)
                code, out = req("/api/artifacts/comment", {"id": a["id"], "op": "add", "version": 1, "body": "oi", "author": "dono@x.com"}, {**guest, **app})
                self.assertEqual((code, out["items"][0]["author"], out["items"][0]["owner"]), (200, "joao@x.com", False))
                cid = out["items"][0]["cid"]
                self.assertEqual(req("/api/artifacts/comment", {"id": a["id"], "op": "resolve", "cid": cid}, {**guest, **app})[0], 403)
                self.assertEqual(req("/api/artifacts/comment", {"id": a["id"], "op": "add", "version": 1, "body": "x"}, {**guest, "Content-Type": "application/json"})[0], 403)
                self.assertEqual(req("/api/nudge", {"sessionId": "s1", "text": "x"}, {**guest, **app})[0], 403)
                owner = {"Host": "mac.tail.ts.net", "Tailscale-User-Login": "dono@x.com"}
                self.assertEqual(req("/api/state", headers=owner)[0], 200)
                self.assertEqual(req("/api/artifacts/comment", {"id": a["id"], "op": "resolve", "cid": cid}, {**owner, **app})[0], 200)
                local = {"Host": "jarbas.localhost"}
                self.assertEqual(req(f"/api/artifacts/{a['id']}", headers=local)[1]["cwd"], "/x/projeto")
        finally:
            httpd.shutdown()

    def test_public_link(self):
        from http.server import ThreadingHTTPServer
        from jarbasd import public
        a = artifacts.publish(self.html("um"), cwd="/x/projeto", session="s1")
        artifacts.comment(a["id"], {"op": "add", "version": 1, "body": "do dono"}, "dono@x.com", True)
        artifacts.comment(a["id"], {"op": "add", "version": 1, "body": "do tailnet"}, "joao@x.com", False)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), public.PublicHandler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        host = f"127.0.0.1:{httpd.server_address[1]}"
        app = {"Origin": f"http://{host}", "X-Jarbas": "1", "Content-Type": "application/json"}

        def req(path, body=None, headers=None):
            r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers or {})
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, resp.read(), resp.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers

        try:
            for path in (f"/a/{a['id']}", f"/api/artifacts/{a['id']}", f"/api/artifacts/{a['id']}/1.html"):
                self.assertEqual(req(path)[0], 404, path)  # privado: o link não existe
            artifacts.set_shared(a["id"], True)
            self.assertEqual(req(f"/a/{a['id']}")[0], 200)
            code, raw, hdr = req(f"/api/artifacts/{a['id']}/1.html")
            self.assertEqual(code, 200)
            self.assertIn("sandbox", hdr["Content-Security-Policy"])
            code, raw, _ = req(f"/api/artifacts/{a['id']}")
            meta = json.loads(raw)
            self.assertNotIn("cwd", meta)
            self.assertNotIn("session", meta)
            self.assertNotIn("x.com", raw.decode())  # e-mail de ninguém vaza
            self.assertEqual([c["author"] for c in meta["comments"]], ["Dono", "joao"])
            for path in ("/api/state", "/api/events", "/api/artifacts", "/api/preview/x.png", "/sw.js", "/test/x", "/", "/a"):
                self.assertEqual(req(path)[0], 404, path)
            add = {"id": a["id"], "op": "add", "version": 1, "body": "do link", "claude": True, "name": "Maria"}
            self.assertEqual(req("/api/artifacts/comment", {**add, "name": ""}, app)[0], 400)  # sem nome
            self.assertEqual(req("/api/artifacts/comment", {**add, "name": "Dono"}, app)[0], 400)  # não se passa pelo dono
            self.assertEqual(req("/api/artifacts/comment", add, {**app, "Origin": "http://outro"})[0], 403)
            code, raw, _ = req("/api/artifacts/comment", add, app)
            self.assertEqual(code, 200)
            c = artifacts.comments(a["id"])[-1]
            self.assertEqual((c["author"], c["owner"], c["claude"]), ("link:Maria", False, False))  # nunca vai para a sessão
            dono = artifacts.comments(a["id"])[0]
            self.assertEqual(req("/api/artifacts/comment", {"id": a["id"], "op": "reply", "cid": dono["cid"], "body": "resp", "name": "Maria"}, app)[0], 200)
            r = artifacts.comments(a["id"])[0]["replies"][-1]
            self.assertEqual((r["author"], r["owner"]), ("link:Maria", False))  # a tela tira do texto da sessão pelo prefixo
            for op in ("resolve", "delete", "sent", "reopen"):
                self.assertEqual(req("/api/artifacts/comment", {"id": a["id"], "op": op, "cid": c["cid"], "cids": [c["cid"]], "name": "Maria"}, app)[0], 403)
            big = {**add, "body": "x" * 9000}
            self.assertEqual(req("/api/artifacts/comment", big, app)[0], 413)
            public._recent.clear()
            codes = [req("/api/artifacts/comment", add, app)[0] for _ in range(public.PER_WINDOW + 1)]
            self.assertEqual(codes[-1], 429)
            artifacts.set_shared(a["id"], False)
            self.assertEqual(req(f"/api/artifacts/{a['id']}")[0], 404)  # desligou: sai do ar na hora
            code, raw, _ = req(f"/a/{a['id']}")
            self.assertEqual(code, 404)
            self.assertIn(b'id="app"', raw)  # a página explica, mas o status continua 404
            with mock.patch.dict(os.environ, {"JARBAS_PUBLIC_URL": "https://mockups.exemplo.com/"}):
                self.assertEqual(artifacts.public_url(a["id"]), f"https://mockups.exemplo.com/a/{a['id']}")
        finally:
            httpd.shutdown()

    def test_funnel_never_reaches_main_server(self):
        from http.server import ThreadingHTTPServer
        from jarbasd import server
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            for headers in ({"Host": "mac.tail.ts.net"}, {"Host": "mac.tail.ts.net:8443", "Tailscale-Funnel-Request": "?1"},
                            {"Host": "jarbas.localhost", "Tailscale-Funnel-Request": "?1"}):
                for path in ("/api/state", "/api/artifacts/x1234567"):
                    r = urllib.request.Request(base + path, headers=headers)
                    with self.assertRaises(urllib.error.HTTPError, msg=(path, headers)) as e:
                        urllib.request.urlopen(r)
                    self.assertEqual(e.exception.code, 403)
                r = urllib.request.Request(base + "/api/nudge", data=b'{"sessionId":"s","text":"x"}', headers={
                    **headers, "Origin": "https://" + headers["Host"], "X-Jarbas": "1", "Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(r)
                self.assertEqual(e.exception.code, 403)
        finally:
            httpd.shutdown()

    def test_server_serves_with_sandbox_csp(self):
        from http.server import ThreadingHTTPServer
        from jarbasd import server
        a = artifacts.publish(self.html("um"))
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/api/artifacts"
        try:
            with urllib.request.urlopen(f"{base}/{a['id']}/1.html") as r:
                csp = r.headers["Content-Security-Policy"]
                self.assertTrue(csp.startswith("sandbox allow-scripts allow-forms;"))
                self.assertIn("connect-src 'none'", csp)
                self.assertNotIn("'self'", csp.replace("frame-ancestors 'self'", ""))
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
            with urllib.request.urlopen(base) as r:
                body = json.load(r)
                self.assertTrue(body["enabled"])
                self.assertEqual(body["items"][0]["id"], a["id"])
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(f"{base}/{a['id']}/7.html")
            self.assertEqual(e.exception.code, 404)
        finally:
            httpd.shutdown()


class ScratchRootTest(unittest.TestCase):
    def test_rascunho_que_nao_e_meu_ou_e_link_nao_vale(self):
        from jarbasd import preview
        home = os.path.realpath(os.path.expanduser("~"))
        real = os.lstat

        def fake(st):  # só o rascunho finge outro dono ou link; o resto (realpath) vê o disco de verdade
            return lambda path: st if str(path).endswith(f"claude-{os.getuid()}") else real(path)
        for mode, uid in ((0o120777, os.getuid()), (0o040700, os.getuid() + 1)):  # link; de outro usuário
            with mock.patch.object(preview.os, "lstat", side_effect=fake(os.stat_result((mode, 0, 0, 0, uid, 0, 0, 0, 0, 0)))):
                self.assertEqual(preview.roots(), (home,))
        with mock.patch.object(preview.os, "lstat", side_effect=fake(os.stat_result((0o040700, 0, 0, 0, os.getuid(), 0, 0, 0, 0, 0)))):
            self.assertEqual(len(preview.roots()), 2)

if __name__ == "__main__":
    unittest.main()
