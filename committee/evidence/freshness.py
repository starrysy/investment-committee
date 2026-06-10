from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from committee.evidence.models import EvidenceBundle, EvidenceSourceType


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
