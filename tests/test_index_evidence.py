import unittest
from unittest.mock import patch

import pandas as pd

from committee.tools.quant_reporter import QuantReporter
from tests.test_quant_reporter_fundamentals import FakeTicker, _make_history


class _FakeFundsData:
    def __init__(self, sector_weightings, top_holdings):
        self.sector_weightings = sector_weightings
        self.top_holdings = top_holdings


class _FakeProxyTicker:
    """Stands in for the tradable proxy ETF (e.g. QQQ) — rich .info + funds_data."""

    def __init__(self, hist):
        self._hist = hist
        self.info = {
            "quoteType": "ETF",
            "trailingPE": 31.2,
            "forwardPE": 28.0,
            "dividendYield": 0.0038,
            "totalAssets": 493_987_528_704,
        }
        self.funds_data = _FakeFundsData(
            sector_weightings={"technology": 0.5865, "consumer_cyclical": 0.1143, "communication_services": 0.1428},
            top_holdings=pd.DataFrame(
                {"Holding Percent": [0.09, 0.08, 0.07, 0.06, 0.05, 0.04, 0.04, 0.03, 0.03, 0.02]},
                index=["AAPL", "MSFT", "NVDA", "AMZN", "AVGO", "META", "TSLA", "GOOGL", "GOOG", "COST"],
            ),
        )

    def history(self, period: str = "2y") -> pd.DataFrame:
        return self._hist


class _FakeIndexTicker:
    """Stands in for the index symbol itself (NDX) — no company financials."""

    def __init__(self, hist):
        self._hist = hist
        self.info = {"quoteType": "INDEX"}
        self.income_stmt = pd.DataFrame()
        self.quarterly_income_stmt = pd.DataFrame()
        self.balance_sheet = pd.DataFrame()
        self.quarterly_balance_sheet = pd.DataFrame()
        self.cashflow = pd.DataFrame()
        self.quarterly_cashflow = pd.DataFrame()
        self.earnings_dates = pd.DataFrame()

    def history(self, period: str = "2y") -> pd.DataFrame:
        return self._hist


_COMPANY_DRIVERS = {
    "revenue_history", "gross_margin", "operating_margin", "net_margin",
    "eps_history", "free_cash_flow", "customer_concentration", "inventory",
}
_INDEX_DRIVERS = {
    "index_pe", "index_forward_pe", "index_dividend_yield",
    "top_holdings_concentration", "sector_concentration", "proxy_aum", "proxy_expense_ratio",
}


class IndexEvidenceTests(unittest.TestCase):
    def _build_ndx_bundle(self):
        hist = _make_history("2025-01-01", 260, 20000.0, 5.0)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        def fake_ticker(symbol):
            return FakeTicker(spy_hist) if symbol == "SPY" else _FakeProxyTicker(spy_hist)

        index_ticker = _FakeIndexTicker(hist)
        info = {"quoteType": "INDEX", "currency": "USD", "exchange": "INDEX"}
        with patch("committee.tools.market_data.yf.Ticker", side_effect=fake_ticker):
            return QuantReporter("NDX", index_ticker, hist, info).build_evidence_bundle()

    def test_index_bundle_carries_proxy_metrics_not_company_fundamentals(self):
        bundle = self._build_ndx_bundle()
        # proxy-derived index evidence is present
        self.assertIn("index_pe", bundle.quant)
        self.assertIn("index_dividend_yield", bundle.quant)
        self.assertIn("top_holdings_concentration", bundle.quant)
        self.assertIn("sector_concentration", bundle.quant)
        self.assertIn("proxy_aum", bundle.quant)
        # company fundamentals are NOT fetched for an index
        self.assertNotIn("revenue_history", bundle.quant)
        self.assertNotIn("gross_margin", bundle.quant)

    def test_index_fundamental_evidence_uses_index_driver_set(self):
        bundle = self._build_ndx_bundle()
        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(fundamental.asset_subtype, "index")
        # missing drivers are index drivers (e.g. expense ratio absent here), never company drivers
        self.assertTrue(set(fundamental.missing_drivers) <= _INDEX_DRIVERS)
        self.assertFalse(set(fundamental.missing_drivers) & _COMPANY_DRIVERS)
        self.assertIn("proxy_expense_ratio", fundamental.missing_drivers)
        # the present index drivers were scored, so completeness is meaningful (> 0)
        self.assertGreater(fundamental.completeness_score, 0.0)
        self.assertIn("index_pe", fundamental.metrics)
        self.assertIn("top_holdings_concentration", fundamental.metrics)


if __name__ == "__main__":
    unittest.main()
