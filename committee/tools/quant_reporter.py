"""Markdown report builder — quantitative analysis, one section per method."""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from committee.evidence import (
    EvidenceBundle,
    FundamentalEvidence,
    ResolvedAsset,
    make_evidence_item,
    summarize_fundamental_source_quality,
)
from committee.asset_routing import resolve_asset_routing, resolve_tradable_proxy_resolution
from committee.market_metadata import resolve_market_metadata
from committee.tools import calculations as ind
from committee.tools.market_data import normalize_history_frame
from committee.tools.unit_normalizer import UnitNormalizer


def _pct(v: float, dec: int = 1) -> str:
    return f"{v:+.{dec}f}%"


def _d(ts) -> str:
    try:
        return pd.Timestamp(ts).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)


def _safe(info: dict, key: str, default=None):
    v = info.get(key, default)
    return default if v is None else v


def _table(headers: list, rows: list) -> str:
    h = "| " + " | ".join(str(x) for x in headers) + " |"
    sep = "| " + " | ".join("---" for _ in headers) + " |"
    body = "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in rows)
    return f"{h}\n{sep}\n{body}"


def _section(num: str, title: str, body: str) -> str:
    return f"## {num}. {title}\n\n{body.strip()}"


def _sub(title: str, body: str) -> str:
    return f"### {title}\n\n{body.strip()}"


# ── reporter ──────────────────────────────────────────────────────────────────

