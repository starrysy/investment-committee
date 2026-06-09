from __future__ import annotations

import json
from datetime import date, timedelta
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from committee.asset_routing import resolve_asset_template


EvidenceSourceType = Literal[
    "market_data",
    "yfinance",
    "sec_filing",
    "company_ir",
    "news",
    "computed",
    "inferred",
    "missing",
]

EvidenceAuditTemplate = Literal[
    "stock",
    "etf",
    "index",
    "hk_stock",
    "adr",
    "uk_stock",
    "uk_bank",
    "us_bank",
    "semiconductor_ai_accelerator_platform",
    "semiconductor_memory_cyclical",
]
FundamentalMetricStatus = Literal["valid", "suspect", "invalid"]
DecisionPositionStatus = Literal["new_candidate", "existing_position", "unknown"]
_STOCK_LIKE_AUDIT_TEMPLATES = {
    "semiconductor_ai_accelerator_platform": "stock",
    "semiconductor_memory_cyclical": "stock",
}


def normalize_asset_type(
    asset_type: str,
    asset_templates: tuple[str, ...] | list[str] | None = None,
    position_status: DecisionPositionStatus | str | None = None,
) -> EvidenceAuditTemplate:
    raw = (asset_type or "").strip().lower()
    templates = tuple(str(template).strip().lower() for template in (asset_templates or ()) if str(template).strip())
    candidates = templates + (raw,)
    resolved_position_status = str(position_status or "").strip().lower()
    if resolved_position_status == "existing_position":
        for template in (
            "uk_bank",
            "uk_stock",
            "hk_stock",
            "us_bank",
            "adr",
            "semiconductor_ai_accelerator_platform",
            "semiconductor_memory_cyclical",
            "stock",
            "etf",
            "index",
        ):
            if template in candidates:
                return template  # type: ignore[return-value]
    for template in (
        "etf",
        "index",
        "uk_bank",
        "uk_stock",
        "hk_stock",
        "us_bank",
        "adr",
        "semiconductor_ai_accelerator_platform",
        "semiconductor_memory_cyclical",
        "stock",
    ):
        if template in candidates:
            return template  # type: ignore[return-value]
    if raw in {"etf", "fund"}:
        return "etf"
    if raw in {"index", "benchmark", "benchmark index", "market index"}:
        return "index"
    if raw in {"hk_stock", "hk", "hong_kong", "hong kong stock"}:
        return "hk_stock"
    if raw in {"uk_stock", "uk", "lse", "london", "london stock", "uk listed company"}:
        return "uk_stock"
    if raw in {"uk_bank", "bank_uk", "uk bank"}:
        return "uk_bank"
    if raw in {"us_bank", "bank_us", "us bank"}:
        return "us_bank"
    if raw in {"adr", "american depositary receipt", "american depositary share", "ads"}:
        return "adr"
    return "stock"


def infer_asset_type(
    ticker: str,
    info: dict[str, Any] | None = None,
) -> EvidenceAuditTemplate:
    return resolve_asset_template(ticker, info)  # shared router


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        amount = float(value)
    except Exception:
        return None
    if amount != amount or amount in {float("inf"), float("-inf")}:
        return None
    return amount


def _count_unique_sources(
    source_type: EvidenceSourceType,
    source_types: list[EvidenceSourceType] | None = None,
) -> int:
    unique_sources: list[EvidenceSourceType] = []
    for candidate in source_types or [source_type]:
        if candidate not in unique_sources:
            unique_sources.append(candidate)
    return len(unique_sources)


def _period_alignment_diagnostic(source_periods: list[str] | tuple[str, ...] | None) -> tuple[str | None, str | None]:
    periods = [period for period in source_periods or () if period]
    if len(periods) < 2:
        return None, None

    unique_periods: list[str] = []
    for period in periods:
        if period not in unique_periods:
            unique_periods.append(period)
    if len(unique_periods) < 2:
        return None, None

    first, second = unique_periods[0], unique_periods[1]
    try:
        first_date = date.fromisoformat(first)
        second_date = date.fromisoformat(second)
    except ValueError:
        return "period mismatch", f"Inputs span multiple periods: {first}, {second}."

    delta_days = abs((first_date - second_date).days)
    if 300 <= delta_days <= 430:
        return None, None
    if 45 <= delta_days <= 120:
        return (
            "period alignment",
            f"Comparing {first} to {second} is a sequential comparison window, not a true year-over-year comparison.",
        )
    return "period mismatch", f"Inputs span an unsupported comparison window: {first}, {second}."


def _parse_iso_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _analysis_date(bundle: EvidenceBundle) -> date:
    diagnostics = bundle.diagnostics if isinstance(bundle.diagnostics, dict) else {}
    return _parse_iso_date(diagnostics.get("analysis_date")) or date.today()


def _business_days_elapsed(start: date, end: date) -> int:
    if end <= start:
        return 0

    days = 0
    current = start + timedelta(days=1)
    while current <= end:
        if current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return days


def is_stale(
    as_of: str | date | None,
    analysis_date: date | None = None,
    max_business_days: int = 2,
) -> bool:
    parsed = _parse_iso_date(as_of)
    if parsed is None:
        return False

    current = analysis_date or date.today()
    if parsed > current:
        return False
    return _business_days_elapsed(parsed, current) > max_business_days


def is_expired(
    as_of: str | date | None,
    analysis_date: date | None = None,
    max_days: int = 90,
) -> bool:
    parsed = _parse_iso_date(as_of)
    if parsed is None:
        return False

    current = analysis_date or date.today()
    if parsed > current:
        return False
    return (current - parsed).days > max_days


def _freshness_record(
    label: str,
    as_of: str | date | None,
    analysis_date: date,
    freshness_kind: str,
) -> dict[str, Any]:
    parsed = _parse_iso_date(as_of)
    if parsed is None:
        return {
            "label": label,
            "as_of": None,
            "status": "unknown",
            "age": None,
            "threshold": None,
            "display": "Data freshness unknown",
        }

    if freshness_kind == "market":
        age = _business_days_elapsed(parsed, analysis_date)
        status = "stale" if age > 2 else "fresh"
        display = f"Data as of {parsed.isoformat()} ({age} business days{' stale' if status == 'stale' else ' old'})"
        return {
            "label": label,
            "as_of": parsed.isoformat(),
            "status": status,
            "age": age,
            "threshold": 2,
            "display": display,
            "kind": freshness_kind,
        }

    age = (analysis_date - parsed).days
    status = "expired" if age > 90 else "fresh"
    display = f"Data as of {parsed.isoformat()} ({age} days{' expired' if status == 'expired' else ' old'})"
    return {
        "label": label,
        "as_of": parsed.isoformat(),
        "status": status,
        "age": age,
        "threshold": 90,
        "display": display,
        "kind": freshness_kind,
    }


