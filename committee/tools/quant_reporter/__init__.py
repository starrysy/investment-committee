"""Markdown report builder — quantitative analysis, one section per method."""
from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from committee.asset_routing import resolve_tradable_proxy_resolution
from committee.evidence import EvidenceBundle, make_evidence_item
from committee.market_metadata import resolve_market_metadata
from committee.tools import calculations as ind
from committee.tools.index_proxy import fetch_proxy_metrics
from committee.tools.market_data import get_ticker, normalize_history_frame
from committee.tools.quant_reporter.compute import _ComputeMixin
from committee.tools.quant_reporter.formatting import _d, _pct, _safe, _section, _sub, _table  # noqa: F401  (re-exported for committee.tools.qual_reporter)
from committee.tools.quant_reporter.formatting_render import _FormatRenderMixin
from committee.tools.quant_reporter.fundamentals_render import _FundamentalsRenderMixin
from committee.tools.quant_reporter.sections_render import _SectionsRenderMixin
from committee.tools.quant_reporter.technical_render import _TechnicalRenderMixin
from committee.tools.sec_companyfacts import build_sec_companyfacts_evidence
from committee.tools.unit_normalizer import UnitNormalizer


class QuantReporter(_ComputeMixin):
    def __init__(
        self,
        ticker: str,
        t: yf.Ticker,
        hist: pd.DataFrame,
        info: dict,
        peer_data: Optional[dict] = None,
    ):
        self.ticker = ticker.upper()
        self.t = t
        self.hist = hist.copy()
        self.info = info
        self.peer_data = peer_data  # {TICK: {hist, info, name}} — main ticker included first
        self.market = resolve_market_metadata(self.ticker, self.info)
        self.units = UnitNormalizer(self.market)

        self._precompute()

    def _precompute(self) -> None:
        h = self.hist
        close = h["Close"]

        mas = ind.moving_averages(close)
        h["MA20"], h["MA50"], h["MA200"] = mas["MA20"], mas["MA50"], mas["MA200"]
        h["RSI"] = ind.rsi(close)
        h["MACD"], h["MACD_Sig"], h["MACD_Hist"] = ind.macd(close)
        h["BB_Upper"], h["BB_Mid"], h["BB_Lower"], h["BB_PctB"] = ind.bollinger(close)
        h["Drawdown"] = ind.drawdown_series(close)

        self.daily_ret = close.pct_change().dropna()
        self.log_ret = np.log(close).diff().dropna()

        self._stats = ind.return_stats(self.daily_ret)
        self._ols = ind.ols_log_trend(close)
        self._var_data = ind.var_cvar(self.daily_ret)
        self._arch = ind.arch_test(self.log_ret)
        self._acf, self._pacf = ind.autocorrelation(self.log_ret, nlags=10)

        # CAPM — single SPY fetch, shared by time-series and summary sections
        self._capm: Optional[dict] = None
        try:
            spy = normalize_history_frame(get_ticker("SPY").history(period="2y"))
            if spy.empty or "Close" not in spy.columns:
                raise ValueError("SPY history unavailable")
            spy_lr = np.log(spy["Close"]).diff().dropna()
            if self.ticker != "SPY":
                self._capm = ind.capm(self.log_ret, spy_lr)
        except Exception:
            pass

    def build_evidence_bundle(self) -> EvidenceBundle:
        i = self.info
        close = float(self.hist["Close"].iloc[-1])
        current_price = _safe(i, "currentPrice", close)
        target = _safe(i, "targetMeanPrice")
        forward_eps = _safe(i, "forwardEps", float("nan"))
        proxy_resolution = resolve_tradable_proxy_resolution(self.ticker, self.info) if self.market.has_template("index") else None
        sec_items, sec_diagnostics = build_sec_companyfacts_evidence(self.ticker, self.info)

        quant: dict[str, Any] = {}
        quant["current_price"] = make_evidence_item(
            "current_price",
            self.units.price(current_price),
            "yfinance snapshot",
            "yfinance",
            confidence=0.99,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["market_cap"] = make_evidence_item(
            "market_cap",
            self.units.market_cap(_safe(i, "marketCap", None)),
            "yfinance snapshot",
            "yfinance",
            confidence=0.95,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["trailing_pe"] = make_evidence_item(
            "trailing_pe",
            self.units.valuation_multiple(
                _safe(i, "trailingPE", None),
                negative_reference=_safe(i, "trailingEps", None),
            ),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["forward_pe"] = make_evidence_item(
            "forward_pe",
            self.units.valuation_multiple(
                _safe(i, "forwardPE", None),
                negative_reference=_safe(i, "forwardEps", None),
            ),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["forward_eps"] = make_evidence_item(
            "forward_eps",
            self.units.eps(forward_eps if pd.notna(forward_eps) else None),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["trailing_eps"] = make_evidence_item(
            "trailing_eps",
            self.units.eps(_safe(i, "trailingEps", None)),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["revenue_ttm"] = make_evidence_item(
            "revenue_ttm",
            self.units.revenue(_safe(i, "totalRevenue", None)),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["profit_margin"] = make_evidence_item(
            "profit_margin",
            self.units.profit_margin(_safe(i, "profitMargins", None)),
            "yfinance snapshot",
            "yfinance",
            confidence=0.9,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["beta"] = make_evidence_item(
            "beta",
            self.units.unitless(_safe(i, "beta", None), decimals=2),
            "yfinance snapshot",
            "yfinance",
            confidence=0.85,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["dividend_yield"] = make_evidence_item(
            "dividend_yield",
            self.units.dividend_yield(_safe(i, "dividendYield", None)),
            "yfinance snapshot",
            "yfinance",
            confidence=0.85,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["analyst_target"] = make_evidence_item(
            "analyst_target",
            self.units.analyst_target(target),
            "yfinance snapshot",
            "yfinance",
            confidence=0.8,
            as_of=str(self.hist.index[-1].date()),
        )
        quant["ma_20"] = make_evidence_item("ma_20", self.units.price(self.hist["MA20"].iloc[-1], metric_name="ma_20"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["ma_50"] = make_evidence_item("ma_50", self.units.price(self.hist["MA50"].iloc[-1], metric_name="ma_50"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["ma_200"] = make_evidence_item("ma_200", self.units.price(self.hist["MA200"].iloc[-1], metric_name="ma_200"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["rsi"] = make_evidence_item("rsi", self.units.unitless(self.hist["RSI"].iloc[-1], decimals=1, metric_name="rsi"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["macd"] = make_evidence_item("macd", self.units.unitless(self.hist["MACD"].iloc[-1], metric_name="macd"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["macd_signal"] = make_evidence_item("macd_signal", self.units.unitless(self.hist["MACD_Sig"].iloc[-1], metric_name="macd_signal"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["macd_hist"] = make_evidence_item("macd_hist", self.units.unitless(self.hist["MACD_Hist"].iloc[-1], metric_name="macd_hist"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["bollinger_pctb"] = make_evidence_item("bollinger_pctb", self.units.percent(self.hist["BB_PctB"].iloc[-1], metric_name="bollinger_pctb"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["drawdown"] = make_evidence_item("drawdown", self.units.percent(self.hist["Drawdown"].iloc[-1], metric_name="drawdown"), "computed technicals", "computed", 0.99, str(self.hist.index[-1].date()))
        quant["annualised_volatility"] = make_evidence_item("annualised_volatility", self.units.volatility(self._stats.get("ann_vol")), "computed statistics", "computed", 0.98, str(self.hist.index[-1].date()))
        quant["sharpe"] = make_evidence_item("sharpe", self.units.unitless(self._stats.get("sharpe"), metric_name="sharpe"), "computed statistics", "computed", 0.98, str(self.hist.index[-1].date()))
        quant["capm_alpha"] = make_evidence_item("capm_alpha", self.units.percent((self._capm or {}).get("alpha_annual"), metric_name="capm_alpha"), "computed CAPM", "computed", 0.9, str(self.hist.index[-1].date()))
        quant["capm_beta"] = make_evidence_item("capm_beta", self.units.unitless((self._capm or {}).get("beta"), metric_name="capm_beta"), "computed CAPM", "computed", 0.9, str(self.hist.index[-1].date()))
        quant["var_95"] = make_evidence_item("var_95", self.units.var(self._var_data.get("var_95")), "computed risk", "computed", 0.98, str(self.hist.index[-1].date()))
        quant["cvar_95"] = make_evidence_item("cvar_95", self.units.var(self._var_data.get("cvar_95")), "computed risk", "computed", 0.98, str(self.hist.index[-1].date()))
        if self.market.has_template("index"):
            quant.update(self._index_proxy_items(proxy_resolution))
        else:
            quant.update(self._extract_fundamental_items())

        diagnostics = {
            "data_range": {
                "start": str(self.hist.index[0].date()),
                "end": str(self.hist.index[-1].date()),
                "rows": int(len(self.hist)),
            },
            "peer_count": len(self.peer_data or {}),
            "proxy_resolution": (
                {
                    "analysis_target": proxy_resolution.analysis_target,
                    "execution_target": proxy_resolution.execution_target,
                    "tradable_proxy_options": list(proxy_resolution.tradable_proxy_options),
                    "requires_proxy": proxy_resolution.requires_proxy,
                    "note": proxy_resolution.note,
                }
                if proxy_resolution is not None
                else None
            ),
        }
        if sec_diagnostics:
            diagnostics["sec_companyfacts"] = sec_diagnostics

        return EvidenceBundle(
            asset=self._asset(),
            quant=quant,
            sec=sec_items,
            diagnostics=diagnostics,
        )

    def _index_proxy_items(self, proxy_resolution) -> dict[str, Any]:
        """Index evidence sourced from the tradable proxy ETF (valuation / income / concentration)."""
        symbol = proxy_resolution.execution_target if proxy_resolution is not None else None
        metrics = fetch_proxy_metrics(symbol)
        if not metrics:
            return {}
        source = f"proxy ETF {metrics.get('proxy_symbol', symbol or '')} (yfinance)"
        as_of = str(self.hist.index[-1].date())
        items: dict[str, Any] = {}
        for key in (
            "index_pe",
            "index_forward_pe",
            "index_dividend_yield",
            "top_holdings_concentration",
            "sector_concentration",
            "proxy_aum",
            "proxy_expense_ratio",
        ):
            if key in metrics:
                items[key] = make_evidence_item(key, metrics[key], source, "yfinance", confidence=0.85, as_of=as_of)
        return items

    def build(self) -> str:
        """Render the full Markdown report (delegates to the render layer)."""
        return QuantReportRenderer(self).build()


class QuantReportRenderer(
    _FormatRenderMixin,
    _TechnicalRenderMixin,
    _FundamentalsRenderMixin,
    _SectionsRenderMixin,
):
    """Markdown rendering for a QuantReporter.

    Holds the compute object and forwards unknown attributes (state + compute
    methods) to it, so render methods read ``self.hist`` / ``self.units`` /
    ``self._extract_fundamental_items()`` exactly as before.
    """

    def __init__(self, reporter: "QuantReporter"):
        self._r = reporter

    def __getattr__(self, name: str):
        return getattr(self._r, name)
