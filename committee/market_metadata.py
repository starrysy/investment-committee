from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from committee.asset_routing import resolve_asset_defaults, resolve_asset_routing

_MINOR_CURRENCY_CODES = {"GBX", "GBPX"}
_TICKER_SUFFIXES: dict[str, dict[str, str]] = {
    ".L": {"exchange": "LSE", "country": "united kingdom", "quote_currency": "GBX", "reporting_currency": "GBP"},
    ".HK": {"exchange": "HKEX", "country": "hong kong", "quote_currency": "HKD", "reporting_currency": "HKD"},
    ".TO": {"exchange": "TSX", "country": "canada", "quote_currency": "CAD", "reporting_currency": "CAD"},
    ".PA": {"exchange": "EPA", "country": "france", "quote_currency": "EUR", "reporting_currency": "EUR"},
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _unique_text_values(*values: Any) -> list[str]:
    unique: list[str] = []
    for value in values:
        text = _text(value)
        if text and text not in unique:
            unique.append(text)
    return unique


def _currency_symbol(code: str) -> str:
    code = _text(code).upper()
    return {
        "USD": "$",
        "CAD": "C$",
        "GBP": "£",
        "GBX": "£",
        "GBPX": "£",
        "HKD": "HK$",
        "EUR": "€",
        "JPY": "¥",
    }.get(code, "$")


def _normalise_percent(value: Any) -> float | None:
    if value is None:
        return None
    try:
        amount = float(value)
    except Exception:
        return None
    if abs(amount) <= 1.5:
        amount *= 100
    return amount


@dataclass
class MarketMetadata:
    ticker: str
    exchange: str = ""
    country: str = ""
    quote_type: str = ""
    market_template: str = "stock"
    asset_templates: tuple[str, ...] = field(default_factory=tuple)
    regulatory_frame: str = "Listed operating company"
    primary_source_frame: str = "SEC EDGAR 10-K / 10-Q"
    quote_currency: str = "USD"
    reporting_currency: str = "USD"
    display_currency: str = "USD"
    reporting_scale: float = 1.0
    price_unit: str = ""
    resolution_status: str = "resolved"
    resolution_warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def asset_template(self) -> str:
        return self.market_template

    @property
    def quote_symbol(self) -> str:
        return _currency_symbol(self.quote_currency)

    @property
    def reporting_symbol(self) -> str:
        return _currency_symbol(self.reporting_currency)

    @property
    def quote_price_suffix(self) -> str:
        if self.quote_currency.upper() in _MINOR_CURRENCY_CODES:
            return "p"
        return ""

    def scale_value(self, value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value) * self.reporting_scale
        except Exception:
            return None

    def format_price(self, value: Any, decimals: int = 2) -> str:
        if value is None:
            return "N/A"
        try:
            raw = float(value)
        except Exception:
            return "N/A"
        unit = self.price_unit or self.quote_price_suffix or self.quote_symbol
        if unit == "p":
            formatted = f"{raw:,.{decimals}f}".rstrip("0").rstrip(".")
            return f"{formatted}{unit}"
        if unit in {"$", "£", "€", "¥", "C$", "HK$"}:
            return f"{unit}{raw:,.{decimals}f}"
        return f"{raw:,.{decimals}f}{unit}"

    def format_money(self, value: Any, decimals: int = 2) -> str:
        scaled = self.scale_value(value)
        if scaled is None:
            return "N/A"
        return f"{self.reporting_symbol}{scaled:,.{decimals}f}"

    def format_percent(self, value: Any, decimals: int = 2) -> str:
        pct = _normalise_percent(value)
        if pct is None:
            return "N/A"
        return f"{pct:.{decimals}f}%"

    def format_large_money(self, value: Any, decimals: int = 2) -> str:
        scaled = self.scale_value(value)
        if scaled is None:
            return "N/A"
        abs_value = abs(scaled)
        if abs_value >= 1e12:
            return f"{self.reporting_symbol}{scaled/1e12:,.{decimals}f}T"
        if abs_value >= 1e9:
            return f"{self.reporting_symbol}{scaled/1e9:,.{decimals}f}B"
        if abs_value >= 1e6:
            return f"{self.reporting_symbol}{scaled/1e6:,.{decimals}f}M"
        return self.format_money(value, decimals=decimals)

    def template_list(self) -> list[str]:
        templates = [template for template in self.asset_templates if template]
        if self.market_template and self.market_template not in templates:
            templates.insert(0, self.market_template)
        return templates or [self.market_template]

    def has_template(self, template: str) -> bool:
        template_norm = _text(template).lower()
        return template_norm in {candidate.lower() for candidate in self.template_list()}

    def metadata_line(self) -> str:
        unit = self.price_unit or self.quote_price_suffix or self.quote_symbol or "unknown"
        exchange = self.exchange or "unknown"
        country = self.country or "unknown"
        quote = self.quote_currency or "unknown"
        reporting = self.reporting_currency or "unknown"
        display = self.display_currency or "unknown"
        resolution = f" &nbsp;·&nbsp; resolution={self.resolution_status}" if self.resolution_status != "resolved" else ""
        return (
            f"**Metadata:** exchange={exchange} &nbsp;·&nbsp; country={country} &nbsp;·&nbsp; "
            f"quote currency={quote} &nbsp;·&nbsp; reporting currency={reporting} &nbsp;·&nbsp; "
            f"price unit={unit} &nbsp;·&nbsp; display currency={display} &nbsp;·&nbsp; "
            f"asset template={self.market_template}{resolution}"
        )


def resolve_market_metadata(ticker: str, info: dict[str, Any] | None = None) -> MarketMetadata:
    info = info or {}
    ticker_norm = _text(ticker).upper()
    defaults = resolve_asset_defaults(ticker_norm)
    exchange = _text(info.get("exchange", "")).upper()
    country = _text(info.get("country", "")).lower()
    quote_type = _text(info.get("quoteType", "")).upper()
    suffix_meta = next((meta for suffix, meta in _TICKER_SUFFIXES.items() if ticker_norm.endswith(suffix)), {})
    warnings: list[str] = []

    def pick_value(label: str, candidates: tuple[Any, ...], fallback: str = "") -> str:
        unique = _unique_text_values(*candidates)
        if len(unique) > 1:
            warnings.append(f"{label} mismatch: {', '.join(unique)}")
        for candidate in candidates:
            text = _text(candidate)
            if text:
                return text
        return fallback

    exchange_candidates = (defaults.get("exchange", ""), exchange, suffix_meta.get("exchange", ""))
    country_candidates = (defaults.get("country", ""), country, suffix_meta.get("country", ""))
    quote_currency_candidates = (
        defaults.get("quote_currency", ""),
        _text(info.get("currency", "")),
        suffix_meta.get("quote_currency", ""),
    )
    resolved_quote_currency = pick_value("quote currency", quote_currency_candidates, fallback="USD").upper() or "USD"
    reporting_currency_candidates = (
        defaults.get("reporting_currency", ""),
        _text(info.get("financialCurrency", "")),
        suffix_meta.get("reporting_currency", ""),
    )

    resolved_exchange = pick_value("exchange", exchange_candidates)
    resolved_country = pick_value("country", country_candidates)
    resolved_reporting_currency = pick_value(
        "reporting currency",
        reporting_currency_candidates,
        fallback=resolved_quote_currency,
    ).upper() or resolved_quote_currency
    resolved_display_currency = resolved_reporting_currency or resolved_quote_currency
    resolved_country = resolved_country or "unknown"
    price_unit = "p" if resolved_quote_currency in _MINOR_CURRENCY_CODES else _currency_symbol(resolved_quote_currency)

    route_info = {
        **info,
        "exchange": resolved_exchange,
        "country": resolved_country,
        "quoteType": quote_type,
        "currency": resolved_quote_currency,
        "financialCurrency": resolved_reporting_currency,
    }
    routing = resolve_asset_routing(ticker_norm, route_info)
    market_template = defaults.get("market_template") or routing.primary_template
    resolution_status = "ambiguous" if warnings else "resolved"

    if quote_type == "ETF" and market_template != "etf":
        warnings.append(f"quote type mismatch: {quote_type} vs {market_template}")

    reporting_scale = 1.0
    if market_template in {"uk_stock", "uk_bank"} and resolved_quote_currency in _MINOR_CURRENCY_CODES:
        reporting_scale = 0.01

    if market_template == "hk_stock":
        return MarketMetadata(
            ticker=ticker_norm,
            exchange=resolved_exchange or "HKEX",
            country=resolved_country or "hong kong",
            quote_type=quote_type or "EQUITY",
            market_template=market_template,
            asset_templates=routing.asset_templates,
            regulatory_frame=routing.regulatory_frame,
            primary_source_frame=routing.primary_source_frame,
            quote_currency=resolved_quote_currency,
            reporting_currency=resolved_reporting_currency,
            display_currency=resolved_display_currency,
            reporting_scale=1.0,
            price_unit=price_unit,
            resolution_status=resolution_status,
            resolution_warnings=tuple(warnings),
        )

    if market_template == "index":
        return MarketMetadata(
            ticker=ticker_norm,
            exchange=resolved_exchange or "INDEX",
            country=resolved_country or "usa",
            quote_type=quote_type or "INDEX",
            market_template=market_template,
            asset_templates=routing.asset_templates,
            regulatory_frame=routing.regulatory_frame,
            primary_source_frame=routing.primary_source_frame,
            quote_currency=resolved_quote_currency,
            reporting_currency=resolved_reporting_currency,
            display_currency=resolved_display_currency,
            reporting_scale=1.0,
            price_unit=price_unit,
            resolution_status=resolution_status,
            resolution_warnings=tuple(warnings),
        )

    if market_template in {"uk_stock", "uk_bank"}:
        return MarketMetadata(
            ticker=ticker_norm,
            exchange=resolved_exchange or "LSE",
            country=resolved_country or "united kingdom",
            quote_type=quote_type or "EQUITY",
            market_template=market_template,
            asset_templates=routing.asset_templates,
            regulatory_frame=routing.regulatory_frame,
            primary_source_frame=routing.primary_source_frame,
            quote_currency=resolved_quote_currency,
            reporting_currency=resolved_reporting_currency,
            display_currency=resolved_display_currency,
            reporting_scale=reporting_scale,
            price_unit=price_unit,
            resolution_status=resolution_status,
            resolution_warnings=tuple(warnings),
        )

    if market_template == "etf":
        return MarketMetadata(
            ticker=ticker_norm,
            exchange=resolved_exchange,
            country=resolved_country,
            quote_type=quote_type or "ETF",
            market_template=market_template,
            asset_templates=routing.asset_templates,
            regulatory_frame=routing.regulatory_frame,
            primary_source_frame=routing.primary_source_frame,
            quote_currency=resolved_quote_currency,
            reporting_currency=resolved_reporting_currency,
            display_currency=resolved_display_currency,
            reporting_scale=1.0,
            price_unit=price_unit,
            resolution_status=resolution_status,
            resolution_warnings=tuple(warnings),
        )

    if market_template == "adr":
        return MarketMetadata(
            ticker=ticker_norm,
            exchange=resolved_exchange,
            country=resolved_country,
            quote_type=quote_type or "EQUITY",
            market_template=market_template,
            asset_templates=routing.asset_templates,
            regulatory_frame=routing.regulatory_frame,
            primary_source_frame=routing.primary_source_frame,
            quote_currency=resolved_quote_currency,
            reporting_currency=resolved_reporting_currency,
            display_currency=resolved_display_currency,
            reporting_scale=1.0,
            price_unit=price_unit,
            resolution_status=resolution_status,
            resolution_warnings=tuple(warnings),
        )

    return MarketMetadata(
        ticker=ticker_norm,
        exchange=resolved_exchange,
        country=resolved_country,
        quote_type=quote_type or "EQUITY",
        market_template=market_template,
        asset_templates=routing.asset_templates,
        regulatory_frame=routing.regulatory_frame,
        primary_source_frame=routing.primary_source_frame,
        quote_currency=resolved_quote_currency,
        reporting_currency=resolved_reporting_currency,
        display_currency=resolved_display_currency,
        reporting_scale=1.0,
        price_unit=price_unit,
        resolution_status=resolution_status,
        resolution_warnings=tuple(warnings),
    )
