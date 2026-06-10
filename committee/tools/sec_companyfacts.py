from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from committee.asset_routing import resolve_asset_routing
from committee.evidence import EvidenceItem, make_evidence_item
from committee.market_metadata import resolve_market_metadata
from committee.tools.http import http_get

SEC_SOURCE_NAME = "sec_companyfacts"
SEC_SOURCE_TYPE = "sec_companyfacts"
COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / "committee/data/cache/sec_companyfacts"
LEGACY_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache/sec"
DEFAULT_USER_AGENT = "investment-committee/1.0 (contact: set SEC_USER_AGENT)"
OFFLINE_ENV = "SEC_COMPANYFACTS_OFFLINE"
DEFAULT_MIN_INTERVAL_SECONDS = 0.5
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")

_ACCEPTED_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}

_FIELD_SPECS: dict[str, dict[str, Any]] = {
    "revenue": {
        "tags": (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "Revenues",
        ),
        "units": ("USD",),
        "confidence": 0.95,
    },
    "gross_profit": {"tags": ("GrossProfit",), "units": ("USD",), "confidence": 0.95},
    "operating_income": {"tags": ("OperatingIncomeLoss",), "units": ("USD",), "confidence": 0.95},
    "net_income": {"tags": ("NetIncomeLoss",), "units": ("USD",), "confidence": 0.95},
    "eps_basic": {
        "tags": ("EarningsPerShareBasic",),
        "units": ("USD/shares", "USD"),
        "confidence": 0.95,
    },
    "eps_diluted": {
        "tags": ("EarningsPerShareDiluted",),
        "units": ("USD/shares", "USD"),
        "confidence": 0.95,
    },
    "operating_cash_flow": {
        "tags": ("NetCashProvidedByUsedInOperatingActivities",),
        "units": ("USD",),
        "confidence": 0.95,
    },
    "capex": {
        "tags": ("PaymentsToAcquirePropertyPlantAndEquipment",),
        "units": ("USD",),
        "confidence": 0.94,
    },
    "cash": {
        "tags": ("CashAndCashEquivalentsAtCarryingValue",),
        "units": ("USD",),
        "confidence": 0.95,
    },
    "debt": {
        "tags": (
            "LongTermDebtAndFinanceLeaseObligations",
            "LongTermDebt",
            "LongTermDebtCurrent",
            "LongTermDebtNoncurrent",
            "DebtCurrent",
        ),
        "units": ("USD",),
        "confidence": 0.93,
    },
    "shares": {
        "tags": (
            "CommonStockSharesOutstanding",
            "WeightedAverageNumberOfDilutedSharesOutstanding",
            "WeightedAverageNumberOfSharesOutstandingBasic",
        ),
        "units": ("shares",),
        "confidence": 0.92,
    },
}


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except Exception:
        return None


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        amount = float(value)
    except Exception:
        return None
    if amount != amount or amount in {float("inf"), float("-inf")}:
        return None
    return amount


def _is_acceptable_form(form: Any) -> bool:
    normalized = str(form or "").strip().upper()
    return normalized in _ACCEPTED_FORMS


def _safe_text(value: Any) -> str:
    return str(value or "").strip()


def _extract_contact_email(user_agent: str) -> str | None:
    match = _EMAIL_RE.search(user_agent)
    if match:
        return match.group(0)
    return None


def _normalize_ticker(ticker: str) -> str:
    return _safe_text(ticker).upper()


def _history_point(
    *,
    row: dict[str, Any],
    tag: str,
    unit: str,
    value: Any,
    confidence: float,
    filing_url: str | None,
) -> EvidenceItem:
    return make_evidence_item(
        tag,
        value,
        SEC_SOURCE_NAME,
        SEC_SOURCE_TYPE,
        confidence=confidence,
        as_of=row.get("end"),
        period_end=row.get("end"),
        fiscal_year=_as_int(row.get("fy")),
        fiscal_period=_safe_text(row.get("fp")) or None,
        unit=unit,
        taxonomy_tag=tag,
        filing_date=row.get("filed"),
        url=filing_url,
    )


