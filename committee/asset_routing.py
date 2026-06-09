from __future__ import annotations

from dataclasses import dataclass
from typing import Any


_EXPLICIT_US_TICKERS = {"AAPL", "NVDA"}
_EXPLICIT_LSE_TICKERS = {"BARC.L", "LLOY.L", "NWG.L"}
_EXPLICIT_UK_BANK_TICKERS = {"BARC.L", "LLOY.L", "NWG.L"}
_EXPLICIT_HK_TICKERS = {"0700.HK", "9988.HK"}
_EXPLICIT_INDEX_TICKERS = {"NDX", "^NDX", ".NDX"}
_EXPLICIT_ETF_TICKERS = {"CNDX", "CSPX", "EQQQ", "VUAG"}
_EXPLICIT_ADR_TICKERS = {"ASML", "BABA", "TSM", "TSMC"}
_NVDA_SUBTYPE = "semiconductor_ai_accelerator_platform"
_TEMPLATE_PRIORITY = ("etf", "index", "uk_bank", "uk_stock", "hk_stock", "us_bank", "adr", _NVDA_SUBTYPE, "stock")
_REGULATORY_FRAMES = {
    "etf": "Exchange-traded fund",
    "index": "Benchmark index",
    "uk_bank": "UK bank / prudential regime",
    "uk_stock": "UK-listed operating company",
    "hk_stock": "HK-listed operating company",
    "us_bank": "US bank / SEC filer",
    "adr": "ADR / foreign issuer",
    _NVDA_SUBTYPE: "Listed operating company",
    "stock": "Listed operating company",
}
_PRIMARY_SOURCE_FRAMES = {
    "etf": "Fund factsheet / prospectus / holdings",
    "index": "Index methodology / market data / benchmark factsheet",
    "uk_bank": "UK annual report / interim report / RNS / Pillar 3",
    "uk_stock": "UK annual report / interim report / RNS",
    "hk_stock": "HKEX annual report / interim report / announcements",
    "us_bank": "SEC EDGAR 10-K / 10-Q",
    "adr": "20-F / 6-K / issuer disclosure",
    _NVDA_SUBTYPE: "SEC EDGAR 10-K / 10-Q",
    "stock": "SEC EDGAR 10-K / 10-Q",
}
_TEMPLATE_FALLBACKS = {
    "etf": ("etf",),
    "index": ("index",),
    "uk_bank": ("uk_bank", "uk_stock"),
    "uk_stock": ("uk_stock",),
    "hk_stock": ("hk_stock",),
    "us_bank": ("us_bank", "stock"),
    "adr": ("adr", "stock"),
    _NVDA_SUBTYPE: (_NVDA_SUBTYPE, "stock"),
    "stock": ("stock",),
}


@dataclass(frozen=True)
class AssetRouting:
    primary_template: str
    asset_templates: tuple[str, ...]
    regulatory_frame: str
    primary_source_frame: str


@dataclass(frozen=True)
class TradableProxyResolution:
    analysis_target: str
    execution_target: str | None
    tradable_proxy_options: tuple[str, ...]
    requires_proxy: bool
    note: str


def _text(value: Any) -> str:
    return str(value or "").strip()


def _looks_like_bank(info: dict[str, Any]) -> bool:
    sector = _text(info.get("sector", "")).lower()
    industry = _text(info.get("industry", "")).lower()
    company = _text(info.get("longName", info.get("shortName", ""))).lower()
    haystack = " ".join([sector, industry, company])
    return any(token in haystack for token in ("bank", "banking", "lender", "financial services", "deposit"))


def looks_like_bank(info: dict[str, Any]) -> bool:
    return _looks_like_bank(info)


def explicit_ticker_defaults(ticker: str) -> dict[str, str]:
    ticker = _text(ticker).upper()
    if ticker == "MU":
        return {
            "exchange": "NMS",
            "country": "usa",
            "quote_currency": "USD",
            "reporting_currency": "USD",
            "market_template": "semiconductor_memory_cyclical",
        }
    if ticker == "NVDA":
        return {
            "exchange": "NMS",
            "country": "usa",
            "quote_currency": "USD",
            "reporting_currency": "USD",
            "market_template": _NVDA_SUBTYPE,
        }
    if ticker in _EXPLICIT_US_TICKERS:
        return {
            "exchange": "NMS",
            "country": "usa",
            "quote_currency": "USD",
            "reporting_currency": "USD",
            "market_template": "stock",
        }
    if ticker in _EXPLICIT_LSE_TICKERS:
        return {
            "exchange": "LSE",
            "country": "united kingdom",
            "quote_currency": "GBX",
            "reporting_currency": "GBP",
            "market_template": "uk_bank",
        }
    if ticker in _EXPLICIT_HK_TICKERS:
        return {
            "exchange": "HKEX",
            "country": "hong kong",
            "quote_currency": "HKD",
            "reporting_currency": "HKD",
            "market_template": "hk_stock",
        }
    if ticker in _EXPLICIT_ETF_TICKERS:
        return {
            "exchange": "LSE",
            "country": "united kingdom",
            "quote_currency": "GBX",
            "reporting_currency": "GBP",
            "market_template": "etf",
        }
    if ticker in _EXPLICIT_INDEX_TICKERS:
        return {
            "exchange": "INDEX",
            "country": "usa",
            "quote_currency": "USD",
            "reporting_currency": "USD",
            "market_template": "index",
        }
    if ticker in _EXPLICIT_ADR_TICKERS:
        country = {
            "ASML": "netherlands",
            "BABA": "china",
            "TSM": "taiwan",
        }.get(ticker, "")
        return {
            "exchange": "NMS",
            "country": country,
            "quote_currency": "USD",
            "reporting_currency": "USD",
            "market_template": "adr",
        }
    return {}


