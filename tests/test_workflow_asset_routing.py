import json
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

dotenv_stub = types.ModuleType("dotenv")
dotenv_stub.load_dotenv = lambda *args, **kwargs: None
sys.modules.setdefault("dotenv", dotenv_stub)

rich_stub = types.ModuleType("rich")
rich_console_stub = types.ModuleType("rich.console")
rich_panel_stub = types.ModuleType("rich.panel")
rich_rule_stub = types.ModuleType("rich.rule")
rich_spinner_stub = types.ModuleType("rich.spinner")
rich_status_stub = types.ModuleType("rich.status")


class _DummyConsole:
    def print(self, *args, **kwargs):
        return None


class _DummyRenderable:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def __str__(self):
        if self.args:
            return str(self.args[0])
        return self.__class__.__name__


class _DummyStatus:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


rich_console_stub.Console = _DummyConsole
rich_panel_stub.Panel = _DummyRenderable
rich_rule_stub.Rule = _DummyRenderable
rich_spinner_stub.Spinner = _DummyRenderable
rich_status_stub.Status = _DummyStatus
rich_stub.console = rich_console_stub
rich_stub.panel = rich_panel_stub
rich_stub.rule = rich_rule_stub
rich_stub.spinner = rich_spinner_stub
rich_stub.status = rich_status_stub
sys.modules.setdefault("rich", rich_stub)
sys.modules.setdefault("rich.console", rich_console_stub)
sys.modules.setdefault("rich.panel", rich_panel_stub)
sys.modules.setdefault("rich.rule", rich_rule_stub)
sys.modules.setdefault("rich.spinner", rich_spinner_stub)
sys.modules.setdefault("rich.status", rich_status_stub)

yfinance_stub = types.ModuleType("yfinance")


class _DummyTicker:
    def __init__(self, *args, **kwargs):
        self.info = {}
        self.t = self

    def history(self, *args, **kwargs):
        return None


yfinance_stub.Ticker = _DummyTicker
sys.modules.setdefault("yfinance", yfinance_stub)

requests_stub = types.ModuleType("requests")
requests_stub.get = lambda *args, **kwargs: None
sys.modules.setdefault("requests", requests_stub)

bs4_stub = types.ModuleType("bs4")


class _DummyBeautifulSoup:
    def __init__(self, *args, **kwargs):
        pass


class _DummyXMLParsedAsHTMLWarning(Warning):
    pass


bs4_stub.BeautifulSoup = _DummyBeautifulSoup
bs4_stub.XMLParsedAsHTMLWarning = _DummyXMLParsedAsHTMLWarning
sys.modules.setdefault("bs4", bs4_stub)

pandas_stub = types.ModuleType("pandas")


class _DummyDataFrame:
    def __init__(self, *args, **kwargs):
        self.empty = True
        self.columns = []
        self.index = []


class _DummyTimestamp:
    def __init__(self, *args, **kwargs):
        pass

    def strftime(self, fmt):
        return ""


pandas_stub.DataFrame = _DummyDataFrame
pandas_stub.Timestamp = _DummyTimestamp
sys.modules.setdefault("pandas", pandas_stub)

numpy_stub = types.ModuleType("numpy")
numpy_stub.log = lambda *args, **kwargs: []
numpy_stub.arange = lambda *args, **kwargs: []
numpy_stub.sqrt = lambda *args, **kwargs: 1
numpy_stub.percentile = lambda *args, **kwargs: 0
numpy_stub.cov = lambda *args, **kwargs: [[0, 0], [0, 0]]
numpy_stub.exp = lambda *args, **kwargs: 1
sys.modules.setdefault("numpy", numpy_stub)

scipy_stub = types.ModuleType("scipy")
scipy_stats_stub = types.ModuleType("scipy.stats")


class _DummyNorm:
    @staticmethod
    def ppf(*args, **kwargs):
        return 0

    @staticmethod
    def pdf(*args, **kwargs):
        return 0