def _collect_freshness(bundle: EvidenceBundle, analysis_date: date) -> dict[str, Any]:
    market_data = {
        key: _freshness_record(key, item.as_of, analysis_date, "market")
        for key, item in bundle.quant.items()
    }

    fundamental_data: dict[str, dict[str, Any]] = {}
    if bundle.fundamental is not None:
        for key, metric in bundle.fundamental.metrics.items():
            fundamental_data[key] = _freshness_record(key, metric.as_of, analysis_date, "fundamental")
        for driver, metrics in bundle.fundamental.segment_metrics.items():
            for metric in metrics:
                fundamental_data[metric.name or driver] = _freshness_record(
                    metric.name or driver,
                    metric.as_of,
                    analysis_date,
                    "fundamental",
                )

    market_issue = any(record["status"] == "stale" for record in market_data.values())
    fundamental_issue = any(record["status"] == "expired" for record in fundamental_data.values())
    return {
        "analysis_date": analysis_date.isoformat(),
        "market_data": market_data,
        "fundamental_data": fundamental_data,
        "market_data_issue": market_issue,
        "fundamental_data_issue": fundamental_issue,
    }

@dataclass
class ResolvedAsset:
    ticker: str
    display_name: str = ""
    asset_type: str = "equity"
    asset_templates: tuple[str, ...] = field(default_factory=tuple)
    resolution: str = "ambiguous"
    exchange: str = ""
    currency: str = ""
    country: str = ""
    sector: str = ""
    industry: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceItem:
    key: str
    value: Any
    source: str
    source_type: EvidenceSourceType
    source_count: int | None
    confidence: float
    as_of: str | None
    url: str | None = None
    formula: str | None = None
    raw_inputs: dict[str, Any] | None = None
    source_periods: list[str] | None = None
    source_types: list[EvidenceSourceType] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceBundle:
    asset: ResolvedAsset
    quant: dict[str, EvidenceItem] = field(default_factory=dict)
    qual: dict[str, EvidenceItem] = field(default_factory=dict)
    sec: dict[str, EvidenceItem] = field(default_factory=dict)
    portfolio: dict[str, EvidenceItem] = field(default_factory=dict)
    fundamental: FundamentalEvidence | None = None
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.fundamental is None:
            self.fundamental = FundamentalEvidenceBuilder(self).build()

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset": self.asset.to_dict(),
            "quant": {key: item.to_dict() for key, item in self.quant.items()},
            "qual": {key: item.to_dict() for key, item in self.qual.items()},
            "sec": {key: item.to_dict() for key, item in self.sec.items()},
            "portfolio": {key: item.to_dict() for key, item in self.portfolio.items()},
            "fundamental": self.fundamental.to_dict() if self.fundamental is not None else None,
            "diagnostics": self.diagnostics,
        }

    def _prompt_fundamental_dict(self, include_suspect: bool = True) -> dict[str, Any] | None:
        if self.fundamental is None:
            return None

        allowed_statuses = {"valid", "suspect"} if include_suspect else {"valid"}
        metrics = {
            key: metric.to_dict()
            for key, metric in self.fundamental.metrics.items()
            if metric.validation_status in allowed_statuses
        }
        segment_metrics = {
            key: [
                metric.to_dict()
                for metric in value
                if metric.validation_status in allowed_statuses
            ]
            for key, value in self.fundamental.segment_metrics.items()
        }
        segment_metrics = {key: value for key, value in segment_metrics.items() if value}
        return {
            "ticker": self.fundamental.ticker,
            "asset_subtype": self.fundamental.asset_subtype,
            "metrics": metrics,
            "segment_metrics": segment_metrics,
            "missing_drivers": list(self.fundamental.missing_drivers),
            "missing_fundamental_drivers": list(self.fundamental.missing_fundamental_drivers),
            "completeness_score": self.fundamental.completeness_score,
            "fundamental_completeness_score": self.fundamental.fundamental_completeness_score,
            "decisive_claims_allowed": self.fundamental.decisive_claims_allowed,
            "action_strength_cap": self.fundamental.action_strength_cap,
        }

    def _prompt_item_allowed(self, key: str, include_suspect: bool = True) -> bool:
        if self.fundamental is None:
            return True

        metric_name = _FUNDAMENTAL_PROMPT_KEY_MAP.get(key)
        if metric_name is None:
            return True

        metric = self.fundamental.metrics.get(metric_name)
        if metric is None:
            return True

        if include_suspect:
            return metric.validation_status in {"valid", "suspect"}
        return metric.validation_status == "valid"

    def _prompt_namespace(
        self,
        namespace: dict[str, EvidenceItem],
        include_suspect: bool = True,
    ) -> dict[str, Any]:
        return {
            key: item.to_dict()
            for key, item in namespace.items()
            if self._prompt_item_allowed(key, include_suspect=include_suspect)
        }

    def to_prompt_dict(self, include_suspect: bool = True) -> dict[str, Any]:
        payload = self.to_dict()
        fundamental = self._prompt_fundamental_dict(include_suspect=include_suspect)
        if fundamental is not None:
            payload["fundamental"] = fundamental
        payload["quant"] = self._prompt_namespace(self.quant, include_suspect=include_suspect)
        payload["qual"] = self._prompt_namespace(self.qual, include_suspect=include_suspect)
        payload["sec"] = self._prompt_namespace(self.sec, include_suspect=include_suspect)
        payload["portfolio"] = self._prompt_namespace(self.portfolio, include_suspect=include_suspect)
        return payload

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, default=str)

    def to_prompt_json(self, indent: int = 2, include_suspect: bool = True) -> str:
        return json.dumps(
            self.to_prompt_dict(include_suspect=include_suspect),
            ensure_ascii=False,
            indent=indent,
            default=str,
        )

    def to_prompt_text(self, include_suspect: bool = True) -> str:
        return (
            "EvidenceBundle JSON:\n"
            + self.to_prompt_json(indent=2, include_suspect=include_suspect)
        )

    def to_decisive_prompt_dict(self) -> dict[str, Any]:
        return self.to_prompt_dict(include_suspect=False)

    def to_decisive_prompt_json(self, indent: int = 2) -> str:
        return self.to_prompt_json(indent=indent, include_suspect=False)

    def to_decisive_prompt_text(self) -> str:
        return self.to_prompt_text(include_suspect=False)

    def get(self, namespace: str, key: str) -> EvidenceItem | FundamentalMetric | None:
        if namespace == "fundamental" and self.fundamental is not None:
            value = self.fundamental.metrics.get(key)
            if value is None:
                mapped_key = _FUNDAMENTAL_PROMPT_KEY_MAP.get(key)
                if mapped_key is not None:
                    value = self.fundamental.metrics.get(mapped_key)
            return value if isinstance(value, FundamentalMetric) else None
        bucket = getattr(self, namespace, None)
        if not isinstance(bucket, dict):
            return None
        value = bucket.get(key)
        return value if isinstance(value, EvidenceItem) else None

    def merge(self, other: EvidenceBundle) -> EvidenceBundle:
        merged = EvidenceBundle(
            asset=other.asset or self.asset,
            quant={**self.quant, **other.quant},
            qual={**self.qual, **other.qual},
            sec={**self.sec, **other.sec},
            portfolio={**self.portfolio, **other.portfolio},
            diagnostics={**self.diagnostics, **other.diagnostics},
        )
        if not merged.asset.display_name:
            merged.asset.display_name = self.asset.display_name
        return merged


