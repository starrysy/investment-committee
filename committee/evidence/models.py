from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from committee._util import coerce_float as _coerce_float
from committee.asset_routing import resolve_asset_template
from committee.evidence.freshness import _count_unique_sources

EvidenceSourceType = Literal[
    "market_data",
    "yfinance",
    "sec_filing",
    "sec_companyfacts",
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
]
FundamentalMetricStatus = Literal["valid", "suspect", "invalid"]
DecisionPositionStatus = Literal["new_candidate", "existing_position", "unknown"]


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
    period_end: str | None = None
    fiscal_year: int | None = None
    fiscal_period: str | None = None
    unit: str | None = None
    taxonomy_tag: str | None = None
    filing_date: str | None = None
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
            from committee.evidence.fundamental import FundamentalEvidenceBuilder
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

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EvidenceBundle":
        asset_payload = payload.get("asset", {})
        asset = ResolvedAsset(
            ticker=str(asset_payload.get("ticker", "")).strip(),
            display_name=str(asset_payload.get("display_name", "")),
            asset_type=str(asset_payload.get("asset_type", "equity")),
            asset_templates=tuple(asset_payload.get("asset_templates", ())),
            resolution=str(asset_payload.get("resolution", "ambiguous")),
            exchange=str(asset_payload.get("exchange", "")),
            currency=str(asset_payload.get("currency", "")),
            country=str(asset_payload.get("country", "")),
            sector=str(asset_payload.get("sector", "")),
            industry=str(asset_payload.get("industry", "")),
        )

        def _evidence_item_from_dict(data: dict[str, Any]) -> EvidenceItem:
            return EvidenceItem(
                key=str(data.get("key", "")),
                value=data.get("value"),
                source=str(data.get("source", "")),
                source_type=str(data.get("source_type", "missing")),
                source_count=data.get("source_count"),
                confidence=float(data.get("confidence", 0.0) or 0.0),
                as_of=data.get("as_of"),
                period_end=data.get("period_end"),
                fiscal_year=data.get("fiscal_year"),
                fiscal_period=data.get("fiscal_period"),
                unit=data.get("unit"),
                taxonomy_tag=data.get("taxonomy_tag"),
                filing_date=data.get("filing_date"),
                url=data.get("url"),
                formula=data.get("formula"),
                raw_inputs=data.get("raw_inputs"),
                source_periods=list(data.get("source_periods") or []) or None,
                source_types=list(data.get("source_types") or []) or None,
            )

        def _fundamental_metric_from_dict(data: dict[str, Any]) -> FundamentalMetric:
            return FundamentalMetric(
                name=str(data.get("name", "")),
                value=data.get("value"),
                unit=data.get("unit"),
                period=data.get("period"),
                source_type=str(data.get("source_type", "missing")),
                source_count=data.get("source_count"),
                source_name=str(data.get("source_name", "")),
                as_of=data.get("as_of"),
                confidence=float(data.get("confidence", 0.0) or 0.0),
                is_primary_source=bool(data.get("is_primary_source", False)),
                validation_status=str(data.get("validation_status", "valid")),
                warnings=list(data.get("warnings") or []),
                formula=data.get("formula"),
                raw_inputs=data.get("raw_inputs"),
                source_periods=list(data.get("source_periods") or []) or None,
                source_types=list(data.get("source_types") or []) or None,
                diagnostic_category=data.get("diagnostic_category"),
                diagnostic_reason=data.get("diagnostic_reason"),
            )

        fundamental_payload = payload.get("fundamental")
        fundamental = None
        if isinstance(fundamental_payload, dict):
            fundamental = FundamentalEvidence(
                ticker=str(fundamental_payload.get("ticker", "")),
                asset_subtype=str(fundamental_payload.get("asset_subtype", "")),
                metrics={
                    key: _fundamental_metric_from_dict(metric)
                    for key, metric in (fundamental_payload.get("metrics") or {}).items()
                    if isinstance(metric, dict)
                },
                segment_metrics={
                    key: [
                        _fundamental_metric_from_dict(metric)
                        for metric in value
                        if isinstance(metric, dict)
                    ]
                    for key, value in (fundamental_payload.get("segment_metrics") or {}).items()
                    if isinstance(value, list)
                },
                missing_drivers=list(
                    fundamental_payload.get("missing_fundamental_drivers")
                    or fundamental_payload.get("missing_drivers")
                    or []
                ),
                completeness_score=float(fundamental_payload.get("completeness_score", 0.0) or 0.0),
                decisive_claims_allowed=bool(fundamental_payload.get("decisive_claims_allowed", False)),
                action_strength_cap=str(fundamental_payload.get("action_strength_cap", "normal")),
            )

        return cls(
            asset=asset,
            quant={key: _evidence_item_from_dict(item) for key, item in (payload.get("quant") or {}).items() if isinstance(item, dict)},
            qual={key: _evidence_item_from_dict(item) for key, item in (payload.get("qual") or {}).items() if isinstance(item, dict)},
            sec={key: _evidence_item_from_dict(item) for key, item in (payload.get("sec") or {}).items() if isinstance(item, dict)},
            portfolio={key: _evidence_item_from_dict(item) for key, item in (payload.get("portfolio") or {}).items() if isinstance(item, dict)},
            fundamental=fundamental,
            diagnostics=dict(payload.get("diagnostics") or {}),
        )

    @classmethod
    def from_json(cls, payload: str) -> "EvidenceBundle":
        return cls.from_dict(json.loads(payload))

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
    "sec_companyfacts": 1.0,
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

# Indices have no company financials; they are judged on valuation, income, and
# composition risk, sourced from the tradable proxy ETF (see committee/tools/index_proxy.py).
_INDEX_DRIVER_KEYS: dict[str, tuple[str, ...]] = {
    "index_pe": ("index_pe", "trailing_pe"),
    "index_forward_pe": ("index_forward_pe", "forward_pe"),
    "index_dividend_yield": ("index_dividend_yield", "dividend_yield"),
    "top_holdings_concentration": ("top_holdings_concentration",),
    "sector_concentration": ("sector_concentration",),
    "proxy_aum": ("proxy_aum",),
    "proxy_expense_ratio": ("proxy_expense_ratio",),
}

_FUNDAMENTAL_PROMPT_KEY_MAP: dict[str, str] = {}
for _driver_keys in (_FUNDAMENTAL_DRIVER_KEYS, _INDEX_DRIVER_KEYS):
    for _metric_name, _aliases in _driver_keys.items():
        for _alias in _aliases:
            _FUNDAMENTAL_PROMPT_KEY_MAP.setdefault(_alias, _metric_name)


@dataclass(frozen=True)
class EvidenceChecklistModule:
    name: str
    label: str
    templates: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    missing_items: tuple[tuple[str, tuple[str, ...]], ...] = ()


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


def make_evidence_item(
    key: str,
    value: Any,
    source: str,
    source_type: EvidenceSourceType,
    confidence: float = 1.0,
    as_of: str | None = None,
    period_end: str | None = None,
    fiscal_year: int | None = None,
    fiscal_period: str | None = None,
    unit: str | None = None,
    taxonomy_tag: str | None = None,
    filing_date: str | None = None,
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
        period_end=period_end,
        fiscal_year=fiscal_year,
        fiscal_period=fiscal_period,
        unit=unit,
        taxonomy_tag=taxonomy_tag,
        filing_date=filing_date,
        url=url,
        formula=formula,
        raw_inputs=raw_inputs,
        source_periods=source_periods,
        source_types=source_types,
    )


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
