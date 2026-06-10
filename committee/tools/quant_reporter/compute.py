"""Compute + model helpers for the quant report (fundamentals extraction, statement frames, asset/source metadata)."""
from __future__ import annotations

from typing import Any

import pandas as pd

from committee.asset_routing import resolve_asset_routing
from committee.evidence import ResolvedAsset, make_evidence_item
from committee.tools.quant_reporter.formatting import _d, _safe


class _ComputeMixin:
    def _asset(self) -> ResolvedAsset:
        routing = resolve_asset_routing(self.ticker, self.info)
        return ResolvedAsset(
            ticker=self.ticker,
            display_name=str(_safe(self.info, "longName", _safe(self.info, "shortName", self.ticker))),
            asset_type=routing.primary_template,
            asset_templates=routing.asset_templates,
            exchange=str(_safe(self.info, "exchange", "")),
            currency=self.market.reporting_currency,
            country=str(_safe(self.info, "country", "")),
            sector=str(_safe(self.info, "sector", "")),
            industry=str(_safe(self.info, "industry", "")),
        )

    @staticmethod
    def _source_types(*types: str | None) -> list[str]:
        seen: list[str] = []
        for source_type in types:
            if not source_type:
                continue
            if source_type not in seen:
                seen.append(source_type)
        return seen

    @staticmethod
    def _periods(*periods: str | None) -> list[str]:
        return [period for period in periods if period]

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