@dataclass(frozen=True)
class DecisionContextResolver:
    ticker: str
    positions: list[dict[str, Any]] | None = None
    current_position: dict[str, Any] | None = None
    portfolio_scope: dict[str, Any] | None = None

    def _normalized_ticker(self) -> str:
        return str(self.ticker or "").strip().upper()

    def _iter_positions(self) -> list[dict[str, Any]]:
        positions = [position for position in (self.positions or []) if isinstance(position, dict)]
        if isinstance(self.current_position, dict):
            positions.append(self.current_position)
        return positions

    @staticmethod
    def _position_is_held(position: dict[str, Any]) -> bool:
        status = str(position.get("status", "")).strip().lower()
        return status in {"long", "short"}

    @staticmethod
    def _position_symbol(position: dict[str, Any]) -> str:
        return str(position.get("symbol", "")).strip().upper()

    def _portfolio_scope_value(self) -> str:
        scope = self.portfolio_scope or {}
        return str(scope.get("scope", "")).strip().lower()

    def resolve_position_status(self) -> DecisionPositionStatus:
        portfolio_scope = self._portfolio_scope_value()
        positions = self._iter_positions()
        ticker = self._normalized_ticker()

        if not ticker:
            return "unknown"
        if portfolio_scope == "unknown":
            for position in positions:
                if self._position_is_held(position) and self._position_symbol(position) == ticker:
                    return "existing_position"
            return "unknown"

        for position in positions:
            if not self._position_is_held(position):
                continue
            if self._position_symbol(position) == ticker:
                return "existing_position"

        if positions:
            return "new_candidate"
        return "unknown"

    def allowed_action_labels(self) -> list[str]:
        position_status = self.resolve_position_status()
        if position_status == "existing_position":
            return ["HOLD", "HOLD_NO_ADD", "ADD", "TRIM", "EXIT_REVIEW"]
        if position_status == "unknown":
            return ["WAIT", "WATCHLIST", "DO_NOT_BUY"]
        return ["BUY", "WAIT", "WATCHLIST", "DO_NOT_BUY"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self._normalized_ticker(),
            "position_status": self.resolve_position_status(),
            "allowed_action_labels": self.allowed_action_labels(),
        }


@dataclass
class FundamentalMetric:
    name: str
    value: float | str | None
    unit: str | None
    period: str | None
    source_type: EvidenceSourceType
    source_count: int | None
    source_name: str
    as_of: str | None
    confidence: float
    is_primary_source: bool
    validation_status: FundamentalMetricStatus = "valid"
    warnings: list[str] = field(default_factory=list)
    formula: str | None = None
    raw_inputs: dict[str, Any] | None = None
    source_periods: list[str] | None = None
    source_types: list[EvidenceSourceType] | None = None
    diagnostic_category: str | None = None
    diagnostic_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FundamentalEvidence:
    ticker: str
    asset_subtype: str
    metrics: dict[str, FundamentalMetric] = field(default_factory=dict)
    segment_metrics: dict[str, list[FundamentalMetric]] = field(default_factory=dict)
    missing_drivers: list[str] = field(default_factory=list)
    completeness_score: float = 0.0
    decisive_claims_allowed: bool = False
    action_strength_cap: str = "normal"

    @property
    def fundamental_completeness_score(self) -> float:
        return self.completeness_score

    @property
    def missing_fundamental_drivers(self) -> list[str]:
        return self.missing_drivers

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "asset_subtype": self.asset_subtype,
            "metrics": {key: metric.to_dict() for key, metric in self.metrics.items()},
            "segment_metrics": {
                key: [metric.to_dict() for metric in metrics]
                for key, metrics in self.segment_metrics.items()
            },
            "missing_drivers": list(self.missing_drivers),
            "missing_fundamental_drivers": list(self.missing_fundamental_drivers),
            "completeness_score": self.completeness_score,
            "fundamental_completeness_score": self.fundamental_completeness_score,
            "decisive_claims_allowed": self.decisive_claims_allowed,
            "action_strength_cap": self.action_strength_cap,
        }


_FUNDAMENTAL_SOURCE_QUALITY: dict[EvidenceSourceType, float] = {
    "sec_filing": 1.0,
    "company_ir": 1.0,
    "yfinance": 0.75,
    "market_data": 0.7,
    "news": 0.65,
    "computed": 0.5,
    "inferred": 0.35,
    "missing": 0.0,
}
_FUNDAMENTAL_SOURCE_WARNING = (
    "Warning: this report relies mostly on secondary or computed data; completeness is capped and confidence should be reduced."
)


def _fundamental_metric_source_quality(source_type: EvidenceSourceType) -> float:
    return _FUNDAMENTAL_SOURCE_QUALITY.get(source_type, 0.5)


def _summarize_fundamental_source_quality(metrics: list[FundamentalMetric]) -> dict[str, Any]:
    source_type_counts: dict[str, int] = {}
    primary_count = 0
    secondary_or_lower_count = 0
    for metric in metrics:
        source_type_counts[metric.source_type] = source_type_counts.get(metric.source_type, 0) + 1
        if metric.is_primary_source:
            primary_count += 1
        else:
            secondary_or_lower_count += 1

    total_count = len(metrics)
    primary_share = round((primary_count / total_count) if total_count else 0.0, 2)
    warning = _FUNDAMENTAL_SOURCE_WARNING if total_count and primary_share < 0.5 else None
    source_mix = ", ".join(f"{key}: {value}" for key, value in sorted(source_type_counts.items())) or "N/A"
    action_strength_cap = "starter_only" if warning else "normal"

    return {
        "total_count": total_count,
        "primary_count": primary_count,
        "secondary_or_lower_count": secondary_or_lower_count,
        "primary_share": primary_share,
        "source_mix": source_mix,
        "warning": warning,
        "action_strength_cap": action_strength_cap,
    }


def summarize_fundamental_source_quality(fundamental: FundamentalEvidence | None) -> dict[str, Any] | None:
    if fundamental is None:
        return None

    metrics = list(fundamental.metrics.values())
    metrics.extend(metric for segment_metrics in fundamental.segment_metrics.values() for metric in segment_metrics)
    return _summarize_fundamental_source_quality(metrics)


def _collect_period_alignment_warnings(fundamental: FundamentalEvidence | None) -> list[str]:
    if fundamental is None:
        return []

    warnings: list[str] = []
    for metric in fundamental.metrics.values():
        if metric.diagnostic_category not in {"period alignment", "period mismatch"}:
            continue
        if metric.diagnostic_reason and metric.diagnostic_reason not in warnings:
            warnings.append(metric.diagnostic_reason)

    for segment_metrics in fundamental.segment_metrics.values():
        for metric in segment_metrics:
            if metric.diagnostic_category not in {"period alignment", "period mismatch"}:
                continue
            if metric.diagnostic_reason and metric.diagnostic_reason not in warnings:
                warnings.append(metric.diagnostic_reason)

    return warnings


_FUNDAMENTAL_DRIVER_KEYS: dict[str, tuple[str, ...]] = {
    "revenue_history": ("revenue_history", "revenue_ttm", "revenue"),
    "revenue_growth": ("revenue_growth", "revenue_growth_pct", "sales_growth"),
    "gross_margin": ("gross_margin", "gross_profit_margin"),
    "operating_margin": ("operating_margin", "operating_profit_margin"),
    "net_margin": ("net_margin", "profit_margin"),
    "dividend_yield": ("dividend_yield",),
    "eps_history": ("eps_history", "trailing_eps", "forward_eps"),
    "free_cash_flow": ("free_cash_flow", "fcf"),
    "capex": ("capex", "capital_expenditure"),
    "cash_and_debt": ("cash_and_debt", "cash", "debt"),
    "share_count": ("share_count", "shares_outstanding", "diluted_shares"),
    "share_dilution": ("share_dilution", "dilution", "share_dilution_rate"),
    "inventory": ("inventory",),
    "customer_concentration": ("customer_concentration",),
    "segment_revenue": ("segment_revenue",),
    "segment_margin": ("segment_margin",),
}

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