def _history_payload(
    row: dict[str, Any],
    tag: str,
    unit: str,
    value: Any,
    confidence: float,
) -> dict[str, Any]:
    return {
        "period": row.get("end"),
        "value": value,
        "fiscal_year": _as_int(row.get("fy")),
        "fiscal_period": _safe_text(row.get("fp")) or None,
        "unit": unit,
        "taxonomy_tag": tag,
        "filing_date": row.get("filed"),
        "source": SEC_SOURCE_NAME,
        "source_type": SEC_SOURCE_TYPE,
        "confidence": confidence,
    }


def _eligible_for_companyfacts(ticker: str, info: dict[str, Any] | None = None) -> bool:
    market = resolve_market_metadata(ticker, info)
    routing = resolve_asset_routing(ticker, info)
    country = market.country.strip().lower()
    if market.has_template("index") or market.has_template("etf"):
        return False
    if routing.primary_template in {"index", "etf", "adr"}:
        return False
    return market.quote_type.upper() == "EQUITY" and country in {"usa", "united states", "us"}


def _rows_for_tag(
    facts: dict[str, Any],
    tag: str,
    units: tuple[str, ...],
) -> list[dict[str, Any]]:
    tag_obj = facts.get("facts", {}).get("us-gaap", {}).get(tag, {})
    units_map = tag_obj.get("units", {}) if isinstance(tag_obj, dict) else {}
    rows: list[dict[str, Any]] = []
    for unit in units:
        for row in units_map.get(unit, []) or []:
            if not isinstance(row, dict):
                continue
            if row.get("val") is None or not row.get("filed") or not row.get("end"):
                continue
            if not _is_acceptable_form(row.get("form")):
                continue
            rows.append({**row, "unit": unit})

    rows.sort(
        key=lambda row: (
            _safe_text(row.get("filed")),
            _safe_text(row.get("end")),
            _safe_text(row.get("fp")),
            _safe_text(row.get("form")),
        ),
        reverse=True,
    )

    seen: set[tuple[Any, ...]] = set()
    unique_rows: list[dict[str, Any]] = []
    for row in rows:
        identity = (
            row.get("filed"),
            row.get("end"),
            row.get("fy"),
            row.get("fp"),
            row.get("val"),
            row.get("unit"),
            row.get("form"),
        )
        if identity in seen:
            continue
        seen.add(identity)
        unique_rows.append(row)
    return unique_rows


def _latest_row(facts: dict[str, Any], tag: str, units: tuple[str, ...]) -> tuple[dict[str, Any] | None, str | None]:
    rows = _rows_for_tag(facts, tag, units)
    if not rows:
        return None, None
    return rows[0], rows[0].get("unit")


def _history_rows(
    facts: dict[str, Any],
    tags: tuple[str, ...],
    units: tuple[str, ...],
    limit: int = 4,
) -> list[tuple[dict[str, Any], str, str]]:
    rows: list[tuple[dict[str, Any], str, str]] = []
    for tag in tags:
        for row in _rows_for_tag(facts, tag, units):
            rows.append((row, tag, row.get("unit", units[0] if units else "")))
    rows.sort(
        key=lambda item: (
            _safe_text(item[0].get("filed")),
            _safe_text(item[0].get("end")),
            _safe_text(item[0].get("fp")),
            _safe_text(item[0].get("form")),
        ),
        reverse=True,
    )
    unique: list[tuple[dict[str, Any], str, str]] = []
    seen_periods: set[tuple[Any, ...]] = set()
    for row, tag, unit in rows:
        identity = (
            row.get("filed"),
            row.get("end"),
            row.get("fy"),
            row.get("fp"),
            row.get("val"),
            tag,
        )
        if identity in seen_periods:
            continue
        seen_periods.add(identity)
        unique.append((row, tag, unit))
        if len(unique) >= limit:
            break
    return unique


def _first_series(
    facts: dict[str, Any],
    tags: tuple[str, ...],
    units: tuple[str, ...],
) -> tuple[str, list[dict[str, Any]]] | None:
    for tag in tags:
        rows = _rows_for_tag(facts, tag, units)
        if rows:
            return tag, rows
    return None


def _companyfacts_url(cik: str) -> str:
    return COMPANYFACTS_URL.format(cik=cik)


