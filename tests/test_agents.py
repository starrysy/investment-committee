import unittest

import config as config_module
from committee.agents import COT_FRAMEWORK, AnalystAgent, RiskAnalyst
from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item


class FakeResult:
    def __init__(self, content: str):
        self.final_output = content


class FakeRunner:
    def __init__(self):
        self.calls = []

    def run_sync(self, agent, input, **kwargs):
        self.calls.append({"agent": agent, "input": input, **kwargs})
        return FakeResult(f"reply {len(self.calls)}")


class AnalystAgentTests(unittest.TestCase):
    def test_all_system_prompts_include_private_analysis_framework(self):
        runner = FakeRunner()
        agent = AnalystAgent("Bull Analyst", config_module.get_settings().bull_model, "BULL", "TSM", runner=runner)
        invalid_metric_rule = "如果材料中的某个基础财务指标被标记为 invalid / Invalid"
        yfinance_decisive_rule = "如果基础财务指标只来自 yfinance snapshot"
        forward_eps_rule = "forward EPS 只有单一来源"
        missing_field_rule = "如果证据包或 missing_fundamental_drivers 列表里没有某个字段"
        unsourced_claim_rule = (
            "You must NOT invent claims or sourcing not present in the provided evidence. "
            "If a number is not in the evidence bundle, do not cite it."
        )

        for system_prompt in [
            agent.opening_system,
            agent.debate_system,
            agent.closing_system,
        ]:
            self.assertIn(COT_FRAMEWORK, system_prompt)
            self.assertIn(invalid_metric_rule, system_prompt)
            self.assertIn(yfinance_decisive_rule, system_prompt)
            self.assertIn(forward_eps_rule, system_prompt)
            self.assertIn(missing_field_rule, system_prompt)
            self.assertIn("不要输出分析过程", system_prompt)
            self.assertIn("只输出最终投资委员会发言", system_prompt)

        self.assertIn(unsourced_claim_rule, agent.opening_system)
        self.assertNotIn(unsourced_claim_rule, agent.debate_system)
        self.assertNotIn(unsourced_claim_rule, agent.closing_system)

        self.assertIn("Opponent exact claim", agent.debate_system)
        self.assertIn("My rebuttal", agent.debate_system)
        self.assertIn("What I concede", agent.debate_system)
        self.assertIn("Why my stance still holds", agent.debate_system)
        self.assertIn("原句 / exact claim", agent.debate_system)

    def test_rejects_invalid_stance(self):
        with self.assertRaisesRegex(ValueError, "stance must be"):
            AnalystAgent("Bull Analyst", config_module.get_settings().bull_model, "MAYBE", "TSM")

    def test_open_uses_configured_model_and_records_reply(self):
        runner = FakeRunner()
        agent = AnalystAgent("Bull Analyst", config_module.get_settings().bull_model, "BULL", "TSM", runner=runner)

        reply = agent.open()

        self.assertEqual(reply, "reply 1")
        self.assertEqual(runner.calls[0]["agent"].model, config_module.get_settings().bull_model)
        self.assertIn("Bull Analyst", runner.calls[0]["agent"].name)
        self.assertEqual(runner.calls[0]["max_turns"], 1)
        self.assertEqual(agent.history, [{"role": "assistant", "content": "reply 1"}])

    def test_respond_includes_opponent_message_and_updates_history(self):
        runner = FakeRunner()
        agent = AnalystAgent("Bear Analyst", config_module.get_settings().bear_model, "BEAR", "TSM", runner=runner)

        reply = agent.respond("Bull valuation claim")

        self.assertEqual(reply, "reply 1")
        call = runner.calls[0]
        self.assertEqual(call["agent"].model, config_module.get_settings().bear_model)
        self.assertIn("Bull valuation claim", call["input"][-1]["content"])
        self.assertEqual(agent.history[-2]["role"], "user")
        self.assertEqual(agent.history[-1], {"role": "assistant", "content": "reply 1"})

    def test_close_uses_transcript_prompt_and_updates_history(self):
        runner = FakeRunner()
        agent = AnalystAgent("Bull Analyst", config_module.get_settings().bull_model, "BULL", "TSM", runner=runner)

        reply = agent.close("[Bull Analyst]: opening")

        self.assertEqual(reply, "reply 1")
        call = runner.calls[0]
        self.assertIn("[Bull Analyst]: opening", call["input"][-1]["content"])
        self.assertEqual(agent.history[-1], {"role": "assistant", "content": "reply 1"})

    def test_opening_prompt_bans_unsourced_claims_when_evidence_is_incomplete(self):
        runner = FakeRunner()
        agent = AnalystAgent(
            "Bull Analyst",
            config_module.get_settings().bull_model,
            "BULL",
            "NVDA",
            background="",
            common_background="Incomplete evidence bundle: revenue only, no forward EPS.",
            runner=runner,
        )

        reply = agent.open()

        self.assertEqual(reply, "reply 1")
        call = runner.calls[0]
        self.assertIn("You must NOT invent claims or sourcing not present in the provided evidence.", call["agent"].instructions)
        self.assertIn("If a number is not in the evidence bundle, do not cite it.", call["agent"].instructions)
        self.assertIn("Incomplete evidence bundle: revenue only, no forward EPS.", call["agent"].instructions)
        self.assertNotIn("forward EPS", reply)


class RiskAnalystTests(unittest.TestCase):
    def test_risk_prompt_frames_role_as_cro_not_bear(self):
        runner = FakeRunner()
        analyst = RiskAnalyst(model=config_module.get_settings().risk_model, runner=runner)
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="MU", display_name="Micron"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    180.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                )
            },
        )

        reply = analyst.review(
            topic="MU",
            transcript=[{"speaker": "Bull Analyst", "message": "Opening"}],
            quant_report="quant",
            qual_report="qual",
            common_background="background",
            position_context="Existing long position in MU",
            evidence_bundle=bundle,
        )

        self.assertEqual(reply, "reply 1")
        call = runner.calls[0]
        self.assertEqual(call["agent"].model, config_module.get_settings().risk_model)
        self.assertIn("Risk Analyst", call["agent"].name)
        self.assertIn("你的职责不是站在空头一边", call["agent"].instructions)
        self.assertIn("Missing evidence should reduce confidence", call["agent"].instructions)
        self.assertIn("If the evidence bundle or missing driver list does not contain a field", call["agent"].instructions)
        self.assertIn("Existing long position in MU", call["input"])
        self.assertIn("quant", call["input"])
        self.assertIn("qual", call["input"])
        self.assertNotIn('"gross_margin"', call["input"])
        self.assertNotIn('"validation_status": "invalid"', call["input"])
        self.assertEqual(call["max_turns"], 1)


if __name__ == "__main__":
    unittest.main()