_SUBTYPE_COMPLETENESS_WEIGHTS: dict[str, dict[str, float]] = {
    "semiconductor_ai_accelerator_platform": {
        "revenue_growth": 1.25,
        "gross_margin": 1.25,
        "operating_margin": 1.25,
        "net_margin": 1.25,
        "customer_concentration": 3.0,
        "segment_revenue": 3.0,
        "segment_margin": 3.0,
    },
    "semiconductor_memory_cyclical": {
        "revenue_growth": 1.25,
        "gross_margin": 1.25,
        "operating_margin": 1.25,
        "net_margin": 1.25,
        "inventory": 1.5,
        "eps_history": 1.5,
        "customer_concentration": 1.5,
        "segment_revenue": 1.5,
        "segment_margin": 1.5,
        "hbm_share": 3.0,
        "inventory_cycle": 3.0,
        "normalized_eps": 3.0,
    },
}

_SUBTYPE_COMPLETENESS_EXTRA_KEYS: dict[str, dict[str, tuple[str, ...]]] = {
    "semiconductor_memory_cyclical": {
        "hbm_share": ("hbm_share", "hbm_mix", "hbm_market_share", "hbm_allocation_share"),
        "inventory_cycle": ("inventory_cycle", "inventory_days", "inventory_turns"),
        "normalized_eps": (
            "normalized_eps",
            "normalized_eps_ttm",
            "normalized_eps_history",
            "normalized_earnings_per_share",
        ),
    },
}

_FUNDAMENTAL_PROMPT_KEY_MAP: dict[str, str] = {}
for _metric_name, _aliases in _FUNDAMENTAL_DRIVER_KEYS.items():
    for _alias in _aliases:
        _FUNDAMENTAL_PROMPT_KEY_MAP.setdefault(_alias, _metric_name)
for _metric_name, _aliases in _SUBTYPE_COMPLETENESS_EXTRA_KEYS.get("semiconductor_memory_cyclical", {}).items():
    for _alias in _aliases:
        _FUNDAMENTAL_PROMPT_KEY_MAP.setdefault(_alias, _metric_name)

_SUBTYPE_COMPLETENESS_CRITICAL_DRIVERS: dict[str, tuple[str, ...]] = {
    "semiconductor_ai_accelerator_platform": ("customer_concentration", "segment_revenue", "segment_margin"),
    "semiconductor_memory_cyclical": ("hbm_share", "inventory_cycle", "normalized_eps"),
}

_MARGIN_VALIDATION_ALLOWLIST: frozenset[str] = frozenset()


@dataclass(frozen=True)
class EvidenceChecklistModule:
    name: str
    label: str
    templates: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    missing_items: tuple[tuple[str, tuple[str, ...]], ...] = ()


_EVIDENCE_CHECKLIST_MODULES: tuple[EvidenceChecklistModule, ...] = (
    EvidenceChecklistModule(
        name="consumer_platform",
        label="Consumer platform",
        keywords=("user retention", "daily active users", "monthly active users", "network effect", "subscription"),
        missing_items=(
            ("user retention / engagement", ("user retention", "engagement", "daily active users", "monthly active users")),
            ("platform monetization", ("monetization", "arpu", "subscription revenue", "gross bookings")),
        ),
    ),
    EvidenceChecklistModule(
        name="capital_equipment_supplier",
        label="Capital equipment supplier",
        keywords=("capital equipment", "equipment supplier", "order book", "backlog", "tooling"),
        missing_items=(
            ("order book / backlog", ("order book", "backlog", "bookings")),
            ("customer capex cycle", ("capex", "customer capex", "spending cycle")),
        ),
    ),
    EvidenceChecklistModule(
        name="platform_moat",
        label="Platform moat",
        templates=("semiconductor_ai_accelerator_platform",),
        keywords=("platform", "ecosystem", "switching costs", "moat"),
        missing_items=(
            ("GPU supply / allocation data", ("gpu", "accelerator", "supply", "allocation")),
        ),
    ),
    EvidenceChecklistModule(
        name="commodity_pricing_exposed",
        label="Commodity pricing exposure",
        templates=("semiconductor_memory_cyclical",),
        missing_items=(
            ("DRAM/NAND pricing data", ("dram", "nand", "pricing")),
        ),
    ),
    EvidenceChecklistModule(
        name="customer_concentration_sensitive",
        label="Customer concentration sensitivity",
        templates=("semiconductor_ai_accelerator_platform", "semiconductor_memory_cyclical"),
        keywords=("customer concentration", "customer mix"),
        missing_items=(
            ("customer concentration", ("customer concentration", "customer mix")),
        ),
    ),
    EvidenceChecklistModule(
        name="export_control_sensitive",
        label="Export control sensitivity",
        templates=("semiconductor_ai_accelerator_platform",),
        keywords=("export control", "export controls", "licensing"),
        missing_items=(
            ("export control / licensing constraints", ("export control", "export controls", "licensing")),
        ),
    ),
    EvidenceChecklistModule(
        name="inventory_cycle_sensitive",
        label="Inventory cycle sensitivity",
        templates=("semiconductor_memory_cyclical",),
        missing_items=(
            ("inventory trend", ("inventory", "inventory days", "inventory turns")),
        ),
    ),
    EvidenceChecklistModule(
        name="supply_chain_sensitive",
        label="Supply chain sensitivity",
        templates=("semiconductor_ai_accelerator_platform", "semiconductor_memory_cyclical"),
        keywords=("supply chain", "allocation", "capacity response"),
        missing_items=(
            ("HBM supply / allocation data", ("hbm", "allocation", "supply")),
            ("competitor supply response", ("competitor", "supply response", "capacity response")),
        ),
    ),
)


