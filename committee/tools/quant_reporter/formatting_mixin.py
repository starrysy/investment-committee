"""Per-instance value/display formatting for the quant report."""
from __future__ import annotations

from typing import Any

from committee.asset_routing import resolve_asset_routing
from committee.evidence import ResolvedAsset
from committee.tools.quant_reporter.formatting import _safe


class _FormattingMixin:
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

    def _price(self, value: Any, decimals: int = 2) -> str:
        return self.units.price(value, decimals=decimals).display_value

    def _money(self, value: Any, decimals: int = 2, *, metric_name: str = "money", allow_negative: bool = True) -> str:
        return self.units.money(value, decimals=decimals, metric_name=metric_name, allow_negative=allow_negative).display_value

    def _money_large(self, value: Any, decimals: int = 2, *, metric_name: str = "money", allow_negative: bool = True) -> str:
        return self.units.money(
            value,
            decimals=decimals,
            large=True,
            metric_name=metric_name,
            allow_negative=allow_negative,
        ).display_value

    def _percent(self, value: Any, decimals: int = 2, *, metric_name: str = "percent") -> str:
        return self.units.percent(value, decimals=decimals, metric_name=metric_name).display_value

    def _normalized_display(self, metric: Any) -> str:
        display_value = getattr(metric, "display_value", None)
        if display_value is None:
            return str(metric)
        if str(display_value) == "Invalid":
            return "Invalid"
        return str(display_value)

    @staticmethod
    def _format_period_context(metric: Any) -> str:
        source_periods = getattr(metric, "source_periods", None)
        periods = []
        if isinstance(source_periods, list):
            periods = [str(period) for period in source_periods if period]
        if not periods:
            period = getattr(metric, "period", None)
            if period:
                periods = [str(period)]
        if len(set(periods)) <= 1:
            return ""

        unique_periods: list[str] = []
        for period in periods:
            if period not in unique_periods:
                unique_periods.append(period)
        if len(unique_periods) == 1:
            return f" ({unique_periods[0]})"
        return f" (Periods: {', '.join(unique_periods)})"

    def _dividend_yield(self, value: Any, decimals: int = 2) -> str:
        metric = self.units.dividend_yield(value, decimals=decimals)
        if metric.normalized_value is None:
            return metric.display_value
        if metric.normalized_value > 25:
            return "Invalid"
        if metric.normalized_value > 15:
            return f"Suspect ({metric.display_value})"
        return metric.display_value

    def _pe(self, value: Any, eps: Any = None, decimals: int = 1) -> str:
        return self.units.ratio(
            value,
            decimals=decimals,
            metric_name="pe",
            negative_reference=eps,
            negative_display="N/A (negative EPS)",
        ).display_value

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

    def _index_52week_display(self, key: str, value: Any) -> str:
        if not self.market.has_template("index"):
            return self._price(value)

        numeric = self._numeric_value(value)
        if numeric is None or numeric <= 0:
            return "Unreliable"

        current = self._numeric_value(_safe(self.info, "currentPrice", None))
        if key == "high" and current is not None and numeric < current:
            return "Unreliable"
        if key == "low" and current is not None and numeric > current:
            return "Unreliable"
        return self._price(value)
