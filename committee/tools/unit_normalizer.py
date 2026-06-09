from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from committee.market_metadata import MarketMetadata


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        amount = float(value)
    except Exception:
        return None
    if math.isnan(amount) or math.isinf(amount):
        return None
    return amount


def _percent_value(value: Any) -> float | None:
    amount = _coerce_float(value)
    if amount is None:
        return None
    if abs(amount) <= 1.5:
        amount *= 100
    return amount


def _is_negative(value: Any) -> bool:
    amount = _coerce_float(value)
    return bool(amount is not None and amount < 0)


def _friendly_metric_name(metric_name: str | None) -> str:
    if not metric_name:
        return ""
    return metric_name.replace("_", " ").strip()


@dataclass(frozen=True)
class NormalizedNumber:
    kind: str
    raw_value: float | None
    raw_unit: str
    normalized_value: float | None
    normalized_unit: str
    display_value: str
    unit: str = "unitless"
    currency: str | None = None
    source: str = "unit_normalizer"
    as_of: date | None = None
    confidence: float = 1.0
    warnings: list[str] = field(default_factory=list)
    flagged: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UnitNormalizer:
    """Normalize market numbers into raw, normalized, and display forms."""

    def __init__(self, market: MarketMetadata):
        self.market = market

    def normalize_metric(
        self,
        *,
        kind: str,
        value: Any,
        raw_unit: str,
        normalized_value: float | None,
        normalized_unit: str,
        display_value: str,
        unit: str,
        currency: str | None = None,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
        warnings: list[str] | None = None,
        flagged: bool = False,
        notes: str = "",
    ) -> NormalizedNumber:
        return NormalizedNumber(
            kind=kind,
            raw_value=_coerce_float(value),
            raw_unit=raw_unit,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            display_value=display_value,
            unit=unit,
            currency=currency,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings or [],
            flagged=flagged,
            notes=notes,
        )

    def _build(
        self,
        *,
        kind: str,
        value: Any,
        raw_unit: str,
        normalized_value: float | None,
        normalized_unit: str,
        display_value: str,
        unit: str,
        currency: str | None = None,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
        warnings: list[str] | None = None,
        flagged: bool = False,
        notes: str = "",
    ) -> NormalizedNumber:
        """Backward-compatible alias for the shared normalization path."""
        return self.normalize_metric(
            kind=kind,
            value=value,
            raw_unit=raw_unit,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            display_value=display_value,
            unit=unit,
            currency=currency,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings,
            flagged=flagged,
            notes=notes,
        )

    def price(
        self,
        value: Any,
        decimals: int = 2,
        *,
        raw_unit: str | None = None,
        metric_name: str = "price",
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        warnings: list[str] = []
        raw_value = _coerce_float(value)
        resolved_raw_unit = raw_unit or self.market.quote_currency or "unknown"
        friendly_name = _friendly_metric_name(metric_name).title() or "Price"
        if (
            raw_unit
            and self.market.quote_currency
            and raw_unit != self.market.quote_currency
            and raw_unit != self.market.reporting_currency
        ):
            warnings.append(
                f"{friendly_name} currency mismatch: raw unit {raw_unit} vs quote currency {self.market.quote_currency}."
            )
        if raw_value is None:
            warnings.append(f"{friendly_name} is missing.")
        elif raw_value < 0:
            warnings.append(f"{friendly_name} is negative.")
        normalized_value = self.market.scale_value(value)
        normalized_unit = self.market.reporting_currency
        display_value = self.market.format_price(value, decimals=decimals)
        return self.normalize_metric(
            kind="price",
            value=value,
            raw_unit=resolved_raw_unit,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            display_value=display_value,
            unit="share",
            currency=self.market.quote_currency or None,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings,
            flagged=bool(warnings),
        )

    def money(
        self,
        value: Any,
        decimals: int = 2,
        large: bool = False,
        *,
        metric_name: str = "money",
        raw_unit: str | None = None,
        allow_negative: bool = True,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        warnings: list[str] = []
        raw_value = _coerce_float(value)
        friendly_name = _friendly_metric_name(metric_name).title() or "Money"
        resolved_raw_unit = raw_unit or self.market.quote_currency or "unknown"
        if (
            raw_unit
            and self.market.quote_currency
            and raw_unit != self.market.quote_currency
            and raw_unit != self.market.reporting_currency
        ):
            warnings.append(
                f"{friendly_name} currency mismatch: raw unit {raw_unit} vs quote currency {self.market.quote_currency}."
            )
        if raw_value is None:
            warnings.append(f"{friendly_name} is missing.")
        elif not allow_negative and raw_value < 0:
            warnings.append(f"{friendly_name} is negative.")
        normalized_value = self.market.scale_value(value)
        normalized_unit = self.market.reporting_currency
        display_value = (
            self.market.format_large_money(value, decimals=decimals)
            if large
            else self.market.format_money(value, decimals=decimals)
        )
        return self.normalize_metric(
            kind="money",
            value=value,
            raw_unit=resolved_raw_unit,
            normalized_value=normalized_value,
            normalized_unit=normalized_unit,
            display_value=display_value,
            unit="currency",
            currency=resolved_raw_unit or None,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings,
        )

    def percent(
        self,
        value: Any,
        decimals: int = 2,
        *,
        metric_name: str = "percent",
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        warnings: list[str] = []
        raw_value = _coerce_float(value)
        normalized_value = _percent_value(value)
        raw_unit = "ratio" if raw_value is not None and abs(raw_value) <= 1.5 else "percent"
        friendly_name = _friendly_metric_name(metric_name).title() or "Percent"
        metric_label = _friendly_metric_name(metric_name).lower()
        display_value = self.market.format_percent(value, decimals=decimals)
        flagged = False
        if normalized_value is None:
            warnings.append(f"{friendly_name} is missing.")
        elif "margin" in metric_label and not -100 <= normalized_value <= 100:
            warnings.append("Margin outside the -100% to +100% range.")
            display_value = "Invalid"
            flagged = True
        elif metric_label == "dividend yield" and normalized_value > 25:
            warnings.append("Dividend yield above 25% should be treated as invalid.")
            flagged = True
        elif metric_label == "dividend yield" and normalized_value > 15:
            warnings.append("Dividend yield above 15% should be treated as suspect.")
            flagged = True
        elif normalized_value > 25 and metric_label in {"volatility", "var"}:
            warnings.append(f"{friendly_name} above 25% should be reviewed.")
        return self.normalize_metric(
            kind="percent",
            value=value,
            raw_unit=raw_unit,
            normalized_value=normalized_value,
            normalized_unit="percent",
            display_value=display_value,
            unit="percent",
            currency=None,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings,
            flagged=flagged or bool(normalized_value is not None and normalized_value > 100),
            notes="Dividend yield above 100% should be treated as a data-quality flag.",
        )

    def ratio(
        self,
        value: Any,
        decimals: int = 2,
        unit: str = "x",
        *,
        metric_name: str = "ratio",
        negative_reference: Any | None = None,
        negative_display: str = "N/A (negative EPS)",
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        raw_value = _coerce_float(value)
        warnings: list[str] = []
        display_value = "N/A" if raw_value is None else f"{raw_value:.{decimals}f}{unit}"
        if _is_negative(negative_reference):
            display_value = negative_display
            warnings.append("P/E is not meaningful when EPS is negative.")
        return self.normalize_metric(
            kind="ratio",
            value=value,
            raw_unit="unitless",
            normalized_value=raw_value,
            normalized_unit="unitless",
            display_value=display_value,
            unit=_friendly_metric_name(metric_name) or "ratio",
            currency=None,
            source=source,
            as_of=as_of,
            confidence=confidence,
            warnings=warnings,
            flagged=bool(warnings),
        )

    def market_cap(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.money(
            value,
            decimals=decimals,
            large=True,
            metric_name="market cap",
            allow_negative=False,
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def eps(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.money(
            value,
            decimals=decimals,
            metric_name="EPS",
            raw_unit=self.market.reporting_currency,
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def revenue(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.money(
            value,
            decimals=decimals,
            large=True,
            metric_name="revenue",
            raw_unit=self.market.reporting_currency,
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def analyst_target(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.price(
            value,
            decimals=decimals,
            metric_name="analyst target",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def profit_margin(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.percent(
            value,
            decimals=decimals,
            metric_name="profit margin",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def dividend_yield(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.percent(
            value,
            decimals=decimals,
            metric_name="dividend yield",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def volatility(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.percent(
            value,
            decimals=decimals,
            metric_name="volatility",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def var(
        self,
        value: Any,
        decimals: int = 2,
        *,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.percent(
            value,
            decimals=decimals,
            metric_name="VaR",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def valuation_multiple(
        self,
        value: Any,
        decimals: int = 2,
        *,
        negative_reference: Any | None = None,
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        return self.ratio(
            value,
            decimals=decimals,
            metric_name="P/E",
            negative_reference=negative_reference,
            negative_display="N/A (negative EPS)",
            source=source,
            as_of=as_of,
            confidence=confidence,
        )

    def unitless(
        self,
        value: Any,
        decimals: int = 2,
        unit: str = "",
        *,
        metric_name: str = "unitless",
        source: str = "unit_normalizer",
        as_of: date | None = None,
        confidence: float = 1.0,
    ) -> NormalizedNumber:
        raw_value = _coerce_float(value)
        return self.normalize_metric(
            kind="unitless",
            value=value,
            raw_unit="unitless",
            normalized_value=raw_value,
            normalized_unit="unitless",
            display_value="N/A" if raw_value is None else f"{raw_value:.{decimals}f}{unit}",
            unit=unit or "unitless",
            currency=None,
            source=source,
            as_of=as_of,
            confidence=confidence,
        )