def _coerce_percent_like_value(value: Any) -> float | None:
    if value is None:
        return None

    if hasattr(value, "normalized_value"):
        value = getattr(value, "normalized_value")

    if isinstance(value, str):
        stripped = value.strip().replace(",", "")
        if stripped.endswith("%"):
            stripped = stripped[:-1]
        value = stripped

    amount = _coerce_float(value)
    if amount is None:
        return None
    if abs(amount) <= 1.5:
        amount *= 100
    return amount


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
        asset_type = str(self.bundle.asset.asset_type or "").strip().lower()
        template_candidates = tuple(
            str(template).strip().lower()
            for template in self.bundle.asset.asset_templates
            if str(template).strip()
        )
        for candidate in (asset_type, *template_candidates):
            if candidate in _SUBTYPE_COMPLETENESS_WEIGHTS or candidate in _SUBTYPE_COMPLETENESS_EXTRA_KEYS:
                return candidate

        asset_blob = " ".join(
            part
            for part in (
                self.bundle.asset.ticker,
                self.bundle.asset.display_name,
                self.bundle.asset.sector,
                self.bundle.asset.industry,
            )
            if part
        ).lower()
        if self.bundle.asset.ticker.upper() == "NVDA" or any(
            token in asset_blob
            for token in ("nvidia", "gpu", "cuda", "accelerator platform", "ai accelerator")
        ):
            return "semiconductor_ai_accelerator_platform"
        if self.bundle.asset.ticker.upper() == "MU" or any(
            token in asset_blob
            for token in ("micron", "memory", "dram", "nand", "hbm")
        ):
            return "semiconductor_memory_cyclical"
        return self.asset_subtype

    def _completeness_driver_keys(self, subtype: str) -> dict[str, tuple[str, ...]]:
        driver_keys = dict(_FUNDAMENTAL_DRIVER_KEYS)
        driver_keys.update(_SUBTYPE_COMPLETENESS_EXTRA_KEYS.get(subtype, {}))
        return driver_keys

    def _completeness_driver_weights(self, subtype: str, driver_keys: dict[str, tuple[str, ...]]) -> dict[str, float]:
        weights = {driver: _FUNDAMENTAL_BASE_WEIGHTS.get(driver, 1.0) for driver in driver_keys}
        for driver, weight in _SUBTYPE_COMPLETENESS_WEIGHTS.get(subtype, {}).items():
            if driver in weights:
                weights[driver] = weight
        return weights

    def _completeness_critical_drivers(self, subtype: str) -> tuple[str, ...]:
        base = ("customer_concentration",)
        subtype_specific = _SUBTYPE_COMPLETENESS_CRITICAL_DRIVERS.get(subtype, ())
        seen: list[str] = []
        for driver in (*base, *subtype_specific):
            if driver not in seen:
                seen.append(driver)
        return tuple(seen)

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
            is_primary_source=item.source_type in {"sec_filing", "company_ir"},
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
                    is_primary_source=item.source_type in {"sec_filing", "company_ir"},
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
        elif name == "dividend_yield" and source_type not in {"sec_filing", "company_ir"}:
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


def make_evidence_item(
    key: str,
    value: Any,
    source: str,
    source_type: EvidenceSourceType,
    confidence: float = 1.0,
    as_of: str | None = None,
    url: str | None = None,
    formula: str | None = None,
    raw_inputs: dict[str, Any] | None = None,
    source_periods: list[str] | None = None,
    source_types: list[EvidenceSourceType] | None = None,
) -> EvidenceItem:
    source_count = _count_unique_sources(source_type, source_types)
    return EvidenceItem(
        key=key,
        value=value,
        source=source,
        source_type=source_type,
        source_count=source_count,
        confidence=confidence,
        as_of=as_of,
        url=url,
        formula=formula,
        raw_inputs=raw_inputs,
        source_periods=source_periods,
        source_types=source_types,
    )


def build_portfolio_bundle(
    asset: ResolvedAsset,
    positions: list[dict[str, Any]] | None,
    position_context: str = "",
    current_position: dict[str, Any] | None = None,
    portfolio_scope: dict[str, Any] | None = None,
) -> EvidenceBundle:
    portfolio: dict[str, EvidenceItem] = {}
    resolver = DecisionContextResolver(
        asset.ticker,
        positions=positions,
        current_position=current_position,
        portfolio_scope=portfolio_scope,
    )
    decision_context = resolver.to_dict()
    asset.resolution = decision_context["position_status"]
    portfolio["position_status"] = make_evidence_item(
        "position_status",
        decision_context["position_status"],
        "decision_context_resolver",
        "inferred",
        confidence=1.0,
    )
    if position_context:
        portfolio["position_context"] = make_evidence_item(
            "position_context",
            position_context,
            "settings.toml",
            "inferred",
            confidence=1.0,
        )

    if positions:
        for index, position in enumerate(positions):
            symbol = str(position.get("symbol", f"position_{index}")).strip().upper()
            key = f"position_{index}_{symbol}" if symbol else f"position_{index}"
            portfolio[key] = make_evidence_item(
                key,
                position,
                "settings.toml",
                "inferred",
                confidence=1.0,
            )

    diagnostics = {
        "portfolio": {
            "position_count": len(positions or []) + (1 if current_position else 0),
            "has_context": bool(position_context or current_position or positions),
        },
        "decision_context": decision_context,
    }
    return EvidenceBundle(asset=asset, portfolio=portfolio, diagnostics=diagnostics)


def _item_has_value(item: EvidenceItem | None) -> bool:
    if item is None:
        return False
    value = item.value
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set, dict)):
        return bool(value)
    return True


def _coverage_status(present: int, total: int) -> str | None:
    if total <= 0:
        return None
    if present <= 0:
        return "missing"
    if present >= total:
        return "complete"
    if present >= max(4, total - 1):
        return "sufficient"
    return "partial"


def _active_evidence_modules(
    audit_template: EvidenceAuditTemplate,
    routed_template: str,
    metadata_blob: str,
) -> list[EvidenceChecklistModule]:
    active: list[EvidenceChecklistModule] = []
    for module in _EVIDENCE_CHECKLIST_MODULES:
        if module.templates and (audit_template in module.templates or routed_template in module.templates):
            active.append(module)
            continue
        if module.keywords and any(keyword in metadata_blob for keyword in module.keywords):
            active.append(module)
    return active


def _module_checklist_entries(active_modules: list[EvidenceChecklistModule]) -> list[dict[str, Any]]:
    return [
        {
            "name": module.name,
            "label": module.label,
            "required_items": [
                {
                    "label": label,
                    "signals": list(needles),
                }
                for label, needles in module.missing_items
            ],
        }
        for module in active_modules
    ]


def _module_missing_checks(active_modules: list[EvidenceChecklistModule]) -> list[tuple[str, tuple[str, ...]]]:
    return [
        check
        for module in active_modules
        for check in module.missing_items
    ]


