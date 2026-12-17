import os
import unittest
from unittest import mock

import tests  # noqa: F401  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import ajustes, login, scope


class ApiEnglishTest(unittest.TestCase):
    def test_ajustes_errors(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            with self.assertRaises(ValueError) as c:
                ajustes.update({})
            self.assertEqual(str(c.exception), "No setting to change.")
            with self.assertRaises(ValueError) as c:
                ajustes.update({"cota": 5})
            self.assertEqual(str(c.exception), "Value out of range for cota (50 to 100).")

    def test_ajustes_errors_pt(self):
        with self.assertRaises(ValueError) as c:
            ajustes.update({"cota": 5})
        self.assertEqual(str(c.exception), "Valor fora da faixa em cota (50 a 100).")

    def test_login_and_scope(self):
        with mock.patch.dict(os.environ, {"JARBAS_LANG": "en"}):
            self.assertEqual(login.screen_said(), ". The screen says: ")
            self.assertTrue(login.said_in("x. The screen says: y"))
            with self.assertRaises(ValueError) as c:
                scope.ignore("relative/path", True)
            self.assertEqual(str(c.exception), "Use the full folder path, starting with / or ~.")
        self.assertTrue(login.said_in("x. A tela diz: y"))


if __name__ == "__main__":
    unittest.main()
