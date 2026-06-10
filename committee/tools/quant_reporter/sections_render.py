"""Header, metrics, analyst, earnings and summary sections."""
from __future__ import annotations

from datetime import date

import pandas as pd

from committee.tools.quant_reporter.formatting import _d, _pct, _safe, _section, _sub, _table


class _SectionsRenderMixin:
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