class SecClient:
    def __init__(
        self,
        user_agent: str | None = None,
        cache_dir: str | Path | None = None,
        min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS,
        offline: bool | None = None,
    ) -> None:
        self.user_agent = (user_agent or os.environ.get("SEC_USER_AGENT") or DEFAULT_USER_AGENT).strip()
        self.from_address = (os.environ.get("SEC_FROM") or _extract_contact_email(self.user_agent) or "").strip()
        self.cache_dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
        self._legacy_cache_dir = LEGACY_CACHE_DIR if cache_dir is None else None
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self.offline = _env_flag(OFFLINE_ENV) if offline is None else bool(offline)
        self._last_request_ts = 0.0
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if self._legacy_cache_dir is not None:
            self._legacy_cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_paths(self, cache_key: str) -> list[Path]:
        paths = [self.cache_dir / f"{cache_key}.json"]
        if self._legacy_cache_dir is not None:
            legacy_path = self._legacy_cache_dir / f"{cache_key}.json"
            if legacy_path not in paths:
                paths.append(legacy_path)
        return paths

    def get_json(self, url: str, cache_key: str) -> dict[str, Any]:
        cache_paths = self._cache_paths(cache_key)
        for cache_path in cache_paths:
            if cache_path.exists():
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                for target_path in cache_paths:
                    if target_path == cache_path:
                        continue
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    if not target_path.exists():
                        shutil.copyfile(cache_path, target_path)
                return data
        if self.offline:
            raise RuntimeError(f"SEC Company Facts is offline and cache miss for {cache_key}")

        elapsed = time.time() - self._last_request_ts if self._last_request_ts else None
        if elapsed is not None and elapsed < self.min_interval_seconds:
            time.sleep(self.min_interval_seconds - elapsed)

        response = http_get(
            url,
            headers={
                "User-Agent": self.user_agent,
                **({"From": self.from_address} if self.from_address else {}),
                "Accept-Encoding": "gzip, deflate",
                "Accept": "application/json",
            },
            timeout=30,
        )
        self._last_request_ts = time.time()
        response.raise_for_status()
        data = response.json()
        for cache_path in self._cache_paths(cache_key):
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        return data


def cik_for_ticker(ticker: str, client: SecClient) -> str | None:
    data = client.get_json(COMPANY_TICKERS_URL, "company_tickers")
    ticker_upper = _normalize_ticker(ticker)
    for row in data.values():
        if not isinstance(row, dict):
            continue
        if _normalize_ticker(row.get("ticker", "")) != ticker_upper:
            continue
        cik = row.get("cik_str")
        if cik is None:
            return None
        try:
            return f"{int(cik):010d}"
        except Exception:
            return None
    return None


def fetch_companyfacts(cik: str, client: SecClient) -> dict[str, Any]:
    return client.get_json(_companyfacts_url(cik), f"companyfacts_{cik}")


