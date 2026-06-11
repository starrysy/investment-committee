"""Proxy-ETF evidence for index tickers.

An index (e.g. NDX) has no company financials, and yfinance returns no usable data
for the index symbol itself. The decision-relevant evidence — valuation, income, size,
and composition / concentration risk — comes from the tradable proxy ETF selected by
``resolve_tradable_proxy_resolution`` (e.g. QQQ for NDX).
"""
from __future__ import annotations

from typing import Any

from committee.tools.market_data import get_ticker


def _num(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _top_holdings_weight(holdings: Any) -> float | None:
    """Sum of the proxy's top-holding weights (concentration), or None."""
    columns = getattr(holdings, "columns", None)
    if columns is None:
        return None
    try:
        weight_col = next(
            (c for c in columns if "percent" in str(c).lower() or "weight" in str(c).lower()),
            None,
        )
        if weight_col is None:
            return None
        total = float(holdings[weight_col].sum())
    except Exception:
        return None
    return total if total > 0 else None


def fetch_proxy_metrics(symbol: str | None) -> dict[str, Any]:
    """Return index-relevant metrics derived from the proxy ETF, or ``{}`` on failure.

    Every field is best-effort: anything yfinance omits is simply left out, so the
    fundamental builder reports it as a genuinely-missing index driver.
    """
    if not symbol:
        return {}
    try:
        ticker = get_ticker(symbol)
        info = ticker.info or {}
    except Exception:
        return {}

    metrics: dict[str, Any] = {}
    for key, field in (
        ("index_pe", "trailingPE"),
        ("index_forward_pe", "forwardPE"),
        ("index_dividend_yield", "dividendYield"),
        ("proxy_expense_ratio", "annualReportExpenseRatio"),
    ):
        value = _num(info.get(field))
        if value is not None:
            metrics[key] = value
    aum = _num(info.get("totalAssets")) or _num(info.get("netAssets"))
    if aum is not None:
        metrics["proxy_aum"] = aum

    try:
        funds = ticker.funds_data
    except Exception:
        funds = None
    if funds is not None:
        try:
            weights = funds.sector_weightings
            if isinstance(weights, dict) and weights:
                top = max((_num(w) or 0.0) for w in weights.values())
                if top > 0:
                    metrics["sector_concentration"] = top
        except Exception:
            pass
        try:
            conc = _top_holdings_weight(funds.top_holdings)
            if conc is not None:
                metrics["top_holdings_concentration"] = conc
        except Exception:
            pass

    if metrics:
        metrics["proxy_symbol"] = str(symbol).upper()
    return metrics