def is_bank_like(ticker: str, info: dict[str, Any] | None = None) -> bool:
    ticker_norm = _text(ticker).upper()
    info = info or {}
    return _looks_like_bank(info) or ticker_norm in _EXPLICIT_UK_BANK_TICKERS


def resolve_asset_defaults(ticker: str) -> dict[str, str]:
    return explicit_ticker_defaults(ticker)


def resolve_asset_template(ticker: str, info: dict[str, Any] | None = None) -> str:
    return resolve_asset_routing(ticker, info).primary_template


def _ordered_templates(*templates: str) -> tuple[str, ...]:
    seen: list[str] = []
    for template in templates:
        text = _text(template).lower()
        if text and text not in seen:
            seen.append(text)
    ordered = [template for template in _TEMPLATE_PRIORITY if template in seen]
    for template in seen:
        if template not in ordered:
            ordered.append(template)
    return tuple(ordered)


def resolve_asset_routing(ticker: str, info: dict[str, Any] | None = None) -> AssetRouting:
    info = info or {}
    ticker_norm = _text(ticker).upper()
    quote_type = _text(info.get("quoteType", "")).upper()
    exchange = _text(info.get("exchange", "")).upper()
    country = _text(info.get("country", "")).lower()
    defaults = explicit_ticker_defaults(ticker_norm)
    is_bank = _looks_like_bank(info) or ticker_norm in _EXPLICIT_UK_BANK_TICKERS

    market_template_default = defaults.get("market_template", "")
    primary_template = "stock"
    if market_template_default == "etf" or ticker_norm in _EXPLICIT_ETF_TICKERS or (quote_type == "ETF" and not market_template_default):
        primary_template = "etf"
    elif market_template_default == "index" or ticker_norm in _EXPLICIT_INDEX_TICKERS or quote_type == "INDEX":
        primary_template = "index"
    elif ticker_norm.endswith(".HK") or ticker_norm in _EXPLICIT_HK_TICKERS or exchange in {"HKG", "HKEX"} or "hong kong" in country:
        primary_template = "hk_stock"
    elif ticker_norm.endswith(".L") or ticker_norm in _EXPLICIT_LSE_TICKERS or exchange == "LSE" or "united kingdom" in country or country == "uk":
        primary_template = "uk_bank" if is_bank else "uk_stock"
    elif market_template_default == "adr" or ticker_norm in _EXPLICIT_ADR_TICKERS or (
        quote_type == "EQUITY" and country not in {"usa", "united states", "us"} and exchange in {"NYQ", "NMS", "ASE", "PNK", "OBB"}
    ):
        primary_template = "adr"
    elif market_template_default and market_template_default not in {"stock"}:
        primary_template = market_template_default
    elif market_template_default == "stock" or ticker_norm in _EXPLICIT_US_TICKERS or (quote_type == "EQUITY" and country in {"usa", "united states", "us"}):
        primary_template = "us_bank" if is_bank else "stock"

    fallback_templates = _TEMPLATE_FALLBACKS.get(primary_template, (primary_template,))
    return AssetRouting(
        primary_template=primary_template,
        asset_templates=_ordered_templates(*fallback_templates),
        regulatory_frame=_REGULATORY_FRAMES.get(primary_template, _REGULATORY_FRAMES["stock"]),
        primary_source_frame=_PRIMARY_SOURCE_FRAMES.get(primary_template, _PRIMARY_SOURCE_FRAMES["stock"]),
    )


def resolve_tradable_proxy_resolution(
    ticker: str,
    info: dict[str, Any] | None = None,
    execution: dict[str, Any] | None = None,
    account_country: str | None = None,
) -> TradableProxyResolution:
    info = info or {}
    execution = execution or {}
    ticker_norm = _text(ticker).upper()
    routing = resolve_asset_routing(ticker_norm, info)
    if routing.primary_template != "index":
        return TradableProxyResolution(
            analysis_target=ticker_norm,
            execution_target=ticker_norm or None,
            tradable_proxy_options=(),
            requires_proxy=False,
            note="",
        )

    account_country_norm = _text(account_country).lower()
    market_country = _text(info.get("country", "")).lower()
    exchange = _text(info.get("exchange", "")).upper()
    quote_type = _text(info.get("quoteType", "")).upper()
    allow_etfs = bool(execution.get("allow_etfs", True))

    if account_country_norm in {"united states", "usa", "us"}:
        proxy_options = ("QQQ",)
    elif account_country_norm in {"united kingdom", "uk"}:
        proxy_options = ("CNDX", "EQQQ", "CNX1")
    elif market_country in {"united states", "usa", "us"} or exchange in {"NMS", "NYQ", "NASDAQ"} or quote_type == "INDEX":
        proxy_options = ("QQQ", "CNDX", "EQQQ", "CNX1")
    else:
        proxy_options = ("CNDX", "EQQQ", "CNX1", "QQQ")

    execution_target = proxy_options[0] if allow_etfs and proxy_options else None
    if execution_target is None:
        note = "NDX is an index; use ETF proxy if buying."
    else:
        note = f"NDX is an index; use ETF proxy if buying. Analysis target remains NDX; execution target is {execution_target}."

    return TradableProxyResolution(
        analysis_target=ticker_norm,
        execution_target=execution_target,
        tradable_proxy_options=proxy_options,
        requires_proxy=True,
        note=note,
    )


def infer_asset_type(ticker: str, info: dict[str, Any] | None = None) -> str:
    return resolve_asset_template(ticker, info)
