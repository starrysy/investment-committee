from __future__ import annotations

from typing import Any

from committee._util import coerce_float as _coerce_float
from committee.evidence.freshness import _period_alignment_diagnostic
from committee.evidence.models import (
    _FUNDAMENTAL_DRIVER_KEYS,
    _INDEX_DRIVER_KEYS,
    EvidenceBundle,
    EvidenceItem,
    EvidenceSourceType,
    FundamentalEvidence,
    FundamentalMetric,
    FundamentalMetricStatus,
    _coerce_percent_like_value,
    _fundamental_metric_source_quality,
    _item_has_value,
    _summarize_fundamental_source_quality,
    normalize_asset_type,
)

_PRIMARY_FUNDAMENTAL_SOURCE_TYPES: frozenset[EvidenceSourceType] = frozenset(
    {"sec_filing", "sec_companyfacts", "company_ir"}
)

_FUNDAMENTAL_BASE_WEIGHTS: dict[str, float] = {
    "revenue_history": 1.0,
    "revenue_growth": 1.0,
    "gross_margin": 1.0,
    "operating_margin": 1.0,
    "net_margin": 1.0,
    "dividend_yield": 0.75,
    "eps_history": 1.0,
    "free_cash_flow": 1.0,
    "capex": 0.75,
    "cash_and_debt": 1.0,
    "share_count": 0.75,
    "share_dilution": 0.75,
    "inventory": 1.0,
    "customer_concentration": 1.0,
    "segment_revenue": 1.0,
    "segment_margin": 1.0,
}

_INDEX_BASE_WEIGHTS: dict[str, float] = {
    "index_pe": 1.0,
    "index_forward_pe": 1.0,
    "index_dividend_yield": 0.5,
    "top_holdings_concentration": 1.0,
    "sector_concentration": 0.75,
    "proxy_aum": 0.5,
    "proxy_expense_ratio": 0.75,
}

_MARGIN_VALIDATION_ALLOWLIST: frozenset[str] = frozenset()


