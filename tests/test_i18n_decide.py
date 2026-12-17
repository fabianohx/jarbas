import os
import unittest
from unittest import mock

import tests  # noqa: F401  (antes do jarbasd: pasta tmp, nunca o ~/.jarbas de verdade)
from jarbasd import answer, deperto, push, summary


class DecideEnglishTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"JARBAS_LANG": "en"})
        p.start()
        self.addCleanup(p.stop)

    def test_final_message_and_step_in_english(self):
        msg = deperto.final_message({"testes": True, "loop": {"limpos": 1, "max": 3}})
        self.assertTrue(msg.startswith("Goal reached. Before wrapping up, in order: 1) run the tests"))
        self.assertIn("until 1 clean cycle in a row, max 3", msg)
        self.assertIn(deperto.LOOP_LINHA, msg)
        self.assertEqual(deperto.step_text({"instrucao": ""}, "x"), deperto.SEGUIR + " Next step: x")

    def test_refusals_push_and_summary_in_english(self):
        with self.assertRaises(answer.Refused) as c:
            answer.clean("")
        self.assertEqual(str(c.exception), "Empty answer.")
        self.assertEqual(push.message_for({"sessionId": "s", "stuck": True})["body"], "Stuck: the goal is not moving. Needs you.")
        self.assertEqual(summary.text({}), "Jarbas acted on its own 0 times today. Nothing waiting for you.")


if __name__ == "__main__":
    unittest.main()
