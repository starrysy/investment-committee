"""Market data fetching — yfinance wrappers for quantitative analysis."""
from __future__ import annotations

import pandas as pd
import yfinance as yf


def get_ticker(symbol: str) -> yf.Ticker:
    """Single boundary for constructing a yfinance Ticker.

    All ticker fetches across the tools layer go through here, so tests patch
    one seam (``committee.tools.market_data.yf.Ticker``) instead of each module.
    """
    return yf.Ticker(symbol)


def normalize_history_frame(frame: pd.DataFrame | None) -> pd.DataFrame:
    """Return a history frame with a timezone-naive DatetimeIndex when possible."""
    if frame is None or not isinstance(frame, pd.DataFrame):
        return pd.DataFrame()
    if frame.empty:
        return frame

    normalized = frame.copy()
    index = normalized.index
    if isinstance(index, pd.DatetimeIndex) and index.tz is not None:
        try:
            normalized.index = index.tz_localize(None)
        except Exception:
            pass
    return normalized


class DataFetcher:
    """Fetch historical price/volume data and company info for a ticker."""

    def __init__(self, ticker: str, period: str = "2y"):
        self.ticker = ticker.upper()
        self.t = get_ticker(self.ticker)
        self.hist = self._fetch(period)
        self.info = self._safe_info()

    def _fetch(self, period: str) -> pd.DataFrame:
        try:
            h = self.t.history(period=period)
        except Exception:
            return pd.DataFrame()
        return normalize_history_frame(h)

    def _safe_info(self) -> dict:
        try:
            info = self.t.info
        except Exception:
            return {}
        return info or {}

    def fetch_peers(self, peers: list[str]) -> dict:
        result: dict = {}
        for p in peers:
            p = p.upper()
            t = get_ticker(p)
            try:
                h = t.history(period="2y")
            except Exception:
                h = pd.DataFrame()
            h = normalize_history_frame(h)
            try:
                info = t.info or {}
            except Exception:
                info = {}
            result[p] = {"hist": h, "info": info, "name": info.get("shortName", p)}
        return result