def _template_checklist(audit_template: EvidenceAuditTemplate) -> dict[str, Any]:
    template_key = _STOCK_LIKE_AUDIT_TEMPLATES.get(audit_template, audit_template)
    base: dict[str, dict[str, Any]] = {
        "stock": {
            "label": "Listed operating company",
            "primary_source_frame": "SEC EDGAR 10-K / 10-Q",
            "required_documents": [
                {"name": "10-K", "sections": ["business", "risk_factors", "mda"]},
                {"name": "10-Q", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": True,
        },
        "us_bank": {
            "label": "US bank / SEC filer",
            "primary_source_frame": "SEC EDGAR 10-K / 10-Q",
            "required_documents": [
                {"name": "10-K", "sections": ["business", "risk_factors", "mda"]},
                {"name": "10-Q", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "capital",
                "profitability",
                "risk",
                "credit",
            ],
            "sec_applicable": True,
        },
        "adr": {
            "label": "ADR / foreign issuer",
            "primary_source_frame": "20-F / 6-K / issuer disclosure",
            "required_documents": [
                {"name": "20-F / annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "6-K / interim disclosure", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "profitability",
                "risk",
                "country exposure",
            ],
            "sec_applicable": True,
        },
        "uk_stock": {
            "label": "UK-listed operating company",
            "primary_source_frame": "UK annual report / interim report / RNS",
            "required_documents": [
                {"name": "annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "interim report / results", "sections": ["highlights", "rns"]},
                {"name": "RNS / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": False,
        },
        "uk_bank": {
            "label": "UK bank / prudential regime",
            "primary_source_frame": "UK annual report / interim report / RNS / Pillar 3",
            "required_documents": [
                {"name": "annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "interim report / results", "sections": ["highlights", "capital", "rns"]},
                {"name": "Pillar 3 report", "sections": ["capital", "liquidity", "risk"]},
                {"name": "RNS / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "capital",
                "liquidity",
                "profitability",
                "risk",
                "credit",
            ],
            "sec_applicable": False,
        },
        "hk_stock": {
            "label": "HK-listed operating company",
            "primary_source_frame": "HKEX annual report / interim report / announcements",
            "required_documents": [
                {"name": "HKEX annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "HKEX interim report", "sections": ["risk_update", "mda"]},
                {"name": "HKEX disclosure / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": False,
        },
        "etf": {
            "label": "Exchange-traded fund",
            "primary_source_frame": "Fund factsheet / prospectus / holdings",
            "required_documents": [
                {"name": "factsheet / prospectus", "sections": ["factsheet", "fees", "methodology"]},
                {"name": "holdings", "sections": ["top holdings", "sector weights"]},
            ],
            "required_metrics": [
                "fees",
                "aum",
                "holdings",
                "tracking",
            ],
            "sec_applicable": False,
        },
        "index": {
            "label": "Benchmark index",
            "primary_source_frame": "Index methodology / market data / benchmark factsheet",
            "required_documents": [
                {"name": "index methodology", "sections": ["constituents", "rebalancing", "weighting"]},
                {"name": "market data", "sections": ["price history", "benchmark performance"]},
            ],
            "required_metrics": [
                "price trend",
                "valuation proxy",
                "sector exposure",
                "macro sensitivity",
                "proxy options",
            ],
            "sec_applicable": False,
        },
    }
    checklist = base[template_key].copy()
    checklist["asset_type"] = audit_template
    return checklist


def _position_status_checklist_overrides(position_status: str) -> dict[str, list[str]]:
    status = str(position_status or "").strip().lower()
    if status == "existing_position":
        return {
            "required_metrics": ["position maintenance", "exit risk"],
        }
    if status == "new_candidate":
        return {
            "required_metrics": ["entry timing"],
        }
    return {}


def _bundle_text(bundle: EvidenceBundle) -> str:
    parts = [
        bundle.asset.display_name,
        bundle.asset.ticker,
        bundle.asset.sector,
        bundle.asset.industry,
    ]
    parts.extend(str(bundle.qual.get(key).value) for key in ("description",) if bundle.qual.get(key))
    return " ".join(part for part in parts if part).lower()


def _bundle_metadata_blob(bundle: EvidenceBundle) -> str:
    parts = [
        bundle.asset.display_name,
        bundle.asset.ticker,
        bundle.asset.sector,
        bundle.asset.industry,
    ]
    return " ".join(part for part in parts if part).lower()


def build_evidence_audit(bundle: EvidenceBundle) -> dict[str, Any]:
    quant = bundle.quant
    sec = bundle.sec
    text_blob = _bundle_text(bundle)
    metadata_blob = _bundle_metadata_blob(bundle)
    analysis_date = _analysis_date(bundle)
    position_status = str(bundle.asset.resolution or "").strip().lower() or "ambiguous"
    fundamental = bundle.fundamental
    source_quality = summarize_fundamental_source_quality(fundamental)
    period_alignment_warnings = _collect_period_alignment_warnings(fundamental)
    period_alignment_penalty = round(min(0.15, 0.05 * len(period_alignment_warnings)), 2)
    audit_template = normalize_asset_type(
        bundle.asset.asset_type,
        bundle.asset.asset_templates,
        position_status=position_status,
    )
    audit_template_key = _STOCK_LIKE_AUDIT_TEMPLATES.get(audit_template, audit_template)
    routed_template = resolve_asset_template(
        bundle.asset.ticker,
        {
            "exchange": bundle.asset.exchange,
            "country": bundle.asset.country,
            "sector": bundle.asset.sector,
            "industry": bundle.asset.industry,
        },
    )
    checklist = _template_checklist(audit_template)
    checklist_overrides = _position_status_checklist_overrides(position_status)
    if checklist_overrides:
        for key, values in checklist_overrides.items():
            existing_values = list(checklist.get(key, []))
            for value in values:
                if value not in existing_values:
                    existing_values.append(value)
            checklist[key] = existing_values
    checklist["position_status"] = position_status
    active_modules = _active_evidence_modules(audit_template_key, routed_template, metadata_blob)
    checklist["modules"] = _module_checklist_entries(active_modules)
    checklist["required_evidence"] = {
        "documents": checklist.get("required_documents", []),
        "metrics": checklist.get("required_metrics", []),
        "module_items": [
            {
                "module": module.name,
                "module_label": module.label,
                "label": label,
                "signals": list(needles),
            }
            for module in active_modules
            for label, needles in module.missing_items
        ],
    }
    is_cyclical_semis = routed_template in {"semiconductor_ai_accelerator_platform", "semiconductor_memory_cyclical"} or (
        audit_template_key in {"stock", "adr", "hk_stock"} and any(
            token in text_blob for token in ("dram", "nand", "memory", "semiconductor")
        )
    )
    accelerator_platform = routed_template == "semiconductor_ai_accelerator_platform"

    valuation_required = ["current_price", "market_cap", "trailing_pe", "forward_pe", "forward_eps", "profit_margin"]
    valuation_present = {key: _item_has_value(quant.get(key)) for key in valuation_required}
    valuation_inputs_reliable = all(valuation_present.values())

    base_missing_map: dict[EvidenceAuditTemplate, list[str]] = {
        "stock": ["SEC Item 1 business", "SEC Item 1A risk factors", "SEC Item 7 MD&A"],
        "us_bank": ["US bank annual report", "US bank risk factors", "US bank MD&A"],
        "adr": ["Foreign issuer annual report / 20-F", "20-F risk factors", "20-F MD&A"],
        "index": ["Index price trend", "Index valuation proxy", "Index sector exposure", "Index macro sensitivity", "Tradable proxy options"],
        "uk_stock": ["UK annual report", "UK interim report", "RNS / FCA disclosures"],
        "uk_bank": ["UK bank annual report", "UK bank interim report", "Pillar 3 capital disclosures", "PRA/FCA updates"],
        "hk_stock": ["HKEX annual report", "HKEX interim report", "HKEX risk disclosures"],
        "etf": ["prospectus / factsheet", "expense ratio", "AUM", "top holdings", "tracking error / index methodology"],
    }
    rule = {
        "sec_applicable": checklist["sec_applicable"],
        "sec_section_required": ["10k_business", "10k_risk_factors", "10k_mda", "10q_risk_update", "10q_mda"]
        if checklist["sec_applicable"]
        else [],
        "sec_metadata_required": ["10k_metadata", "10q_metadata"] if checklist["sec_applicable"] else [],
        "base_missing": base_missing_map[audit_template_key],
        "label": checklist["label"],
    }

    sec_section_present = {key: _item_has_value(sec.get(key)) for key in rule["sec_section_required"]}
    sec_metadata_present = {key: _item_has_value(sec.get(key)) for key in rule["sec_metadata_required"]}
    critical_missing: list[str] = []
    coverage_pct: float | None = None

    if audit_template_key in {"uk_bank", "uk_stock"}:
        doc_labels = {
            "annual_report": "UK annual report",
            "results": "Latest results / RNS",
            "pillar3": "Pillar 3 capital disclosures",
            "rns": "RNS / announcement",
        }
        section_keys = {
            "annual_report": ["business", "risk_factors", "mda"],
            "results": ["highlights", "capital", "rns"],
            "pillar3": ["capital", "liquidity", "risk"],
            "rns": ["announcement"],
        }
        doc_meta_present = {doc: _item_has_value(sec.get(f"{doc}_metadata")) for doc in doc_labels}
        doc_section_present = {
            f"{doc}_{section}": _item_has_value(sec.get(f"{doc}_{section}"))
            for doc, sections in section_keys.items()
            for section in sections
        }

        for doc, label in doc_labels.items():
            if not doc_meta_present.get(doc):
                critical_missing.append(label)

        if not doc_section_present.get("annual_report_business", False):
            critical_missing.append("UK annual report business / strategy")
        if not doc_section_present.get("annual_report_risk_factors", False):
            critical_missing.append("UK annual report principal risks")
        if not doc_section_present.get("annual_report_mda", False):
            critical_missing.append("UK annual report financial review")
        if not doc_section_present.get("results_highlights", False):
            critical_missing.append("Latest results highlights")
        if not doc_section_present.get("pillar3_capital", False):
            critical_missing.append("Pillar 3 capital ratios / RWA")
        if not doc_section_present.get("pillar3_liquidity", False):
            critical_missing.append("Pillar 3 liquidity coverage / funding")
        if not doc_section_present.get("pillar3_risk", False):
            critical_missing.append("Pillar 3 risk profile")
        if not doc_section_present.get("rns_announcement", False):
            critical_missing.append("RNS / announcement text")

        bank_core_checks = [
            ("RoTE / ROE", ["rote", "roe", "return on equity"]),
            ("CET1 ratio", ["cet1", "common equity tier 1"]),
            ("P/TBV", ["ptbv", "price to tangible book", "tangible book"]),
            ("Net interest margin", ["nim", "net interest margin"]),
            ("Impairment charge / provisions", ["impairment", "loan loss", "provision"]),
        ]
        for label, needles in bank_core_checks:
            if not any(needle in text_blob for needle in needles):
                critical_missing.append(label)

        required_data_present = valuation_inputs_reliable and not critical_missing
        sec_section_present_count = sum(1 for v in doc_section_present.values() if v)
        sec_section_total = len(doc_section_present)
        sec_extraction_status = _coverage_status(sec_section_present_count, sec_section_total)
        sec_metadata_status = _coverage_status(sum(1 for v in doc_meta_present.values() if v), len(doc_meta_present))
        risk_coverage_status = _coverage_status(
            sum(1 for key in ("annual_report_risk_factors", "pillar3_risk") if doc_section_present.get(key)),
            2,
        )
        business_coverage_status = _coverage_status(1 if doc_section_present.get("annual_report_business") else 0, 1)
        mda_coverage_status = _coverage_status(
            sum(1 for key in ("annual_report_mda", "results_highlights", "pillar3_capital") if doc_section_present.get(key)),
            3,
        )
        asset_type_appropriate = True

        confidence_penalty = 0.0
        for present in doc_meta_present.values():
            if not present:
                confidence_penalty += 0.08
        for present in doc_section_present.values():
            if not present:
                confidence_penalty += 0.02
        if not valuation_inputs_reliable:
            confidence_penalty += 0.1
        confidence_penalty = min(confidence_penalty, 0.5)
        coverage_pct = round((sec_section_present_count / sec_section_total * 100) if sec_section_total else 0.0, 1)
    else:
        if rule["sec_applicable"]:
            if audit_template == "adr" and not sec_metadata_present.get("10k_metadata", False):
                critical_missing.append("Foreign issuer annual report / 20-F")
            if audit_template == "adr" and not sec_section_present.get("10k_business", False):
                critical_missing.append("Foreign issuer business overview / 20-F Item 4")
            if audit_template == "adr" and not sec_section_present.get("10k_mda", False):
                critical_missing.append("Foreign issuer MD&A / 20-F Item 5")
            if not sec_section_present.get("10k_risk_factors", False):
                critical_missing.append("20-F risk factors" if audit_template == "adr" else "SEC Item 1A risk factors")
            if audit_template == "stock" and not sec_section_present.get("10k_business", False):
                critical_missing.append("SEC Item 1 business")
            if audit_template == "stock" and not sec_section_present.get("10k_mda", False):
                critical_missing.append("SEC Item 7 MD&A")
            if not sec_section_present.get("10q_risk_update", False):
                critical_missing.append("SEC interim risk update / 10-Q Item 1A")
            if not sec_section_present.get("10q_mda", False):
                critical_missing.append("SEC interim MD&A / 10-Q Item 2")
        else:
            critical_missing.extend(rule["base_missing"])

        if audit_template_key in {"uk_bank", "us_bank"}:
            bank_checks = [
                ("RoTE / ROE", ["rote", "roe", "return on equity"]),
                ("CET1 ratio", ["cet1", "common equity tier 1"]),
                ("P/TBV", ["ptbv", "price to tangible book", "tangible book"]),
                ("Net interest margin", ["nim", "net interest margin"]),
                ("Cost-income ratio", ["cost-income", "cost income", "efficiency ratio"]),
                ("Impairment charge / provisions", ["impairment", "loan loss", "provision"]),
                ("Loan growth", ["loan growth", "lending growth"]),
                ("Deposit beta", ["deposit beta"]),
                ("Capital return coverage", ["capital return", "capital buffer"]),
                ("Dividend payout ratio", ["payout ratio", "dividend payout"]),
                ("Buyback size", ["buyback", "share repurchase"]),
                ("Regulatory capital buffer", ["regulatory capital buffer", "capital buffer", "buffer"]),
            ]
            for label, needles in bank_checks:
                if not any(needle in text_blob for needle in needles):
                    critical_missing.append(label)

        for label, needles in _module_missing_checks(active_modules):
            if not any(needle in text_blob for needle in needles):
                critical_missing.append(label)

        required_data_present = valuation_inputs_reliable and not critical_missing
        sec_section_present_count = sum(1 for v in sec_section_present.values() if v)
        sec_section_total = len(rule["sec_section_required"])
        sec_extraction_status = _coverage_status(sec_section_present_count, sec_section_total) if rule["sec_applicable"] else None
        sec_metadata_status = _coverage_status(sum(1 for v in sec_metadata_present.values() if v), len(sec_metadata_present)) if sec_metadata_present else None
        risk_coverage_status = None
        business_coverage_status = None
        mda_coverage_status = None
        if rule["sec_applicable"]:
            risk_coverage_status = _coverage_status(
                sum(1 for k in ("10k_risk_factors", "10q_risk_update") if sec_section_present.get(k)),
                2,
            )
            if audit_template_key in {"stock", "adr"}:
                business_coverage_status = _coverage_status(1 if sec_section_present.get("10k_business") else 0, 1)
            mda_coverage_status = _coverage_status(
                sum(1 for k in ("10k_mda", "10q_mda") if sec_section_present.get(k)),
                2,
            )
        asset_type_appropriate = audit_template_key in {"stock", "adr", "hk_stock", "etf", "index"}

        confidence_penalty = 0.0
        if rule["sec_applicable"]:
            if audit_template_key == "stock":
                if not sec_section_present.get("10k_risk_factors", False):
                    confidence_penalty += 0.15
                if not sec_section_present.get("10k_business", False):
                    confidence_penalty += 0.05
                if not sec_section_present.get("10k_mda", False):
                    confidence_penalty += 0.05
            if audit_template_key == "adr":
                if not sec_section_present.get("10k_risk_factors", False):
                    confidence_penalty += 0.15
                if not sec_section_present.get("10k_business", False):
                    confidence_penalty += 0.05
                if not sec_section_present.get("10k_mda", False):
                    confidence_penalty += 0.05
            if not sec_section_present.get("10q_risk_update", False):
                confidence_penalty += 0.03
            if not sec_section_present.get("10q_mda", False):
                confidence_penalty += 0.03
        else:
            confidence_penalty += 0.04
        if is_cyclical_semis and critical_missing:
            confidence_penalty += min(0.25, 0.03 * sum(
                1 for item in critical_missing
                if item not in {
                    "SEC Item 1A risk factors",
                    "SEC Item 1 business",
                    "SEC Item 7 MD&A",
                    "Foreign issuer annual report / 20-F",
                    "20-F risk factors",
                    "20-F MD&A",
                    "Foreign issuer business overview / 20-F Item 4",
                    "Foreign issuer MD&A / 20-F Item 5",
                    "GPU supply / allocation data",
                    "SEC interim risk update / 10-Q Item 1A",
                    "SEC interim MD&A / 10-Q Item 2",
                }
            ))
        if not asset_type_appropriate:
            confidence_penalty += 0.05
            if not valuation_inputs_reliable:
                confidence_penalty += 0.1
        confidence_penalty = min(confidence_penalty, 0.5)
        coverage_pct = round((sec_section_present_count / sec_section_total * 100) if sec_section_total else 0.0, 1) if rule["sec_applicable"] else None

    freshness = _collect_freshness(bundle, analysis_date)

    return {
        "required_data_present": required_data_present,
        "checklist": checklist,
        "checklist_used": [doc["name"] for doc in checklist.get("required_documents", [])],
        "primary_source_frame": checklist.get("primary_source_frame", "N/A"),
        "sec_extracted": sec_extraction_status if rule["sec_applicable"] else None,
        "sec_coverage_pct": coverage_pct,
        "sec_metadata_status": sec_metadata_status,
        "risk_coverage_status": risk_coverage_status,
        "business_coverage_status": business_coverage_status,
        "mda_coverage_status": mda_coverage_status,
        "valuation_inputs_reliable": valuation_inputs_reliable,
        "asset_type_appropriate": asset_type_appropriate,
        "audit_template": audit_template,
        "position_status": position_status,
        "regulatory_label": rule["label"],
        "critical_missing": critical_missing,
        "confidence_penalty": round(min(confidence_penalty + period_alignment_penalty, 0.5), 2),
        "source_quality": source_quality,
        "source_quality_warning": source_quality["warning"] if source_quality is not None else None,
        "action_strength_cap": source_quality.get("action_strength_cap", "normal") if source_quality is not None else "normal",
        "period_alignment_warnings": period_alignment_warnings,
        "period_alignment_penalty": period_alignment_penalty,
        "analysis_date": analysis_date.isoformat(),
        "freshness": freshness,
        "checks": {
            "sec_section_present": sec_section_present,
            "sec_metadata_present": sec_metadata_present,
            "valuation_present": valuation_present,
            "is_cyclical_semis": is_cyclical_semis,
            "freshness": freshness,
        },
        "active_modules": [module.name for module in active_modules],
        "asset_templates": list(bundle.asset.asset_templates or (audit_template,)),
    }


def render_evidence_audit(audit: dict[str, Any]) -> str:
    sec_extracted = audit.get("sec_extracted")
    sec_coverage_pct = audit.get("sec_coverage_pct")
    if sec_extracted is None:
        sec_extracted_text = "N/A"
    else:
        sec_extracted_text = str(sec_extracted).replace("_", " ").title()
    freshness = audit.get("freshness") or {}
    lines = [
        "## Evidence Audit",
        "",
        f"- Asset template: {audit.get('audit_template', 'stock')}",
        f"- Regulatory frame: {audit.get('regulatory_label', 'N/A')}",
        f"- Primary source frame: {audit.get('primary_source_frame', 'N/A')}",
        f"- Checklist used: {', '.join(audit.get('checklist_used', [])) or 'N/A'}",
        f"- Active evidence modules: {', '.join(audit.get('active_modules', [])) or 'N/A'}",
        f"- Required data present: {'Yes' if audit.get('required_data_present') else 'No'}",
        f"- SEC extraction status: {sec_extracted_text}" + (f" ({sec_coverage_pct:.1f}% section coverage)" if isinstance(sec_coverage_pct, (int, float)) else ""),
        f"- SEC business coverage: {str(audit.get('business_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- SEC risk coverage: {str(audit.get('risk_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- SEC MD&A coverage: {str(audit.get('mda_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- Valuation inputs reliable: {'Yes' if audit.get('valuation_inputs_reliable') else 'No'}",
        f"- Asset-type appropriate: {'Yes' if audit.get('asset_type_appropriate') else 'No'}",
        f"- Decision confidence penalty: {float(audit.get('confidence_penalty', 0.0)):.2f}",
    ]
    analysis_date = freshness.get("analysis_date") or audit.get("analysis_date")
    if analysis_date:
        lines.append(f"- Analysis date: {analysis_date}")

    def _append_freshness_issue(title: str, records: dict[str, Any], issue_status: str) -> None:
        issue_records = [record for record in records.values() if record.get("status") == issue_status]
        if not issue_records:
            return

        lines.append(f"⚠️ {title}")
        for record in issue_records:
            lines.append(f"- {record.get('label', 'data point')}: {record.get('display', 'Data freshness issue')}")

    _append_freshness_issue("Market data freshness issue", freshness.get("market_data", {}), "stale")
    _append_freshness_issue("Fundamental data freshness issue", freshness.get("fundamental_data", {}), "expired")

    source_quality = audit.get("source_quality") or {}
    if source_quality:
        lines.append(f"- Source mix: {source_quality.get('source_mix', 'N/A')}")
        lines.append(f"- Primary source share: {float(source_quality.get('primary_share', 0.0)):.2f}")
        lines.append(f"- Action strength cap: {source_quality.get('action_strength_cap', 'normal').replace('_', ' ').title()}")
        warning = source_quality.get("warning") or audit.get("source_quality_warning")
        if warning:
            lines.append(f"- Source quality warning: {warning}")
    elif audit.get("source_quality_warning"):
        lines.append(f"- Source quality warning: {audit.get('source_quality_warning')}")
    period_alignment_warnings = audit.get("period_alignment_warnings", [])
    if period_alignment_warnings:
        lines.append(f"- Period alignment warning: {'; '.join(period_alignment_warnings)}")
        lines.append(f"- Period alignment penalty: {float(audit.get('period_alignment_penalty', 0.0)):.2f}")
    lines.extend([
        "",
        "Missing evidence (confidence only):",
    ])
    missing = audit.get("critical_missing", [])
    if missing:
        lines.extend(f"- {item}" for item in missing)
    else:
        lines.append("- None")
    lines += [
        "",
        "_Missing evidence should reduce confidence, not automatically award the bear side._",
    ]
    return "\n".join(lines)
