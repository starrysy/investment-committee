import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from committee.tools.quant_reporter import QuantReporter, QuantReportRenderer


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


class QuantReporterFundamentalTests(unittest.TestCase):
    def test_build_evidence_bundle_extracts_core_fundamentals(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        income_stmt = pd.DataFrame(
            {
                pd.Timestamp("2025-12-31"): [1000.0, 700.0, 300.0, 200.0, 150.0, 5.0, 250.0],
                pd.Timestamp("2024-12-31"): [900.0, 650.0, 250.0, 180.0, 120.0, 4.5, 240.0],
            },
            index=[
                "Total Revenue",
                "Cost Of Revenue",
                "Gross Profit",
                "Operating Income",
                "Net Income",
                "Diluted EPS",
                "Diluted Average Shares",
            ],
        )
        balance_sheet = pd.DataFrame(
            {
                pd.Timestamp("2025-12-31"): [100.0, 400.0, 50.0],
                pd.Timestamp("2024-12-31"): [90.0, 380.0, 60.0],
            },
            index=["Inventory", "Cash And Cash Equivalents", "Long Term Debt"],
        )
        cashflow = pd.DataFrame(
            {
                pd.Timestamp("2025-12-31"): [260.0, -40.0],
                pd.Timestamp("2024-12-31"): [240.0, -35.0],
            },
            index=["Total Cash From Operating Activities", "Capital Expenditure"],
        )
        ticker = SimpleNamespace(
            income_stmt=income_stmt,
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=balance_sheet,
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=cashflow,
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000_000_000,
            "profitMargins": 0.15,
            "beta": 1.05,
            "dividendYield": 0.0,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
            "customerConcentration": [
                {"customer": "Hyperscaler A", "pct": 0.28},
                {"customer": "Hyperscaler B", "pct": 0.17},
            ],
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertIn("revenue_history", fundamental.metrics)
        self.assertIn("revenue_growth", fundamental.metrics)
        self.assertIn("gross_margin", fundamental.metrics)
        self.assertIn("operating_margin", fundamental.metrics)
        self.assertIn("net_margin", fundamental.metrics)
        self.assertIn("eps_history", fundamental.metrics)
        self.assertIn("free_cash_flow", fundamental.metrics)
        self.assertIn("capex", fundamental.metrics)
        self.assertIn("cash_and_debt", fundamental.metrics)
        self.assertIn("share_count", fundamental.metrics)
        self.assertIn("share_dilution", fundamental.metrics)
        self.assertIn("inventory", fundamental.metrics)

        self.assertEqual(fundamental.metrics["revenue_history"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["revenue_history"].source_name, "yfinance financial statements")
        self.assertEqual(fundamental.metrics["revenue_growth"].source_type, "computed")
        self.assertEqual(
            fundamental.metrics["revenue_growth"].source_name,
            "computed from yfinance financial statements",
        )
        self.assertEqual(
            fundamental.metrics["revenue_growth"].formula,
            "revenue_growth = (current_revenue - previous_revenue) / abs(previous_revenue)",
        )
        self.assertEqual(
            fundamental.metrics["revenue_growth"].raw_inputs,
            {"current_revenue": 1000.0, "previous_revenue": 900.0},
        )
        self.assertEqual(
            fundamental.metrics["revenue_growth"].source_periods,
            ["2025-12-31", "2024-12-31"],
        )
        self.assertEqual(fundamental.metrics["revenue_growth"].source_types, ["yfinance"])
        self.assertEqual(fundamental.metrics["free_cash_flow"].source_type, "computed")
        self.assertEqual(fundamental.metrics["free_cash_flow"].source_name, "computed")
        self.assertEqual(
            fundamental.metrics["free_cash_flow"].formula,
            "free_cash_flow = operating_cash_flow + capex",
        )
        self.assertEqual(
            fundamental.metrics["free_cash_flow"].raw_inputs,
            {"operating_cash_flow": 260.0, "capex": -40.0},
        )
        self.assertEqual(
            fundamental.metrics["free_cash_flow"].source_periods,
            ["2025-12-31", "2025-12-31"],
        )
        self.assertEqual(fundamental.metrics["free_cash_flow"].source_types, ["yfinance"])
        self.assertEqual(fundamental.metrics["inventory"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["share_count"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["share_dilution"].source_type, "computed")
        self.assertEqual(fundamental.metrics["customer_concentration"].source_name, "yfinance")

        self.assertEqual(fundamental.metrics["revenue_history"].value[0]["period"], "2025-12-31")
        self.assertAlmostEqual(float(fundamental.metrics["revenue_growth"].value), 0.1111111111, places=6)
        self.assertAlmostEqual(float(fundamental.metrics["gross_margin"].value), 0.3, places=6)
        self.assertAlmostEqual(float(fundamental.metrics["operating_margin"].value), 0.2, places=6)
        self.assertAlmostEqual(float(fundamental.metrics["net_margin"].value), 0.15, places=6)
        self.assertAlmostEqual(float(fundamental.metrics["free_cash_flow"].value), 220.0, places=6)
        self.assertEqual(fundamental.metrics["inventory"].value, 100.0)
        self.assertEqual(fundamental.metrics["cash_and_debt"].value[0]["label"], "cash")
        self.assertEqual(fundamental.metrics["share_count"].value[0]["value"], 250.0)
        self.assertEqual(fundamental.metrics["share_count"].value[0]["basis"], "diluted average shares")
        self.assertAlmostEqual(float(fundamental.metrics["share_dilution"].value["percent_change"]), 0.0416666667, places=6)
        self.assertEqual(fundamental.metrics["share_dilution"].value["direction"], "dilution")
        self.assertEqual(fundamental.metrics["customer_concentration"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["customer_concentration"].value[0]["customer"], "Hyperscaler A")

    def test_build_evidence_bundle_marks_out_of_range_profit_margin_invalid_in_preview(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000_000_000,
            "profitMargins": 180.0,
            "beta": 1.05,
            "dividendYield": 0.0,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(bundle.quant["profit_margin"].value.display_value, "Invalid")
        self.assertEqual(fundamental.metrics["net_margin"].validation_status, "invalid")
        self.assertEqual(QuantReportRenderer(reporter)._fundamental_metric_preview(fundamental.metrics["net_margin"]), "Invalid")

    def test_build_report_marks_high_dividend_yield_invalid_in_snapshot(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000_000_000,
            "profitMargins": 0.15,
            "beta": 1.05,
            "dividendYield": 0.27,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            metrics = QuantReportRenderer(reporter)._metrics()

        self.assertIn("Dividend Yield", metrics)
        self.assertIn("Invalid", metrics)

    def test_build_report_marks_nvda_invalid_margin_and_49_percent_dividend_yield_invalid_in_snapshot(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000_000_000,
            "profitMargins": 180.0,
            "beta": 1.05,
            "dividendYield": 0.49,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()
            metrics = QuantReportRenderer(reporter)._metrics()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(fundamental.metrics["net_margin"].validation_status, "invalid")
        self.assertEqual(fundamental.metrics["dividend_yield"].validation_status, "invalid")
        self.assertIn("Profit Margin", metrics)
        self.assertIn("Dividend Yield", metrics)
        self.assertEqual(metrics.count("Invalid"), 2)
        self.assertNotIn("180.00%", metrics)
        self.assertNotIn("49.00%", metrics)

    def test_build_report_shows_root_cause_for_period_mismatched_gross_margin(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        income_stmt = pd.DataFrame(
            {
                pd.Timestamp("2025-12-31"): [180000.0],
            },
            index=["Gross Profit"],
        )
        ticker = SimpleNamespace(
            income_stmt=income_stmt,
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000.0,
            "profitMargins": 0.15,
            "beta": 1.05,
            "dividendYield": 0.12,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()
            report = reporter.build()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(fundamental.metrics["gross_margin"].validation_status, "invalid")
        self.assertEqual(fundamental.metrics["gross_margin"].diagnostic_category, "period mismatch")
        preview = QuantReportRenderer(reporter)._fundamental_metric_preview(fundamental.metrics["gross_margin"])
        self.assertIn("2025-12-31", preview)
        self.assertIn("latest", preview)
        self.assertIn("Period Mismatch", report)
        self.assertIn("Gross margin", report)
        self.assertIn("2025-12-31", report)
        self.assertIn("latest", report)

    def test_build_report_marks_recent_bad_computed_margins_invalid_in_summary(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)

        income_stmt = pd.DataFrame(
            {
                pd.Timestamp("2025-12-31"): [1000.0, 0.0, 2989.3929025320167, 2616.873594681787, 2850.76742594584],
            },
            index=[
                "Total Revenue",
                "Cost Of Revenue",
                "Gross Profit",
                "Operating Income",
                "Net Income",
            ],
        )
        ticker = SimpleNamespace(
            income_stmt=income_stmt,
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 205.10,
            "marketCap": 4_970_000_000_000,
            "trailingPE": 31.5,
            "forwardPE": 16.2,
            "forwardEps": 12.68,
            "trailingEps": 6.52,
            "totalRevenue": 253_490_000_000,
            "profitMargins": 0.6297,
            "beta": 2.20,
            "dividendYield": 0.49,
            "targetMeanPrice": 298.42,
            "exchange": "NMS",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()
            report = reporter.build()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(fundamental.metrics["gross_margin"].validation_status, "invalid")
        self.assertEqual(fundamental.metrics["operating_margin"].validation_status, "invalid")
        self.assertEqual(fundamental.metrics["net_margin"].validation_status, "invalid")

        summary = report.split("## 1. Key Metrics Snapshot", 1)[0]
        self.assertIn("| Gross margin | Invalid | Invalid", summary)
        self.assertIn("| Operating margin | Invalid | Invalid", summary)
        self.assertIn("| Net margin | Invalid | Invalid", summary)
        self.assertNotIn("2.9893929025320167", summary)
        self.assertNotIn("2.616873594681787", summary)
        self.assertNotIn("2.85076742594584", summary)

    def test_build_report_does_not_render_invalid_profit_margin_as_normal_value(self) -> None:
        hist = _make_history("2025-01-01", 260, 100.0, 0.25)
        spy_hist = _make_history("2025-01-01", 260, 500.0, 0.08)
        peer_hist = _make_history("2025-01-01", 260, 90.0, 0.2)

        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "trailingPE": 10.0,
            "forwardPE": 9.0,
            "forwardEps": 5.2,
            "trailingEps": 5.0,
            "totalRevenue": 1000_000_000,
            "profitMargins": 180.0,
            "beta": 1.05,
            "dividendYield": 0.12,
            "targetMeanPrice": 120.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }
        peer_info = {
            "currentPrice": 90.0,
            "marketCap": 50_000_000_000,
            "trailingPE": 12.0,
            "forwardPE": 11.0,
            "forwardEps": 4.1,
            "trailingEps": 4.0,
            "totalRevenue": 500_000_000,
            "profitMargins": 0.22,
            "beta": 0.98,
            "dividendYield": 0.03,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }
        peer_data = {
            "NVDA": {"hist": hist, "info": info, "name": "Nvidia"},
            "AMD": {"hist": peer_hist, "info": peer_info, "name": "AMD"},
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info, peer_data=peer_data)
            metrics = QuantReportRenderer(reporter)._metrics()
            peers = QuantReportRenderer(reporter)._peers()

        self.assertIn("Invalid", metrics)
        self.assertNotIn("180.00%", metrics)
        self.assertIn("Invalid", peers)
        self.assertNotIn("180.00%", peers)

    def test_build_evidence_bundle_tags_quarterly_statements_as_10q(self) -> None:
        hist = _make_history("2025-01-01", 120, 100.0, 0.1)
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)

        quarterly_income_stmt = pd.DataFrame(
            {
                pd.Timestamp("2025-03-31"): [250.0, 150.0, 100.0, 60.0, 45.0, 1.0, 100.0],
                pd.Timestamp("2024-12-31"): [225.0, 140.0, 85.0, 55.0, 40.0, 0.9, 98.0],
            },
            index=[
                "Total Revenue",
                "Cost Of Revenue",
                "Gross Profit",
                "Operating Income",
                "Net Income",
                "Diluted EPS",
                "Diluted Average Shares",
            ],
        )
        quarterly_balance_sheet = pd.DataFrame(
            {
                pd.Timestamp("2025-03-31"): [40.0, 120.0, 20.0],
                pd.Timestamp("2024-12-31"): [38.0, 115.0, 22.0],
            },
            index=["Inventory", "Cash And Cash Equivalents", "Long Term Debt"],
        )
        quarterly_cashflow = pd.DataFrame(
            {
                pd.Timestamp("2025-03-31"): [70.0, -15.0],
                pd.Timestamp("2024-12-31"): [65.0, -12.0],
            },
            index=["Total Cash From Operating Activities", "Capital Expenditure"],
        )
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=quarterly_income_stmt,
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=quarterly_balance_sheet,
            cashflow=pd.DataFrame(),
            quarterly_cashflow=quarterly_cashflow,
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 1.2,
            "trailingEps": 1.0,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertEqual(fundamental.metrics["revenue_history"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["revenue_history"].source_name, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["eps_history"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["capex"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["cash_and_debt"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["share_count"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["inventory"].source_type, "sec_filing")
        self.assertEqual(fundamental.metrics["revenue_growth"].source_type, "sec_companyfacts")
        self.assertEqual(fundamental.metrics["revenue_growth"].source_name, "sec_companyfacts")

    def test_build_report_includes_fundamental_evidence_summary_near_top(self) -> None:
        hist = _make_history("2025-01-01", 120, 100.0, 0.2)
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 5.2,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
            "customerConcentration": "Top 3 customers represent 58% of revenue",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            report = reporter.build()

        self.assertIn("Fundamental Evidence Summary", report)
        self.assertIn("Fundamental completeness", report)
        self.assertLess(report.index("Fundamental Evidence Summary"), report.index("Key Metrics Snapshot"))
        self.assertNotIn("DRAM/NAND", report)
        self.assertIn("Interpretation rule", report)

    def test_build_report_treats_ndx_as_index_benchmark(self) -> None:
        hist = _make_history("2025-01-01", 120, 16000.0, 8.0)
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 16000.0,
            "marketCap": 25_000_000_000_000,
            "trailingPE": 30.0,
            "forwardPE": 28.0,
            "forwardEps": 500.0,
            "trailingEps": 450.0,
            "beta": 1.0,
            "exchange": "INDEX",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "INDEX",
            "sector": "Technology",
            "industry": "Benchmark Index",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NDX", ticker, hist, info)
            report = reporter.build()

        self.assertIn("Quantitative Index Report", report)
        self.assertIn("Index / Benchmark Lens", report)
        self.assertIn("Tradable proxy options", report)
        self.assertIn("NDX is an index; use ETF proxy if buying.", report)
        self.assertIn("macro sensitivity", report)
        self.assertIn("benchmark series", report)
        self.assertNotIn("Fundamental Evidence Summary", report)
        self.assertNotIn("SEC Item 1 business", report)
        self.assertLess(report.index("Index / Benchmark Lens"), report.index("Key Metrics Snapshot"))

    def test_build_report_warns_on_suspicious_index_market_data_and_price_only_volume(self) -> None:
        hist = _make_history("2025-01-01", 120, 16000.0, 8.0)
        hist["Volume"] = 0
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 16000.0,
            "marketCap": 25_000_000_000_000,
            "fiftyTwoWeekHigh": 15000.0,
            "fiftyTwoWeekLow": 0.0,
            "trailingPE": 30.0,
            "forwardPE": 28.0,
            "forwardEps": 500.0,
            "trailingEps": 450.0,
            "beta": 1.0,
            "exchange": "INDEX",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "INDEX",
            "sector": "Technology",
            "industry": "Benchmark Index",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NDX", ticker, hist, info)
            report = reporter.build()

        self.assertIn("Market Data Quality", report)
        self.assertIn("52-week low is zero or negative", report)
        self.assertIn("52-week high is below the current price", report)
        self.assertIn("Price History & Moving Averages (Price-only)", report)
        self.assertIn("Candlestick — Recent 10 Sessions (Price-only)", report)
        self.assertIn("**Technical label:** price-only analysis", report)
        self.assertIn("Technical interpretation is price-only because volume data is unavailable or all zero.", report)

    def test_build_evidence_bundle_uses_index_routing_for_ndx(self) -> None:
        hist = _make_history("2025-01-01", 120, 16000.0, 8.0)
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 16000.0,
            "marketCap": 25_000_000_000_000,
            "trailingPE": 30.0,
            "forwardPE": 28.0,
            "forwardEps": 500.0,
            "trailingEps": 450.0,
            "beta": 1.0,
            "exchange": "INDEX",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "INDEX",
            "sector": "Technology",
            "industry": "Benchmark Index",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)):
            reporter = QuantReporter("NDX", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        self.assertEqual(bundle.asset.asset_type, "index")
        self.assertEqual(bundle.asset.asset_templates, ("index",))
        self.assertEqual(json.loads(bundle.to_json())["asset"]["asset_templates"], ["index"])

    def test_build_report_warns_when_fundamentals_are_secondary_or_computed_only(self) -> None:
        hist = _make_history("2025-01-01", 120, 100.0, 0.2)
        spy_hist = _make_history("2025-01-01", 120, 500.0, 0.08)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 5.2,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

        with (
            patch("committee.tools.quant_reporter.build_sec_companyfacts_evidence", return_value=({}, {"enabled": False, "status": "unavailable"})),
            patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            report = reporter.build()

        self.assertIn("Source-Quality Caution", report)
        self.assertIn("relies mostly on secondary or computed data", report)
        self.assertIn("Action strength cap", report)
        self.assertIn("Starter Only", report)
        self.assertLess(report.index("Source-Quality Caution"), report.index("Key Metrics Snapshot"))

    def test_build_evidence_bundle_extracts_customer_concentration(self) -> None:
        hist = _make_history("2025-01-01", 60, 100.0, 0.1)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 5.2,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
            "customerConcentration": "Top 3 customers represent 58% of revenue",
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertIn("customer_concentration", fundamental.metrics)
        self.assertEqual(fundamental.metrics["customer_concentration"].source_type, "yfinance")
        self.assertEqual(
            fundamental.metrics["customer_concentration"].value,
            "Top 3 customers represent 58% of revenue",
        )

    def test_build_evidence_bundle_extracts_segment_revenue(self) -> None:
        hist = _make_history("2025-01-01", 60, 100.0, 0.1)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 5.2,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
            "segmentRevenue": {"data_center": 700, "gaming": 300},
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertIn("segment_revenue", fundamental.metrics)
        self.assertEqual(fundamental.metrics["segment_revenue"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["segment_revenue"].value["data_center"], 700)
        self.assertIn("segment_revenue", fundamental.segment_metrics)
        self.assertEqual(len(fundamental.segment_metrics["segment_revenue"]), 2)
        self.assertEqual(fundamental.segment_metrics["segment_revenue"][0].name, "segment_revenue:data_center")

    def test_build_evidence_bundle_extracts_segment_margin(self) -> None:
        hist = _make_history("2025-01-01", 60, 100.0, 0.1)
        ticker = SimpleNamespace(
            income_stmt=pd.DataFrame(),
            quarterly_income_stmt=pd.DataFrame(),
            balance_sheet=pd.DataFrame(),
            quarterly_balance_sheet=pd.DataFrame(),
            cashflow=pd.DataFrame(),
            quarterly_cashflow=pd.DataFrame(),
            earnings_dates=pd.DataFrame(),
        )
        info = {
            "currentPrice": 100.0,
            "marketCap": 100_000_000_000,
            "forwardEps": 5.2,
            "exchange": "NASDAQ",
            "country": "United States",
            "currency": "USD",
            "financialCurrency": "USD",
            "quoteType": "EQUITY",
            "sector": "Technology",
            "industry": "Semiconductors",
            "segmentMargin": {"data_center": 0.45, "gaming": 0.12},
        }

        with patch("committee.tools.market_data.yf.Ticker", side_effect=lambda symbol: FakeTicker(hist)):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        fundamental = bundle.fundamental
        self.assertIsNotNone(fundamental)
        self.assertIn("segment_margin", fundamental.metrics)
        self.assertEqual(fundamental.metrics["segment_margin"].source_type, "yfinance")
        self.assertEqual(fundamental.metrics["segment_margin"].value["data_center"], 0.45)
        self.assertIn("segment_margin", fundamental.segment_metrics)
        self.assertEqual(len(fundamental.segment_metrics["segment_margin"]), 2)
        self.assertEqual(fundamental.segment_metrics["segment_margin"][0].name, "segment_margin:data_center")


if __name__ == "__main__":
    unittest.main()
