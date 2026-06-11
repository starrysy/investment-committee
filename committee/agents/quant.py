"""Quantitative Analyst agent — wraps QuantReporter as an OpenAI Agents SDK agent."""
from __future__ import annotations

import os
from typing import Any, Optional

from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item
from committee.market_metadata import resolve_market_metadata
from committee.tools.market_data import DataFetcher
from committee.tools.quant_reporter import QuantReporter
from committee.tools.sec_companyfacts import build_sec_companyfacts_evidence
from config import get_settings


class QuantAnalyst:
    """
    Quantitative Analyst that produces a full structured Markdown report.

    Builds the report directly via QuantReporter — no LLM summarisation step,
    so every computed section (technicals, risk metrics, peer comparison, etc.)
    is preserved in full.
    """

    def __init__(self, model: str = "", runner: Any = None):
        # model / runner kept for API compatibility but not used in the direct path
        self.model = model or get_settings().quant_model
        self.runner = runner

    def _fallback_research(self, ticker: str, info: dict[str, Any] | None = None) -> tuple[str, EvidenceBundle]:
        info = info or {}
        market = resolve_market_metadata(ticker, info)
        sec_items, sec_diagnostics = build_sec_companyfacts_evidence(ticker, info)
        asset = ResolvedAsset(
            ticker=ticker,
            display_name=str(info.get("longName") or info.get("shortName") or ticker),
            asset_type=market.market_template,
            asset_templates=market.template_list(),
            exchange=market.exchange,
            currency=market.reporting_currency,
            country=str(info.get("country", "")),
            sector=str(info.get("sector", "")),
            industry=str(info.get("industry", "")),
        )
        diagnostics = {
            "data_status": "unavailable",
            "reason": "No usable historical price data was returned by yfinance.",
        }
        quant = {
            "data_status": make_evidence_item(
                "data_status",
                "no usable historical price data",
                "yfinance history",
                "missing",
                confidence=0.0,
                as_of=None,
            )
        }
        sec = dict(sec_items)
        report = (
            f"# {ticker} — Quantitative Stock Report\n\n"
            f"> *{asset.display_name}*\n\n"
            f"{market.metadata_line()}\n\n"
            "## 1. Data Availability\n\n"
            "No historical price data was returned by yfinance for this ticker. "
            "The quantitative pipeline could not compute technical indicators, valuation context, or risk metrics.\n"
        )
        if sec_diagnostics:
            diagnostics["sec_companyfacts"] = sec_diagnostics
        if sec:
            diagnostics["sec_companyfacts_status"] = "loaded" if sec else "empty"
            report += "\n## 2. SEC Company Facts\n\n"
            report += "SEC Company Facts evidence was loaded even though yfinance history was unavailable.\n"
        return report, EvidenceBundle(asset=asset, quant=quant, sec=sec, diagnostics=diagnostics)

    def analyse(
        self,
        ticker: str,
        period: str = "2y",
        peers: Optional[list[str]] = None,
        extra_context: str = "",
    ) -> str:
        """
        Run quantitative analysis and return the full Markdown report.

        Fetches price / fundamental data then runs QuantReporter directly,
        returning all computed sections without any LLM summarisation.

        Args:
            ticker: Stock ticker symbol.
            period: Historical data window ("1y", "2y", "5y").
            peers: Optional peer tickers for comparison.
            extra_context: Ignored in the direct path (kept for API compatibility).
        """
        ticker = ticker.upper()
        fetcher = DataFetcher(ticker, period)
        if fetcher.hist.empty or "Close" not in fetcher.hist.columns:
            report, _ = self._fallback_research(ticker, fetcher.info)
            return report

        peer_data: dict | None = None
        if peers:
            clean_peers = [p.upper() for p in peers if p.strip() and p.upper() != ticker]
            if clean_peers:
                peer_data = fetcher.fetch_peers(clean_peers)
            peer_data = {
                ticker: {
                    "hist": fetcher.hist,
                    "info": fetcher.info,
                    "name": fetcher.info.get("shortName", ticker),
                },
                **(peer_data or {}),
            }

        reporter = QuantReporter(ticker, fetcher.t, fetcher.hist, fetcher.info, peer_data)
        return reporter.build()

    def research(
        self,
        ticker: str,
        period: str = "2y",
        peers: Optional[list[str]] = None,
        extra_context: str = "",
    ) -> tuple[str, EvidenceBundle]:
        """
        Run quantitative analysis and return both Markdown and EvidenceBundle.
        """
        ticker = ticker.upper()
        fetcher = DataFetcher(ticker, period)
        if fetcher.hist.empty or "Close" not in fetcher.hist.columns:
            report, bundle = self._fallback_research(ticker, fetcher.info)
            if extra_context:
                bundle.diagnostics["extra_context"] = extra_context
            return report, bundle

        peer_data: dict | None = None
        if peers:
            clean_peers = [p.upper() for p in peers if p.strip() and p.upper() != ticker]
            if clean_peers:
                peer_data = fetcher.fetch_peers(clean_peers)
            peer_data = {
                ticker: {
                    "hist": fetcher.hist,
                    "info": fetcher.info,
                    "name": fetcher.info.get("shortName", ticker),
                },
                **(peer_data or {}),
            }

        reporter = QuantReporter(ticker, fetcher.t, fetcher.hist, fetcher.info, peer_data)
        bundle = reporter.build_evidence_bundle()
        if extra_context:
            bundle.diagnostics["extra_context"] = extra_context
        return reporter.build(), bundle

    def save_report(self, report: str, ticker: str, output_dir: str = "reports") -> str:
        """Save a report string to a Markdown file. Returns the output path."""
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, f"{ticker.upper()}_Quant.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(report)
        return path