scipy_stats_stub.norm = _DummyNorm()
scipy_stub.stats = scipy_stats_stub
sys.modules.setdefault("scipy", scipy_stub)
sys.modules.setdefault("scipy.stats", scipy_stats_stub)

statsmodels_stub = types.ModuleType("statsmodels")
statsmodels_api_stub = types.ModuleType("statsmodels.api")
statsmodels_tsa_stub = types.ModuleType("statsmodels.tsa")
statsmodels_tsa_stattools_stub = types.ModuleType("statsmodels.tsa.stattools")
statsmodels_stats_stub = types.ModuleType("statsmodels.stats")
statsmodels_stats_diagnostic_stub = types.ModuleType("statsmodels.stats.diagnostic")


class _DummyFit:
    params = [0, 0]
    rsquared = 0
    pvalues = [0, 0]


class _DummyOLS:
    def __init__(self, *args, **kwargs):
        pass

    def fit(self):
        return _DummyFit()


statsmodels_api_stub.OLS = _DummyOLS
statsmodels_api_stub.add_constant = lambda value: value
statsmodels_tsa_stattools_stub.adfuller = lambda *args, **kwargs: (0, 0, 0, {}, {})
statsmodels_tsa_stattools_stub.acf = lambda *args, **kwargs: []
statsmodels_tsa_stattools_stub.pacf = lambda *args, **kwargs: []
statsmodels_stats_diagnostic_stub.het_arch = lambda *args, **kwargs: (0, 0, 0, 0)
statsmodels_stub.api = statsmodels_api_stub
statsmodels_stub.tsa = statsmodels_tsa_stub
statsmodels_stub.stats = statsmodels_stats_stub
statsmodels_tsa_stub.stattools = statsmodels_tsa_stattools_stub
statsmodels_stats_stub.diagnostic = statsmodels_stats_diagnostic_stub
sys.modules.setdefault("statsmodels", statsmodels_stub)
sys.modules.setdefault("statsmodels.api", statsmodels_api_stub)
sys.modules.setdefault("statsmodels.tsa", statsmodels_tsa_stub)
sys.modules.setdefault("statsmodels.tsa.stattools", statsmodels_tsa_stattools_stub)
sys.modules.setdefault("statsmodels.stats", statsmodels_stats_stub)
sys.modules.setdefault("statsmodels.stats.diagnostic", statsmodels_stats_diagnostic_stub)

agents_stub = types.ModuleType("agents")


class _DummyAgent:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.instructions = kwargs.get("instructions", "")
        self.tools = tuple(self._wrap_tool(tool) for tool in kwargs.get("tools", ()))
        self.name = kwargs.get("name", "")

    @staticmethod
    def _wrap_tool(tool):
        async def on_invoke_tool(_ctx, payload="{}"):
            data = json.loads(payload or "{}")
            if isinstance(data, dict) and data:
                return tool(**data)
            return tool()

        return types.SimpleNamespace(name=getattr(tool, "__name__", str(tool)), on_invoke_tool=on_invoke_tool)


class _DummyRunner:
    def run_sync(self, *args, **kwargs):
        raise RuntimeError("not used in this test")


def _function_tool(func=None, **kwargs):
    return func if func is not None else (lambda f: f)


agents_stub.Agent = _DummyAgent
agents_stub.Runner = _DummyRunner
agents_stub.function_tool = _function_tool
sys.modules.setdefault("agents", agents_stub)

import workflow
from committee.evidence import EvidenceBundle, FundamentalEvidence, ResolvedAsset, make_evidence_item