class QuantReporter:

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

    def _asset(self) -> ResolvedAsset:
        routing = resolve_asset_routing(self.ticker, self.info)
        return ResolvedAsset(
            ticker=self.ticker,
            display_name=str(_safe(self.info, "longName", _safe(self.info, "shortName", self.ticker))),
            asset_type=routing.primary_template,
            asset_templates=routing.asset_templates,
            exchange=str(_safe(self.info, "exchange", "")),
            currency=self.market.reporting_currency,
            country=str(_safe(self.info, "country", "")),
            sector=str(_safe(self.info, "sector", "")),
            industry=str(_safe(self.info, "industry", "")),
        )

    def _price(self, value: Any, decimals: int = 2) -> str:
        return self.units.price(value, decimals=decimals).display_value

    def _money(self, value: Any, decimals: int = 2, *, metric_name: str = "money", allow_negative: bool = True) -> str:
        return self.units.money(value, decimals=decimals, metric_name=metric_name, allow_negative=allow_negative).display_value

    def _money_large(self, value: Any, decimals: int = 2, *, metric_name: str = "money", allow_negative: bool = True) -> str:
        return self.units.money(
            value,
            decimals=decimals,
            large=True,
            metric_name=metric_name,
            allow_negative=allow_negative,
        ).display_value

    def _percent(self, value: Any, decimals: int = 2, *, metric_name: str = "percent") -> str:
        return self.units.percent(value, decimals=decimals, metric_name=metric_name).display_value

    def _normalized_display(self, metric: Any) -> str:
        display_value = getattr(metric, "display_value", None)
        if display_value is None:
            return str(metric)
        if str(display_value) == "Invalid":
            return "Invalid"
        return str(display_value)

    @staticmethod
    def _format_period_context(metric: Any) -> str:
        source_periods = getattr(metric, "source_periods", None)
        periods = []
        if isinstance(source_periods, list):
            periods = [str(period) for period in source_periods if period]
        if not periods:
            period = getattr(metric, "period", None)
            if period:
                periods = [str(period)]
        if len(set(periods)) <= 1:
            return ""

        unique_periods: list[str] = []
        for period in periods:
            if period not in unique_periods:
                unique_periods.append(period)
        if len(unique_periods) == 1:
            return f" ({unique_periods[0]})"
        return f" (Periods: {', '.join(unique_periods)})"

    def _dividend_yield(self, value: Any, decimals: int = 2) -> str:
        metric = self.units.dividend_yield(value, decimals=decimals)
        if metric.normalized_value is None:
            return metric.display_value
        if metric.normalized_value > 25:
            return "Invalid"
        if metric.normalized_value > 15:
            return f"Suspect ({metric.display_value})"
        return metric.display_value

    def _pe(self, value: Any, eps: Any = None, decimals: int = 1) -> str:
        return self.units.ratio(
            value,
            decimals=decimals,
            metric_name="pe",
            negative_reference=eps,
            negative_display="N/A (negative EPS)",
        ).display_value

    @staticmethod
    def _source_types(*types: str | None) -> list[str]:
        seen: list[str] = []
        for source_type in types:
            if not source_type:
                continue
            if source_type not in seen:
                seen.append(source_type)
        return seen

    @staticmethod
    def _periods(*periods: str | None) -> list[str]:
        return [period for period in periods if period]

    def _index_market_data_quality_checks(self) -> list[str]:
        if not self.market.has_template("index"):
            return []

        warnings: list[str] = []
        current = self._numeric_value(_safe(self.info, "currentPrice", None))
        low = self._numeric_value(_safe(self.info, "fiftyTwoWeekLow", None))
        high = self._numeric_value(_safe(self.info, "fiftyTwoWeekHigh", None))

        if low is not None and low <= 0:
            warnings.append("52-week low is zero or negative, so the low watermark is unreliable.")
        if high is not None and current is not None and high < current:
            warnings.append("52-week high is below the current price, so the market snapshot is suspicious.")
        if low is not None and high is not None and low > high:
            warnings.append("52-week low is above 52-week high, so the range metadata is inconsistent.")
        if current is not None and low is not None and current < low:
            warnings.append("Current price is below the reported 52-week low, so the range metadata is unreliable.")
        if current is not None and high is not None and current > high:
            warnings.append("Current price is above the reported 52-week high, so the range metadata is unreliable.")

        volume = self._volume_series()
        if volume is None:
            warnings.append("Volume data is unavailable or all zero, so technical analysis is price-only.")
        return warnings

    def _volume_series(self) -> pd.Series | None:
        if "Volume" not in self.hist.columns:
            return None
        volume = pd.to_numeric(self.hist["Volume"], errors="coerce")
        if volume.dropna().empty:
            return None
        if (volume.fillna(0) <= 0).all():
            return None
        return volume

    def _index_52week_display(self, key: str, value: Any) -> str:
        if not self.market.has_template("index"):
            return self._price(value)

        numeric = self._numeric_value(value)
        if numeric is None or numeric <= 0:
            return "Unreliable"

        current = self._numeric_value(_safe(self.info, "currentPrice", None))
        if key == "high" and current is not None and numeric < current:
            return "Unreliable"
        if key == "low" and current is not None and numeric > current:
            return "Unreliable"
        return self._price(value)

    def _price_history_title(self) -> str:
        if self._volume_series() is None:
            return "Price History & Moving Averages (Price-only)"
        return "Price History & Moving Averages"

    # ── pre-computation ───────────────────────────────────────────────────────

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
            spy = normalize_history_frame(yf.Ticker("SPY").history(period="2y"))
            if spy.empty or "Close" not in spy.columns:
                raise ValueError("SPY history unavailable")
            spy_lr = np.log(spy["Close"]).diff().dropna()
            if self.ticker != "SPY":
                self._capm = ind.capm(self.log_ret, spy_lr)
        except Exception:
            pass

    # ── section builders ──────────────────────────────────────────────────────

    def _header(self) -> str:
        h = self.hist
        name = _safe(self.info, "longName", self.ticker)
        sector = _safe(self.info, "sector", "")
        industry = _safe(self.info, "industry", "")
        meta = f"{sector} · {industry}" if sector else ""
        report_kind = "Index" if self.market.has_template("index") else "Stock"
        return (
            f"# {self.ticker} — Quantitative {report_kind} Report\n\n"
            f"> *{name}{(' | ' + meta) if meta else ''}*\n\n"
            f"{self.market.metadata_line()}\n\n"
            f"**Data range:** {_d(h.index[0])} → {_d(h.index[-1])} "
            f"({len(h)} trading days) &nbsp;·&nbsp; **Generated:** {date.today()}\n"
        )

    def _metrics(self) -> str:
        i = self.info
        close = self.hist["Close"].iloc[-1]
        target = _safe(i, "targetMeanPrice")
        forward_eps = _safe(i, "forwardEps", float("nan"))
        upside = ((target - close) / close * 100) if target else None
        rows = [
            ["Current Price",      self._price(_safe(i, 'currentPrice', close))],
            ["Market Cap",         self._money_large(_safe(i, 'marketCap', None), metric_name="market_cap", allow_negative=False)],
            ["52-Week High",       self._index_52week_display("high", _safe(i, 'fiftyTwoWeekHigh'))],
            ["52-Week Low",        self._index_52week_display("low", _safe(i, 'fiftyTwoWeekLow'))],
            ["P/E Ratio (TTM)",    self._pe(_safe(i, 'trailingPE', float('nan')), _safe(i, 'trailingEps', None)) if pd.notna(_safe(i,'trailingPE',float('nan'))) else "N/A"],
            ["Forward P/E",        self._pe(_safe(i, 'forwardPE', float('nan')), _safe(i, 'forwardEps', None)) if pd.notna(_safe(i,'forwardPE',float('nan'))) else "N/A"],
            ["Forward EPS",        self.units.eps(forward_eps).display_value if pd.notna(forward_eps) else "N/A"],
            ["EPS (TTM)",          self.units.eps(_safe(i, 'trailingEps', float('nan'))).display_value if pd.notna(_safe(i, 'trailingEps', float('nan'))) else "N/A"],
            ["Revenue (TTM)",      self.units.revenue(_safe(i, 'totalRevenue', None)).display_value],
            ["Profit Margin (snapshot)",      self._normalized_display(self.units.profit_margin(_safe(i, 'profitMargins', None)))],
            ["Beta (vs S&P 500)",  self.units.unitless(_safe(i,'beta',float('nan')), decimals=2, metric_name="beta").display_value if pd.notna(_safe(i,'beta',float('nan'))) else "N/A"],
            ["Dividend Yield (snapshot)",     self._dividend_yield(_safe(i, 'dividendYield', None))],
            ["Analyst Target",     f"{self.units.analyst_target(target).display_value} ({_pct(upside)} upside)" if target else "N/A"],
        ]
        return _section("1", "Key Metrics Snapshot", _table(["Metric", "Value"], rows))

    def _fundamental_metric_preview(self, metric: Any) -> str:
        validation_status = getattr(metric, "validation_status", "valid")
        period_context = self._format_period_context(metric)
        if validation_status == "invalid":
            return f"Invalid{period_context}"
        value = getattr(metric, "value", None)
        display_value = getattr(value, "display_value", None)
        if display_value is not None:
            preview = str(display_value)
            if validation_status != "valid":
                return f"{preview}{period_context}"
            return preview
        if isinstance(value, list):
            if not value:
                return "Empty"
            first = value[0]
            if isinstance(first, dict):
                parts = []
                period = first.get("period")
                raw = first.get("value")
                if period:
                    parts.append(str(period))
                if raw is not None:
                    parts.append(str(raw))
                if parts:
                    return " / ".join(parts) + f" ({len(value)} periods)"
            return f"List ({len(value)} items)"
        if isinstance(value, dict):
            keys = list(value.keys())
            if keys:
                preview = f"{len(keys)} items: {', '.join(str(k) for k in keys[:3])}"
                if validation_status != "valid":
                    return f"{preview}{period_context}"
                return preview
            return "Empty"
        preview = str(value)
        if validation_status != "valid":
            return f"{preview}{period_context}"
        return preview

    @staticmethod
    def _titleize_category(category: Any) -> str:
        return str(category).replace("_", " ").strip().title()

    def _fundamental_metric_status(self, metric: Any) -> str:
        validation_status = str(getattr(metric, "validation_status", "valid") or "valid")
        if validation_status == "valid":
            return "Valid"

        category = getattr(metric, "diagnostic_category", None)
        reason = getattr(metric, "diagnostic_reason", None)
        warning = None
        warnings = getattr(metric, "warnings", None)
        if isinstance(warnings, list) and warnings:
            warning = str(warnings[0]).rstrip(".")

        parts: list[str] = [validation_status.title()]
        if category and reason:
            parts.append(f"{self._titleize_category(category)}: {reason}")
        elif category:
            parts.append(self._titleize_category(category))
        elif reason:
            parts.append(str(reason))
        elif warning:
            parts.append(warning)
        else:
            parts.append("unknown")
        return " — ".join(parts[:2])

    def _fundamental_evidence_summary(self) -> str:
        if self.market.has_template("index"):
            close = self.hist["Close"].iloc[-1]
            start = self.hist["Close"].iloc[0]
            ret2y = (close / start - 1) * 100 if start else float("nan")
            target = _safe(self.info, "targetMeanPrice")
            pe = _safe(self.info, "trailingPE", float("nan"))
            fpe = _safe(self.info, "forwardPE", float("nan"))
            beta = _safe(self.info, "beta", float("nan"))
            proxy_resolution = resolve_tradable_proxy_resolution(self.ticker, self.info)
            quality_warnings = self._index_market_data_quality_checks()
            rows = [
                ["Price trend", f"{self._price(start)} → {self._price(close)}", "Use chart/returns stack"],
                ["2Y return", _pct(ret2y) if pd.notna(ret2y) else "N/A", "Benchmark momentum"],
                ["Valuation proxy", "Available" if pd.notna(pe) or pd.notna(fpe) or target else "Unavailable", "Use ETF/market proxy if needed"],
                ["Sector exposure", "Not applicable at index level", "Read from benchmark constituents, not company filings"],
                ["Macro sensitivity", self.units.unitless(beta, decimals=2, metric_name="beta").display_value if pd.notna(beta) else "N/A", "Use CAPM / correlation vs broad market"],
                ["Tradable proxy options", ", ".join(proxy_resolution.tradable_proxy_options) or "Unavailable", proxy_resolution.note or "Execution target should be a tradable ETF proxy"],
            ]
            body_parts = [
                "Index and benchmark coverage should be read as a market series, not a company dossier.",
                proxy_resolution.note,
            ]
            if quality_warnings:
                body_parts.append(
                    _sub(
                        "Market Data Quality",
                        "\n".join(f"- {warning}" for warning in quality_warnings),
                    )
                )
            body_parts.append(_sub("Benchmark Focus", _table(["Focus", "Current status", "Interpretation"], rows)))
            body = "\n\n".join(part for part in body_parts if part)
            return _section("0", "Index / Benchmark Lens", body)

        bundle = self.build_evidence_bundle()
        fundamental = bundle.fundamental
        if fundamental is None:
            return _section("0", "Fundamental Evidence Summary", "_Fundamental evidence is unavailable._")

        key_metrics = [
            ("Revenue history", "revenue_history"),
            ("Revenue growth", "revenue_growth"),
            ("Gross margin", "gross_margin"),
            ("Operating margin", "operating_margin"),
            ("Net margin", "net_margin"),
            ("EPS history", "eps_history"),
            ("Free cash flow", "free_cash_flow"),
            ("Capex", "capex"),
            ("Cash and debt", "cash_and_debt"),
            ("Share count", "share_count"),
            ("Customer concentration", "customer_concentration"),
            ("Segment revenue", "segment_revenue"),
            ("Segment margin", "segment_margin"),
        ]

        source_quality = summarize_fundamental_source_quality(fundamental) or {}
        rows = []
        for label, key in key_metrics:
            metric = fundamental.metrics.get(key)
            if metric is None:
                rows.append([label, "Missing", "Missing", "Missing"])
                continue
            rows.append(
                [
                    label,
                    self._fundamental_metric_preview(metric),
                    self._fundamental_metric_status(metric),
                    metric.source_name,
                ]
            )

        missing = ", ".join(fundamental.missing_fundamental_drivers) or "None"
        status = "Yes" if fundamental.decisive_claims_allowed else "No"
        warning = source_quality.get("warning")
        source_mix = source_quality.get("source_mix", "N/A")
        primary_share = float(source_quality.get("primary_share", 0.0))
        action_strength_cap = str(source_quality.get("action_strength_cap", "normal")).replace("_", " ").title()
        body = (
            f"**Fundamental completeness:** {fundamental.fundamental_completeness_score:.0%}\n\n"
            f"**Decisive claims allowed:** {status}\n\n"
            f"**Missing drivers:** {missing}\n\n"
            f"**Primary source share:** {primary_share:.0%}\n\n"
            f"**Source mix:** {source_mix}\n\n"
            f"**Action strength cap:** {action_strength_cap}\n\n"
        )
        if warning:
            body += _sub(
                "Source-Quality Caution",
                (
                    f"{warning}\n\n"
                    "Interpretation rule: when a report relies mostly on secondary or computed data, "
                    "treat completeness, confidence, and final action strength as capped until more primary disclosure is available."
                ),
            )
            body += "\n\n"
        body += _sub("Core Drivers", _table(["Driver", "Preview", "Status / Root cause", "Source"], rows))
        return _section("0", "Fundamental Evidence Summary", body)

    def _valuation_context(self) -> str:
        i = self.info
        sector = str(_safe(i, "sector", "") or "").lower()
        industry = str(_safe(i, "industry", "") or "").lower()
        close = self.hist["Close"].iloc[-1]
        pe = _safe(i, "trailingPE", float("nan"))
        fpe = _safe(i, "forwardPE", float("nan"))
        forward_eps = _safe(i, "forwardEps", float("nan"))

        asset_subtype = str(self.market.market_template or "").lower()
        cyclical_semis = (
            any(key in industry for key in ("semiconductor", "memory", "dram", "nand"))
            or ("technology" in sector and "semi" in industry)
        )
        accelerator_platform = asset_subtype == "semiconductor_ai_accelerator_platform"

        lines = [
            "**Source provenance:** key snapshot numbers (price, market cap, P/E, forward P/E, EPS, margin, dividend yield) are generated from the yfinance snapshot used by this report.",
            "**Interpretation rule:** a low forward P/E is only meaningful if the earnings embedded in it are robust; in cyclicals, it can be a mechanical artefact of peak or trough earnings.",
        ]
        if self.market.has_template("index"):
            lines.append(
                "**Index lens:** read this as a benchmark series. Company fundamentals are not the decision frame; sector mix, macro sensitivity, and tradable proxy choice matter more than issuer-level disclosure."
            )
        if pd.notna(forward_eps):
            lines.append(
                f"**Forward EPS snapshot:** yfinance reports forward EPS of {self.units.eps(forward_eps).display_value} at a current price of {self._price(close)}; that is the raw input behind the forward P/E, not proof that earnings will actually print at that level."
            )
        if pd.notna(pe) and pd.notna(fpe) and pe > 0 and fpe > 0 and abs(pe - fpe) / pe > 0.5:
            lines.append(
                f"**TTM vs forward gap:** TTM P/E ({pe:.1f}x) vs forward P/E ({fpe:.1f}x) is wide enough to demand a cycle check, a margin bridge, and a sensitivity check before anyone calls the stock cheap."
            )
        if accelerator_platform:
            lines.append(
                "**Cycle caution:** accelerator-platform names should be read against GPU supply, product mix, software attach, customer concentration, capex discipline, and peer response. Snapshot profitability alone does not establish durability."
            )
        elif cyclical_semis:
            lines.append(
                "**Cycle caution:** for memory-cycle names, the report should be read against pricing, mix, inventory digestion, capex discipline, customer concentration, and peer supply response. Snapshot profitability alone does not establish durability."
            )
        if (accelerator_platform or cyclical_semis) and pd.notna(fpe) and fpe > 0:
            scenario_rows = [
                ["Bear", "EPS -20%", f"{(fpe / 0.8):.1f}x", "Earnings disappoint / cycle normalises"],
                ["Base", "EPS flat", f"{fpe:.1f}x", "Consensus-like continuation"],
                ["Bull", "EPS +20%", f"{(fpe / 1.2):.1f}x", "Supply / pricing / mix surprise"],
            ]
            lines.append(
                "\n\n"
                + _sub(
                    "Illustrative Forward P/E Sensitivity",
                    _table(["Scenario", "EPS Shock", "Implied Forward P/E", "Interpretation"], scenario_rows)
                )
            )
        return _section("1b", "Valuation Context & Data Quality", "\n\n".join(lines))

    def _banking_lens(self) -> str:
        if not (self.market.has_template("uk_bank") or self.market.has_template("us_bank")):
            return ""

        i = self.info
        rows = [
            ["RoTE / ROE", self._percent(_safe(i, "returnOnEquity", None), metric_name="return_on_equity"), "Proxy from yfinance; primary source should be annual report / results presentation."],
            ["P/TBV", self.units.unitless(_safe(i, 'priceToBook', float('nan')), decimals=2, unit="x", metric_name="P/TBV").display_value if pd.notna(_safe(i, 'priceToBook', float('nan'))) else "Missing", "Use tangible book from the bank's financial statements."],
            ["Net interest margin", self._percent(_safe(i, "netInterestMargin", None), metric_name="net_interest_margin"), "Usually primary-source only."],
            ["Cost-income ratio", self._percent(_safe(i, "costIncomeRatio", None), metric_name="cost_income_ratio"), "Often reported in results decks / annual report."],
            ["Impairment charge / provisions", self._money_large(_safe(i, "impairmentCharge", None), metric_name="impairment_charge"), "Needs primary disclosures; not reliably covered by yfinance."],
            ["Loan growth", self._percent(_safe(i, "loanGrowth", None), metric_name="loan_growth"), "Typically from management commentary."],
            ["Deposit beta", self._percent(_safe(i, "depositBeta", None), metric_name="deposit_beta"), "Usually disclosed in investor materials."],
            ["Capital return coverage", self._percent(_safe(i, "capitalReturnCoverage", None), metric_name="capital_return_coverage"), "Primary-source disclosure expected."],
            ["Dividend payout ratio", self._percent(_safe(i, "payoutRatio", None), metric_name="payout_ratio"), "From annual report / results presentation."],
            ["Buyback size", self._money_large(_safe(i, "buybackSize", None), metric_name="buyback_size"), "Primary-source expected."],
            ["Regulatory capital buffer", self._percent(_safe(i, "regulatoryCapitalBuffer", None), metric_name="regulatory_capital_buffer"), "Usually in Pillar 3 / capital update."],
        ]
        body = (
            "Bank names should not be judged on generic revenue / margin framing alone. "
            "The decision set needs capital, liquidity, credit and payout coverage.")
        return _section("1c", "Banking Lens", body + "\n\n" + _sub("Core Banking Metrics", _table(["Metric", "Value", "Source note"], rows)))

    def _price_history(self) -> str:
        h = self.hist
        close, ma20, ma50, ma200 = (
            h["Close"].iloc[-1], h["MA20"].iloc[-1],
            h["MA50"].iloc[-1], h["MA200"].iloc[-1],
        )
        volume = self._volume_series()
        if close > ma20 > ma50 > ma200:
            trend = "**BULLISH STACK** — Close > MA20 > MA50 > MA200"
        elif close < ma20 < ma50 < ma200:
            trend = "**BEARISH STACK** — Close < MA20 < MA50 < MA200"
        elif close > ma50 and close > ma200:
            trend = "Moderate uptrend — above MA50 and MA200"
        elif close < ma50 and close < ma200:
            trend = "Moderate downtrend — below MA50 and MA200"
        else:
            trend = "Mixed — moving averages not aligned"

        vol_20 = volume.tail(20).mean() if volume is not None else None
        vol_last = volume.iloc[-1] if volume is not None else None

        recent_cols = ["Close", "MA20", "MA50", "MA200"] + (["Volume"] if "Volume" in h.columns else [])
        recent = h[recent_cols].tail(10)
        rows = [
            [
                _d(dt),
                self._price(r['Close']),
                self._price(r["MA20"]) if pd.notna(r["MA20"]) else "—",
                self._price(r["MA50"]) if pd.notna(r["MA50"]) else "—",
                self._price(r["MA200"]) if pd.notna(r["MA200"]) else "—",
                f"{r['Volume']/1e6:.1f}M" if volume is not None and "Volume" in r.index and pd.notna(r["Volume"]) else "N/A",
            ]
            for dt, r in recent.iterrows()
        ]
        price_only_note = "**Technical label:** price-only analysis\n\n" if volume is None else ""
        body = (
            price_only_note
            + f"**Trend:** {trend}\n\n"
            + f"**Levels:** Close {self._price(close)} | MA20 {self._price(ma20)} | MA50 {self._price(ma50)} | MA200 {self._price(ma200)}\n\n"
            + (
                f"**Volume:** 20-day avg {vol_20/1e6:.1f}M | Last {vol_last/1e6:.1f}M "
                f"({'above' if vol_last > vol_20 else 'below'} average)\n\n"
                if volume is not None and vol_20 is not None and vol_last is not None
                else "**Volume:** Unavailable\n\n"
            )
            + _sub("Recent 10 Trading Days", _table(["Date","Close","MA20","MA50","MA200","Volume"], rows))
        )
        return _section("2", self._price_history_title(), body)

    def _returns(self) -> str:
        close = self.hist["Close"]
        s = self._stats

        def _pr(n: int) -> str:
            return _pct((close.iloc[-1] / close.iloc[-n] - 1) * 100) if len(close) > n else "N/A"

        period_rows = [
            ["1 Week",  _pr(6)],  ["1 Month",  _pr(22)],
            ["3 Months", _pr(66)], ["6 Months", _pr(126)],
            ["1 Year",  _pr(252)], ["2 Years",  _pr(504)],
        ]
        bv, bd = s["best_day"]
        wv, wd = s["worst_day"]
        dist_rows = [
            ["Mean Daily Return",  _pct(s["mean_daily"])],
            ["Annualised Volatility", f"{s['ann_vol']:.1f}%"],
            ["Sharpe Ratio",       f"{s['sharpe']:.2f}"],
            ["Skewness",           f"{s['skewness']:.3f}"],
            ["Excess Kurtosis",    f"{s['excess_kurtosis']:.3f}"],
            ["Best Single Day",    f"{_pct(bv)} on {_d(bd)}"],
            ["Worst Single Day",   f"{_pct(wv)} on {_d(wd)}"],
            ["% Positive Days",    f"{s['pct_positive']:.1f}%"],
        ]
        body = (
            _sub("Period Returns", _table(["Period", "Return"], period_rows))
            + "\n\n"
            + _sub("Return Distribution", _table(["Metric", "Value"], dist_rows))
        )
        return _section("3", "Returns Analysis", body)

    def _rsi(self) -> str:
        h = self.hist
        rsi_now = h["RSI"].iloc[-1]
        if rsi_now > 70:
            sig = f"**OVERBOUGHT** ({rsi_now:.1f}) — momentum extended; pullback risk elevated"
        elif rsi_now < 30:
            sig = f"**OVERSOLD** ({rsi_now:.1f}) — potential mean-reversion bounce"
        elif rsi_now > 60:
            sig = f"Bullish ({rsi_now:.1f}) — strong momentum, not extreme"
        elif rsi_now < 40:
            sig = f"Bearish ({rsi_now:.1f}) — weak momentum"
        else:
            sig = f"Neutral ({rsi_now:.1f}) — no extreme reading"

        recent = h["RSI"].dropna().tail(10)
        rows = [
            [_d(dt), f"{v:.1f}", "Overbought" if v > 70 else ("Oversold" if v < 30 else "Neutral")]
            for dt, v in recent.items()
        ]
        body = (
            f"**Signal:** {sig}\n\n"
            + _sub("RSI (14) — Last 10 Sessions", _table(["Date", "RSI", "Zone"], rows))
        )
        return _section("4", "RSI (Relative Strength Index)", body)

    def _drawdown(self) -> str:
        h = self.hist
        dd = h["Drawdown"]
        cur_dd = dd.iloc[-1]
        max_dd = dd.min()
        max_dd_date = dd.idxmin()
        peak_before = h["Close"][:max_dd_date].idxmax()
        cur_peak = h["Close"].idxmax()
        trough_price = h["Close"][max_dd_date]
        recovery = (h["Close"].iloc[-1] / trough_price - 1) * 100

        rows = [
            ["Current Drawdown",        f"{cur_dd:.1f}%"],
            ["Current Peak",            f"{self._price(h['Close'][cur_peak])} on {_d(cur_peak)}"],
            ["Max Drawdown (period)",   f"{max_dd:.1f}%"],
            ["Date of Max Drawdown",    _d(max_dd_date)],
            ["Pre-DD Peak Price",       f"{self._price(h['Close'][peak_before])} on {_d(peak_before)}"],
            ["Trough Price",            self._price(trough_price)],
            ["Recovery from Trough",   f"{recovery:+.1f}%"],
        ]
        return _section("5", "Drawdown Analysis", _table(["Metric", "Value"], rows))

    def _analyst(self) -> str:
        parts = []

        # recommendations_summary gives clean Strong Buy/Buy/Hold/Sell counts
        try:
            rs = self.t.recommendations_summary
            if rs is not None and not rs.empty:
                # columns: period, strongBuy, buy, hold, sell, strongSell
                latest = rs.iloc[0]
                period_label = str(latest.get("period", "current"))
                rec_rows = []
                for col in ["strongBuy", "buy", "hold", "sell", "strongSell"]:
                    v = latest.get(col, 0)
                    if pd.notna(v) and int(v) > 0:
                        rec_rows.append([col, int(v)])
                if rec_rows:
                    parts.append(_sub(
                        f"Analyst Ratings Summary ({period_label})",
                        _table(["Rating", "# Analysts"], rec_rows)
                    ))
        except Exception:
            pass

        i = self.info
        target = _safe(i, "targetMeanPrice")
        current = _safe(i, "currentPrice", self.hist["Close"].iloc[-1])
        if target:
            upside = (target - current) / current * 100
            rows = [
                ["Consensus Rating",   _safe(i, "recommendationKey", "N/A").upper()],
                ["# of Analysts",      str(_safe(i, "numberOfAnalystOpinions", "N/A"))],
                ["Mean Target",        self._price(target)],
                ["High Target",        self._price(_safe(i,'targetHighPrice'))],
                ["Low Target",         self._price(_safe(i,'targetLowPrice'))],
                ["Current Price",      self._price(current)],
                ["Implied Upside",     _pct(upside)],
            ]
            parts.append(_sub("Price Targets", _table(["Metric", "Value"], rows)))

        body = "\n\n".join(parts) if parts else "_No analyst data available._"
        return _section("6", "Analyst Recommendations", body)

    def _peers(self) -> str:
        if not self.peer_data:
            return ""
        parts = []

        fund_rows = []
        for tick, d in self.peer_data.items():
            info = d["info"]
            b = "**" if tick == self.ticker else ""
            pe = _safe(info, "trailingPE", float("nan"))
            eps = _safe(info, "trailingEps", None)
            beta = _safe(info, "beta", float("nan"))
            peer_units = UnitNormalizer(resolve_market_metadata(tick, info))
            fund_rows.append([
                f"{b}{d.get('name', tick)}{b}",
                f"{b}{tick}{b}",
                f"{b}{peer_units.market_cap(_safe(info,'marketCap',None)).display_value}{b}",
                f"{b}{peer_units.valuation_multiple(pe, negative_reference=eps).display_value}{b}" if pd.notna(pe) else f"{b}N/A{b}",
                f"{b}{peer_units.revenue(_safe(info,'totalRevenue',None)).display_value}{b}",
                f"{b}{self._normalized_display(peer_units.profit_margin(_safe(info,'profitMargins',None)))}{b}",
                f"{b}{peer_units.unitless(beta, decimals=2, metric_name='beta').display_value}{b}" if pd.notna(beta) else f"{b}N/A{b}",
            ])
        parts.append(_sub(
            "Fundamentals",
            _table(["Company","Ticker","Mkt Cap","P/E","Revenue","Net Margin","Beta"], fund_rows)
        ))

        stat_rows = []
        for tick, d in self.peer_data.items():
            c = d["hist"]["Close"]
            dr = c.pct_change().dropna()
            n = min(252, len(c) - 1)
            ret1y = (c.iloc[-1] / c.iloc[-n] - 1) * 100 if n > 10 else float("nan")
            vol = dr.std() * np.sqrt(252) * 100
            sharpe = (dr.mean() * 252) / (dr.std() * np.sqrt(252)) if dr.std() > 0 else float("nan")
            b = "**" if tick == self.ticker else ""
            peer_units = UnitNormalizer(resolve_market_metadata(tick, d.get("info", {})))
            stat_rows.append([
                f"{b}{tick}{b}",
                f"{b}{_pct(ret1y)}{b}" if pd.notna(ret1y) else "N/A",
                f"{b}{peer_units.volatility(vol).display_value}{b}",
                f"{b}{peer_units.unitless(sharpe, decimals=2, metric_name='Sharpe ratio').display_value}{b}" if pd.notna(sharpe) else "N/A",
            ])
        parts.append(_sub(
            "1-Year Return & Risk",
            _table(["Ticker","1Y Return","Ann. Vol","Sharpe"], stat_rows)
        ))

        snap_rows = []
        for tick, d in self.peer_data.items():
            c = d["hist"]["Close"]
            base = c.iloc[0]
            def _snap(n: int, _c: pd.Series = c) -> str:
                return _pct((_c.iloc[-n] / base - 1) * 100) if len(_c) > n else "N/A"
            b = "**" if tick == self.ticker else ""
            peer_units = UnitNormalizer(resolve_market_metadata(tick, d.get("info", {})))
            snap_rows.append([
                f"{b}{tick}{b}",
                f"{b}{_snap(252)}{b}",
                f"{b}{_snap(126)}{b}",
                f"{b}{_snap(66)}{b}",
                f"{b}{_pct((c.iloc[-1]/base-1)*100)}{b}",
            ])
        parts.append(_sub(
            "Relative Performance (rebased to shared start date)",
            _table(["Ticker","1Y Ago","6M Ago","3M Ago","Full Period"], snap_rows)
        ))

        return _section("7", "Competitor Analysis", "\n\n".join(parts))

    def _time_series(self) -> str:
        parts = []

        o = self._ols
        parts.append(_sub("8a. Log-Linear Price Trend (OLS)", _table(
            ["Metric", "Value"],
            [
                ["Implied Annual CAGR",      _pct(o["annual_cagr"])],
                ["Daily Growth Rate",        f"{o['beta']*100:+.5f}%"],
                ["R² (fit quality)",         f"{o['r2']:.4f}"],
                ["p-value (significance)",   f"{o['pvalue']:.4e}"],
            ]
        )))

        adf_p = ind.adf_test(self.hist["Close"])
        adf_r = ind.adf_test(self.log_ret)
        parts.append(_sub("8b. Stationarity — ADF Test", _table(
            ["Series", "ADF Stat", "p-value", "5% Critical", "Stationary?"],
            [
                ["Price level", f"{adf_p['statistic']:.4f}", f"{adf_p['pvalue']:.4f}",
                 f"{adf_p['critical_5%']:.3f}", "Yes" if adf_p["pvalue"] < 0.05 else "No"],
                ["Log returns", f"{adf_r['statistic']:.4f}", f"{adf_r['pvalue']:.4f}",
                 f"{adf_r['critical_5%']:.3f}", "Yes" if adf_r["pvalue"] < 0.05 else "No"],
            ]
        )))

        conf = 1.96 / np.sqrt(len(self.log_ret))
        acf_rows = [
            [str(lag), f"{self._acf[lag]:.4f}", f"{self._pacf[lag]:.4f}",
             "Yes" if abs(self._acf[lag]) > conf else "No"]
            for lag in range(1, 11)
        ]
        parts.append(_sub(
            "8c. Autocorrelation of Log Returns (ACF & PACF)",
            f"95% significance band: ±{conf:.4f}\n\n"
            + _table(["Lag", "ACF", "PACF", "Significant?"], acf_rows)
        ))

        a = self._arch
        parts.append(_sub("8d. Volatility Clustering (ARCH Effects)", _table(
            ["Metric", "Value"],
            [
                ["ARCH LM Statistic",    f"{a['statistic']:.4f}"],
                ["p-value",              f"{a['pvalue']:.4e}"],
                ["Clustering present?",  "Yes — ARCH effects detected" if a["pvalue"] < 0.05 else "No — homoscedastic"],
            ]
        )))

        if self._capm:
            c = self._capm
            parts.append(_sub("8e. CAPM Regression (vs S&P 500)", _table(
                ["Metric", "Value"],
                [
                    ["Alpha (annualised)",          _pct(c["alpha_annual"])],
                    ["Beta",                         f"{c['beta']:.3f}"],
                    ["R²",                           f"{c['r2']:.4f}"],
                    ["Rolling Beta — current (90d)", f"{c['beta_current']:.3f}"],
                    ["Rolling Beta — min",           f"{c['beta_min']:.3f}"],
                    ["Rolling Beta — max",           f"{c['beta_max']:.3f}"],
                ]
            )))
        else:
            parts.append(_sub("8e. CAPM Regression", "_CAPM not computed (SPY data unavailable or ticker is SPY)._"))

        if self.market.has_template("index") and self._volume_series() is None:
            parts.append(_sub("Index Technical Note", "Technical analysis is price-only because volume data is unavailable or all zero."))

        return _section("8", "Statistical & Time Series Analysis", "\n\n".join(parts))

    def _candlestick(self) -> str:
        recent_cols = ["Open", "High", "Low", "Close"] + (["Volume"] if "Volume" in self.hist.columns else [])
        recent = self.hist[recent_cols].tail(10)
        volume = self._volume_series()
        price_only = volume is None
        rows = [
            [
                _d(dt),
                self._price(r['Open']), self._price(r['High']),
                self._price(r['Low']),  self._price(r['Close']),
                f"{r['Volume']/1e6:.1f}M" if volume is not None and "Volume" in r.index and pd.notna(r["Volume"]) else "N/A",
                "↑" if r["Close"] >= r["Open"] else "↓",
                self._money(abs(r['Close']-r['Open'])),
            ]
            for dt, r in recent.iterrows()
        ]
        title = "Candlestick — Recent 10 Sessions (Price-only)" if price_only else "Candlestick — Recent 10 Sessions"
        return _section(
            "9", title,
            _table(["Date","Open","High","Low","Close","Volume","Dir","Body"], rows)
        )

    def _bollinger(self) -> str:
        h = self.hist
        recent = h[["Close","BB_Upper","BB_Mid","BB_Lower","BB_PctB"]].dropna().tail(10)
        pb = recent["BB_PctB"].iloc[-1]
        if pb > 1:
            sig = f"**OVERBOUGHT** (%B {pb:.2f}) — price above upper band"
        elif pb < 0:
            sig = f"**OVERSOLD** (%B {pb:.2f}) — price below lower band"
        elif pb > 0.8:
            sig = f"Caution (%B {pb:.2f}) — approaching upper band"
        elif pb < 0.2:
            sig = f"Caution (%B {pb:.2f}) — approaching lower band"
        else:
            sig = f"Neutral (%B {pb:.2f}) — within normal range"

        rows = [
            [_d(dt), self._price(r['Close']), self._price(r['BB_Upper']),
             self._price(r['BB_Mid']), self._price(r['BB_Lower']), f"{r['BB_PctB']:.2f}"]
            for dt, r in recent.iterrows()
        ]
        body = (
            f"**Signal:** {sig}\n\n"
            + _sub("Bollinger Bands (20-day, ±2σ) — Last 10 Sessions",
                   _table(["Date","Close","Upper","Mid","Lower","%B"], rows))
        )
        return _section("10", "Bollinger Bands", body)

    def _macd(self) -> str:
        h = self.hist
        recent = h[["MACD","MACD_Sig","MACD_Hist"]].dropna().tail(10)
        cur_m = recent["MACD"].iloc[-1]
        cur_s = recent["MACD_Sig"].iloc[-1]
        cur_h = recent["MACD_Hist"].iloc[-1]
        prev_h = recent["MACD_Hist"].iloc[-2] if len(recent) > 1 else 0
        trend = "Bullish" if cur_m > cur_s else "Bearish"
        accel = "accelerating" if abs(cur_h) > abs(prev_h) else "decelerating"

        rows = [
            [_d(dt), f"{r['MACD']:.4f}", f"{r['MACD_Sig']:.4f}",
             f"{r['MACD_Hist']:+.4f}", "Bull" if r["MACD"] > r["MACD_Sig"] else "Bear"]
            for dt, r in recent.iterrows()
        ]
        body = (
            f"**Signal:** {trend} — MACD {cur_m:.4f} vs Signal {cur_s:.4f} | "
            f"Histogram {cur_h:+.4f} ({accel})\n\n"
            + _sub("MACD (12/26/9) — Last 10 Sessions",
                   _table(["Date","MACD","Signal","Histogram","Trend"], rows))
        )
        return _section("11", "MACD", body)

    def _earnings(self) -> str:
        # Strategy 1: earnings_dates (EPS beat/miss history)
        try:
            earn = self.t.earnings_dates
            if earn is not None and not earn.empty:
                past = earn[earn.index <= pd.Timestamp.now()].dropna(
                    subset=["Reported EPS", "EPS Estimate"]
                )
                if not past.empty:
                    rows = []
                    for dt, r in past.head(8).iterrows():
                        rep, est = r["Reported EPS"], r["EPS Estimate"]
                        surprise = (rep - est) / abs(est) * 100 if est != 0 else 0
                        rows.append([_d(dt), self._money(rep), self._money(est),
                                      f"{surprise:+.1f}%", "Beat" if rep >= est else "Miss"])
                    return _section("12", "Earnings History",
                                    _table(["Date", "Reported EPS", "Estimate", "Surprise", "Result"], rows))
        except Exception:
            pass

        # Strategy 2: quarterly financials from income statement
        try:
            inc = self.t.quarterly_income_stmt
            if inc is not None and not inc.empty:
                rows = []
                # rows are metrics, columns are quarters
                net_row = None
                rev_row = None
                for idx in inc.index:
                    lk = str(idx).lower()
                    if "net income" in lk and net_row is None:
                        net_row = inc.loc[idx]
                    if "total revenue" in lk and rev_row is None:
                        rev_row = inc.loc[idx]

                quarters = list(inc.columns[:8])
                for col in quarters:
                    net = net_row[col] if net_row is not None else None
                    rev = rev_row[col] if rev_row is not None else None
                    net_str = self._money_large(net) if pd.notna(net) else "N/A"
                    rev_str = self._money_large(rev) if pd.notna(rev) else "N/A"
                    margin = f"{net/rev*100:.1f}%" if (pd.notna(net) and pd.notna(rev) and rev != 0) else "N/A"
                    rows.append([_d(col), rev_str, net_str, margin])

                if rows:
                    note = "_EPS beat/miss data unavailable; showing quarterly income statement._"
                    return _section("12", "Earnings History",
                                    note + "\n\n" + _table(["Quarter", "Revenue", "Net Income", "Net Margin"], rows))
        except Exception:
            pass

        # Strategy 3: annual financials
        try:
            inc = self.t.income_stmt
            if inc is not None and not inc.empty:
                rows = []
                net_row = None
                rev_row = None
                for idx in inc.index:
                    lk = str(idx).lower()
                    if "net income" in lk and net_row is None:
                        net_row = inc.loc[idx]
                    if "total revenue" in lk and rev_row is None:
                        rev_row = inc.loc[idx]

                for col in list(inc.columns[:4]):
                    net = net_row[col] if net_row is not None else None
                    rev = rev_row[col] if rev_row is not None else None
                    net_str = self._money_large(net) if pd.notna(net) else "N/A"
                    rev_str = self._money_large(rev) if pd.notna(rev) else "N/A"
                    margin = f"{net/rev*100:.1f}%" if (pd.notna(net) and pd.notna(rev) and rev != 0) else "N/A"
                    rows.append([_d(col), rev_str, net_str, margin])

                if rows:
                    note = "_EPS beat/miss data unavailable; showing annual income statement._"
                    return _section("12", "Earnings History",
                                    note + "\n\n" + _table(["Year", "Revenue", "Net Income", "Net Margin"], rows))
        except Exception:
            pass

        return _section("12", "Earnings History", "_Earnings data could not be retrieved._")

    def _var(self) -> str:
        rows = []
        for level, d in self._var_data.items():
            rows += [
                [level, "Historical", self.units.var(d['h_var']).display_value, self.units.var(d['h_cvar']).display_value,
                 f"{self.market.reporting_symbol}{abs(d['h_var'])*100_000:,.0f}"],
                [level, "Parametric", self.units.var(d['p_var']).display_value, self.units.var(d['p_cvar']).display_value,
                 f"{self.market.reporting_symbol}{abs(d['p_var'])*100_000:,.0f}"],
            ]
        body = (
            f"_Worst-case estimated daily loss on a {self.market.reporting_symbol}100,000 position._\n\n"
            + _table(["Confidence","Method","VaR","CVaR",f"{self.market.reporting_symbol} VaR ({self.market.reporting_symbol}100K)"], rows)
        )
        return _section("13", "Value at Risk (VaR) & Conditional VaR", body)

    def _summary(self) -> str:
        h = self.hist
        close = h["Close"].iloc[-1]
        ma20, ma50, ma200 = h["MA20"].iloc[-1], h["MA50"].iloc[-1], h["MA200"].iloc[-1]
        rsi_val = h["RSI"].iloc[-1]
        pb = h["BB_PctB"].dropna().iloc[-1]
        cur_dd = h["Drawdown"].iloc[-1]
        max_dd = h["Drawdown"].min()

        macd_line = h["MACD_Hist"].dropna()
        cur_hist, prev_hist = macd_line.iloc[-1], macd_line.iloc[-2] if len(macd_line) > 1 else 0
        macd_bull = h["MACD"].dropna().iloc[-1] > h["MACD_Sig"].dropna().iloc[-1]
        accel = "accelerating" if abs(cur_hist) > abs(prev_hist) else "decelerating"

        alpha = self._capm["alpha_annual"] if self._capm else None
        beta = self._capm["beta"] if self._capm else _safe(self.info, "beta", float("nan"))
        sharpe = self._stats["sharpe"]
        var95 = abs(self._var_data["95%"]["h_var"]) * 100

        # ── signal scoring ──
        if close > ma20 > ma50 > ma200:
            ma_sig, ma_note, ma_s = "Bullish",    "Bullish MA stack (Close > MA20 > MA50 > MA200)", +1
        elif close < ma20 < ma50 < ma200:
            ma_sig, ma_note, ma_s = "Bearish",    "Bearish MA stack",                               -1
        else:
            ma_sig, ma_note, ma_s = "Neutral",    "MAs not fully aligned",                           0

        if rsi_val > 70:
            rsi_sig, rsi_note, rsi_s = "Overbought", f"RSI {rsi_val:.1f} — extended", -1
        elif rsi_val < 30:
            rsi_sig, rsi_note, rsi_s = "Oversold",   f"RSI {rsi_val:.1f} — depressed", +1
        else:
            rsi_sig, rsi_note, rsi_s = "Neutral",    f"RSI {rsi_val:.1f}",              0

        macd_sig  = "Bullish" if macd_bull else "Bearish"
        macd_note = f'MACD {"above" if macd_bull else "below"} signal line, momentum {accel}'
        macd_s    = +1 if macd_bull else -1

        if pb > 1:
            bb_sig, bb_note, bb_s = "Overbought", f"%B {pb:.2f} — above upper band", -1
        elif pb < 0:
            bb_sig, bb_note, bb_s = "Oversold",   f"%B {pb:.2f} — below lower band", +1
        elif pb > 0.8:
            bb_sig, bb_note, bb_s = "Caution",    f"%B {pb:.2f} — near upper band",   0
        else:
            bb_sig, bb_note, bb_s = "Neutral",    f"%B {pb:.2f}",                      0

        if cur_dd < -40:
            dd_sig, dd_note, dd_s = "Bearish", f"{cur_dd:.1f}% — severe drawdown",    -1
        elif cur_dd < -20:
            dd_sig, dd_note, dd_s = "Caution", f"{cur_dd:.1f}% — meaningful pullback", 0
        elif cur_dd < -10:
            dd_sig, dd_note, dd_s = "Neutral", f"{cur_dd:.1f}% — minor pullback",      0
        else:
            dd_sig, dd_note, dd_s = "Bullish", f"{cur_dd:.1f}% — near all-time high",  +1

        if alpha is not None:
            al_sig  = "Bullish" if alpha > 0 else "Bearish"
            al_note = f"Alpha {alpha:+.1f}% annualised vs S&P 500"
            al_s    = +1 if alpha > 0 else -1
        else:
            al_sig, al_note, al_s = "Neutral", "Alpha not computed", 0

        if sharpe > 1.5:
            sh_sig, sh_note, sh_s = "Bullish", f"Sharpe {sharpe:.2f} — strong risk-adjusted returns", +1
        elif sharpe > 0.5:
            sh_sig, sh_note, sh_s = "Neutral", f"Sharpe {sharpe:.2f} — acceptable",                    0
        else:
            sh_sig, sh_note, sh_s = "Bearish", f"Sharpe {sharpe:.2f} — poor risk-adjusted returns",   -1

        vr_sig  = "Caution" if var95 > 6 else "Neutral"
        vr_note = f"95% VaR {var95:.1f}%/day — {'high' if var95 > 6 else 'moderate'} tail risk"
        vr_s    = 0

        vol_sig  = "Caution" if self._arch["pvalue"] < 0.05 else "Neutral"
        vol_note = (f"ARCH p={self._arch['pvalue']:.2e} — "
                    f"{'clustering present' if self._arch['pvalue'] < 0.05 else 'no clustering'}")
        vol_s = 0

        signals = [
            ("Trend (MA Stack)",    ma_sig,   ma_note,   ma_s),
            ("RSI (14)",            rsi_sig,  rsi_note,  rsi_s),
            ("MACD (12/26/9)",      macd_sig, macd_note, macd_s),
            ("Bollinger Bands (%B)",bb_sig,   bb_note,   bb_s),
            ("Drawdown",            dd_sig,   dd_note,   dd_s),
            ("CAPM Alpha",          al_sig,   al_note,   al_s),
            ("Sharpe Ratio",        sh_sig,   sh_note,   sh_s),
            ("VaR (95%)",           vr_sig,   vr_note,   vr_s),
            ("Volatility Regime",   vol_sig,  vol_note,  vol_s),
        ]

        close0 = self.hist["Close"].iloc[0]
        ret2y  = (close / close0 - 1) * 100
        ret1y  = (close / self.hist["Close"].iloc[-252] - 1) * 100 if len(self.hist) > 252 else float("nan")
        pe     = _safe(self.info, "trailingPE", float("nan"))
        fpe    = _safe(self.info, "forwardPE",  float("nan"))
        tgt    = _safe(self.info, "targetMeanPrice")
        upside = (tgt - close) / close * 100 if tgt else float("nan")

        stats_rows = [
            ["Price",            self._price(close),            "Market Cap",        self.units.market_cap(_safe(self.info, 'marketCap', None)).display_value],
            ["1Y Return",        _pct(ret1y) if pd.notna(ret1y) else "N/A",
                                                                 "2Y Return",         _pct(ret2y)],
            ["Ann. Volatility",  self.units.volatility(self._stats['ann_vol']).display_value,"Sharpe Ratio",    self.units.unitless(sharpe, decimals=2, metric_name="Sharpe ratio").display_value],
            ["P/E (TTM)",        self._pe(pe, _safe(self.info, "trailingEps", None)) if pd.notna(pe) else "N/A",
                                                                 "Forward P/E",       self._pe(fpe, _safe(self.info, "forwardEps", None)) if pd.notna(fpe) else "N/A"],
            ["Trend CAGR (2Y)",  _pct(self._ols["annual_cagr"]), "Beta vs S&P 500",  self.units.unitless(beta, decimals=2, metric_name="beta").display_value if pd.notna(beta) else "N/A"],
            ["Max Drawdown",     f"{max_dd:.1f}%",               "Analyst Upside",    _pct(upside) if pd.notna(upside) else "N/A"],
        ]

        total = sum(s for *_, s in signals)
        n = len(signals)
        pct = total / n
        if pct >= 0.4:    verdict = "BULLISH"
        elif pct >= 0.15: verdict = "MODERATELY BULLISH"
        elif pct > -0.15: verdict = "NEUTRAL / MIXED"
        elif pct > -0.4:  verdict = "MODERATELY BEARISH"
        else:             verdict = "BEARISH"

        bull_c = sum(1 for *_, s in signals if s > 0)
        bear_c = sum(1 for *_, s in signals if s < 0)
        neut_c = n - bull_c - bear_c

        bulls, bears = [], []
        if ma_s > 0:   bulls.append("Price in **bullish MA stack** — confirmed uptrend across all time frames.")
        if ma_s < 0:   bears.append("Price in **bearish MA stack** — broad-based selling pressure.")
        if macd_s > 0: bulls.append(f"**MACD bullish** ({accel}) — buyers control short-term momentum.")
        if macd_s < 0: bears.append(f"**MACD bearish** ({accel}) — sellers dominate short-term momentum.")
        if al_s > 0:   bulls.append(f"**Positive alpha {alpha:+.1f}%** — outperforms market on risk-adjusted basis.")
        if al_s < 0:   bears.append(f"**Negative alpha {alpha:+.1f}%** — underperforms market on risk-adjusted basis.")
        if sh_s > 0:   bulls.append(f"**Sharpe {sharpe:.2f}** — strong risk-adjusted returns; volatility well compensated.")
        if sh_s < 0:   bears.append(f"**Sharpe {sharpe:.2f}** — poor risk-adjusted returns relative to volatility.")
        if dd_s > 0:   bulls.append(f"**Near all-time high** ({cur_dd:.1f}% drawdown) — sustained investor confidence.")
        if dd_s < 0:   bears.append(f"**Significant drawdown {cur_dd:.1f}%** — pressure on recent buyers.")
        if rsi_s < 0:  bears.append(f"**RSI {rsi_val:.1f}** — overbought; statistically prone to consolidation.")
        if rsi_s > 0:  bulls.append(f"**RSI {rsi_val:.1f}** — oversold; potential mean-reversion entry.")
        if self._arch["pvalue"] < 0.05:
            bears.append(f"**Volatility clustering** (ARCH p={self._arch['pvalue']:.2e}) — risk arrives in bursts.")
        if pd.notna(upside) and upside > 10:
            bulls.append(f"**Analyst consensus {upside:.0f}% upside** to target {self._price(tgt)}.")

        bull_md = "\n".join(f"- {b}" for b in bulls) or "- No strong bullish signals at current levels."
        bear_md = "\n".join(f"- {b}" for b in bears) or "- No strong bearish signals at current levels."
        price_only_note = ""
        if self.market.has_template("index") and self._volume_series() is None:
            price_only_note = "\n\nTechnical interpretation is price-only because volume data is unavailable or all zero."

        body = (
            _sub("Signal Dashboard",
                 _table(["Indicator","Signal","Reading"],
                        [[name, sig, note] for name, sig, note, _ in signals]))
            + "\n\n"
            + _sub("Key Statistics",
                   _table(["Metric","Value","Metric","Value"], stats_rows))
            + f"\n\n### Bull Case\n\n{bull_md}"
            + f"\n\n### Bear / Risk Case\n\n{bear_md}"
            + f"\n\n### Overall Verdict\n\n"
              f"> **{self.ticker} as of {_d(h.index[-1])}**\n"
              f">\n"
              f"> ## {verdict}\n"
              f">\n"
              f"> {bull_c} bullish · {neut_c} neutral · {bear_c} bearish "
              f"across {n} indicators\n"
              f">\n"
              f"> *Algorithmic summary only — not financial advice.*"
              f"{price_only_note}"
        )
        return _section("14", "Investment Summary", body)

    def _fundamental_summary(self, fundamental: FundamentalEvidence | None) -> str:
        if fundamental is None:
            return _section("1a", "Fundamental Evidence Summary", "_No fundamental evidence bundle was available._")

        source_quality = summarize_fundamental_source_quality(fundamental) or {}
        rows = [
            ["Completeness score", f"{fundamental.completeness_score:.2f}"],
            ["Decisive claims allowed", "Yes" if fundamental.decisive_claims_allowed else "No"],
            ["Primary source share", f"{float(source_quality.get('primary_share', 0.0)):.2f}"],
            ["Source mix", source_quality.get("source_mix", "N/A")],
            ["Action strength cap", str(source_quality.get("action_strength_cap", "normal")).replace("_", " ").title()],
        ]
        body = _table(["Measure", "Value"], rows)
        covered = ", ".join(metric.name for metric in fundamental.metrics.values()) or "_No fundamental drivers were extracted._"
        body += "\n\n" + _sub("Covered Drivers", covered)
        if fundamental.missing_drivers:
            body += "\n\n" + _sub("Missing Drivers", ", ".join(fundamental.missing_drivers))
        warning = source_quality.get("warning")
        if warning:
            body += "\n\n" + _sub(
                "Source-Quality Caution",
                (
                    f"{warning}\n\n"
                    "Interpretation rule: when a report relies mostly on secondary or computed data, "
                    "treat completeness, confidence, and final action strength as capped until more primary disclosure is available."
                ),
            )
        return _section("1a", "Fundamental Evidence Summary", body)

    @staticmethod
    def _numeric_value(value: Any) -> float | None:
        try:
            if value is None or pd.isna(value):
                return None
        except Exception:
            if value is None:
                return None
        try:
            amount = float(value)
        except Exception:
            return None
        if pd.isna(amount):
            return None
        return amount

    def _statement_frame(self, *names: str) -> pd.DataFrame | None:
        for name in names:
            try:
                frame = getattr(self.t, name, None)
            except Exception:
                continue
            if isinstance(frame, pd.DataFrame) and not frame.empty:
                return frame
        return None

    def _statement_frame_with_source(self, *names: str) -> tuple[pd.DataFrame | None, str, str]:
        for name in names:
            try:
                frame = getattr(self.t, name, None)
            except Exception:
                continue
            if not isinstance(frame, pd.DataFrame) or frame.empty:
                continue
            if name.startswith("quarterly_"):
                return frame, "SEC EDGAR 10-Q", "sec_filing"
            return frame, "yfinance financial statements", "yfinance"
        return None, "yfinance financial statements", "yfinance"

    @staticmethod
    def _find_statement_row(frame: pd.DataFrame | None, needles: tuple[str, ...]) -> pd.Series | None:
        if frame is None or frame.empty:
            return None
        for index in frame.index:
            label = str(index).lower()
            if any(needle in label for needle in needles):
                row = frame.loc[index]
                if isinstance(row, pd.DataFrame):
                    row = row.iloc[0]
                if isinstance(row, pd.Series):
                    return row
        return None

    def _statement_history(
        self,
        frame: pd.DataFrame | None,
        needles: tuple[str, ...],
        *,
        limit: int = 4,
    ) -> list[dict[str, Any]]:
        row = self._find_statement_row(frame, needles)
        if row is None or frame is None or frame.empty:
            return []

        points: list[dict[str, Any]] = []
        for column in list(frame.columns)[:limit]:
            value = self._numeric_value(row.get(column))
            if value is None:
                continue
            points.append(
                {
                    "period": _d(column),
                    "value": value,
                }
            )
        return points

    def _pick_period_value(
        self,
        frame: pd.DataFrame | None,
        needles: tuple[str, ...],
    ) -> tuple[float | None, str | None]:
        history = self._statement_history(frame, needles, limit=1)
        if not history:
            return None, None
        return history[0]["value"], history[0]["period"]

    def _growth_from_history(self, history: list[dict[str, Any]]) -> float | None:
        if len(history) < 2:
            return None
        current = self._numeric_value(history[0].get("value"))
        previous = self._numeric_value(history[1].get("value"))
        if current is None or previous in (None, 0):
            return None
        return (current - previous) / abs(previous)

    def _extract_fundamental_items(self) -> dict[str, Any]:
        income_frame, income_source_prefix, income_source_type = self._statement_frame_with_source("quarterly_income_stmt", "income_stmt")
        balance_frame, balance_source_prefix, balance_source_type = self._statement_frame_with_source("quarterly_balance_sheet", "balance_sheet")
        cashflow_frame, cashflow_source_prefix, cashflow_source_type = self._statement_frame_with_source("quarterly_cashflow", "cashflow")

        if income_frame is None:
            income_frame = pd.DataFrame()
        if balance_frame is None:
            balance_frame = pd.DataFrame()
        if cashflow_frame is None:
            cashflow_frame = pd.DataFrame()

        fundamental: dict[str, Any] = {}
        as_of = None
        income_source_name = income_source_prefix
        balance_source_name = balance_source_prefix
        cashflow_source_name = cashflow_source_prefix

        revenue_history = self._statement_history(income_frame, ("total revenue", "revenue"), limit=4)
        if not revenue_history:
            revenue_value = self._numeric_value(_safe(self.info, "totalRevenue", None))
            if revenue_value is not None:
                revenue_history = [{"period": "latest", "value": revenue_value}]
        if revenue_history:
            as_of = revenue_history[0]["period"]
            fundamental["revenue_history"] = make_evidence_item(
                "revenue_history",
                revenue_history,
                income_source_name,
                income_source_type,
                confidence=0.94 if len(revenue_history) > 1 else 0.9,
                as_of=as_of,
            )
            growth = self._growth_from_history(revenue_history)
            if growth is None:
                growth = self._numeric_value(_safe(self.info, "revenueGrowth", _safe(self.info, "revenueGrowthPct", None)))
            if growth is not None:
                growth_source_name = f"computed from {income_source_name}"
                fundamental["revenue_growth"] = make_evidence_item(
                    "revenue_growth",
                    growth,
                    growth_source_name,
                    "computed",
                    confidence=0.88,
                    as_of=as_of,
                    formula="revenue_growth = (current_revenue - previous_revenue) / abs(previous_revenue)",
                    raw_inputs={
                        "current_revenue": self._numeric_value(revenue_history[0].get("value")),
                        "previous_revenue": self._numeric_value(revenue_history[1].get("value")) if len(revenue_history) > 1 else None,
                    },
                    source_periods=self._periods(
                        str(revenue_history[0].get("period")) if revenue_history[0].get("period") else None,
                        str(revenue_history[1].get("period")) if len(revenue_history) > 1 and revenue_history[1].get("period") else None,
                    ),
                    source_types=self._source_types(income_source_type),
                )

        eps_history = self._statement_history(income_frame, ("diluted eps", "eps"), limit=4)
        if not eps_history:
            eps_value = self._numeric_value(_safe(self.info, "trailingEps", None))
            if eps_value is not None:
                eps_history = [{"period": "latest", "value": eps_value}]
        if eps_history:
            fundamental["eps_history"] = make_evidence_item(
                "eps_history",
                eps_history,
                income_source_name,
                income_source_type,
                confidence=0.9,
                as_of=eps_history[0]["period"],
            )

        gross_profit = self._pick_period_value(income_frame, ("gross profit",))
        operating_income = self._pick_period_value(income_frame, ("operating income",))
        net_income = self._pick_period_value(income_frame, ("net income",))
        revenue = self._pick_period_value(income_frame, ("total revenue", "revenue"))
        if revenue[0] is None:
            revenue = (self._numeric_value(_safe(self.info, "totalRevenue", None)), "latest")

        if revenue[0] not in (None, 0):
            if gross_profit[0] is not None:
                fundamental["gross_margin"] = make_evidence_item(
                    "gross_margin",
                    gross_profit[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=gross_profit[1] or revenue[1],
                    formula="gross_margin = gross_profit / revenue",
                    raw_inputs={"gross_profit": gross_profit[0], "revenue": revenue[0]},
                    source_periods=self._periods(gross_profit[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )
            if operating_income[0] is not None:
                fundamental["operating_margin"] = make_evidence_item(
                    "operating_margin",
                    operating_income[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=operating_income[1] or revenue[1],
                    formula="operating_margin = operating_income / revenue",
                    raw_inputs={"operating_income": operating_income[0], "revenue": revenue[0]},
                    source_periods=self._periods(operating_income[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )
            if net_income[0] is not None:
                fundamental["net_margin"] = make_evidence_item(
                    "net_margin",
                    net_income[0] / revenue[0],
                    "computed",
                    "computed",
                    confidence=0.88,
                    as_of=net_income[1] or revenue[1],
                    formula="net_margin = net_income / revenue",
                    raw_inputs={"net_income": net_income[0], "revenue": revenue[0]},
                    source_periods=self._periods(net_income[1], revenue[1]),
                    source_types=self._source_types(income_source_type),
                )

        operating_cashflow = self._pick_period_value(
            cashflow_frame,
            ("total cash from operating activities", "operating cash flow", "cash from operating activities"),
        )
        capex = self._pick_period_value(cashflow_frame, ("capital expenditure", "capital expenditures"))
        if capex[0] is None:
            capex = (self._numeric_value(_safe(self.info, "capitalExpenditure", _safe(self.info, "capex", None))), "latest")
        if capex[0] is not None:
            fundamental["capex"] = make_evidence_item(
                "capex",
                capex[0],
                cashflow_source_name,
                cashflow_source_type,
                confidence=0.88,
                as_of=capex[1],
            )
        if operating_cashflow[0] is not None or capex[0] is not None:
            fcf_value = (operating_cashflow[0] or 0.0) + (capex[0] or 0.0)
            fundamental["free_cash_flow"] = make_evidence_item(
                "free_cash_flow",
                fcf_value,
                "computed",
                "computed",
                confidence=0.88,
                as_of=operating_cashflow[1] or capex[1],
                formula="free_cash_flow = operating_cash_flow + capex",
                raw_inputs={
                    "operating_cash_flow": operating_cashflow[0],
                    "capex": capex[0],
                },
                source_periods=self._periods(operating_cashflow[1], capex[1]),
                source_types=self._source_types(cashflow_source_type),
            )

        cash_value = self._pick_period_value(
            balance_frame,
            (
                "cash and cash equivalents",
                "cash and short term investments",
                "cash cash equivalents and short term investments",
            ),
        )
        debt_value = self._pick_period_value(
            balance_frame,
            (
                "total debt",
                "long term debt",
                "short long term debt",
                "short term debt",
            ),
        )
        if cash_value[0] is None:
            cash_value = (self._numeric_value(_safe(self.info, "totalCash", None)), "latest")
        if debt_value[0] is None:
            debt_value = (self._numeric_value(_safe(self.info, "totalDebt", None)), "latest")
        cash_and_debt: list[dict[str, Any]] = []
        if cash_value[0] is not None:
            cash_and_debt.append({"label": "cash", "period": cash_value[1], "value": cash_value[0]})
        if debt_value[0] is not None:
            cash_and_debt.append({"label": "debt", "period": debt_value[1], "value": debt_value[0]})
        if cash_and_debt:
            fundamental["cash_and_debt"] = make_evidence_item(
                "cash_and_debt",
                cash_and_debt,
                balance_source_name,
                balance_source_type,
                confidence=0.88,
                as_of=cash_value[1] or debt_value[1],
            )

        share_history = self._statement_history(
            income_frame,
            ("diluted average shares", "weighted average shares", "basic average shares"),
            limit=4,
        )
        share_basis = None
        for needle in ("diluted average shares", "weighted average shares", "basic average shares"):
            if any(needle in str(index).lower() for index in income_frame.index):
                share_basis = needle
                break
        if not share_history:
            share_value = self._numeric_value(_safe(self.info, "sharesOutstanding", _safe(self.info, "impliedSharesOutstanding", None)))
            if share_value is not None:
                share_history = [{"period": "latest", "value": share_value}]
        if share_history:
            if share_basis:
                share_history = [{**point, "basis": share_basis} for point in share_history]
            fundamental["share_count"] = make_evidence_item(
                "share_count",
                share_history,
                income_source_name,
                income_source_type,
                confidence=0.87,
                as_of=share_history[0]["period"],
            )
            if len(share_history) >= 2:
                current = self._numeric_value(share_history[0].get("value"))
                previous = self._numeric_value(share_history[1].get("value"))
                if current is not None and previous not in (None, 0):
                    dilution = (current - previous) / abs(previous)
                    fundamental["share_dilution"] = make_evidence_item(
                        "share_dilution",
                        {
                            "basis": share_basis or "shares outstanding",
                            "from_period": share_history[1].get("period"),
                            "to_period": share_history[0].get("period"),
                            "previous_shares": previous,
                            "current_shares": current,
                            "absolute_change": current - previous,
                            "percent_change": dilution,
                            "direction": "dilution" if current > previous else ("reduction" if current < previous else "flat"),
                        },
                        "computed",
                        "computed",
                        confidence=0.86,
                        as_of=share_history[0]["period"],
                        formula="share_dilution = (current_shares - previous_shares) / abs(previous_shares)",
                        raw_inputs={
                            "current_shares": current,
                            "previous_shares": previous,
                        },
                        source_periods=self._periods(
                            str(share_history[0].get("period")) if share_history[0].get("period") else None,
                            str(share_history[1].get("period")) if share_history[1].get("period") else None,
                        ),
                        source_types=self._source_types(income_source_type),
                    )
            elif len(share_history) >= 2:
                share_dilution = self._growth_from_history(share_history)
                if share_dilution is not None:
                    fundamental["share_dilution"] = make_evidence_item(
                        "share_dilution",
                        share_dilution,
                        "computed",
                        "computed",
                        confidence=0.86,
                        as_of=share_history[0]["period"],
                        formula="share_dilution = (current_shares - previous_shares) / abs(previous_shares)",
                        raw_inputs={
                            "current_shares": self._numeric_value(share_history[0].get("value")),
                            "previous_shares": self._numeric_value(share_history[1].get("value")),
                        },
                        source_periods=self._periods(
                            str(share_history[0].get("period")) if share_history[0].get("period") else None,
                            str(share_history[1].get("period")) if share_history[1].get("period") else None,
                        ),
                        source_types=self._source_types(income_source_type),
                    )

        inventory_history = self._statement_history(
            balance_frame,
            ("inventory",),
            limit=1,
        )
        if not inventory_history:
            inventory_value = self._numeric_value(_safe(self.info, "inventory", None))
            if inventory_value is not None:
                inventory_history = [{"period": "latest", "value": inventory_value}]
        if inventory_history:
            fundamental["inventory"] = make_evidence_item(
                "inventory",
                inventory_history[0]["value"],
                balance_source_name,
                balance_source_type,
                confidence=0.88,
                as_of=inventory_history[0]["period"],
            )

        customer_concentration = _safe(
            self.info,
            "customerConcentration",
            _safe(
                self.info,
                "customer_concentration",
                _safe(self.info, "majorCustomers", _safe(self.info, "customerMix", _safe(self.info, "topCustomers", None))),
            ),
        )
        if customer_concentration is not None:
            fundamental["customer_concentration"] = make_evidence_item(
                "customer_concentration",
                customer_concentration,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        segment_revenue = _safe(
            self.info,
            "segmentRevenue",
            _safe(self.info, "segment_revenue", _safe(self.info, "segments", _safe(self.info, "operatingSegments", None))),
        )
        if segment_revenue is not None:
            fundamental["segment_revenue"] = make_evidence_item(
                "segment_revenue",
                segment_revenue,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        segment_margin = _safe(
            self.info,
            "segmentMargin",
            _safe(self.info, "segment_margin", _safe(self.info, "segmentMargins", None)),
        )
        if segment_margin is not None:
            fundamental["segment_margin"] = make_evidence_item(
                "segment_margin",
                segment_margin,
                "yfinance",
                "yfinance",
                confidence=0.7,
                as_of=None,
            )

        return fundamental

    def build_evidence_bundle(self) -> EvidenceBundle:
        i = self.info
        close = float(self.hist["Close"].iloc[-1])
        current_price = _safe(i, "currentPrice", close)
        target = _safe(i, "targetMeanPrice")
        forward_eps = _safe(i, "forwardEps", float("nan"))
        proxy_resolution = resolve_tradable_proxy_resolution(self.ticker, self.info) if self.market.has_template("index") else None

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

        return EvidenceBundle(
            asset=self._asset(),
            quant=quant,
            diagnostics=diagnostics,
        )

    # ── public ────────────────────────────────────────────────────────────────

    def build(self) -> str:
        sections = [
            self._header(),
            self._fundamental_evidence_summary(),
            self._metrics(),
            self._valuation_context(),
            self._banking_lens(),
            self._price_history(),
            self._returns(),
            self._rsi(),
            self._drawdown(),
            self._analyst(),
        ]
        if self.peer_data:
            sections.append(self._peers())
        sections += [
            self._time_series(),
            self._candlestick(),
            self._bollinger(),
            self._macd(),
            self._earnings(),
            self._var(),
            self._summary(),
        ]
        return "\n\n---\n\n".join(s.strip() for s in sections if s and s.strip())
