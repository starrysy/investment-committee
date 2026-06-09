import unittest

from committee.asset_routing import resolve_asset_routing, resolve_asset_template
from committee.evidence import infer_asset_type
from committee.market_metadata import resolve_market_metadata


class MarketMetadataTests(unittest.TestCase):
    def test_resolves_us_ticker_as_us_stock(self):
        meta = resolve_market_metadata(
            "MU",
            {
                "exchange": "NMS",
                "country": "USA",
                "currency": "USD",
                "financialCurrency": "USD",
                "quoteType": "EQUITY",
                "sector": "Technology",
                "industry": "Semiconductors",
            },
        )

        self.assertEqual(meta.market_template, "semiconductor_memory_cyclical")
        self.assertEqual(meta.asset_template, "semiconductor_memory_cyclical")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.display_currency, "USD")
        self.assertEqual(meta.format_price(864.01), "$864.01")
        self.assertEqual(meta.format_money(864.01), "$864.01")
        self.assertEqual(meta.format_large_money(107_000_000_000), "$107.00B")

    def test_mu_price_displays_as_usd(self):
        meta = resolve_market_metadata("MU", {})

        self.assertEqual(meta.format_price(864.01), "$864.01")
        self.assertEqual(meta.price_unit, "$")

    def test_lse_gbx_metadata(self):
        meta = resolve_market_metadata(
            "NWG.L",
            {
                "exchange": "LSE",
                "country": "United Kingdom",
                "currency": "GBX",
                "financialCurrency": "GBP",
                "quoteType": "EQUITY",
                "sector": "Financial Services",
                "industry": "Banks - Diversified",
            },
        )

        self.assertEqual(meta.market_template, "uk_bank")
        self.assertEqual(meta.asset_template, "uk_bank")
        self.assertEqual(meta.quote_currency, "GBX")
        self.assertEqual(meta.reporting_currency, "GBP")
        self.assertEqual(meta.display_currency, "GBP")
        self.assertEqual(meta.price_unit, "p")
        self.assertEqual(meta.format_price(593.8), "593.8p")
        self.assertEqual(meta.format_money(593.8), "£5.94")
        self.assertEqual(meta.format_large_money(107_000_000_000), "£1.07B")
        self.assertEqual(meta.format_percent(5.47), "5.47%")
        self.assertEqual(meta.asset_templates, ("uk_bank", "uk_stock"))
        self.assertEqual(meta.regulatory_frame, "UK bank / prudential regime")
        self.assertEqual(meta.primary_source_frame, "UK annual report / interim report / RNS / Pillar 3")

    def test_resolves_suffix_only_market_metadata(self):
        meta = resolve_market_metadata("BMO.TO", {"quoteType": "EQUITY"})

        self.assertEqual(meta.exchange, "TSX")
        self.assertEqual(meta.country, "canada")
        self.assertEqual(meta.quote_currency, "CAD")
        self.assertEqual(meta.reporting_currency, "CAD")
        self.assertEqual(meta.display_currency, "CAD")
        self.assertEqual(meta.format_price(123.45), "C$123.45")

    def test_resolves_explicit_us_ticker_defaults(self):
        meta = resolve_market_metadata("MU", {})

        self.assertEqual(meta.exchange, "NMS")
        self.assertEqual(meta.country, "usa")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.display_currency, "USD")
        self.assertEqual(meta.asset_template, "semiconductor_memory_cyclical")
        self.assertEqual(meta.metadata_line(), "**Metadata:** exchange=NMS &nbsp;·&nbsp; country=usa &nbsp;·&nbsp; quote currency=USD &nbsp;·&nbsp; reporting currency=USD &nbsp;·&nbsp; price unit=$ &nbsp;·&nbsp; display currency=USD &nbsp;·&nbsp; asset template=semiconductor_memory_cyclical")

    def test_conflicting_metadata_is_marked_ambiguous(self):
        meta = resolve_market_metadata(
            "MU",
            {
                "exchange": "LSE",
                "country": "United Kingdom",
                "currency": "GBX",
                "financialCurrency": "GBP",
                "quoteType": "ETF",
                "sector": "Technology",
                "industry": "Semiconductors",
            },
        )

        self.assertEqual(meta.exchange, "NMS")
        self.assertEqual(meta.country, "usa")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.asset_template, "semiconductor_memory_cyclical")
        self.assertEqual(meta.resolution_status, "ambiguous")
        self.assertTrue(meta.resolution_warnings)
        self.assertIn("resolution=ambiguous", meta.metadata_line())

    def test_explicit_ticker_defaults_cover_named_tickers(self):
        cases = {
            "MU": ("NMS", "usa", "USD", "USD", "semiconductor_memory_cyclical"),
            "NVDA": ("NMS", "usa", "USD", "USD", "semiconductor_ai_accelerator_platform"),
            "AAPL": ("NMS", "usa", "USD", "USD", "stock"),
            "NWG.L": ("LSE", "united kingdom", "GBX", "GBP", "uk_bank"),
            "LLOY.L": ("LSE", "united kingdom", "GBX", "GBP", "uk_bank"),
            "BARC.L": ("LSE", "united kingdom", "GBX", "GBP", "uk_bank"),
            "0700.HK": ("HKEX", "hong kong", "HKD", "HKD", "hk_stock"),
            "9988.HK": ("HKEX", "hong kong", "HKD", "HKD", "hk_stock"),
            "NDX": ("INDEX", "usa", "USD", "USD", "index"),
            "CNDX": ("LSE", "united kingdom", "GBX", "GBP", "etf"),
            "EQQQ": ("LSE", "united kingdom", "GBX", "GBP", "etf"),
            "VUAG": ("LSE", "united kingdom", "GBX", "GBP", "etf"),
            "CSPX": ("LSE", "united kingdom", "GBX", "GBP", "etf"),
            "BABA": ("NMS", "china", "USD", "USD", "adr"),
            "TSM": ("NMS", "taiwan", "USD", "USD", "adr"),
            "ASML": ("NMS", "netherlands", "USD", "USD", "adr"),
        }

        for ticker, (exchange, country, quote_currency, reporting_currency, asset_template) in cases.items():
            with self.subTest(ticker=ticker):
                meta = resolve_market_metadata(ticker, {})
                self.assertEqual(meta.exchange, exchange)
                self.assertEqual(meta.country, country)
                self.assertEqual(meta.quote_currency, quote_currency)
                self.assertEqual(meta.reporting_currency, reporting_currency)
                self.assertEqual(meta.asset_template, asset_template)

    def test_resolves_explicit_lse_ticker_defaults(self):
        meta = resolve_market_metadata("NWG.L", {})

        self.assertEqual(meta.exchange, "LSE")
        self.assertEqual(meta.country, "united kingdom")
        self.assertEqual(meta.quote_currency, "GBX")
        self.assertEqual(meta.reporting_currency, "GBP")
        self.assertEqual(meta.display_currency, "GBP")
        self.assertEqual(meta.price_unit, "p")
        self.assertEqual(meta.asset_template, "uk_bank")

    def test_resolves_explicit_hk_ticker_defaults(self):
        meta = resolve_market_metadata("0700.HK", {})

        self.assertEqual(meta.exchange, "HKEX")
        self.assertEqual(meta.country, "hong kong")
        self.assertEqual(meta.quote_currency, "HKD")
        self.assertEqual(meta.reporting_currency, "HKD")
        self.assertEqual(meta.display_currency, "HKD")
        self.assertEqual(meta.format_price(320.5), "HK$320.50")
        self.assertEqual(meta.asset_template, "hk_stock")

    def test_resolves_explicit_etf_defaults(self):
        meta = resolve_market_metadata("CNDX", {})

        self.assertEqual(meta.exchange, "LSE")
        self.assertEqual(meta.country, "united kingdom")
        self.assertEqual(meta.quote_currency, "GBX")
        self.assertEqual(meta.reporting_currency, "GBP")
        self.assertEqual(meta.display_currency, "GBP")
        self.assertEqual(meta.asset_template, "etf")

    def test_resolves_explicit_index_defaults(self):
        meta = resolve_market_metadata("NDX", {})

        self.assertEqual(meta.exchange, "INDEX")
        self.assertEqual(meta.country, "usa")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.display_currency, "USD")
        self.assertEqual(meta.quote_type, "INDEX")
        self.assertEqual(meta.asset_template, "index")
        self.assertEqual(meta.regulatory_frame, "Benchmark index")
        self.assertEqual(meta.primary_source_frame, "Index methodology / market data / benchmark factsheet")

    def test_etf_metadata(self):
        meta = resolve_market_metadata("CNDX", {})

        self.assertEqual(meta.exchange, "LSE")
        self.assertEqual(meta.country, "united kingdom")
        self.assertEqual(meta.quote_currency, "GBX")
        self.assertEqual(meta.reporting_currency, "GBP")
        self.assertEqual(meta.display_currency, "GBP")
        self.assertEqual(meta.asset_template, "etf")

    def test_cndx_is_inferred_as_etf(self):
        self.assertEqual(infer_asset_type("CNDX", {}), "etf")

    def test_shared_asset_router_matches_expected_templates(self):
        cases = {
            "CNDX": "etf",
            "NWG.L": "uk_bank",
            "0700.HK": "hk_stock",
            "NDX": "index",
            "BABA": "adr",
        }

        for ticker, expected in cases.items():
            with self.subTest(ticker=ticker):
                routing = resolve_asset_routing(ticker, {})
                self.assertEqual(routing.primary_template, expected)
                self.assertEqual(resolve_asset_template(ticker, {}), expected)
                self.assertTrue(routing.asset_templates)

    def test_resolves_explicit_adr_defaults(self):
        meta = resolve_market_metadata("BABA", {})

        self.assertEqual(meta.exchange, "NMS")
        self.assertEqual(meta.country, "china")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.display_currency, "USD")
        self.assertEqual(meta.asset_template, "adr")

    def test_unknown_ticker_still_gets_country_fallback(self):
        meta = resolve_market_metadata("ZZZ", {})

        self.assertEqual(meta.country, "unknown")
        self.assertEqual(meta.quote_currency, "USD")
        self.assertEqual(meta.reporting_currency, "USD")
        self.assertEqual(meta.display_currency, "USD")
        self.assertEqual(meta.asset_template, "stock")
        self.assertIn("country=unknown", meta.metadata_line())

    def test_asset_routing_shared_with_market_metadata(self):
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
                meta = resolve_market_metadata(ticker, {})
                self.assertEqual(route.primary_template, expected_template)
                self.assertEqual(resolve_asset_template(ticker, {}), expected_template)
                self.assertEqual(meta.asset_template, expected_template)
                self.assertEqual(infer_asset_type(ticker, {}), expected_template)


if __name__ == "__main__":
    unittest.main()
