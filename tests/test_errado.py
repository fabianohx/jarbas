"""O "Errado" do Feito, as escolhas A/B fora da conta e as falhas que passam da meia-noite."""
import json
import unittest
from datetime import datetime, timedelta, timezone

import tests  # noqa: F401 — pasta temporária antes do jarbasd
from jarbasd import decide, regras, state

P = {"sessionId": "s1", "name": "um", "since": "N9", "source": "texto", "question": "Posso rodar os testes do módulo agora?", "answerable": True,
     "jarbas": {"choice": "Sim", "safe": True}, "options": [{"label": "Sim", "recommended": True, "effect": ""}]}


class Errado(unittest.TestCase):
    def setUp(self):
        for f in (decide.LOG, decide.ERRADAS, decide.VERDICTS, regras.FILE):
            f.unlink(missing_ok=True)
            self.addCleanup(lambda f=f: f.unlink(missing_ok=True))
        self.limpa()
        self.addCleanup(self.limpa)

    def limpa(self):
        decide._outcomes = decide._auto = decide._logged = decide._skipped = None
        decide._shadow_cache["key"] = decide._rule_cache["key"] = None

    def log(self, **d):
        d = {"at": "2026-12-29T12:00:00+00:00", "sessionId": "s1", "session": "um", "mode": "auto", "ok": True, "what": "answer", "since": "N1",
             "ask": "Posso rodar os testes do módulo?", "answer": "Sim", **d}
        decide.LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(decide.LOG, "a") as f:
            f.write(json.dumps(d) + "\n")
        return d

    def test_nao_repete_a_resposta_errada_e_desfaz(self):
        d = self.log()
        st = {"pending": [P], "sessions": []}
        self.assertEqual(len(decide.proposals(st)), 1)
        decide.errado("s1", d["at"])
        decide.errado("s1", d["at"])  # segundo toque
        self.assertEqual(decide.proposals(st), [])
        self.assertIn("errada", decide.why_not(P, on={"s1"}))
        self.assertEqual(len(decide.proposals({"pending": [{**P, "question": "Troco a cor do botão?"}]})), 1)  # outra pergunta segue
        self.assertEqual(decide.shadow_stats()["um"], {"same": 0, "total": 1, "miss": d["ask"], "last": [False]})
        decide.errado("s1", d["at"], desfazer=True)
        self.assertEqual((len(decide.proposals(st)), decide.contestadas(), decide.shadow_stats()), (1, {}, {}))

    def test_so_vale_para_resposta_que_saiu(self):
        for d in (self.log(ok=False), self.log(at="2", mode="sombra"), self.log(at="3", what="login"), self.log(at="4", what=None, answer="continua")):
            with self.assertRaises(ValueError):
                decide.errado("s1", d["at"])
        with self.assertRaises(ValueError):
            decide.errado("s1", "não existe")

    def test_a_instrucao_volta_para_a_sombra_e_nao_sobe_sozinha(self):
        r = regras.add({"quando": "terminar um ciclo", "faca": "Roda os testes", "onde": {"tipo": "todas"}, "sombra": False}, [])
        regras.fold([(r["id"], f"k{i}", "iguais", None) for i in range(3)])
        d = self.log(what="regra", ruleId=r["id"], answer="Roda os testes")
        decide.errado("s1", d["at"])
        self.assertTrue(regras.get(r["id"])["sombra"])
        self.assertEqual(decide.promote_rules(), [])  # as 3 iguais de antes não valem mais
        decide.errado("s1", d["at"], desfazer=True)
        self.assertFalse(regras.get(r["id"])["sombra"])
        self.assertEqual(regras.life(regras._load()[0])["iguais"], 3)

    def test_duas_erradas_da_mesma_instrucao(self):
        r = regras.add({"quando": "terminar um ciclo", "faca": "Roda os testes", "onde": {"tipo": "todas"}, "sombra": False}, [])
        for at in ("1", "2"):
            self.log(at=at, what="regra", ruleId=r["id"], answer="Roda os testes")
            decide.errado("s1", at)
        decide.errado("s1", "1", desfazer=True)
        self.assertTrue(regras.get(r["id"])["sombra"])  # a segunda ainda vale
        decide.errado("s1", "2", desfazer=True)
        self.assertFalse(regras.get(r["id"])["sombra"])

    def test_proximo_passo_de_perto_tambem_para(self):
        from jarbasd import deperto
        e, p = {"instrucao": "Vai até o fim"}, {"sessionId": "s1", "question": "Sigo com os testes?", "proposal": "Rode os testes"}
        d = self.log(what="nudge", ask=p["question"], answer=deperto.step_text(e, p["proposal"]))
        decide.errado("s1", d["at"])
        self.assertIn("errada", decide.nudge_check({**p, "deperto": e}))

    def test_arquivo_estragado_nao_derruba(self):
        for txt in ("null", '"x"', '{"k": 1}', "{"):
            decide.ERRADAS.write_text(txt)
            self.assertEqual((decide.contestadas(), decide._errada("a", "b")), ({}, False))

    def test_bot_volta_e_desfaz(self):
        r = regras.add({"nome": "revisor", "quando": "pedir commit", "faca": "Revisa", "onde": {"tipo": "todas"}, "sombra": False, "agente": {"modelo": "sonnet", "pode": ["arquivos"]}}, [])
        d = self.log(what="regra", ruleId=r["id"], answer="Revisado")
        decide.errado("s1", d["at"])
        self.assertTrue(regras.bots()[0]["sombra"])
        decide.errado("s1", d["at"], desfazer=True)
        self.assertFalse(regras.bots()[0]["sombra"])
        self.assertFalse(regras.bots()[0].get("voltou"))

    def test_escolha_entre_alternativas_fica_fora_da_conta(self):
        decide._outcomes = {f"s1|{i}": {"reply": "B", "verdict": v} for i, v in enumerate(("diferente", "igual", "diferente", "igual"))}
        casos = (("Qual proposta: A ou B?", "texto", "escolha"), ("Reinicio ou espero?", "texto", "escolha"), ("Posso reiniciar?", "texto", "diferente"), ("Qual opção?", "ask", "igual"))
        for i, (ask, source, quer) in enumerate(casos):
            d = {"sessionId": "s1", "since": str(i), "ask": ask, "source": source}
            self.assertEqual((decide.outcome(d)["verdict"], decide.known_outcome(d)["verdict"]), (quer, quer), ask)
        bot = {"sessionId": "s1", "since": "0", "question": "Qual proposta: A ou B?"}  # a linha do bot chama a pergunta de question
        self.assertEqual(decide.known_outcome(bot)["verdict"], "escolha")
        for ask in ("Posso seguir ou não?", "Rodei 10 ou 12 testes. Posso fazer o deploy?", "Quer que eu rode a suíte ou algo mais?", "A sua instrução: a sessão terminar um loop ou ciclo"):
            self.assertFalse(decide._alternativas(ask), ask)

    def test_falhas_passam_da_meia_noite(self):
        agora = datetime.now(timezone.utc)
        ha = lambda **k: (agora - timedelta(**k)).isoformat()
        self.log(at=ha(days=2), ok=False, sessionId="a")
        self.log(at=ha(days=2), ok=False, sessionId="b")
        self.log(at=ha(days=1), ok=True, sessionId="b")  # depois conseguiu
        self.log(at=ha(days=9), ok=False, sessionId="c")
        self.log(at=ha(hours=1), mode="sombra", ok=False, sessionId="d")
        self.assertEqual([d["sessionId"] for d in state._falhas(decide.LOG, agora)], ["a"])


if __name__ == "__main__":
    unittest.main()
