import asyncio
import unittest
from types import SimpleNamespace

import config as config_module
from committee.agents import RiskAnalyst, build_fact_check_report, judge_debate, make_investment_decision
from committee.evidence import EvidenceBundle, FundamentalEvidence, ResolvedAsset, build_portfolio_bundle, make_evidence_item
from committee.portfolio_policy_render import build_portfolio_policy_summary


class FakeResult:
    def __init__(self, content: str):
        self.final_output = content


class FakeRunner:
    def __init__(self, content: str):
        self.content = content
        self.calls = []

    def run_sync(self, agent, input, **kwargs):
        self.calls.append({"agent": agent, "input": input, **kwargs})
        return FakeResult(self.content)


class CommitteeAgentTests(unittest.TestCase):
    def test_fact_check_report_includes_source_column(self):
        report = build_fact_check_report(
            [
                {
                    "claim_type": "DATA_FACT",
                    "speaker": "Bull Analyst",
                    "claim": "Forward P/E = 8.2x",
                    "status": "supported",
                    "severity": "decisive",
                    "source": "yfinance snapshot",
                    "source_type": "yfinance",
                    "evidence": "Forward P/E 8.2x",
                }
            ]
        )

        self.assertIn("| Speaker | Claim | Status | Severity | Source | Source Type | Evidence |", report)
        self.assertIn("yfinance snapshot", report)
        self.assertIn("yfinance", report)

    def test_chair_instructions_require_source_audit_and_scenario_analysis(self):
        runner = FakeRunner("verdict")
        judge_debate("MU", [], "report", [], runner=runner)

        call = runner.calls[0]
        self.assertIn("事实来源审计", call["agent"].instructions)
        self.assertIn("internal report", call["agent"].instructions)
        self.assertIn("debate transcript", call["agent"].instructions)
        self.assertIn("get_evidence_audit", call["agent"].instructions)
        self.assertIn("get_evidence_bundle", call["agent"].instructions)
        self.assertIn("get_risk_report", call["agent"].instructions)
        self.assertIn("get_personal_policy", call["agent"].instructions)
        self.assertIn("执行约束", call["agent"].instructions)
        self.assertIn("不得把这些工具写成可执行建议", call["agent"].instructions)
        self.assertIn("证据缺口只降低置信度", call["agent"].instructions)
        self.assertIn("公司质量", call["agent"].instructions)
        self.assertIn("盈利持续性", call["agent"].instructions)
        self.assertIn("当前入场", call["agent"].instructions)
        self.assertIn("组合适配", call["agent"].instructions)
        self.assertIn("Risk Analyst", call["agent"].instructions)
        self.assertIn("Personal Portfolio Policy", call["agent"].instructions)
        self.assertIn("如果证据包或 missing_fundamental_drivers 列表里没有某个字段", call["agent"].instructions)
        self.assertGreater(len(call["agent"].tools), 0)
        self.assertEqual(call["max_turns"], 20)

    def test_chair_instructions_can_omit_policy_context(self):
        runner = FakeRunner("decision")

        make_investment_decision(
            "NVDA",
            [],
            "report",
            [],
            "quant",
            "qual",
            "No current position.",
            risk_report="Risk review report",
            personal_policy="",
            include_personal_policy=False,
            runner=runner,
        )

        call = runner.calls[0]
        self.assertNotIn("get_personal_policy", call["agent"].instructions)
        self.assertNotIn("个人组合政策", call["agent"].instructions)
        self.assertNotIn("Policy Gates (pre-Chair)", call["agent"].instructions)
        self.assertNotIn("Execution Constraints", call["agent"].instructions)
        self.assertNotIn("Gate Evaluation", call["agent"].instructions)

    def test_chair_evidence_bundle_withholds_invalid_metrics_from_prompt_tools(self):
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
                )
            },
        )

        payload = bundle.to_prompt_json()

        self.assertFalse(bundle._prompt_item_allowed("gross_margin"))
        self.assertNotIn('"gross_margin"', payload)
        self.assertNotIn('"validation_status": "invalid"', payload)

    def test_chair_evidence_bundle_withholds_suspect_metrics_from_prompt_tools(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "dividend_yield": make_evidence_item(
                    "dividend_yield",
                    18.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                )
            },
        )
        runner = FakeRunner("decision")

        make_investment_decision(
            "NVDA",
            [],
            "report",
            [],
            "quant",
            "qual",
            "No current position.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        tool_map = {tool.name: tool for tool in call["agent"].tools}
        ctx_bundle = SimpleNamespace(
            tool_name="get_evidence_bundle",
            run_config=SimpleNamespace(trace_include_sensitive_data=False),
        )
        ctx_item = SimpleNamespace(
            tool_name="get_evidence_item",
            run_config=SimpleNamespace(trace_include_sensitive_data=False),
        )

        bundle_payload = asyncio.run(tool_map["get_evidence_bundle"].on_invoke_tool(ctx_bundle, "{}"))
        item_payload = asyncio.run(
            tool_map["get_evidence_item"].on_invoke_tool(
                ctx_item,
                '{"namespace":"fundamental","key":"dividend_yield"}',
            )
        )

        self.assertIn("suspect / invalid 基础指标", call["agent"].instructions)
        self.assertIn("decisive claim", call["agent"].instructions)
        self.assertNotIn('"dividend_yield"', bundle_payload)
        self.assertIn("withheld from decisive prompt-facing evidence", item_payload)

    def test_chair_evidence_bundle_withholds_single_source_forward_eps_from_decisive_tools(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "forward_eps": make_evidence_item(
                    "forward_eps",
                    5.2,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                )
            },
        )
        runner = FakeRunner("decision")

        make_investment_decision(
            "NVDA",
            [],
            "report",
            [],
            "quant",
            "qual",
            "No current position.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        tool_map = {tool.name: tool for tool in call["agent"].tools}
        ctx_bundle = SimpleNamespace(
            tool_name="get_evidence_bundle",
            run_config=SimpleNamespace(trace_include_sensitive_data=False),
        )
        ctx_item = SimpleNamespace(
            tool_name="get_evidence_item",
            run_config=SimpleNamespace(trace_include_sensitive_data=False),
        )

        bundle_payload = asyncio.run(tool_map["get_evidence_bundle"].on_invoke_tool(ctx_bundle, "{}"))
        item_payload = asyncio.run(
            tool_map["get_evidence_item"].on_invoke_tool(
                ctx_item,
                '{"namespace":"fundamental","key":"forward_eps"}',
            )
        )

        self.assertNotIn('"forward_eps"', bundle_payload)
        self.assertIn("withheld from decisive prompt-facing evidence", item_payload)

    def test_risk_prompt_bans_unsourced_claims_with_incomplete_evidence(self):
        runner = FakeRunner("decision")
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

        analyst = RiskAnalyst(model=config_module.get_settings().risk_model, runner=runner)
        analyst.review(
            topic="NVDA",
            transcript=[{"speaker": "Bull Analyst", "message": "Opening"}],
            quant_report="quant",
            qual_report="qual",
            evidence_bundle=bundle,
            common_background="background",
            position_context="No current position.",
        )

        call = runner.calls[0]
        self.assertIn(
            "You must NOT invent claims or sourcing not present in the provided evidence.",
            call["agent"].instructions,
        )
        self.assertIn(
            "If a number is not in the evidence bundle, do not cite it.",
            call["agent"].instructions,
        )
        self.assertIn('"revenue_ttm"', call["input"])
        self.assertNotIn('"forward_eps"', call["input"])
        self.assertNotIn("forward EPS", call["input"])

    def test_final_decision_prompt_explains_hold_vs_reduce(self):
        runner = FakeRunner("decision")
        bundle = build_portfolio_bundle(
            ResolvedAsset(ticker="MU", display_name="Micron"),
            [{"status": "long", "symbol": "MU", "market_value": 4000, "currency": "USD"}],
            "Existing long position in MU, 4% portfolio weight, average cost $800.",
            portfolio_scope={"scope": "declared_positions_only"},
        )
        make_investment_decision(
            "MU",
            [],
            "report",
            [],
            "quant",
            "qual",
            "Existing long position in MU, 4% portfolio weight, average cost $800.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        self.assertIn("持有观望", call["agent"].instructions)
        self.assertIn("减持", call["agent"].instructions)
        self.assertIn("估值情景分析", call["agent"].instructions)
        self.assertIn("Personal Action Memo", call["agent"].instructions)
        self.assertIn("事实来源审计", call["agent"].instructions)
        self.assertIn("get_evidence_audit", call["agent"].instructions)
        self.assertIn("get_evidence_bundle", call["agent"].instructions)
        self.assertIn("get_risk_report", call["agent"].instructions)
        self.assertIn("get_personal_policy", call["agent"].instructions)
        self.assertIn("执行约束", call["agent"].instructions)
        self.assertIn("最终动作必须落到 broker 可执行的标的与仓位上", call["agent"].instructions)
        self.assertIn("Evidence Audit Gate", call["agent"].instructions)
        self.assertIn("Existing long position in MU", call["agent"].instructions)
        self.assertIn("持仓状态", call["agent"].instructions)
        self.assertIn("阻断门槛", call["agent"].instructions)
        self.assertIn("触发警示", call["agent"].instructions)
        self.assertIn("证据质量", call["agent"].instructions)
        self.assertIn("复核触发", call["agent"].instructions)
        self.assertIn("公司质量", call["agent"].instructions)
        self.assertIn("盈利持续性", call["agent"].instructions)
        self.assertIn("当前入场", call["agent"].instructions)
        self.assertIn("组合适配", call["agent"].instructions)
        self.assertIn("Action strength cap", call["agent"].instructions)
        self.assertIn("Policy Gates (pre-Chair)", call["agent"].instructions)
        self.assertIn("硬门槛是绝对约束", call["agent"].instructions)
        self.assertIn("如果证据包或 missing_fundamental_drivers 列表里没有某个字段", call["agent"].instructions)
        self.assertIn("HOLD_NO_ADD", call["agent"].instructions)
        self.assertIn("标的代码：MU", call["agent"].instructions)
        self.assertIn("position_status：existing_position", call["agent"].instructions)
        self.assertIn("可用动作标签：HOLD / HOLD_NO_ADD / ADD / TRIM / EXIT_REVIEW", call["agent"].instructions)
        self.assertIn("**Position status：** existing_position", call["agent"].instructions)
        self.assertIn("**今日动作：** [HOLD / HOLD_NO_ADD / ADD / TRIM / EXIT_REVIEW]", call["agent"].instructions)
        self.assertIn("Gate Evaluation", call["agent"].instructions)
        self.assertIn("Broker-aware execution", call["agent"].instructions)
        self.assertIn("max notional", call["agent"].instructions)
        self.assertIn("风险分析摘要", call["agent"].instructions)
        self.assertIn("今日动作", call["agent"].instructions)
        self.assertIn("建议仓位", call["agent"].instructions)
        self.assertIn("Personal Action Memo", call["agent"].instructions)
        self.assertLess(call["agent"].instructions.index("### Personal Action Memo"), call["agent"].instructions.index("### 定量信号摘要"))
        self.assertIn("今日动作", call["agent"].instructions)
        self.assertIn("建议仓位", call["agent"].instructions)

    def test_final_decision_prompt_uses_new_candidate_action_labels(self):
        runner = FakeRunner("decision")
        bundle = build_portfolio_bundle(
            ResolvedAsset(ticker="MU", display_name="Micron"),
            [{"status": "long", "symbol": "NVDA", "market_value": 4000, "currency": "USD"}],
            "No current position in MU.",
            portfolio_scope={"scope": "declared_positions_only"},
        )
        make_investment_decision(
            "MU",
            [],
            "report",
            [],
            "quant",
            "qual",
            "No current position in MU.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        self.assertIn("position_status：new_candidate", call["agent"].instructions)
        self.assertIn("可用动作标签：BUY / WAIT / WATCHLIST / DO_NOT_BUY", call["agent"].instructions)
        self.assertIn("**Position status：** new_candidate", call["agent"].instructions)
        self.assertIn("**今日动作：** [BUY / WAIT / WATCHLIST / DO_NOT_BUY]", call["agent"].instructions)

    def test_final_decision_prompt_blocks_add_when_decisive_claims_disallowed(self):
        runner = FakeRunner("decision")
        bundle = EvidenceBundle(asset=ResolvedAsset(ticker="MU", display_name="Micron"))

        make_investment_decision(
            "MU",
            [],
            "report",
            [],
            "quant",
            "qual",
            "Existing long position in MU, 4% portfolio weight, average cost $800.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        self.assertIn("结构化证据门控：No。", call["agent"].instructions)
        self.assertIn("不得把结论写成 ADD / 加仓", call["agent"].instructions)
        self.assertIn("HOLD_NO_ADD", call["agent"].instructions)

    def test_final_decision_prompt_includes_missing_driver_list(self):
        runner = FakeRunner("decision")
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="MU", display_name="Micron"),
            fundamental=FundamentalEvidence(
                ticker="MU",
                asset_subtype="stock",
                missing_drivers=["customer_concentration"],
            ),
        )

        make_investment_decision(
            "MU",
            [],
            "report",
            [],
            "quant",
            "qual",
            "Existing long position in MU, 4% portfolio weight, average cost $800.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        call = runner.calls[0]
        self.assertIn("缺失的基础驱动列表：customer_concentration", call["agent"].instructions)
        self.assertIn("如果证据包或 missing_fundamental_drivers 列表里没有某个字段", call["agent"].instructions)

    def test_final_decision_output_includes_metadata_line(self):
        runner = FakeRunner(
            "## Personal Action Memo\n\n"
            "**Metadata:** stale\n\n"
            "### Fundamental Evidence Summary\n\n"
            "- Completeness: 0.10\n\n"
            "Preamble text that should be removed.\n\n"
            "### Personal Action Memo\n\n"
            "**持仓状态：** 已持有\n\n"
            "### 定量信号摘要\n\n"
            "Decision body"
        )
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron",
                asset_type="stock",
                exchange="NMS",
                country="usa",
                currency="USD",
            )
        )

        report = make_investment_decision(
            "MU",
            [],
            "report",
            [],
            "quant",
            "qual",
            "Existing long position in MU, 4% portfolio weight, average cost $800.",
            evidence_bundle=bundle,
            risk_report="Risk review report",
            runner=runner,
        )

        self.assertTrue(report.startswith("### Personal Action Memo"))
        self.assertEqual(report.splitlines().count("## Personal Action Memo"), 0)
        self.assertIn("### Fundamental Evidence Summary", report)
        self.assertIn("- Completeness:", report)
        self.assertIn("Decision body", report)
        self.assertLess(report.index("### Personal Action Memo"), report.index("**Metadata:** exchange=NMS"))

    def test_portfolio_context_formats_multiple_positions(self):
        sample_data = {
            "portfolio": {
                "positions": [
                    {
                        "status": "long",
                        "symbol": "NVDA",
                        "market_value": 250,
                        "currency": "USD",
                        "notes": "少量",
                    },
                    {
                        "status": "long",
                        "symbol": "TSLA",
                        "market_value": 150,
                        "currency": "USD",
                        "notes": "少量",
                    },
                    {
                        "status": "long",
                        "symbol": "CNDX",
                        "market_value": 500,
                        "currency": "GBP",
                        "notes": "少量",
                    },
                ]
            }
        }

        context = config_module._portfolio.load_portfolio_position_context(sample_data)

        self.assertIn("NVDA", context)
        self.assertIn("TSLA", context)
        self.assertIn("CNDX", context)
        self.assertIn("市值约 $250.00", context)
        self.assertIn("市值约 £500.00", context)

    def test_personal_policy_context_includes_guardrails(self):
        self.assertIn("Personal Portfolio Policy", config_module.get_settings().personal_policy_context)
        self.assertIn("Max single stock weight", config_module.get_settings().personal_policy_context)
        self.assertIn("Max initial new position weight: 1.0%", config_module.get_settings().personal_policy_context)
        self.assertIn("Max single stock weight: 5.0%", config_module.get_settings().personal_policy_context)

        triggered_summary = build_portfolio_policy_summary(
            [
                {"status": "long", "symbol": "NVDA", "notes": "semiconductor"},
                {"status": "long", "symbol": "AMD", "notes": "semiconductor"},
            ],
            config_module.get_settings().personal_policy,
            config_module.get_settings().execution_config,
        )

        self.assertIn("Portfolio Guardrails", triggered_summary)


if __name__ == "__main__":
    unittest.main()
