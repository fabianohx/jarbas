"""Revisão diária (caminho B): cria em sombra, arquiva e junta só as do Jarbas, diário com Desfazer, push só se espera você."""
import json
import shutil
import unittest
from datetime import datetime, timedelta, timezone

import tests  # noqa: F401  (antes do jarbasd: pasta tmp)
from jarbasd import aprender, regras, revisao  # noqa: E402

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
TODAS = {"tipo": "todas"}


def sug(faca, vezes=3, sessoes=2, sid=None):
    return {"id": sid or "s" + str(abs(hash(faca)))[:8], "quando": "a sessão " + faca.lower(), "faca": faca, "onde": TODAS,
            "vezes": vezes, "sessoes": sessoes}


class RevisaoTest(unittest.TestCase):
    def setUp(self):
        regras.HOME.mkdir(parents=True, exist_ok=True)
        for f in (regras.FILE, aprender.FILE, revisao.DIARY, revisao.FILE):
            f.unlink(missing_ok=True)
        shutil.rmtree(regras.HOME / "copias", ignore_errors=True)
        self.pushed = []

    def run_(self, sugs=(), stats=None, now=NOW):
        return revisao.run(now=now, learn_fn=lambda d: {"sugestoes": list(sugs)}, stats_fn=lambda: stats or {},
                           push_fn=self.pushed.append)

    def test_cria_em_sombra_o_que_voce_repetiu_em_2_sessoes(self):
        regras.add({"quando": "q", "faca": "f", "onde": TODAS}, [])  # sem arquivo seu, não há o que copiar
        rows = self.run_([sug("Volta a falar português."), sug("Só numa sessão.", sessoes=1)])
        self.assertEqual([r["acao"] for r in rows], ["criou"])
        r = regras.get(rows[0]["ruleId"])
        self.assertEqual((r["origem"], r["sombra"], r["ligada"]), ("jarbas", True, True))
        self.assertTrue((regras.HOME / "copias").is_dir())  # cópia antes de mexer
        self.assertEqual(self.run_([sug("Volta a falar português.")]), [])  # não cria duas vezes
        self.assertEqual(self.pushed, [])

    def test_arquiva_so_as_do_jarbas_que_morreram(self):
        dead = regras.add({"quando": "q1", "faca": "f1", "onde": TODAS}, [], now=NOW - timedelta(days=40), origem="jarbas")
        wrong = regras.add({"quando": "q2", "faca": "f2", "onde": TODAS}, [], now=NOW, origem="jarbas")
        alive = regras.add({"quando": "q3", "faca": "f3", "onde": TODAS}, [], now=NOW - timedelta(days=40), origem="jarbas")
        yours = regras.add({"quando": "q4", "faca": "f4", "onde": TODAS}, [], now=NOW - timedelta(days=90))
        lie = regras.add({"quando": "q5", "faca": "Já reconectei. Pode continuar.", "onde": TODAS}, [], now=NOW, origem="jarbas")
        stats = {wrong["id"]: {"diferentes": 2, "iguais": 0}, alive["id"]: {"casou": (NOW - timedelta(days=3)).isoformat()}}
        rows = self.run_(stats=stats)
        self.assertEqual({(r["ruleId"], r["motivo"]) for r in rows}, {(dead["id"], "parada"), (wrong["id"], "diferente"), (lie["id"], "trava")})
        self.assertFalse(regras.get(yours["id"]).get("arquivada"))
        self.assertFalse(regras.get(alive["id"]).get("arquivada"))
        self.assertEqual({r["id"] for r in regras.for_agent({"sessionId": "s"})}, {alive["id"], yours["id"]})

    def test_junta_as_do_jarbas_repetidas_e_desfaz(self):
        a = regras.add({"quando": "q", "faca": "Resolve os achados.", "onde": TODAS}, [], now=NOW - timedelta(days=2), origem="jarbas")
        b = regras.add({"quando": "outra forma", "faca": "resolve os achados", "onde": TODAS}, [], now=NOW, origem="jarbas")
        rows = self.run_()
        self.assertEqual([(r["acao"], r["ruleId"], r["com"]) for r in rows], [("juntou", b["id"], a["id"])])
        revisao.undo(rows[0]["id"])
        self.assertFalse(regras.get(b["id"]).get("arquivada"))
        self.assertTrue(regras.get(b["id"])["ligada"])
        self.assertTrue(revisao.diary()[0]["desfeita"])
        with self.assertRaises(ValueError):
            revisao.undo(rows[0]["id"])

    def test_desfazer_criou_arquiva_e_o_texto_nao_volta(self):
        rows = self.run_([sug("Volta a falar português.")])
        revisao.undo(rows[0]["id"])
        self.assertEqual(regras.get(rows[0]["ruleId"])["arquivada"]["motivo"], "desfeita")
        self.assertIn(aprender._key("Volta a falar português."), json.loads(aprender.FILE.read_text())["descartadas"])

    def test_push_so_quando_alguma_espera_voce(self):
        r = regras.add({"quando": "q", "faca": "f", "onde": TODAS}, [], now=NOW, origem="jarbas")
        self.run_(stats={r["id"]: {"iguais": 2, "casou": NOW.isoformat()}})
        self.assertEqual(self.pushed, [])
        self.run_(stats={r["id"]: {"iguais": 3, "casou": NOW.isoformat()}})
        self.assertEqual(len(self.pushed), 1)
        self.assertEqual(self.pushed[0]["url"], "/#/memoria")

    def test_teto_de_8_por_sessao_suas_primeiro(self):
        mine = [regras.add({"quando": f"m{i}", "faca": f"m{i}", "onde": TODAS}, []) for i in range(3)]
        for i in range(regras.MAX_PER_SESSION):
            regras.add({"quando": f"j{i}", "faca": f"j{i}", "onde": TODAS}, [], origem="jarbas")
        hits = regras.for_agent({"sessionId": "s"})
        self.assertEqual(len(hits), regras.MAX_PER_SESSION)
        self.assertEqual([h["id"] for h in hits[:3]], [m["id"] for m in mine])

    def test_uma_vez_por_dia_depois_das_9(self):
        local = datetime(2026, 12, 17, 8, 59).astimezone()
        self.assertFalse(revisao.due(local))
        self.assertTrue(revisao.due(local + timedelta(minutes=1)))
        revisao.mark(local + timedelta(minutes=1))
        self.assertFalse(revisao.due(local + timedelta(hours=5)))
        self.assertTrue(revisao.due(local + timedelta(days=1, minutes=1)))


if __name__ == "__main__":
    unittest.main()
