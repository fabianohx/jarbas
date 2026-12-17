"""Os testes nunca tocam o ~/.jarbas de verdade, nem quando o jarbasd é importado antes do pacote tests."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(code):
    env = {k: v for k, v in os.environ.items() if k not in ("JARBAS_HOME", "JARBAS_PROJECTS")}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


class IsolamentoTest(unittest.TestCase):
    def test_pacote_tests_poe_a_pasta_num_tmp(self):
        out = run("import tests; from jarbasd import classify, sessions, login; "
                  "print(classify.HOME); print(sessions.PROJECTS_DIR); print(login.ENV)")
        self.assertEqual(out.returncode, 0, out.stderr)
        real = str(Path.home() / ".jarbas")
        for line in out.stdout.split():
            self.assertIn("jarbas-tests-", line)
            self.assertFalse(line.startswith(real))

    def test_cada_modulo_carregado_fora_do_pacote_usa_tmp(self):
        # discover sem -t (ex.: -s tests -p 'test_i18n*') carrega o módulo fora do pacote tests
        real = os.path.realpath(Path.home() / ".jarbas")
        for f in sorted((ROOT / "tests").glob("test_*.py")):
            if f.stem == "test_isolamento":  # este não importa o jarbasd
                continue
            out = run(f"import sys; sys.path.insert(0, 'tests'); import {f.stem}; from jarbasd import classify, sessions, login; "
                      "print(classify.HOME); print(sessions.PROJECTS_DIR); print(login.ENV)")
            self.assertEqual(out.returncode, 0, f"{f.stem}: {out.stderr[-300:]}")
            home, projects, env = out.stdout.split()
            self.assertNotEqual(os.path.realpath(home), real, f.stem)
            self.assertNotEqual(os.path.realpath(projects), os.path.realpath(Path.home() / ".claude" / "projects"), f.stem)
            self.assertFalse(os.path.realpath(env).startswith(real), f.stem)

    def test_jarbasd_importado_antes_trava_tudo(self):
        out = run("import jarbasd.classify; import tests.test_jarbasd")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("pasta real", out.stderr)


if __name__ == "__main__":
    unittest.main()
