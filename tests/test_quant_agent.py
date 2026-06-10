import unittest
from unittest.mock import patch

import pandas as pd

from committee.agents.quant import QuantAnalyst
from committee.evidence import make_evidence_item


class FakeFetcher:
    def __init__(self, hist=None, info=None):
        self.hist = hist if hist is not None else pd.DataFrame()
        self.info = info or {}
        self.t = object()

    def fetch_peers(self, peers):  # pragma: no cover - not used in fallback path
        return {}


class QuantAnalystTests(unittest.TestCase):
    def test_research_returns_fallback_when_market_data_missing(self):
        sec_items = {
            "revenue": make_evidence_item(
                "revenue",
                100.0,
                "SEC company facts",
                "sec_companyfacts",
                confidence=0.95,
                as_of="2026-06-09",
            )
        }
        sec_diag = {"enabled": True, "status": "loaded"}
        with (
            patch("committee.agents.quant.DataFetcher", return_value=FakeFetcher()),
            patch("committee.agents.quant.build_sec_companyfacts_evidence", return_value=(sec_items, sec_diag)),
        ):
            report, bundle = QuantAnalyst().research("TSMC")

        self.assertIn("No historical price data", report)
        self.assertIn("SEC Company Facts", report)
        self.assertIn("**Metadata:** exchange=NMS", report)
        self.assertEqual(bundle.asset.ticker, "TSMC")
        self.assertEqual(bundle.diagnostics["data_status"], "unavailable")
        self.assertEqual(bundle.diagnostics["sec_companyfacts"], sec_diag)
        self.assertEqual(bundle.diagnostics["sec_companyfacts_status"], "loaded")
        self.assertIn("revenue", bundle.sec)
        self.assertIn("data_status", bundle.quant)
        self.assertEqual(bundle.quant["data_status"].source_type, "missing")


if __name__ == "__main__":
    unittest.main()
