"""Per-instance value/number formatting for the quant report (render layer)."""
from __future__ import annotations

from typing import Any

from committee.tools.quant_reporter.formatting import _safe


class _FormatRenderMixin:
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
