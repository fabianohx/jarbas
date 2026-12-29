"""Cópia diária do que você escreveu: grava, poda em 30 dias e restaura o que um teste apagou."""
import json
import unittest
from datetime import datetime, timedelta

import tests  # noqa: F401  (antes do jarbasd: pasta tmp)
from jarbasd import copias  # noqa: E402

NOW = datetime(2026, 12, 17, 9, 0)


class CopiasTest(unittest.TestCase):
    def setUp(self):
        copias.HOME.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.rmtree(copias.DIR, ignore_errors=True)
        self.regras = copias.HOME / "regras.json"
        self.regras.write_text(json.dumps({"regras": [{"id": "r1", "quando": "q", "faca": "f"}]}))
        self.addCleanup(self.regras.unlink, missing_ok=True)
        # com regras.json apagado, ainda há o que guardar antes de restaurar
        ajustes = copias.HOME / "ajustes.json"
        ajustes.write_text("{}")
        self.addCleanup(ajustes.unlink, missing_ok=True)

    def test_apagou_e_volta(self):
        dest = copias.snapshot(now=NOW)
        self.assertEqual(dest.name, "2026-12-17")
        self.assertEqual((dest / "regras.json").stat().st_mode & 0o777, 0o600)
        self.regras.unlink()
        self.assertIn("regras.json", copias.restore("2026-12-17", now=NOW))
        self.assertEqual(json.loads(self.regras.read_text())["regras"][0]["id"], "r1")
        self.assertTrue((copias.DIR / "2026-12-17-antes-restaurar").is_dir())

    def test_poda_so_o_que_passou_de_30_dias(self):
        copias.snapshot(now=NOW - timedelta(days=31))
        copias.snapshot(now=NOW - timedelta(days=29))
        (copias.DIR / "outra-coisa").mkdir()
        copias.snapshot(now=NOW)
        names = sorted(p.name for p in copias.DIR.iterdir())
        self.assertEqual(names, ["2026-11-18", "2026-12-17", "outra-coisa"])

    def test_nome_invalido_nao_restaura(self):
        for name in ("", "../x", "2026-12-40/../.."):
            with self.assertRaises(ValueError):
                copias.restore(name, now=NOW)


if __name__ == "__main__":
    unittest.main()