class FundamentalEvidenceBuilder:
    """Build a structured fundamental evidence snapshot from an EvidenceBundle.

    The initial implementation only consumes evidence that already exists in the
    shared bundle and preserves its provenance. That gives the rest of the
    pipeline a stable shape to depend on while the metric extraction logic is
    expanded in later tasks.
    """

    _SOURCE_PRIORITY: tuple[EvidenceSourceType, ...] = (
        "sec_filing",
        "company_ir",
        "yfinance",
        "computed",
        "inferred",
        "missing",
    )

    def __init__(self, bundle: EvidenceBundle):
        self.bundle = bundle
        self.asset_subtype = normalize_asset_type(bundle.asset.asset_type, bundle.asset.asset_templates)

    def build(self) -> FundamentalEvidence:
        scoring_subtype = self._completeness_subtype()
        driver_keys = self._completeness_driver_keys(scoring_subtype)
        driver_weights = self._completeness_driver_weights(scoring_subtype, driver_keys)
        critical_drivers = self._completeness_critical_drivers(scoring_subtype)
        metrics: dict[str, FundamentalMetric] = {}
        segment_metrics: dict[str, list[FundamentalMetric]] = {}
        missing: list[str] = []

        for driver, candidates in driver_keys.items():
            item = self._pick_item(candidates)
            if item is None:
                missing.append(driver)
                continue

            metric = self._make_metric(driver, item)
            if metric is None:
                missing.append(driver)
                continue

            metrics[driver] = metric
            if isinstance(item.value, dict):
                expanded = self._expand_segment_metrics(driver, item)
                if expanded:
                    segment_metrics[driver] = expanded
                    self._apply_segment_validation(metric, expanded)

        present_weight = sum(driver_weights.get(driver, 1.0) for driver in metrics)
        total_weight = sum(driver_weights.values())
        source_quality_weight = sum(
            driver_weights.get(driver, 1.0) * _fundamental_metric_source_quality(metric.source_type)
            for driver, metric in metrics.items()
        )
        completeness_score = (source_quality_weight / total_weight) if total_weight else 0.0
        primary_weight = sum(driver_weights.get(driver, 1.0) for driver, metric in metrics.items() if metric.is_primary_source)
        primary_share = (primary_weight / present_weight) if present_weight else 0.0
        if present_weight and primary_share == 0.0:
            completeness_score = min(completeness_score, 0.65)
        elif present_weight and primary_share < 0.5:
            completeness_score = min(completeness_score, 0.8)
        has_non_valid_metrics = any(
            metric.validation_status != "valid"
            for metric in metrics.values()
        ) or any(
            segment_metric.validation_status != "valid"
            for segment_list in segment_metrics.values()
            for segment_metric in segment_list
        )
        has_primary_source_metrics = any(metric.is_primary_source for metric in metrics.values()) or any(
            segment_metric.is_primary_source
            for segment_list in segment_metrics.values()
            for segment_metric in segment_list
        )
        source_quality = _summarize_fundamental_source_quality(
            [
                *metrics.values(),
                *(segment_metric for segment_list in segment_metrics.values() for segment_metric in segment_list),
            ]
        )
        missing_primary_disclosure = any(
            driver not in metrics or not metrics[driver].is_primary_source
            for driver in critical_drivers
        )
        if source_quality.get("warning"):
            # Low primary-source share should also soften the final action strength.
            completeness_score = min(completeness_score, 0.74)
        if missing_primary_disclosure:
            # A core driver without primary disclosure should not look fully complete.
            completeness_score = min(completeness_score, 0.74)
        completeness_score = round(completeness_score, 2)
        decisive_claims_allowed = (
            completeness_score >= 0.75
            and not any(driver in missing for driver in critical_drivers)
            and not has_non_valid_metrics
            and has_primary_source_metrics
            and not source_quality.get("warning")
        )
        action_strength_cap = (
            source_quality.get("action_strength_cap", "starter_only")
            if (source_quality.get("warning") or not decisive_claims_allowed)
            else "normal"
        )

        return FundamentalEvidence(
            ticker=self.bundle.asset.ticker.upper(),
            asset_subtype=self.asset_subtype,
            metrics=metrics,
            segment_metrics=segment_metrics,
            missing_drivers=missing,
            completeness_score=completeness_score,
            decisive_claims_allowed=decisive_claims_allowed,
            action_strength_cap=action_strength_cap,
        )

    def _completeness_subtype(self) -> str:
        return self.asset_subtype

    def _completeness_driver_keys(self, subtype: str) -> dict[str, tuple[str, ...]]:
        if subtype == "index":
            return dict(_INDEX_DRIVER_KEYS)
        return dict(_FUNDAMENTAL_DRIVER_KEYS)

    def _completeness_driver_weights(self, subtype: str, driver_keys: dict[str, tuple[str, ...]]) -> dict[str, float]:
        base = _INDEX_BASE_WEIGHTS if subtype == "index" else _FUNDAMENTAL_BASE_WEIGHTS
        return {driver: base.get(driver, 1.0) for driver in driver_keys}

    def _completeness_critical_drivers(self, subtype: str) -> tuple[str, ...]:
        if subtype == "index":
            return ("top_holdings_concentration", "index_pe")
        return ("customer_concentration",)

    def _pick_item(self, candidates: tuple[str, ...]) -> EvidenceItem | None:
        buckets = (self.bundle.sec, self.bundle.qual, self.bundle.quant, self.bundle.portfolio)
        for candidate in candidates:
            for bucket in buckets:
                item = bucket.get(candidate)
                if _item_has_value(item):
                    return item
        return None

    @staticmethod
    def _unique_preserve_order(values: list[str] | tuple[str, ...] | None) -> list[str]:
        seen: list[str] = []
        for value in values or ():
            if value and value not in seen:
                seen.append(value)
        return seen

    def _diagnose_metric(
        self,
        name: str,
        item: EvidenceItem,
        warnings: list[str],
        validation_status: FundamentalMetricStatus,
    ) -> tuple[str | None, str | None]:
        raw_inputs = item.raw_inputs or {}
        missing_inputs = [key for key, value in raw_inputs.items() if value is None]
        if missing_inputs:
            return (
                "missing input",
                f"Missing input(s): {', '.join(sorted(missing_inputs))}.",
            )

        diagnostic_category, diagnostic_reason = _period_alignment_diagnostic(item.source_periods)
        if diagnostic_category is not None:
            return diagnostic_category, diagnostic_reason

        if validation_status == "valid":
            return None, None

        source_types = self._unique_preserve_order(item.source_types or [item.source_type])
        if len(source_types) > 1:
            return (
                "provider ambiguity",
                f"Inputs mix source types: {', '.join(source_types)}.",
            )

        warning_blob = " ".join(warnings).lower()
        value = item.value
        if "margin" in name and validation_status == "invalid":
            if "margin outside the -100% to +100% range" in warning_blob:
                return (
                    "unit issue",
                    "Margin is outside the normal percentage range, which usually means a unit mismatch or wrong-row extraction.",
                )
            return (
                "wrong row",
                "The derived margin is extreme even though the inputs are from one period, which suggests the wrong statement row may have been used.",
            )

        if name == "dividend_yield":
            if any("dividend yield above" in warning for warning in warnings):
                return (
                    "unit issue",
                    "Dividend yield is unusually high for a percentage field and may be scaled or sourced incorrectly.",
                )

        if isinstance(value, (int, float)) and validation_status == "invalid":
            return (
                "unknown",
                "The available provenance does not isolate a more specific root cause.",
            )

        return (
            "suspect_unknown_cause",
            "The available provenance does not isolate a more specific root cause.",
        )

    def _make_metric(self, name: str, item: EvidenceItem) -> FundamentalMetric | None:
        value = item.value
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, (list, tuple, set, dict)) and not value:
            return None

        warnings, validation_status = self._validate_metric(
            name,
            value,
            item.source_type,
            item.source_count,
            item.key,
        )
        diagnostic_category, diagnostic_reason = self._diagnose_metric(name, item, warnings, validation_status)

        return FundamentalMetric(
            name=name,
            value=value,
            unit=None,
            period=item.as_of,
            source_type=item.source_type,
            source_count=item.source_count,
            source_name=item.source,
            as_of=item.as_of,
            confidence=item.confidence,
            is_primary_source=item.source_type in _PRIMARY_FUNDAMENTAL_SOURCE_TYPES,
            validation_status=validation_status,
            warnings=warnings,
            formula=item.formula,
            raw_inputs=item.raw_inputs,
            source_periods=item.source_periods,
            source_types=item.source_types,
            diagnostic_category=diagnostic_category,
            diagnostic_reason=diagnostic_reason,
        )

    def _expand_segment_metrics(self, name: str, item: EvidenceItem) -> list[FundamentalMetric]:
        if not isinstance(item.value, dict):
            return []

        metrics: list[FundamentalMetric] = []
        for segment, raw_value in item.value.items():
            if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
                continue
            warnings, validation_status = self._validate_metric(
                f"{name}:{segment}",
                raw_value,
                item.source_type,
                item.source_count,
                item.key,
            )
            diagnostic_category, diagnostic_reason = self._diagnose_metric(
                f"{name}:{segment}",
                item,
                warnings,
                validation_status,
            )
            metrics.append(
                FundamentalMetric(
                    name=f"{name}:{segment}",
                    value=raw_value,
                    unit=None,
                    period=item.as_of,
                    source_type=item.source_type,
                    source_count=item.source_count,
                    source_name=item.source,
                    as_of=item.as_of,
                    confidence=item.confidence,
                    is_primary_source=item.source_type in _PRIMARY_FUNDAMENTAL_SOURCE_TYPES,
                    validation_status=validation_status,
                    warnings=self._segment_metric_warnings(name, segment, raw_value, item.source_type),
                    formula=item.formula,
                    raw_inputs=item.raw_inputs,
                    source_periods=item.source_periods,
                    source_types=item.source_types,
                    diagnostic_category=diagnostic_category,
                    diagnostic_reason=diagnostic_reason,
                )
            )
        return metrics

    def _validate_metric(
        self,
        name: str,
        value: Any,
        source_type: EvidenceSourceType,
        source_count: int | None = None,
        source_key: str | None = None,
    ) -> tuple[list[str], FundamentalMetricStatus]:
        warnings: list[str] = []
        validation_status: FundamentalMetricStatus = "valid"

        if source_type in {"computed", "inferred"}:
            warnings.append("non-primary source")

        if name == "forward_eps" or source_key == "forward_eps":
            if (source_count or 1) < 2:
                warnings.append("forward EPS requires 2+ independent sources")
                validation_status = "suspect"

        if "margin" in name and name not in _MARGIN_VALIDATION_ALLOWLIST:
            raw_margin_value = _coerce_float(value)
            if source_type == "computed" and raw_margin_value is not None:
                if not -1 <= raw_margin_value <= 1:
                    warnings.append("margin outside the -100% to +100% range")
                    validation_status = "invalid"
            else:
                margin_value = _coerce_percent_like_value(value)
                if margin_value is not None and not -100 <= margin_value <= 100:
                    warnings.append("margin outside the -100% to +100% range")
                    validation_status = "invalid"
        elif name == "dividend_yield" and source_type not in _PRIMARY_FUNDAMENTAL_SOURCE_TYPES:
            dividend_yield_value = _coerce_percent_like_value(value)
            if dividend_yield_value is not None:
                if dividend_yield_value > 25:
                    warnings.append("dividend yield above 25% should be treated as invalid")
                    validation_status = "invalid"
                elif dividend_yield_value > 15:
                    warnings.append("dividend yield above 15% should be treated as suspect")
                    validation_status = "suspect"

        return warnings, validation_status

    def _segment_metric_warnings(
        self,
        name: str,
        segment: str,
        value: Any,
        source_type: EvidenceSourceType,
    ) -> list[str]:
        warnings, validation_status = self._validate_metric(f"{name}:{segment}", value, source_type)
        warnings.append("segment-level value")
        if validation_status != "valid":
            warnings.append(f"segment-level metric {validation_status}")
        return warnings

    def _apply_segment_validation(
        self,
        metric: FundamentalMetric,
        segment_metrics: list[FundamentalMetric],
    ) -> None:
        if not segment_metrics:
            return

        statuses = {segment_metric.validation_status for segment_metric in segment_metrics}
        if "invalid" in statuses:
            metric.validation_status = "invalid"
        elif "suspect" in statuses and metric.validation_status == "valid":
            metric.validation_status = "suspect"

        segment_warnings = {warning for segment_metric in segment_metrics for warning in segment_metric.warnings}
        for warning in sorted(segment_warnings):
            if warning not in metric.warnings:
                metric.warnings.append(warning)
