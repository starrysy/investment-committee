import unittest
from unittest.mock import patch

import pandas as pd

from committee.agents.quant import QuantAnalyst


class FakeFetcher:
    def __init__(self, hist=None, info=None):
        self.hist = hist if hist is not None else pd.DataFrame()
        self.info = info or {}
        self.t = object()

    def fetch_peers(self, peers):  # pragma: no cover - not used in fallback path
        return {}


class QuantAnalystTests(unittest.TestCase):
    def test_research_returns_fallback_when_market_data_missing(self):
        with patch("committee.agents.quant.DataFetcher", return_value=FakeFetcher()):
            report, bundle = QuantAnalyst().research("TSMC")

        self.assertIn("No historical price data", report)
        self.assertIn("**Metadata:** exchange=NMS", report)
        self.assertEqual(bundle.asset.ticker, "TSMC")
        self.assertEqual(bundle.diagnostics["data_status"], "unavailable")
        self.assertIn("data_status", bundle.quant)
        self.assertEqual(bundle.quant["data_status"].source_type, "missing")


if __name__ == "__main__":
    unittest.main()
