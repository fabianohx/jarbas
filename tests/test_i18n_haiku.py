import os
import unittest
from unittest import mock

import tests  # noqa: F401  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import aprender, classify, regras


class HaikuI18nTest(unittest.TestCase):
    def test_idioma_no_prompt_e_erros(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            self.assertIn("English", classify.compose("s", {"text": "ok"}))
            with self.assertRaises(ValueError) as e:
                regras.draft("")
            self.assertEqual(str(e.exception), "Write the instruction.")
            with self.assertRaises(ValueError) as e:
                aprender.start(5)
            self.assertEqual(str(e.exception), "Choose 7, 14 or 30 days.")

    def test_portugues_mantem_texto_original(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "pt-BR"}):
            self.assertIn("Brazilian Portuguese", classify.compose("s", {"text": "ok"}))
            with self.assertRaises(ValueError) as e:
                regras.draft("")
            self.assertEqual(str(e.exception), "Escreva a instrução.")
