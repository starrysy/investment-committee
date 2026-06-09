import unittest

from committee.asset_routing import resolve_asset_routing, resolve_tradable_proxy_resolution
from committee.evidence import infer_asset_type as evidence_infer_asset_type
from committee.market_metadata import resolve_market_metadata


class AssetRoutingTests(unittest.TestCase):
    def test_primary_template_is_shared_across_consumers(self):
        cases = {
            "MU": "semiconductor_memory_cyclical",
            "NVDA": "semiconductor_ai_accelerator_platform",
            "NWG.L": "uk_bank",
            "0700.HK": "hk_stock",
            "NDX": "index",
            "CNDX": "etf",
            "BABA": "adr",
        }

        for ticker, expected_template in cases.items():
            with self.subTest(ticker=ticker):
                route = resolve_asset_routing(ticker, {})
                self.assertEqual(route.primary_template, expected_template)
                self.assertEqual(resolve_market_metadata(ticker, {}).asset_template, expected_template)
                self.assertEqual(evidence_infer_asset_type(ticker, {}), expected_template)

    def test_ndx_proxy_resolution_separates_analysis_from_execution(self):
        resolution = resolve_tradable_proxy_resolution(
            "NDX",
            {
                "exchange": "INDEX",
                "country": "United States",
                "quoteType": "INDEX",
            },
            execution={"allow_etfs": True},
        )

        self.assertEqual(resolution.analysis_target, "NDX")
        self.assertTrue(resolution.requires_proxy)
        self.assertIn("NDX is an index; use ETF proxy if buying.", resolution.note)
        self.assertTrue(resolution.tradable_proxy_options)
        self.assertEqual(resolution.execution_target, resolution.tradable_proxy_options[0])
        self.assertNotEqual(resolution.analysis_target, resolution.execution_target)