class WorkflowAssetRoutingTests(unittest.TestCase):
    def test_run_workflow_topic_only_skips_market_research_and_saves_debate_report(self):
        topic = "Should we buy NVIDIA given the current AI capex cycle?"
        recorded_analysts: list[dict[str, str]] = []

        class RecordingAnalyst:
            def __init__(
                self,
                name: str,
                model: str,
                topic: str,
                background: str = "",
                common_background: str = "",
                runner=None,
            ):
                self.name = name
                self.model = model
                self.topic = topic
                self.background = background
                self.common_background = common_background
                recorded_analysts.append(
                    {
                        "name": name,
                        "topic": topic,
                        "background": background,
                        "common_background": common_background,
                    }
                )

            def open(self) -> str:
                return f"{self.name} opening on {self.topic}"

            def respond(self, opponent_message: str) -> str:
                return f"{self.name} rebuttal to {opponent_message}"

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(workflow, "RESULTS_DIR", workflow.Path(tmpdir)),
                patch.object(workflow, "BullAnalyst", RecordingAnalyst),
                patch.object(workflow, "BearAnalyst", RecordingAnalyst),
                patch.object(workflow, "ensure_openai_api_key"),
                patch.object(workflow, "run_risk_review_phase", return_value="## Risk review report"),
                patch.object(
                    workflow,
                    "run_verification_phase",
                    return_value=("## Fact-check report", []),
                ),
                patch.object(
                    workflow,
                    "run_decision_phase",
                    return_value="### Personal Action Memo\n\nDebate-only decision.",
                ),
                patch.object(workflow.console, "print"),
            ):
                path = workflow.run_workflow(topic, ticker=None)

            report = path.read_text(encoding="utf-8")

        self.assertEqual(len(recorded_analysts), 2)
        for analyst in recorded_analysts:
            if analyst["name"] == workflow.BULL_ANALYST_NAME:
                self.assertEqual(analyst["background"], workflow.BULL_BACKGROUND)
            else:
                self.assertEqual(analyst["background"], workflow.BEAR_BACKGROUND)
            self.assertEqual(analyst["common_background"], workflow.PERSONAL_POLICY_CONTEXT)
            self.assertNotIn("SEC", analyst["common_background"])
            self.assertNotIn("market data", analyst["common_background"].lower())
            self.assertEqual(analyst["topic"], topic)

        self.assertIn("# Personal Action Memo", report)
        self.assertIn("**投资议题：**", report)
        self.assertNotIn("**标的代码：**", report)
        self.assertIn("## Debate Details", report)
        self.assertIn("## Risk Review Details", report)
        self.assertIn("## Fact-check Details", report)
        self.assertNotIn("## Research Details", report)
        self.assertIn("Debate-only decision.", report)
        self.assertIn("Should we buy NVIDIA given the current AI capex cycle?", report)

    def test_build_research_brief_includes_missing_driver_list(self):
        asset = ResolvedAsset(ticker="MU", display_name="Micron")
        bundle = EvidenceBundle(
            asset=asset,
            fundamental=FundamentalEvidence(
                ticker="MU",
                asset_subtype="stock",
                missing_drivers=["customer_concentration"],
            ),
        )

        brief = workflow._build_research_brief(bundle)

        self.assertIn("【缺失的基础驱动列表】", brief)
        self.assertIn("- customer_concentration", brief)
        self.assertIn("【证据边界】缺失项只能作为缺口或置信度折扣", brief)

    def test_run_research_phase_forwards_asset_template_context(self):
        asset = ResolvedAsset(ticker="NWG.L", display_name="NatWest Group", asset_type="uk_stock")
        quant_bundle = EvidenceBundle(asset=asset)
        qual_bundle = EvidenceBundle(asset=asset)

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(workflow, "RESEARCH_CACHE_DIR", workflow.Path(tmpdir)),
                patch.object(workflow, "QuantAnalyst") as mock_quant,
                patch.object(workflow, "QualAnalyst") as mock_qual,
            ):
                mock_quant.return_value.research.return_value = ("quant report", quant_bundle)
                mock_qual.return_value.research.return_value = ("qual report", qual_bundle)

                quant_report, qual_report, evidence_bundle = workflow.run_research_phase("NWG.L")

        self.assertEqual(quant_report, "quant report")
        self.assertEqual(qual_report, "qual report")
        self.assertEqual(evidence_bundle.asset.asset_type, "uk_stock")

        quant_kwargs = mock_quant.return_value.research.call_args.kwargs
        qual_kwargs = mock_qual.return_value.research.call_args.kwargs
        self.assertIn("Asset template routed before research: uk_bank", quant_kwargs["extra_context"])
        self.assertIn("Asset template routed before research: uk_bank", qual_kwargs["extra_context"])

    def test_run_research_phase_logs_market_metadata(self):
        asset = ResolvedAsset(ticker="NWG.L", display_name="NatWest Group", asset_type="uk_stock")
        quant_bundle = EvidenceBundle(asset=asset)
        qual_bundle = EvidenceBundle(asset=asset)

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(workflow, "RESEARCH_CACHE_DIR", workflow.Path(tmpdir)),
                patch.object(workflow, "QuantAnalyst") as mock_quant,
                patch.object(workflow, "QualAnalyst") as mock_qual,
            ):
                mock_quant.return_value.research.return_value = ("quant report", quant_bundle)
                mock_qual.return_value.research.return_value = ("qual report", qual_bundle)

                with patch.object(workflow.console, "print") as mock_print:
                    workflow.run_research_phase("NWG.L")

        printed = " ".join(str(call.args[0]) for call in mock_print.call_args_list if call.args)
        self.assertIn("**Metadata:** exchange=LSE", printed)
        self.assertIn("asset template=uk_bank", printed)

    def test_save_results_keeps_header_metadata_only_once(self):
        asset = ResolvedAsset(ticker="NWG.L", display_name="NatWest Group", asset_type="uk_bank")
        evidence_bundle = EvidenceBundle(asset=asset)
        metadata_line = workflow.resolve_market_metadata("NWG.L").metadata_line()
        decision = (
            f"{metadata_line}\n\n"
            "### Personal Action Memo\n\n"
            "Decision body\n\n"
            "### 定量信号摘要\n\n"
            "First quantitative summary.\n\n"
            "### 定量信号摘要\n\n"
            "Repeated quantitative summary.\n\n"
            "### Gate Evaluation\n\n"
            "First gate note.\n\n"
            "### Gate Evaluation\n\n"
            "Repeated gate note."
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(workflow, "RESULTS_DIR", workflow.Path(tmpdir)):
                path = workflow.save_results(
                    topic="Test topic",
                    ticker="NWG.L",
                    position_context="Existing long position",
                    quant_report="Quant report",
                    qual_report="Qual report",
                    transcript=[],
                    fact_check_report="Fact check report",
                    decision=decision,
                    started_at=datetime(2026, 6, 7, 12, 0, 0),
                    evidence_bundle=evidence_bundle,
                    risk_report="Risk review report",
                    personal_policy=workflow.PERSONAL_POLICY_CONTEXT,
                )

            report = path.read_text(encoding="utf-8")

        self.assertIn("**Metadata:** exchange=LSE", report)
        self.assertIn("asset template=uk_bank", report)
        self.assertEqual(report.count("**Metadata:** exchange=LSE"), 1)
        self.assertEqual(report.splitlines().count("## Personal Action Memo"), 0)
        self.assertEqual(report.splitlines().count("### Personal Action Memo"), 0)
        self.assertEqual(report.splitlines().count("### 定量信号摘要"), 1)
        self.assertEqual(report.splitlines().count("### Gate Evaluation"), 1)
        self.assertEqual(report.count("Broker-aware execution"), 1)
        self.assertNotIn("### Execution Constraints", report)
        self.assertIn("Decision body", report)
        self.assertIn("First quantitative summary.", report)
        self.assertIn("## Decision Details", report)
        self.assertIn("## Research Details", report)
        self.assertIn("## Risk Review Details", report)
        self.assertIn("## Fact-check Details", report)
        self.assertIn("## Personal Portfolio Policy Details", report)
        self.assertIn("<details>", report)
        self.assertIn("<summary>Show full policy context</summary>", report)
        self.assertIn("## Broker-aware execution", report)
        self.assertIn("Broker: Trading212", report)
        self.assertLess(report.index("Decision body"), report.index("### Gate Evaluation"))
        self.assertLess(report.index("### Gate Evaluation"), report.index("## Decision Details"))
        self.assertLess(report.index("## Decision Details"), report.index("## Research Details"))
        self.assertLess(report.index("## Research Details"), report.index("## Risk Review Details"))
        self.assertLess(report.index("## Risk Review Details"), report.index("## Fact-check Details"))
        self.assertLess(report.index("## Fact-check Details"), report.index("## Personal Portfolio Policy Details"))
        self.assertLess(report.index("## Personal Portfolio Policy Details"), report.index("<summary>Show full policy context</summary>"))
        self.assertLess(report.index("<summary>Show full policy context</summary>"), report.index("**个人组合政策：**"))

    def test_save_results_includes_tradable_proxy_resolution_for_indices(self):
        asset = ResolvedAsset(ticker="NDX", display_name="Nasdaq 100", asset_type="index")
        evidence_bundle = EvidenceBundle(
            asset=asset,
            diagnostics={
                "proxy_resolution": {
                    "analysis_target": "NDX",
                    "execution_target": "CNDX",
                    "tradable_proxy_options": ["CNDX", "EQQQ", "CNX1"],
                    "requires_proxy": True,
                    "note": "NDX is an index; use ETF proxy if buying. Analysis target remains NDX; execution target is CNDX.",
                }
            },
        )
        decision = "### Personal Action Memo\n\nDecision body"

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(workflow, "RESULTS_DIR", workflow.Path(tmpdir)):
                path = workflow.save_results(
                    topic="Test topic",
                    ticker="NDX",
                    position_context="No current positions",
                    quant_report="Quant report",
                    qual_report="Qual report",
                    transcript=[],
                    fact_check_report="Fact check report",
                    decision=decision,
                    started_at=datetime(2026, 6, 7, 12, 0, 0),
                    evidence_bundle=evidence_bundle,
                    risk_report="Risk review report",
                    personal_policy=workflow.PERSONAL_POLICY_CONTEXT,
                )

            report = path.read_text(encoding="utf-8")

        self.assertIn("## Tradable Proxy Resolution", report)
        self.assertIn("- Analysis target: NDX", report)
        self.assertIn("- Tradable proxy options: CNDX, EQQQ, CNX1", report)
        self.assertIn("- Execution target: CNDX", report)
        self.assertIn("NDX is an index; use ETF proxy if buying.", report)
        self.assertLess(report.index("## Tradable Proxy Resolution"), report.index("## Personal Portfolio Policy Details"))

    def test_save_results_writes_structured_policy_gates_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(workflow, "RESULTS_DIR", workflow.Path(tmpdir)):
                with patch.object(workflow.console, "print"):
                    workflow.save_results(
                        topic="Test topic",
                        ticker="NWG.L",
                        position_context="Existing long position",
                        quant_report="",
                        qual_report="",
                        transcript=[],
                        fact_check_report="",
                        decision="Decision body",
                        started_at=datetime(2026, 6, 7, 12, 0, 0),
                        evidence_bundle=None,
                        personal_policy=workflow.PERSONAL_POLICY_CONTEXT,
                    )

            policy_gates_path = Path(tmpdir) / "20260607_120000_policy_gates.json"
            payload = json.loads(policy_gates_path.read_text(encoding="utf-8"))

        self.assertIn("scope", payload)
        self.assertIn("execution", payload)
        self.assertIn("active_constraints", payload)
        self.assertIn("triggered_gates", payload)
        self.assertIn("blocking_gates", payload)
        self.assertGreaterEqual(payload["active_constraint_count"], 1)
        self.assertGreaterEqual(payload["triggered_gate_count"], 1)
        self.assertEqual(payload["blocking_gate_count"], 0)
        self.assertEqual(payload["execution"]["broker"], "Trading212")
        self.assertTrue(any(gate["rule"] == "options_disallowed" for gate in payload["active_constraints"]))
        self.assertTrue(any(gate["rule"] == "portfolio_scope_declared_positions_only" for gate in payload["triggered_gates"]))
        self.assertFalse(any(gate["rule"] == "options_disallowed" for gate in payload["blocking_gates"]))

    def test_save_results_omits_policy_artifacts_when_unconstrained(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(workflow, "RESULTS_DIR", workflow.Path(tmpdir)):
                with patch.object(workflow.console, "print"):
                    path = workflow.save_results(
                        topic="Test topic",
                        ticker="NWG.L",
                        position_context="",
                        quant_report="",
                        qual_report="",
                        transcript=[],
                        fact_check_report="",
                        decision="Decision body",
                        started_at=datetime(2026, 6, 7, 12, 0, 0),
                        evidence_bundle=None,
                        personal_policy="",
                        include_policy_artifacts=False,
                    )

            report = path.read_text(encoding="utf-8")
            policy_gates_path = Path(tmpdir) / "20260607_120000_policy_gates.json"

        self.assertNotIn("## Personal Portfolio Policy Details", report)
        self.assertNotIn("Policy Gates", report)
        self.assertNotIn("### Gate Evaluation", report)
        self.assertFalse(policy_gates_path.exists())

    def test_run_research_phase_reuses_cached_reports_and_bundle(self):
        asset = ResolvedAsset(ticker="NVDA", display_name="NVIDIA")
        quant_bundle = EvidenceBundle(
            asset=asset,
            quant={
                "current_price": make_evidence_item(
                    "current_price",
                    100,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.99,
                    as_of="2026-06-07",
                )
            },
        )
        qual_bundle = EvidenceBundle(
            asset=asset,
            qual={
                "company_overview": make_evidence_item(
                    "company_overview",
                    "AI semiconductor leader",
                    "company overview",
                    "company_ir",
                    confidence=0.95,
                    as_of="2026-06-07",
                )
            },
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(workflow, "RESEARCH_CACHE_DIR", Path(tmpdir)),
                patch.object(workflow, "RESEARCH_CACHE_MODE", "timestamped"),
                patch.object(workflow.console, "print"),
                patch.object(workflow, "QuantAnalyst") as mock_quant,
                patch.object(workflow, "QualAnalyst") as mock_qual,
            ):
                mock_quant.return_value.research.return_value = ("quant report", quant_bundle)
                mock_qual.return_value.research.return_value = ("qual report", qual_bundle)

                first_quant, first_qual, first_bundle = workflow.run_research_phase(
                    "NVDA",
                    cache_timestamp=datetime(2026, 6, 7, 12, 0, 0),
                )

                mock_quant.return_value.research.side_effect = AssertionError("cache should avoid quant rerun")
                mock_qual.return_value.research.side_effect = AssertionError("cache should avoid qual rerun")

                second_quant, second_qual, second_bundle = workflow.run_research_phase(
                    "NVDA",
                    cache_timestamp=datetime(2026, 6, 7, 12, 0, 0),
                )

            cache_dir = Path(tmpdir) / "NVDA"
            self.assertTrue((cache_dir / "quant_latest.md").exists())
            self.assertTrue((cache_dir / "qual_latest.md").exists())
            self.assertTrue((cache_dir / "bundle_latest.json").exists())
            self.assertTrue((cache_dir / "quant_20260607_120000.md").exists())
            self.assertTrue((cache_dir / "qual_20260607_120000.md").exists())
            self.assertTrue((cache_dir / "bundle_20260607_120000.json").exists())

        self.assertEqual(first_quant, "quant report")
        self.assertEqual(first_qual, "qual report")
        self.assertEqual(second_quant, "quant report")
        self.assertEqual(second_qual, "qual report")
        self.assertEqual(first_bundle.asset.ticker, "NVDA")
        self.assertEqual(second_bundle.asset.ticker, "NVDA")
        self.assertIn("current_price", second_bundle.quant)
        self.assertIn("company_overview", second_bundle.qual)


if __name__ == "__main__":
    unittest.main()
