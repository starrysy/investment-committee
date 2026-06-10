"""Price-history and technical-analysis report sections."""
from __future__ import annotations

import numpy as np
import pandas as pd

from committee.market_metadata import resolve_market_metadata
from committee.tools import calculations as ind
from committee.tools.quant_reporter.formatting import _d, _pct, _safe, _section, _sub, _table
from committee.tools.unit_normalizer import UnitNormalizer


class _TechnicalRenderMixin:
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

    def _price_history_title(self) -> str:
        if self._volume_series() is None:
            return "Price History & Moving Averages (Price-only)"
        return "Price History & Moving Averages"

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
