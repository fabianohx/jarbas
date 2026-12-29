"""Fechar aba: sai em segundos, ou diz em segundos por que não saiu. A extensão roda no node com um Chrome de mentira."""
import json
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (antes do jarbasd: põe a pasta dele num tmp)
from jarbasd import browser

EXT = Path(__file__).resolve().parent.parent / "extension"
# Chrome de mentira: aba 7 no grupo Jarbas; o que cada caso muda vem em CASO
NODE = r"""
const fs = require('fs'), vm = require('vm'), [, , pasta, caso] = process.argv
const C = JSON.parse(caso), eventos = [], pedidos = []
let travou = false, ligado = false, fechar = null, removes = 0
const nunca = () => new Promise(() => {})
const debug = {
  attach: async () => { ligado = true }, detach: async () => { ligado = false },
  onDetach: { addListener() {} }, onEvent: { addListener: (f) => eventos.push(f) },
  sendCommand: async (alvo, m, p) => {
    pedidos.push(m)
    if (m === 'Page.handleJavaScriptDialog' && p.accept) fechar()
    if (travou && /^(Runtime|Page\.(add|remove)Script)/.test(m)) return nunca()
    return { identifier: '1', executionContextId: 1, frameTree: { frame: { id: 'f' } }, result: { value: null } }
  },
}
const tabs = {
  query: async () => [{ id: 7, url: 'http://localhost/' }], get: async () => ({ id: 7, url: 'http://localhost/' }),
  remove: () => new Promise((ok) => {
    if (++removes > 1 && !C.nuncaFecha) return ok()
    if (C.nuncaFecha) return
    if (!C.beforeunload) return ok()
    fechar = ok
    if (ligado) for (const f of eventos) f({ tabId: 7 }, 'Page.javascriptDialogOpening', { type: 'beforeunload', message: '' })
  }),
}
const solto = () => new Proxy(function () {}, { get: (_, k) => (k === 'then' ? undefined : solto()), apply: () => Promise.resolve({}) })
const com = (o) => new Proxy(o, { get: (a, k) => (k in a ? a[k] : solto()) })
const chrome = com({ debugger: com(debug), tabs: com(tabs), tabGroups: com({ query: async () => [{ id: 1 }] }), i18n: com({ getMessage: () => '', getUILanguage: () => 'pt-BR' }) })
const trava = () => { travou = true }
const ctx = vm.createContext({ chrome, trava, setTimeout, clearTimeout, console, URL, crypto, AbortSignal, navigator: { language: 'pt-BR' }, fetch: async () => { throw new Error('sem rede') } })
ctx.self = ctx
ctx.importScripts = (...fs_) => fs_.forEach((f) => vm.runInContext(fs.readFileSync(pasta + '/' + f, 'utf8'), ctx))
vm.runInContext(fs.readFileSync(pasta + '/background.js', 'utf8'), ctx)
const t0 = Date.now()
vm.runInContext("(async (c) => { if (c.travada) { await attach(7); trava() } return runOp('close', { op: 'close', args: { tab: 7 } }, {}) })", ctx)(C)
  .then((r) => { console.log(JSON.stringify({ ...r, ms: Date.now() - t0, removes })); process.exit(0) })
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class FecharNaExtensao(unittest.TestCase):
    def fecha(self, **caso):
        out = subprocess.run(["node", "-", str(EXT), json.dumps(caso)], input=NODE, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        self.assertTrue(out.stdout.strip(), out.stderr[-500:])
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_sem_depurador_o_sair_da_pagina_e_aceito(self):
        r = self.fecha(beforeunload=True)
        self.assertEqual((r.get("result"), r["removes"]), ("ok", 1), r)  # aceito na 1ª, não vencido pela 2ª

    def test_pagina_travada_fecha(self):
        r = self.fecha(travada=True)
        self.assertEqual(r.get("result"), "ok", r)
        self.assertLess(r["ms"], 5000)

    def test_que_nao_fecha_diz_a_etapa_em_5_s(self):
        r = self.fecha(nuncaFecha=True)
        self.assertEqual(r.get("error"), "falha", r)
        self.assertIn("o Chrome fechar a aba", r["detail"])
        self.assertLess(r["ms"], 6000)


class FecharNaFila(unittest.TestCase):
    def setUp(self):
        self.antes = {k: browser._ext[k] for k in browser._ext}
        browser._ext.update(seen=0.0, jobs=[], done={}, browsers={}, taken={}, owner={})
        self.prazo, browser.FECHA_S = browser.FECHA_S, 0.3
        browser.next_job(timeout=0, bid="aa")

    def tearDown(self):
        browser._ext.update(self.antes)
        browser.FECHA_S = self.prazo

    def pede(self, op, tab, out):
        def f():
            try:
                out.append(browser.call(op, {"tab": tab}, timeout=3))
            except browser.Failed as e:
                out.append(str(e))
        t = threading.Thread(target=f)
        t.start()
        return t

    def test_aba_ocupada_avisa_logo_e_sai_da_fila(self):
        a, b = [], []
        t1 = self.pede("eval", 7, a)
        job = browser.next_job(timeout=2, bid="aa")
        t0 = time.monotonic()
        t2 = self.pede("close", 7, b)
        t2.join(2)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertIn("ocupada com outro pedido (eval)", b[0])
        self.assertEqual(browser._ext["jobs"], [])  # não fecha sozinha depois de ter dito que não fechou
        browser.result({"id": job["id"], "result": "ok", "data": 1}, bid="aa")
        t1.join(2)
        self.assertEqual(a, [1])

    def test_pedido_curto_na_frente_nao_impede(self):
        a, b = [], []
        t1 = self.pede("eval", 7, a)
        job = browser.next_job(timeout=2, bid="aa")
        t2 = self.pede("close", 7, b)
        browser.result({"id": job["id"], "result": "ok", "data": 1}, bid="aa")
        job = browser.next_job(timeout=2, bid="aa")
        self.assertEqual(job["op"], "close")
        time.sleep(0.5)  # já com a extensão: o prazo da fila não vale mais
        browser.result({"id": job["id"], "result": "ok", "data": {"closed": 7}}, bid="aa")
        t1.join(2)
        t2.join(2)
        self.assertEqual(b, [{"closed": 7}])


if __name__ == "__main__":
    unittest.main()
