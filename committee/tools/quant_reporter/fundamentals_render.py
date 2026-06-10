"""Fundamental-evidence Markdown sections (render layer)."""
from __future__ import annotations

from typing import Any

import pandas as pd

from committee.asset_routing import resolve_tradable_proxy_resolution
from committee.evidence import FundamentalEvidence, summarize_fundamental_source_quality
from committee.tools.quant_reporter.formatting import _pct, _safe, _section, _sub, _table


class _FundamentalsRenderMixin:
    def _fundamental_metric_preview(self, metric: Any) -> str:
        validation_status = getattr(metric, "validation_status", "valid")
        period_context = self._format_period_context(metric)
        if validation_status == "invalid":
            return f"Invalid{period_context}"
        value = getattr(metric, "value", None)
        display_value = getattr(value, "display_value", None)
        if display_value is not None:
            preview = str(display_value)
            if validation_status != "valid":
                return f"{preview}{period_context}"
            return preview
        if isinstance(value, list):
            if not value:
                return "Empty"
            first = value[0]
            if isinstance(first, dict):
                parts = []
                period = first.get("period")
                raw = first.get("value")
                if period:
                    parts.append(str(period))
                if raw is not None:
                    parts.append(str(raw))
                if parts:
                    return " / ".join(parts) + f" ({len(value)} periods)"
            return f"List ({len(value)} items)"
        if isinstance(value, dict):
            keys = list(value.keys())
            if keys:
                preview = f"{len(keys)} items: {', '.join(str(k) for k in keys[:3])}"
                if validation_status != "valid":
                    return f"{preview}{period_context}"
                return preview
            return "Empty"
        preview = str(value)
        if validation_status != "valid":
            return f"{preview}{period_context}"
        return preview

    @staticmethod
    def _titleize_category(category: Any) -> str:
        return str(category).replace("_", " ").strip().title()

    def _fundamental_metric_status(self, metric: Any) -> str:
        validation_status = str(getattr(metric, "validation_status", "valid") or "valid")
        if validation_status == "valid":
            return "Valid"

        category = getattr(metric, "diagnostic_category", None)
        reason = getattr(metric, "diagnostic_reason", None)
        warning = None
        warnings = getattr(metric, "warnings", None)
        if isinstance(warnings, list) and warnings:
            warning = str(warnings[0]).rstrip(".")

        parts: list[str] = [validation_status.title()]
        if category and reason:
            parts.append(f"{self._titleize_category(category)}: {reason}")
        elif category:
            parts.append(self._titleize_category(category))
        elif reason:
            parts.append(str(reason))
        elif warning:
            parts.append(warning)
        else:
            parts.append("unknown")
        return " — ".join(parts[:2])

    def _fundamental_evidence_summary(self) -> str:
        if self.market.has_template("index"):
            close = self.hist["Close"].iloc[-1]
            start = self.hist["Close"].iloc[0]
            ret2y = (close / start - 1) * 100 if start else float("nan")
            target = _safe(self.info, "targetMeanPrice")
            pe = _safe(self.info, "trailingPE", float("nan"))
            fpe = _safe(self.info, "forwardPE", float("nan"))
            beta = _safe(self.info, "beta", float("nan"))
            proxy_resolution = resolve_tradable_proxy_resolution(self.ticker, self.info)
            quality_warnings = self._index_market_data_quality_checks()
            rows = [
                ["Price trend", f"{self._price(start)} → {self._price(close)}", "Use chart/returns stack"],
                ["2Y return", _pct(ret2y) if pd.notna(ret2y) else "N/A", "Benchmark momentum"],
                ["Valuation proxy", "Available" if pd.notna(pe) or pd.notna(fpe) or target else "Unavailable", "Use ETF/market proxy if needed"],
                ["Sector exposure", "Not applicable at index level", "Read from benchmark constituents, not company filings"],
                ["Macro sensitivity", self.units.unitless(beta, decimals=2, metric_name="beta").display_value if pd.notna(beta) else "N/A", "Use CAPM / correlation vs broad market"],
                ["Tradable proxy options", ", ".join(proxy_resolution.tradable_proxy_options) or "Unavailable", proxy_resolution.note or "Execution target should be a tradable ETF proxy"],
            ]
            body_parts = [
                "Index and benchmark coverage should be read as a market series, not a company dossier.",
                proxy_resolution.note,
            ]
            if quality_warnings:
                body_parts.append(
                    _sub(
                        "Market Data Quality",
                        "\n".join(f"- {warning}" for warning in quality_warnings),
                    )
                )
            body_parts.append(_sub("Benchmark Focus", _table(["Focus", "Current status", "Interpretation"], rows)))
            body = "\n\n".join(part for part in body_parts if part)
            return _section("0", "Index / Benchmark Lens", body)

        bundle = self.build_evidence_bundle()
        fundamental = bundle.fundamental
        if fundamental is None:
            return _section("0", "Fundamental Evidence Summary", "_Fundamental evidence is unavailable._")

        key_metrics = [
            ("Revenue history", "revenue_history"),
            ("Revenue growth", "revenue_growth"),
            ("Gross margin", "gross_margin"),
            ("Operating margin", "operating_margin"),
            ("Net margin", "net_margin"),
            ("EPS history", "eps_history"),
            ("Free cash flow", "free_cash_flow"),
            ("Capex", "capex"),
            ("Cash and debt", "cash_and_debt"),
            ("Share count", "share_count"),
            ("Customer concentration", "customer_concentration"),
            ("Segment revenue", "segment_revenue"),
            ("Segment margin", "segment_margin"),
        ]

        source_quality = summarize_fundamental_source_quality(fundamental) or {}
        rows = []
        for label, key in key_metrics:
            metric = fundamental.metrics.get(key)
            if metric is None:
                rows.append([label, "Missing", "Missing", "Missing"])
                continue
            rows.append(
                [
                    label,
                    self._fundamental_metric_preview(metric),
                    self._fundamental_metric_status(metric),
                    metric.source_name,
                ]
            )

        missing = ", ".join(fundamental.missing_fundamental_drivers) or "None"
        status = "Yes" if fundamental.decisive_claims_allowed else "No"
        warning = source_quality.get("warning")
        source_mix = source_quality.get("source_mix", "N/A")
        primary_share = float(source_quality.get("primary_share", 0.0))
        action_strength_cap = str(source_quality.get("action_strength_cap", "normal")).replace("_", " ").title()
        body = (
            f"**Fundamental completeness:** {fundamental.fundamental_completeness_score:.0%}\n\n"
            f"**Decisive claims allowed:** {status}\n\n"
            f"**Missing drivers:** {missing}\n\n"
            f"**Primary source share:** {primary_share:.0%}\n\n"
            f"**Source mix:** {source_mix}\n\n"
            f"**Action strength cap:** {action_strength_cap}\n\n"
        )
        if warning:
            body += _sub(
                "Source-Quality Caution",
                (
                    f"{warning}\n\n"
                    "Interpretation rule: when a report relies mostly on secondary or computed data, "
                    "treat completeness, confidence, and final action strength as capped until more primary disclosure is available."
                ),
            )
            body += "\n\n"
        body += _sub("Core Drivers", _table(["Driver", "Preview", "Status / Root cause", "Source"], rows))
        return _section("0", "Fundamental Evidence Summary", body)

    def _valuation_context(self) -> str:
        i = self.info
        close = self.hist["Close"].iloc[-1]
        pe = _safe(i, "trailingPE", float("nan"))
        fpe = _safe(i, "forwardPE", float("nan"))
        forward_eps = _safe(i, "forwardEps", float("nan"))

        lines = [
            "**Source provenance:** key snapshot numbers (price, market cap, P/E, forward P/E, EPS, margin, dividend yield) are generated from the yfinance snapshot used by this report.",
            "**Interpretation rule:** a low forward P/E is only meaningful if the earnings embedded in it are robust; in cyclicals, it can be a mechanical artefact of peak or trough earnings.",
        ]
        if self.market.has_template("index"):
            lines.append(
                "**Index lens:** read this as a benchmark series. Company fundamentals are not the decision frame; sector mix, macro sensitivity, and tradable proxy choice matter more than issuer-level disclosure."
            )
        if pd.notna(forward_eps):
            lines.append(
                f"**Forward EPS snapshot:** yfinance reports forward EPS of {self.units.eps(forward_eps).display_value} at a current price of {self._price(close)}; that is the raw input behind the forward P/E, not proof that earnings will actually print at that level."
            )
        if pd.notna(pe) and pd.notna(fpe) and pe > 0 and fpe > 0 and abs(pe - fpe) / pe > 0.5:
            lines.append(
                f"**TTM vs forward gap:** TTM P/E ({pe:.1f}x) vs forward P/E ({fpe:.1f}x) is wide enough to demand a cycle check, a margin bridge, and a sensitivity check before anyone calls the stock cheap."
            )
        if pd.notna(fpe) and fpe > 0:
            scenario_rows = [
                ["Bear", "EPS -20%", f"{(fpe / 0.8):.1f}x", "Earnings disappoint / cycle normalises"],
                ["Base", "EPS flat", f"{fpe:.1f}x", "Consensus-like continuation"],
                ["Bull", "EPS +20%", f"{(fpe / 1.2):.1f}x", "Supply / pricing / mix surprise"],
            ]
            lines.append(
                "\n\n"
                + _sub(
                    "Illustrative Forward P/E Sensitivity",
                    _table(["Scenario", "EPS Shock", "Implied Forward P/E", "Interpretation"], scenario_rows)
                )
            )
        return _section("1b", "Valuation Context & Data Quality", "\n\n".join(lines))

    def _banking_lens(self) -> str:
        if not (self.market.has_template("uk_bank") or self.market.has_template("us_bank")):
            return ""

        i = self.info
        rows = [
            ["RoTE / ROE", self._percent(_safe(i, "returnOnEquity", None), metric_name="return_on_equity"), "Proxy from yfinance; primary source should be annual report / results presentation."],
            ["P/TBV", self.units.unitless(_safe(i, 'priceToBook', float('nan')), decimals=2, unit="x", metric_name="P/TBV").display_value if pd.notna(_safe(i, 'priceToBook', float('nan'))) else "Missing", "Use tangible book from the bank's financial statements."],
            ["Net interest margin", self._percent(_safe(i, "netInterestMargin", None), metric_name="net_interest_margin"), "Usually primary-source only."],
            ["Cost-income ratio", self._percent(_safe(i, "costIncomeRatio", None), metric_name="cost_income_ratio"), "Often reported in results decks / annual report."],
            ["Impairment charge / provisions", self._money_large(_safe(i, "impairmentCharge", None), metric_name="impairment_charge"), "Needs primary disclosures; not reliably covered by yfinance."],
            ["Loan growth", self._percent(_safe(i, "loanGrowth", None), metric_name="loan_growth"), "Typically from management commentary."],
            ["Deposit beta", self._percent(_safe(i, "depositBeta", None), metric_name="deposit_beta"), "Usually disclosed in investor materials."],
            ["Capital return coverage", self._percent(_safe(i, "capitalReturnCoverage", None), metric_name="capital_return_coverage"), "Primary-source disclosure expected."],
            ["Dividend payout ratio", self._percent(_safe(i, "payoutRatio", None), metric_name="payout_ratio"), "From annual report / results presentation."],
            ["Buyback size", self._money_large(_safe(i, "buybackSize", None), metric_name="buyback_size"), "Primary-source expected."],
            ["Regulatory capital buffer", self._percent(_safe(i, "regulatoryCapitalBuffer", None), metric_name="regulatory_capital_buffer"), "Usually in Pillar 3 / capital update."],
        ]
        body = (
            "Bank names should not be judged on generic revenue / margin framing alone. "
            "The decision set needs capital, liquidity, credit and payout coverage.")
        return _section("1c", "Banking Lens", body + "\n\n" + _sub("Core Banking Metrics", _table(["Metric", "Value", "Source note"], rows)))

    def _fundamental_summary(self, fundamental: FundamentalEvidence | None) -> str:
        if fundamental is None:
            return _section("1a", "Fundamental Evidence Summary", "_No fundamental evidence bundle was available._")

        source_quality = summarize_fundamental_source_quality(fundamental) or {}
        rows = [
            ["Completeness score", f"{fundamental.completeness_score:.2f}"],
            ["Decisive claims allowed", "Yes" if fundamental.decisive_claims_allowed else "No"],
            ["Primary source share", f"{float(source_quality.get('primary_share', 0.0)):.2f}"],
            ["Source mix", source_quality.get("source_mix", "N/A")],
            ["Action strength cap", str(source_quality.get("action_strength_cap", "normal")).replace("_", " ").title()],
        ]
        body = _table(["Measure", "Value"], rows)
        covered = ", ".join(metric.name for metric in fundamental.metrics.values()) or "_No fundamental drivers were extracted._"
        body += "\n\n" + _sub("Covered Drivers", covered)
        if fundamental.missing_drivers:
            body += "\n\n" + _sub("Missing Drivers", ", ".join(fundamental.missing_drivers))
        warning = source_quality.get("warning")
        if warning:
            body += "\n\n" + _sub(
                "Source-Quality Caution",
                (
                    f"{warning}\n\n"
                    "Interpretation rule: when a report relies mostly on secondary or computed data, "
                    "treat completeness, confidence, and final action strength as capped until more primary disclosure is available."
                ),
            )
        return _section("1a", "Fundamental Evidence Summary", body)
