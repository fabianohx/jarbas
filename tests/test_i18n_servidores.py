import os
import unittest
from unittest import mock

import tests  # noqa: F401  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import pedidos, validate


class ServidoresEnTest(unittest.TestCase):
    def test_pedido_em_ingles(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            msg = pedidos.compose("make it blue", "http://x.localhost", {"selector": "button"}, {})
        self.assertIn("Fix request on screen, via Jarbas: make it blue", msg)
        self.assertIn("Screen: http://x.localhost", msg)
        self.assertIn("Element: button", msg)
        with self.assertRaises(ValueError) as cm, mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            pedidos.compose("", "u", {}, {})
        self.assertEqual(str(cm.exception), "Write what to fix.")

    def test_pedido_em_portugues(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "pt-BR"}):
            msg = pedidos.compose("deixa azul", "http://x.localhost", {}, {})
        self.assertIn("Pedido de correção na tela, pelo Jarbas: deixa azul", msg)

    def test_texto_para_a_sessao_da_validacao(self):
        v = {"url": "http://x", "resumo": "Broke.", "problemas": [{"o_que": "a", "onde": "b"}]}
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            self.assertTrue(validate.problems_text(v).startswith("I validated in the browser (http://x): Broke. Problems: a (b)."))


if __name__ == "__main__":
    unittest.main()
