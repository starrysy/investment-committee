import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import committee.agents.fact_checker as fc_module
import config as config_module
import workflow
from committee.agents import judge_debate
from committee.agents.fact_checker import FACT_CHECKER_MODEL


class FakeResult:
    def __init__(self, content: str):
        self.final_output = content


class FakeRunner:
    def __init__(self, content: str | list[str]):
        self.contents = content if isinstance(content, list) else [content]
        self.calls = []

    def run_sync(self, agent, input, **kwargs):
        self.calls.append({"agent": agent, "input": input, **kwargs})
        index = min(len(self.calls) - 1, len(self.contents) - 1)
        return FakeResult(self.contents[index])


class DebateTests(unittest.TestCase):
    def test_ensure_openai_api_key_requires_openai_key(self):
        with patch.dict("os.environ", {config_module.ACTIVE_API_KEY_ENV: "provider-key"}, clear=True):
            workflow.ensure_openai_api_key()

        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, config_module.ACTIVE_API_KEY_ENV):
                workflow.ensure_openai_api_key()

    def test_bull_and_bear_models_are_openai_agent_models(self):
        self.assertEqual(workflow.BULL_MODEL_NAME, config_module.BULL_MODEL)
        self.assertEqual(workflow.BEAR_MODEL_NAME, config_module.BEAR_MODEL)

    def test_should_continue_parses_moderator_json(self):
        runner = FakeRunner('{"continue": false, "reason": "repetitive"}')
        last_two = [
            {"speaker": "Bull Analyst", "message": "First claim"},
            {"speaker": "Bear Analyst", "message": "Second claim"},
        ]

        keep_going, reason = workflow.should_continue("TSM", last_two, runner)

        self.assertFalse(keep_going)
        self.assertEqual(reason, "repetitive")
        call = runner.calls[0]
        self.assertEqual(call["agent"].model, workflow.MODERATOR_MODEL)
        self.assertIn("investment committee moderator", call["agent"].instructions.lower())
        self.assertIn("[Bull Analyst]: First claim", call["input"])

    def test_should_continue_defaults_to_continue_when_fields_missing(self):
        runner = FakeRunner("{}")

        keep_going, reason = workflow.should_continue("TSM", [], runner)

        self.assertTrue(keep_going)
        self.assertEqual(reason, "")

    def test_judge_debate_uses_judge_model_and_returns_stripped_text(self):
        runner = FakeRunner("  verdict text  ")
        transcript = [{"speaker": "Bull Analyst", "message": "Opening"}]

        verdict = judge_debate("TSM", transcript, "fact-check report", runner=runner)

        self.assertEqual(verdict, "verdict text")
        call = runner.calls[0]
        self.assertEqual(call["agent"].model, workflow.JUDGE_MODEL)
        # Data is now accessed via tools — check instructions contain key rubric content
        self.assertIn("TSM", call["agent"].instructions)
        self.assertIn("Evidence verifiability / grounding", call["agent"].instructions)
        self.assertIn("多头", call["agent"].instructions)
        self.assertIn("空头", call["agent"].instructions)
        # Chair must have tools registered
        self.assertGreater(len(call["agent"].tools), 0)
        self.assertGreater(call["max_turns"], 1)

    def test_run_fact_checking_extracts_verifies_and_formats_report(self):
        runner = FakeRunner(
            '{"claims": [{"speaker": "Bull Analyst", "turn_index": 0, '
            '"claim": "TSM price = 415.26", '
            '"quote": "TSM price = 415.26", '
            '"status": "supported", "severity": "decisive", '
            '"source": "yfinance snapshot", '
            '"evidence": "Current Price $415.26"}]}'
        )
        transcript = [{"speaker": "Bull Analyst", "message": "TSM price = 415.26"}]

        with patch.object(fc_module, "COMMON_BACKGROUND", "TSMC (TSM) Stock Analysis"):
            report = fc_module.run_fact_checking("TSM valuation", transcript, runner)

        self.assertIn("TSM price = 415.26", report)
        self.assertIn("supported", report)
        self.assertIn("decisive", report)
        self.assertEqual(len(runner.calls), 1)

        call = runner.calls[0]
        self.assertEqual(call["agent"].model, FACT_CHECKER_MODEL)
        self.assertEqual(call["max_turns"], 1)
        self.assertEqual(len(call["agent"].tools), 0)
        self.assertIn("TSM price = 415.26", call["agent"].instructions)
        self.assertIn("source of truth", call["agent"].instructions)
        self.assertIn("source provenance rule", call["agent"].instructions.lower() if isinstance(call["agent"].instructions, str) else "")

    def test_fact_checker_sanitizes_invalid_metrics_from_dict_background(self):
        import committee.agents.fact_checker as fc_module
        from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item

        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    180.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                ),
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                ),
            },
        )
        runner = FakeRunner(
            '{"claims": [{"speaker": "Bull Analyst", "turn_index": 0, '
            '"claim": "Revenue is 1000", '
            '"quote": "Revenue is 1000", '
            '"status": "supported", "severity": "minor", '
            '"source": "yfinance snapshot", '
            '"source_type": "yfinance", '
            '"evidence": "Revenue TTM 1000"}]}'
        )

        fc_module.run_fact_checking_fast("NVDA valuation", [], runner=runner, background=bundle.to_dict())

        call = runner.calls[0]
        self.assertNotIn('"gross_margin"', call["agent"].instructions)
        self.assertNotIn('"validation_status": "invalid"', call["agent"].instructions)
        self.assertIn('"revenue_ttm"', call["agent"].instructions)

    def test_fact_checker_prompt_bans_unsourced_claims_with_incomplete_evidence(self):
        import committee.agents.fact_checker as fc_module
        from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item

        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                )
            },
        )
        runner = FakeRunner(
            '{"claims": [{"speaker": "Bull Analyst", "turn_index": 0, '
            '"claim": "Customer concentration is 48%", '
            '"quote": "Customer concentration is 48%", '
            '"status": "unsupported", "severity": "minor", '
            '"source": "customer concentration", '
            '"source_type": "missing", '
            '"evidence": "none"}]}'
        )

        background = {
            "asset": bundle.asset.to_dict(),
            "quant": {"revenue_ttm": bundle.quant["revenue_ttm"].to_dict()},
            "qual": {},
            "sec": {},
            "portfolio": {},
        }

        fc_module.run_fact_checking_fast(
            "NVDA valuation",
            [],
            runner=runner,
            background=background,
        )

        call = runner.calls[0]
        self.assertIn("Do not make claims about information not provided in the evidence bundle.", call["agent"].instructions)
        self.assertIn("Do not invent sources, quotes, or citations.", call["agent"].instructions)
        self.assertIn("Only evaluate the logical consistency and completeness of the arguments provided.", call["agent"].instructions)
        self.assertNotIn('"customer_concentration"', call["agent"].instructions)
        self.assertNotIn("customer concentration", call["agent"].instructions)

    def test_save_results_writes_markdown_file(self):
        started_at = datetime(2026, 5, 16, 12, 30, 45)
        transcript = [{"speaker": "Bull Analyst", "message": "Opening"}]

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(workflow, "RESULTS_DIR", Path(tmpdir)):
                with patch.object(workflow.console, "print"):
                    workflow.save_results(
                        "TSM",
                        None,
                        "",
                        "",
                        "",
                        transcript,
                        "## Fact-checking report",
                        "Verdict",
                        started_at,
                    )

            path = Path(tmpdir) / "20260516_123045.md"
            content = path.read_text(encoding="utf-8")

        self.assertIn("# Personal Action Memo", content)
        self.assertIn("**投资议题：** TSM", content)
        self.assertIn("### Bull Analyst", content)
        self.assertIn("Opening", content)
        self.assertIn("## Fact-checking report", content)
        self.assertIn("Verdict", content)
        self.assertIn("## Decision Details", content)
        self.assertIn("## Debate Details", content)


if __name__ == "__main__":
    unittest.main()
