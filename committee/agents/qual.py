"""Qualitative Analyst agent — wraps QualReporter as an OpenAI Agents SDK agent."""
from __future__ import annotations

import os

from committee.agents.llm import DEFAULT_RUNNER, LLMRunner, build_agent, function_tool, run_text
from committee.evidence import EvidenceBundle
from committee.prompts import load
from committee.tools.fundamentals import QualDataFetcher
from committee.tools.qual_reporter import QualReporter
from config import get_settings

_QUAL_INSTRUCTIONS = load("qual_instructions.md")


def _make_qual_tools() -> list:
    @function_tool
    def get_qual_report(ticker: str) -> str:
        """
        Generate a full qualitative Markdown report for a stock ticker.

        Builds a structured evidence bundle from yfinance and SEC EDGAR, then
        renders a Markdown qualitative report with filing coverage, extraction
        diagnostics, and an evidence quality audit.

        Args:
            ticker: Stock ticker symbol (e.g. AAPL, NVDA, TSM).

        Returns:
            A Markdown string containing the full qualitative report.
        """
        ticker = ticker.upper()
        fetcher = QualDataFetcher(ticker)
        bundle = fetcher.build_evidence_bundle()
        reporter = QualReporter(ticker, bundle)
        return reporter.build()

    return [get_qual_report]


class QualAnalyst:
    """
    Qualitative Analyst agent built on the OpenAI Agents SDK.

    Capabilities:
    - Fetches company metadata, management team, and ownership data via yfinance
    - Retrieves recent news headlines with keyword-based sentiment scoring
    - Scrapes and parses SEC EDGAR 10-K filings (Business, Risk Factors, MD&A)
    - Produces a structured Markdown report with a qualitative signal scorecard
    """

    def __init__(self, model: str = "", runner: LLMRunner = DEFAULT_RUNNER):
        self.model = model or get_settings().qual_model
        self.runner = runner
        self._tools = _make_qual_tools()
        self._sdk_agent = build_agent(
            "Qualitative Analyst",
            _QUAL_INSTRUCTIONS,
            self.model,
            tools=self._tools,
        )

    def analyse(self, ticker: str, extra_context: str = "") -> str:
        """
        Run qualitative analysis and return the Markdown report as a string.

        Args:
            ticker: Stock ticker symbol.
            extra_context: Any additional context or questions to include in the prompt.
        """
        prompt = f"Generate a qualitative analysis report for {ticker.upper()}."
        if extra_context:
            prompt += f"\n\nAdditional context: {extra_context}"

        return run_text(self.runner, self._sdk_agent, prompt, max_turns=5)

    def research(self, ticker: str, extra_context: str = "") -> tuple[str, EvidenceBundle]:
        """
        Return both the human-readable qualitative report and the structured EvidenceBundle.
        """
        ticker = ticker.upper()
        fetcher = QualDataFetcher(ticker)
        bundle = fetcher.build_evidence_bundle()
        evidence_bundle = bundle.to_evidence_bundle(ticker, fetcher.info)
        reporter = QualReporter(ticker, bundle)
        report = reporter.build()
        if extra_context:
            evidence_bundle.diagnostics["extra_context"] = extra_context
        return report, evidence_bundle

    def save_report(self, report: str, ticker: str, output_dir: str = "reports") -> str:
        """Save a report string to a Markdown file. Returns the output path."""
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, f"{ticker.upper()}_Qual.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(report)
        return path