def extract_companyfacts_evidence(
    ticker: str,
    info: dict[str, Any] | None,
    facts: dict[str, Any],
    *,
    cik: str | None = None,
    filing_url: str | None = None,
) -> dict[str, EvidenceItem]:
    if not _eligible_for_companyfacts(ticker, info):
        return {}

    resolved_filing_url = filing_url or (f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json" if cik else None)
    output: dict[str, EvidenceItem] = {}

    raw_rows: dict[str, tuple[dict[str, Any], str, dict[str, Any]]] = {}
    for field, spec in _FIELD_SPECS.items():
        for tag in spec["tags"]:
            row, unit = _latest_row(facts, tag, tuple(spec["units"]))
            if row is None:
                continue
            raw_rows[field] = (row, unit or spec["units"][0], spec)
            break

    def _raw_value(field: str, row: dict[str, Any]) -> Any:
        value = row.get("val")
        if field == "capex" and value is not None:
            numeric = _as_float(value)
            return None if numeric is None else -abs(numeric)
        return value

    for field, (row, unit, spec) in raw_rows.items():
        tag = next(tag for tag in spec["tags"] if _rows_for_tag(facts, tag, tuple(spec["units"])))
        item = _history_point(
            row=row,
            tag=field,
            unit=unit,
            value=_raw_value(field, row),
            confidence=float(spec["confidence"]),
            filing_url=resolved_filing_url,
        )
        item.taxonomy_tag = tag
        output[field] = item

    revenue_spec = _FIELD_SPECS["revenue"]
    revenue_series = _first_series(facts, revenue_spec["tags"], tuple(revenue_spec["units"]))
    if revenue_series is not None:
        revenue_tag, revenue_rows = revenue_series
        history = [
            _history_payload(
                row=row,
                tag=revenue_tag,
                unit=row.get("unit", revenue_spec["units"][0]),
                value=row.get("val"),
                confidence=float(revenue_spec["confidence"]),
            )
            for row in revenue_rows[:4]
        ]
        output["revenue_history"] = make_evidence_item(
            "revenue_history",
            history,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.95 if len(history) > 1 else 0.92,
            as_of=history[0]["period"],
            period_end=history[0]["period"],
            fiscal_year=history[0]["fiscal_year"],
            fiscal_period=history[0]["fiscal_period"],
            unit="USD",
            taxonomy_tag=revenue_tag,
            filing_date=history[0]["filing_date"],
            url=resolved_filing_url,
            source_periods=[point["period"] for point in history if point.get("period")],
            source_types=[SEC_SOURCE_TYPE for _ in history],
        )
        if len(history) >= 2:
            current = _as_float(history[0].get("value"))
            previous = _as_float(history[1].get("value"))
            if current is not None and previous not in (None, 0):
                growth = (current - previous) / abs(previous)
                output["revenue_growth"] = make_evidence_item(
                    "revenue_growth",
                    growth,
                    SEC_SOURCE_NAME,
                    SEC_SOURCE_TYPE,
                    confidence=0.9,
                    as_of=history[0]["period"],
                    period_end=history[0]["period"],
                    fiscal_year=history[0]["fiscal_year"],
                    fiscal_period=history[0]["fiscal_period"],
                    unit="ratio",
                    taxonomy_tag=history[0]["taxonomy_tag"],
                    filing_date=history[0]["filing_date"],
                    url=resolved_filing_url,
                    formula="revenue_growth = (current_revenue - previous_revenue) / abs(previous_revenue)",
                    raw_inputs={"current_revenue": current, "previous_revenue": previous},
                    source_periods=[history[0]["period"], history[1]["period"]],
                    source_types=[SEC_SOURCE_TYPE],
                )

    eps_series = _first_series(
        facts,
        _FIELD_SPECS["eps_diluted"]["tags"] + _FIELD_SPECS["eps_basic"]["tags"],
        tuple(_FIELD_SPECS["eps_basic"]["units"]),
    )
    if eps_series is not None:
        eps_tag, eps_rows = eps_series
        history = [
            _history_payload(
                row=row,
                tag=eps_tag,
                unit=row.get("unit", _FIELD_SPECS["eps_basic"]["units"][0]),
                value=row.get("val"),
                confidence=0.95,
            )
            for row in eps_rows[:4]
        ]
        output["eps_history"] = make_evidence_item(
            "eps_history",
            history,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.93 if len(history) > 1 else 0.9,
            as_of=history[0]["period"],
            period_end=history[0]["period"],
            fiscal_year=history[0]["fiscal_year"],
            fiscal_period=history[0]["fiscal_period"],
            unit="USD/share",
            taxonomy_tag=eps_tag,
            filing_date=history[0]["filing_date"],
            url=resolved_filing_url,
            source_periods=[point["period"] for point in history if point.get("period")],
            source_types=[SEC_SOURCE_TYPE for _ in history],
        )

    revenue_item = output.get("revenue")
    revenue_value = _as_float(revenue_item.value) if revenue_item is not None else None
    gross_profit_item = output.get("gross_profit")
    gross_profit = _as_float(gross_profit_item.value) if gross_profit_item is not None else None
    if gross_profit is not None and revenue_value not in (None, 0):
        item = make_evidence_item(
            "gross_margin",
            gross_profit / revenue_value,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.9,
            as_of=gross_profit_item.as_of,
            period_end=gross_profit_item.period_end,
            fiscal_year=gross_profit_item.fiscal_year,
            fiscal_period=gross_profit_item.fiscal_period,
            unit="ratio",
            taxonomy_tag=gross_profit_item.taxonomy_tag,
            filing_date=gross_profit_item.filing_date,
            url=resolved_filing_url,
            raw_inputs={"gross_profit": gross_profit, "revenue": revenue_value},
            source_periods=[gross_profit_item.period_end, revenue_item.period_end],
            source_types=[SEC_SOURCE_TYPE],
        )
        output["gross_margin"] = item

    operating_income_item = output.get("operating_income")
    operating_income = _as_float(operating_income_item.value) if operating_income_item is not None else None
    if operating_income is not None and revenue_value not in (None, 0):
        item = make_evidence_item(
            "operating_margin",
            operating_income / revenue_value,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.9,
            as_of=operating_income_item.as_of,
            period_end=operating_income_item.period_end,
            fiscal_year=operating_income_item.fiscal_year,
            fiscal_period=operating_income_item.fiscal_period,
            unit="ratio",
            taxonomy_tag=operating_income_item.taxonomy_tag,
            filing_date=operating_income_item.filing_date,
            url=resolved_filing_url,
            raw_inputs={"operating_income": operating_income, "revenue": revenue_value},
            source_periods=[operating_income_item.period_end, revenue_item.period_end],
            source_types=[SEC_SOURCE_TYPE],
        )
        output["operating_margin"] = item

    net_income_item = output.get("net_income")
    net_income = _as_float(net_income_item.value) if net_income_item is not None else None
    if net_income is not None and revenue_value not in (None, 0):
        item = make_evidence_item(
            "net_margin",
            net_income / revenue_value,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.9,
            as_of=net_income_item.as_of,
            period_end=net_income_item.period_end,
            fiscal_year=net_income_item.fiscal_year,
            fiscal_period=net_income_item.fiscal_period,
            unit="ratio",
            taxonomy_tag=net_income_item.taxonomy_tag,
            filing_date=net_income_item.filing_date,
            url=resolved_filing_url,
            raw_inputs={"net_income": net_income, "revenue": revenue_value},
            source_periods=[net_income_item.period_end, revenue_item.period_end],
            source_types=[SEC_SOURCE_TYPE],
        )
        output["net_margin"] = item

    operating_cash_flow_item = output.get("operating_cash_flow")
    operating_cash_flow = _as_float(operating_cash_flow_item.value) if operating_cash_flow_item is not None else None
    capex_item = output.get("capex")
    capex_value = _as_float(capex_item.value) if capex_item is not None else None
    if operating_cash_flow is not None and capex_value is not None:
        output["free_cash_flow"] = make_evidence_item(
            "free_cash_flow",
            operating_cash_flow + capex_value,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.92,
            as_of=operating_cash_flow_item.as_of,
            period_end=operating_cash_flow_item.period_end,
            fiscal_year=operating_cash_flow_item.fiscal_year,
            fiscal_period=operating_cash_flow_item.fiscal_period,
            unit="USD",
            taxonomy_tag=operating_cash_flow_item.taxonomy_tag,
            filing_date=operating_cash_flow_item.filing_date,
            url=resolved_filing_url,
            formula="free_cash_flow = operating_cash_flow + capex",
            raw_inputs={"operating_cash_flow": operating_cash_flow, "capex": capex_value},
            source_periods=[operating_cash_flow_item.period_end, capex_item.period_end if capex_item else None],
            source_types=[SEC_SOURCE_TYPE],
        )

    cash_item = output.get("cash")
    debt_item = output.get("debt")
    cash_and_debt: list[dict[str, Any]] = []
    if cash_item is not None:
        cash_and_debt.append(
            {
                "label": "cash",
                "period": cash_item.period_end,
                "value": cash_item.value,
                "unit": cash_item.unit,
                "taxonomy_tag": cash_item.taxonomy_tag,
                "filing_date": cash_item.filing_date,
                "source": SEC_SOURCE_NAME,
                "source_type": SEC_SOURCE_TYPE,
            }
        )
    if debt_item is not None:
        cash_and_debt.append(
            {
                "label": "debt",
                "period": debt_item.period_end,
                "value": debt_item.value,
                "unit": debt_item.unit,
                "taxonomy_tag": debt_item.taxonomy_tag,
                "filing_date": debt_item.filing_date,
                "source": SEC_SOURCE_NAME,
                "source_type": SEC_SOURCE_TYPE,
            }
        )
    if cash_and_debt:
        output["cash_and_debt"] = make_evidence_item(
            "cash_and_debt",
            cash_and_debt,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.92,
            as_of=cash_item.period_end if cash_item is not None else debt_item.period_end if debt_item is not None else None,
            period_end=cash_item.period_end if cash_item is not None else debt_item.period_end if debt_item is not None else None,
            fiscal_year=cash_item.fiscal_year if cash_item is not None else debt_item.fiscal_year if debt_item is not None else None,
            fiscal_period=cash_item.fiscal_period if cash_item is not None else debt_item.fiscal_period if debt_item is not None else None,
            unit="USD",
            taxonomy_tag=(cash_item.taxonomy_tag if cash_item is not None else debt_item.taxonomy_tag if debt_item is not None else None),
            filing_date=cash_item.filing_date if cash_item is not None else debt_item.filing_date if debt_item is not None else None,
            url=resolved_filing_url,
            source_periods=[entry.get("period") for entry in cash_and_debt if entry.get("period")],
            source_types=[SEC_SOURCE_TYPE],
        )

    share_series = _first_series(
        facts,
        (
            "WeightedAverageNumberOfDilutedSharesOutstanding",
            "WeightedAverageNumberOfSharesOutstandingBasic",
            "CommonStockSharesOutstanding",
        ),
        ("shares",),
    )
    if share_series is not None:
        share_tag, share_rows = share_series
        history = [
            _history_payload(
                row=row,
                tag=share_tag,
                unit=row.get("unit", "shares"),
                value=row.get("val"),
                confidence=0.92,
            )
            for row in share_rows[:4]
        ]
        output["share_count"] = make_evidence_item(
            "share_count",
            history,
            SEC_SOURCE_NAME,
            SEC_SOURCE_TYPE,
            confidence=0.91 if len(history) > 1 else 0.88,
            as_of=history[0]["period"],
            period_end=history[0]["period"],
            fiscal_year=history[0]["fiscal_year"],
            fiscal_period=history[0]["fiscal_period"],
            unit="shares",
            taxonomy_tag=share_tag,
            filing_date=history[0]["filing_date"],
            url=resolved_filing_url,
            source_periods=[point["period"] for point in history if point.get("period")],
            source_types=[SEC_SOURCE_TYPE for _ in history],
        )
        if len(history) >= 2:
            current = _as_float(history[0].get("value"))
            previous = _as_float(history[1].get("value"))
            if current is not None and previous not in (None, 0):
                output["share_dilution"] = make_evidence_item(
                    "share_dilution",
                    {
                        "basis": "shares",
                        "from_period": history[1]["period"],
                        "to_period": history[0]["period"],
                        "previous_shares": previous,
                        "current_shares": current,
                        "absolute_change": current - previous,
                        "percent_change": (current - previous) / abs(previous),
                        "direction": "dilution" if current > previous else ("reduction" if current < previous else "flat"),
                    },
                    SEC_SOURCE_NAME,
                    SEC_SOURCE_TYPE,
                    confidence=0.9,
                    as_of=history[0]["period"],
                    period_end=history[0]["period"],
                    fiscal_year=history[0]["fiscal_year"],
                    fiscal_period=history[0]["fiscal_period"],
                    unit="ratio",
                    taxonomy_tag=history[0]["taxonomy_tag"],
                    filing_date=history[0]["filing_date"],
                    url=resolved_filing_url,
                    formula="share_dilution = (current_shares - previous_shares) / abs(previous_shares)",
                    raw_inputs={"current_shares": current, "previous_shares": previous},
                    source_periods=[history[0]["period"], history[1]["period"]],
                    source_types=[SEC_SOURCE_TYPE],
                )

    return output


def build_sec_companyfacts_evidence(
    ticker: str,
    info: dict[str, Any] | None = None,
    *,
    client: SecClient | None = None,
) -> tuple[dict[str, EvidenceItem], dict[str, Any]]:
    info = info or {}
    diagnostics: dict[str, Any] = {
        "ticker": _normalize_ticker(ticker),
        "enabled": False,
        "status": "skipped",
        "reason": "not eligible",
    }
    if not _eligible_for_companyfacts(ticker, info):
        return {}, diagnostics

    client = client or SecClient()
    try:
        cik = cik_for_ticker(ticker, client)
        if not cik:
            diagnostics.update({"enabled": True, "status": "unavailable", "reason": "CIK not found"})
            return {}, diagnostics
        facts = fetch_companyfacts(cik, client)
        items = extract_companyfacts_evidence(ticker, info, facts, cik=cik)
        diagnostics.update(
            {
                "enabled": True,
                "status": "loaded" if items else "empty",
                "cik": cik,
                "item_count": len(items),
                "cache_dir": str(client.cache_dir),
            }
        )
        return items, diagnostics
    except Exception as exc:
        diagnostics.update({"enabled": True, "status": "unavailable", "reason": str(exc)})
        return {}, diagnostics
