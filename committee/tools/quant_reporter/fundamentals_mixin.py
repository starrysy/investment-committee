"""Fundamental evidence extraction and summary sections."""
from __future__ import annotations

from typing import Any

import pandas as pd

from committee.asset_routing import resolve_tradable_proxy_resolution
from committee.evidence import FundamentalEvidence, make_evidence_item, summarize_fundamental_source_quality
from committee.tools.quant_reporter.formatting import _d, _pct, _safe, _section, _sub, _table


class _FundamentalsMixin:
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

    @staticmethod
    def _numeric_value(value: Any) -> float | None:
        try:
            if value is None or pd.isna(value):
                return None
        except Exception:
            if value is None:
                return None
        try:
            amount = float(value)
        except Exception:
            return None
        if pd.isna(amount):
            return None
        return amount

    def _statement_frame(self, *names: str) -> pd.DataFrame | None:
        for name in names:
            try:
                frame = getattr(self.t, name, None)
            except Exception:
                continue
            if isinstance(frame, pd.DataFrame) and not frame.empty:
                return frame
        return None

    def _statement_frame_with_source(self, *names: str) -> tuple[pd.DataFrame | None, str, str]:
        for name in names:
            try:
                frame = getattr(self.t, name, None)
            except Exception:
                continue
            if not isinstance(frame, pd.DataFrame) or frame.empty:
                continue
            if name.startswith("quarterly_"):
                return frame, "SEC EDGAR 10-Q", "sec_filing"
            return frame, "yfinance financial statements", "yfinance"
        return None, "yfinance financial statements", "yfinance"

    @staticmethod
    def _find_statement_row(frame: pd.DataFrame | None, needles: tuple[str, ...]) -> pd.Series | None:
        if frame is None or frame.empty:
            return None
        for index in frame.index:
            label = str(index).lower()
            if any(needle in label for needle in needles):
                row = frame.loc[index]
                if isinstance(row, pd.DataFrame):
                    row = row.iloc[0]
                if isinstance(row, pd.Series):
                    return row
        return None

    def _statement_history(
        self,
        frame: pd.DataFrame | None,
        needles: tuple[str, ...],
        *,
        limit: int = 4,
    ) -> list[dict[str, Any]]:
        row = self._find_statement_row(frame, needles)
        if row is None or frame is None or frame.empty:
            return []

        points: list[dict[str, Any]] = []
        for column in list(frame.columns)[:limit]:
            value = self._numeric_value(row.get(column))
            if value is None:
                continue
            points.append(
                {
                    "period": _d(column),
                    "value": value,
                }
            )
        return points

    def _pick_period_value(
        self,
        frame: pd.DataFrame | None,
        needles: tuple[str, ...],
    ) -> tuple[float | None, str | None]:
        history = self._statement_history(frame, needles, limit=1)
        if not history:
            return None, None
        return history[0]["value"], history[0]["period"]

    def _growth_from_history(self, history: list[dict[str, Any]]) -> float | None:
        if len(history) < 2:
            return None
        current = self._numeric_value(history[0].get("value"))
        previous = self._numeric_value(history[1].get("value"))
        if current is None or previous in (None, 0):
            return None
        return (current - previous) / abs(previous)

    def _extract_fundamental_items(self) -> dict[str, Any]:
        income_frame, income_source_prefix, income_source_type = self._statement_frame_with_source("quarterly_income_stmt", "income_stmt")
        balance_frame, balance_source_prefix, balance_source_type = self._statement_frame_with_source("quarterly_balance_sheet", "balance_sheet")
        cashflow_frame, cashflow_source_prefix, cashflow_source_type = self._statement_frame_with_source("quarterly_cashflow", "cashflow")

        if income_frame is None:
            income_frame = pd.DataFrame()
        if balance_frame is None:
            balance_frame = pd.DataFrame()
        if cashflow_frame is None:
            cashflow_frame = pd.DataFrame()

        fundamental: dict[str, Any] = {}
        as_of = None
        income_source_name = income_source_prefix
        balance_source_name = balance_source_prefix
        cashflow_source_name = cashflow_source_prefix

        revenue_history = self._statement_history(income_frame, ("total revenue", "revenue"), limit=4)
        if not revenue_history:
            revenue_value = self._numeric_value(_safe(self.info, "totalRevenue", None))
            if revenue_value is not None:
                revenue_history = [{"period": "latest", "value": revenue_value}]
        if revenue_history:
            as_of = revenue_history[0]["period"]
            fundamental["revenue_history"] = make_evidence_item(
                "revenue_history",
                revenue_history,
                income_source_name,
                income_source_type,
                confidence=0.94 if len(revenue_history) > 1 else 0.9,
                as_of=as_of,
            )
            growth = self._growth_from_history(revenue_history)
            if growth is None:
                growth = self._numeric_value(_safe(self.info, "revenueGrowth", _safe(self.info, "revenueGrowthPct", None)))
            if growth is not None:
                growth_source_name = f"computed from {income_source_name}"
                fundamental["revenue_growth"] = make_evidence_item(
                    "revenue_growth",
                    growth,
                    growth_source_name,
                    "computed",
                    confidence=0.88,
                    as_of=as_of,
                    formula="revenue_growth = (current_revenue - previous_revenue) / abs(previous_revenue)",
                    raw_inputs={
                        "current_revenue": self._numeric_value(revenue_history[0].get("value")),
                        "previous_revenue": self._numeric_value(revenue_history[1].get("value")) if len(revenue_history) > 1 else None,
                    },
                    source_periods=self._periods(
                        str(revenue_history[0].get("period")) if revenue_history[0].get("period") else None,
                        str(revenue_history[1].get("period")) if len(revenue_history) > 1 and revenue_history[1].get("period") else None,
                    ),
                    source_types=self._source_types(income_source_type),
                )

        eps_history = self._statement_history(income_frame, ("diluted eps", "eps"), limit=4)
        if not eps_history:
            eps_value = self._numeric_value(_safe(self.info, "trailingEps", None))
            if eps_value is not None:
                eps_history = [{"period": "latest", "value": eps_value}]
        if eps_history:
            fundamental["eps_history"] = make_evidence_item(
                "eps_history",
                eps_history,
                income_source_name,
                income_source_type,
                confidence=0.9,
                as_of=eps_history[0]["period"],
            )

        gross_profit = self._pick_period_value(income_frame, ("gross profit",))
        operating_income = self._pick_period_value(income_frame, ("operating income",))
        net_income = self._pick_period_value(income_frame, ("net income",))
        revenue = self._pick_period_value(income_frame, ("total revenue", "revenue"))
        if revenue[0] is None:
            revenue = (self._numeric_value(_safe(self.info, "totalRevenue", None)), "latest")

        if revenue[0] not in (None, 0):
            if gross_profit[0] is not None:
                fundamental["gross_margin"] = make_evidence_item(
                    "gross_margin",
                    gross_profit[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=gross_profit[1] or revenue[1],
                    formula="gross_margin = gross_profit / revenue",
                    raw_inputs={"gross_profit": gross_profit[0], "revenue": revenue[0]},
                    source_periods=self._periods(gross_profit[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )
            if operating_income[0] is not None:
                fundamental["operating_margin"] = make_evidence_item(
                    "operating_margin",
                    operating_income[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=operating_income[1] or revenue[1],
                    formula="operating_margin = operating_income / revenue",
                    raw_inputs={"operating_income": operating_income[0], "revenue": revenue[0]},
                    source_periods=self._periods(operating_income[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )
            if net_income[0] is not None:
                fundamental["net_margin"] = make_evidence_item(
                    "net_margin",
                    net_income[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=net_income[1] or revenue[1],
                    formula="net_margin = net_income / revenue",
                    raw_inputs={"net_income": net_income[0], "revenue": revenue[0]},
                    source_periods=self._periods(net_income[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )

        operating_cashflow = self._pick_period_value(
            cashflow_frame,
            ("total cash from operating activities", "operating cash flow", "cash from operating activities"),
        )
        capex = self._pick_period_value(cashflow_frame, ("capital expenditure", "capital expenditures"))
        if capex[0] is None:
            capex = (self._numeric_value(_safe(self.info, "capitalExpenditure", _safe(self.info, "capex", None))), "latest")
        if capex[0] is not None:
            fundamental["capex"] = make_evidence_item(
                "capex",
                capex[0],
                cashflow_source_name,
                cashflow_source_type,
                confidence=0.88,
                as_of=capex[1],
            )
        if operating_cashflow[0] is not None or capex[0] is not None:
            fcf_value = (operating_cashflow[0] or 0.0) + (capex[0] or 0.0)
            fundamental["free_cash_flow"] = make_evidence_item(
                "free_cash_flow",
                fcf_value,
                "computed",
                "computed",
                confidence=0.88,
                as_of=operating_cashflow[1] or capex[1],
                formula="free_cash_flow = operating_cash_flow + capex",
                raw_inputs={
                    "operating_cash_flow": operating_cashflow[0],
                    "capex": capex[0],
                },
                source_periods=self._periods(operating_cashflow[1], capex[1]),
                source_types=self._source_types(cashflow_source_type),
            )

        cash_value = self._pick_period_value(
            balance_frame,
            (
                "cash and cash equivalents",
                "cash and short term investments",
                "cash cash equivalents and short term investments",
            ),
        )
        debt_value = self._pick_period_value(
            balance_frame,
            (
                "total debt",
                "long term debt",
                "short long term debt",
                "short term debt",
            ),
        )
        if cash_value[0] is None:
            cash_value = (self._numeric_value(_safe(self.info, "totalCash", None)), "latest")
        if debt_value[0] is None:
            debt_value = (self._numeric_value(_safe(self.info, "totalDebt", None)), "latest")
        cash_and_debt: list[dict[str, Any]] = []
        if cash_value[0] is not None:
            cash_and_debt.append({"label": "cash", "period": cash_value[1], "value": cash_value[0]})
        if debt_value[0] is not None:
            cash_and_debt.append({"label": "debt", "period": debt_value[1], "value": debt_value[0]})
        if cash_and_debt:
            fundamental["cash_and_debt"] = make_evidence_item(
                "cash_and_debt",
                cash_and_debt,
                balance_source_name,
                balance_source_type,
                confidence=0.88,
                as_of=cash_value[1] or debt_value[1],
            )

        share_history = self._statement_history(
            income_frame,
            ("diluted average shares", "weighted average shares", "basic average shares"),
            limit=4,
        )
        share_basis = None
        for needle in ("diluted average shares", "weighted average shares", "basic average shares"):
            if any(needle in str(index).lower() for index in income_frame.index):
                share_basis = needle
                break
        if not share_history:
            share_value = self._numeric_value(_safe(self.info, "sharesOutstanding", _safe(self.info, "impliedSharesOutstanding", None)))
            if share_value is not None:
                share_history = [{"period": "latest", "value": share_value}]
        if share_history:
            if share_basis:
                share_history = [{**point, "basis": share_basis} for point in share_history]
            fundamental["share_count"] = make_evidence_item(
                "share_count",
                share_history,
                income_source_name,
                income_source_type,
                confidence=0.87,
                as_of=share_history[0]["period"],
            )
            if len(share_history) >= 2:
                current = self._numeric_value(share_history[0].get("value"))
                previous = self._numeric_value(share_history[1].get("value"))
                if current is not None and previous not in (None, 0):
                    dilution = (current - previous) / abs(previous)
                    fundamental["share_dilution"] = make_evidence_item(
                        "share_dilution",
                        {
                            "basis": share_basis or "shares outstanding",
                            "from_period": share_history[1].get("period"),
                            "to_period": share_history[0].get("period"),
                            "previous_shares": previous,
                            "current_shares": current,
                            "absolute_change": current - previous,
                            "percent_change": dilution,
                            "direction": "dilution" if current > previous else ("reduction" if current < previous else "flat"),
                        },
                        "computed",
                        "computed",
                        confidence=0.86,
                        as_of=share_history[0]["period"],
                        formula="share_dilution = (current_shares - previous_shares) / abs(previous_shares)",
                        raw_inputs={
                            "current_shares": current,
                            "previous_shares": previous,
                        },
                        source_periods=self._periods(
                            str(share_history[0].get("period")) if share_history[0].get("period") else None,
                            str(share_history[1].get("period")) if share_history[1].get("period") else None,
                        ),
                        source_types=self._source_types(income_source_type),
                    )
            elif len(share_history) >= 2:
                share_dilution = self._growth_from_history(share_history)
                if share_dilution is not None:
                    fundamental["share_dilution"] = make_evidence_item(
                        "share_dilution",
                        share_dilution,
                        "computed",
                        "computed",
                        confidence=0.86,
                        as_of=share_history[0]["period"],
                        formula="share_dilution = (current_shares - previous_shares) / abs(previous_shares)",
                        raw_inputs={
                            "current_shares": self._numeric_value(share_history[0].get("value")),
                            "previous_shares": self._numeric_value(share_history[1].get("value")),
                        },
                        source_periods=self._periods(
                            str(share_history[0].get("period")) if share_history[0].get("period") else None,
                            str(share_history[1].get("period")) if share_history[1].get("period") else None,
                        ),
                        source_types=self._source_types(income_source_type),
                    )

        inventory_history = self._statement_history(
            balance_frame,
            ("inventory",),
            limit=1,
        )
        if not inventory_history:
            inventory_value = self._numeric_value(_safe(self.info, "inventory", None))
            if inventory_value is not None:
                inventory_history = [{"period": "latest", "value": inventory_value}]
        if inventory_history:
            fundamental["inventory"] = make_evidence_item(
                "inventory",
                inventory_history[0]["value"],
                balance_source_name,
                balance_source_type,
                confidence=0.88,
                as_of=inventory_history[0]["period"],
            )

        customer_concentration = _safe(
            self.info,
            "customerConcentration",
            _safe(
                self.info,
                "customer_concentration",
                _safe(self.info, "majorCustomers", _safe(self.info, "customerMix", _safe(self.info, "topCustomers", None))),
            ),
        )
        if customer_concentration is not None:
            fundamental["customer_concentration"] = make_evidence_item(
                "customer_concentration",
                customer_concentration,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        segment_revenue = _safe(
            self.info,
            "segmentRevenue",
            _safe(self.info, "segment_revenue", _safe(self.info, "segments", _safe(self.info, "operatingSegments", None))),
        )
        if segment_revenue is not None:
            fundamental["segment_revenue"] = make_evidence_item(
                "segment_revenue",
                segment_revenue,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        segment_margin = _safe(
            self.info,
            "segmentMargin",
            _safe(self.info, "segment_margin", _safe(self.info, "segmentMargins", None)),
        )
        if segment_margin is not None:
            fundamental["segment_margin"] = make_evidence_item(
                "segment_margin",
                segment_margin,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        return fundamental
