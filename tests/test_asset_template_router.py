import unittest

from committee.asset_routing import resolve_asset_routing
from committee.evidence import infer_asset_type
from committee.market_metadata import resolve_market_metadata


class AssetTemplateRouterTests(unittest.TestCase):
    def assert_route(self, ticker: str, info: dict[str, str], expected: str):
        market = resolve_market_metadata(ticker, info)
        routing = resolve_asset_routing(ticker, info)

        self.assertEqual(market.market_template, expected)
        self.assertEqual(infer_asset_type(ticker, info), expected)
        self.assertEqual(market.market_template, routing.primary_template)
        self.assertEqual(market.template_list(), list(routing.asset_templates))
        self.assertEqual(market.regulatory_frame, routing.regulatory_frame)
        self.assertEqual(market.primary_source_frame, routing.primary_source_frame)

    def test_mu_semis(self):
        self.assert_route(
            "MU",
            {
                "exchange": "NMS",
                "country": "USA",
                "quoteType": "EQUITY",
                "sector": "Technology",
                "industry": "Semiconductors",
            },
            "semiconductor_memory_cyclical",
        )

    def test_nvda_ai_accelerator_platform(self):
        self.assert_route(
            "NVDA",
            {
                "exchange": "NMS",
                "country": "USA",
                "quoteType": "EQUITY",
                "sector": "Technology",
                "industry": "Semiconductors",
            },
            "semiconductor_ai_accelerator_platform",
        )

    def test_nwg_uk_bank(self):
        self.assert_route(
            "NWG.L",
            {
                "exchange": "LSE",
                "country": "United Kingdom",
                "quoteType": "EQUITY",
                "sector": "Financial Services",
                "industry": "Banks - Diversified",
            },
            "uk_bank",
        )

    def test_cndx_etf(self):
        self.assert_route(
            "CNDX",
            {
                "quoteType": "ETF",
            },
            "etf",
        )

    def test_ndx_index(self):
        for ticker in ("NDX", "^NDX", ".NDX"):
            with self.subTest(ticker=ticker):
                self.assert_route(
                    ticker,
                    {
                        "quoteType": "INDEX",
                    },
                    "index",
                )

    def test_adr_routing(self):
        self.assert_route(
            "BABA",
            {
                "exchange": "NMS",
                "country": "China",
                "quoteType": "EQUITY",
                "sector": "Consumer Cyclical",
                "industry": "Internet Retail",
            },
            "adr",
        )


if __name__ == "__main__":
    unittest.main()
