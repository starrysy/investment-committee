import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from committee.market_metadata import resolve_market_metadata
from committee.tools.quant_reporter import QuantReporter, QuantReportRenderer
from committee.tools.unit_normalizer import UnitNormalizer


def _make_history(start: str, periods: int, first: float, step: float) -> pd.DataFrame:
    index = pd.date_range(start=start, periods=periods, freq="B")
    close = [first + step * i for i in range(periods)]
    return pd.DataFrame(
        {
            "Open": [value - 0.05 for value in close],
            "High": [value + 0.15 for value in close],
            "Low": [value - 0.20 for value in close],
            "Close": close,
            "Volume": [1_000_000 + 1_000 * i for i in range(periods)],
        },
        index=index,
    )


class FakeTicker:
    def __init__(self, hist: pd.DataFrame):
        self._hist = hist

    def history(self, period: str = "2y") -> pd.DataFrame:  # pragma: no cover - trivial
        return self._hist


class UnitNormalizerTests(unittest.TestCase):
    def test_normalize_metric_preserves_raw_normalized_and_display_layers(self):
        meta = resolve_market_metadata("MU", {})

        normalizer = UnitNormalizer(meta)
        metric = normalizer.normalize_metric(
            kind="custom",
            value="864.01",
            raw_unit="USD",
            normalized_value=864.01,
            normalized_unit="USD",
            display_value="$864.01",
            unit="currency",
            currency="USD",
            source="test",
            as_of=date(2026, 6, 7),
            confidence=0.77,
            warnings=["check source"],
            flagged=True,
            notes="example",
        )

        self.assertEqual(metric.kind, "custom")
        self.assertEqual(metric.raw_value, 864.01)
        self.assertEqual(metric.raw_unit, "USD")
        self.assertEqual(metric.normalized_value, 864.01)
        self.assertEqual(metric.normalized_unit, "USD")
        self.assertEqual(metric.display_value, "$864.01")
        self.assertEqual(metric.unit, "currency")
        self.assertEqual(metric.currency, "USD")
        self.assertEqual(metric.source, "test")
        self.assertEqual(metric.as_of, date(2026, 6, 7))
        self.assertEqual(metric.confidence, 0.77)
        self.assertEqual(metric.warnings, ["check source"])
        self.assertTrue(metric.flagged)
        self.assertEqual(metric.notes, "example")

    def test_dividend_yield_decimal(self):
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

        normalizer = UnitNormalizer(meta)

        yield_value = normalizer.percent(0.0547, metric_name="dividend_yield")

        self.assertEqual(yield_value.raw_value, 0.0547)
        self.assertAlmostEqual(yield_value.normalized_value or 0.0, 5.47)
        self.assertEqual(yield_value.unit, "percent")
        self.assertEqual(yield_value.display_value, "5.47%")
        self.assertEqual(yield_value.warnings, [])

    def test_dividend_yield_percent(self):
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

        normalizer = UnitNormalizer(meta)

        yield_value = normalizer.percent(5.47, metric_name="dividend_yield")

        self.assertEqual(yield_value.raw_value, 5.47)
        self.assertAlmostEqual(yield_value.normalized_value or 0.0, 5.47)
        self.assertEqual(yield_value.display_value, "5.47%")
        self.assertEqual(yield_value.unit, "percent")

    def test_dividend_yield_out_of_range_is_flagged(self):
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

        normalizer = UnitNormalizer(meta)

        suspect_yield = normalizer.dividend_yield(18.0)
        invalid_yield = normalizer.dividend_yield(27.0)

        self.assertIn("Dividend yield above 15% should be treated as suspect.", suspect_yield.warnings)
        self.assertTrue(suspect_yield.flagged)
        self.assertIn("Dividend yield above 25% should be treated as invalid.", invalid_yield.warnings)
        self.assertTrue(invalid_yield.flagged)

    def test_profit_margin_out_of_range_is_rendered_as_invalid(self):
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

        normalizer = UnitNormalizer(meta)

        margin_value = normalizer.profit_margin(180.0)

        self.assertEqual(margin_value.raw_value, 180.0)
        self.assertAlmostEqual(margin_value.normalized_value or 0.0, 180.0)
        self.assertEqual(margin_value.display_value, "Invalid")
        self.assertTrue(margin_value.flagged)
        self.assertTrue(any("Margin outside the -100% to +100% range." in warning for warning in margin_value.warnings))

    def test_gbx_to_gbp(self):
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

        normalizer = UnitNormalizer(meta)

        price = normalizer.price(593.8)
        money = normalizer.money(593.8, metric_name="market_cap", allow_negative=False)

        self.assertEqual(price.raw_value, 593.8)
        self.assertAlmostEqual(price.normalized_value or 0.0, 5.938)
        self.assertEqual(price.raw_unit, "GBX")
        self.assertEqual(price.normalized_unit, "GBP")
        self.assertEqual(price.unit, "share")
        self.assertEqual(price.display_value, "593.8p")
        self.assertEqual(money.display_value, "£5.94")
        self.assertEqual(money.unit, "currency")

    def test_price_currency_mismatch_warning(self):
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

        normalizer = UnitNormalizer(meta)

        price = normalizer.price(593.8, raw_unit="USD", metric_name="current_price")

        self.assertTrue(any("currency mismatch" in warning for warning in price.warnings))
        self.assertTrue(price.flagged)

    def test_quant_reporter_emits_structured_numeric_values(self):
        hist = _make_history("2025-01-01", 260, 593.8, 0.1)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)
        info = {
            "currentPrice": 593.8,
            "marketCap": 107_000_000_000,
            "trailingPE": 9.8,
            "forwardPE": 8.7,
            "forwardEps": 0.62,
            "trailingEps": 0.57,
            "totalRevenue": 12_400_000_000,
            "profitMargins": 0.24,
            "beta": 1.12,
            "dividendYield": 0.0547,
            "targetMeanPrice": 650.0,
            "exchange": "LSE",
            "country": "United Kingdom",
            "currency": "GBX",
            "financialCurrency": "GBP",
            "quoteType": "EQUITY",
            "sector": "Financial Services",
            "industry": "Banks - Diversified",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda ticker: FakeTicker(spy_hist)):
            reporter = QuantReporter("NWG.L", SimpleNamespace(), hist, info)
            bundle = reporter.build_evidence_bundle()
            report = reporter.build()

        current_price = bundle.quant["current_price"].value
        dividend_yield = bundle.quant["dividend_yield"].value

        self.assertEqual(current_price.raw_value, 593.8)
        self.assertEqual(current_price.raw_unit, "GBX")
        self.assertEqual(current_price.display_value, "593.8p")
        self.assertAlmostEqual(current_price.normalized_value or 0.0, 5.938)
        self.assertEqual(current_price.unit, "share")
        self.assertEqual(current_price.currency, "GBX")
        self.assertEqual(dividend_yield.display_value, "5.47%")
        self.assertEqual(dividend_yield.normalized_unit, "percent")
        self.assertEqual(dividend_yield.unit, "percent")
        self.assertEqual(dividend_yield.warnings, [])
        self.assertIn('"raw_unit": "GBX"', bundle.to_json())
        self.assertIn('"display_value": "593.8p"', bundle.to_json())
        self.assertIn("**Metadata:** exchange=LSE", report)

    def test_quant_reporter_marks_high_dividend_yield_invalid_in_snapshot(self):
        hist = _make_history("2025-01-01", 260, 593.8, 0.1)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)
        info = {
            "currentPrice": 593.8,
            "marketCap": 107_000_000_000,
            "trailingPE": 9.8,
            "forwardPE": 8.7,
            "forwardEps": 0.62,
            "trailingEps": 0.57,
            "totalRevenue": 12_400_000_000,
            "profitMargins": 0.24,
            "beta": 1.12,
            "dividendYield": 0.27,
            "targetMeanPrice": 650.0,
            "exchange": "LSE",
            "country": "United Kingdom",
            "currency": "GBX",
            "financialCurrency": "GBP",
            "quoteType": "EQUITY",
            "sector": "Financial Services",
            "industry": "Banks - Diversified",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda ticker: FakeTicker(spy_hist)):
            reporter = QuantReporter("NWG.L", SimpleNamespace(), hist, info)
            metrics = QuantReportRenderer(reporter)._metrics()

        self.assertIn("Dividend Yield", metrics)
        self.assertIn("Invalid", metrics)

    def test_negative_eps_pe_display(self):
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

        normalizer = UnitNormalizer(meta)

        pe = normalizer.ratio(8.5, metric_name="pe", negative_reference=-0.1)

        self.assertEqual(pe.display_value, "N/A (negative EPS)")
        self.assertTrue(pe.flagged)
        self.assertTrue(any("not meaningful" in warning for warning in pe.warnings))


if __name__ == "__main__":
    unittest.main()
