from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from committee.tools.quant_reporter import QuantReporter
from committee.tools.sec_companyfacts import SecClient, extract_companyfacts_evidence


def _companyfacts_fixture() -> dict[str, object]:
    def _rows(values: list[tuple[str, float, str, str]]) -> list[dict[str, object]]:
        return [
            {
                "end": period_end,
                "val": value,
                "fy": fiscal_year,
                "fp": "FY",
                "filed": filed,
                "form": "10-K",
            }
            for period_end, value, fiscal_year, filed in values
        ]

    return {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 1000.0, 2025, "2026-02-01"),
                                ("2024-12-31", 900.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "GrossProfit": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 300.0, 2025, "2026-02-01"),
                                ("2024-12-31", 250.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "OperatingIncomeLoss": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 200.0, 2025, "2026-02-01"),
                                ("2024-12-31", 180.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 150.0, 2025, "2026-02-01"),
                                ("2024-12-31", 120.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "EarningsPerShareBasic": {
                    "units": {
                        "USD/shares": _rows(
                            [
                                ("2025-12-31", 4.8, 2025, "2026-02-01"),
                                ("2024-12-31", 4.2, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "EarningsPerShareDiluted": {
                    "units": {
                        "USD/shares": _rows(
                            [
                                ("2025-12-31", 5.0, 2025, "2026-02-01"),
                                ("2024-12-31", 4.5, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "NetCashProvidedByUsedInOperatingActivities": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 260.0, 2025, "2026-02-01"),
                                ("2024-12-31", 240.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "PaymentsToAcquirePropertyPlantAndEquipment": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 40.0, 2025, "2026-02-01"),
                                ("2024-12-31", 35.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "CashAndCashEquivalentsAtCarryingValue": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 400.0, 2025, "2026-02-01"),
                                ("2024-12-31", 380.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "LongTermDebt": {
                    "units": {
                        "USD": _rows(
                            [
                                ("2025-12-31", 50.0, 2025, "2026-02-01"),
                                ("2024-12-31", 60.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {
                        "shares": _rows(
                            [
                                ("2025-12-31", 250.0, 2025, "2026-02-01"),
                                ("2024-12-31", 240.0, 2024, "2025-02-01"),
                            ]
                        )
                    }
                },
            }
        }
    }


def _history_frame(start: str, first: float, step: float) -> pd.DataFrame:
    index = pd.date_range(start=start, periods=260, freq="B")
    close = [first + step * i for i in range(len(index))]
    return pd.DataFrame(
        {
            "Open": [value - 0.05 for value in close],
            "High": [value + 0.15 for value in close],
            "Low": [value - 0.20 for value in close],
            "Close": close,
            "Volume": [1_000_000 + 1_000 * i for i in range(len(index))],
        },
        index=index,
    )


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def json(self) -> dict[str, object]:
        return self.payload

    def raise_for_status(self) -> None:  # pragma: no cover - trivial
        return None


class FakeTicker:
    def __init__(self, hist: pd.DataFrame) -> None:
        self._hist = hist

    def history(self, period: str = "2y") -> pd.DataFrame:  # pragma: no cover - trivial
        return self._hist


class SecCompanyFactsTests(unittest.TestCase):
    def test_sec_client_caches_json_and_sends_user_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = SecClient(user_agent="test-agent", cache_dir=tmpdir, min_interval_seconds=0.5, offline=False)
            payload = {"ok": True}

            with patch("committee.tools.sec_companyfacts.requests.get", return_value=FakeResponse(payload)) as mock_get:
                first = client.get_json("https://example.com/data", "payload")
                second = client.get_json("https://example.com/data", "payload")

            self.assertEqual(first, payload)
            self.assertEqual(second, payload)
            self.assertEqual(mock_get.call_count, 1)
            self.assertEqual(mock_get.call_args.kwargs["headers"]["User-Agent"], "test-agent")

    def test_sec_client_picks_up_env_user_agent_at_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"SEC_USER_AGENT": "Investment Committee research <qa@example.com>"}, clear=False):
                client = SecClient(cache_dir=tmpdir, min_interval_seconds=0.0, offline=False)

            self.assertEqual(client.user_agent, "Investment Committee research <qa@example.com>")

    def test_sec_client_derives_from_header_from_email(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = SecClient(user_agent="Investment Committee research <qa@example.com>", cache_dir=tmpdir, min_interval_seconds=0.0, offline=False)

        self.assertEqual(client.from_address, "qa@example.com")

    def test_sec_client_uses_legacy_notebook_cache_as_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            primary = Path(tmpdir) / "primary"
            legacy = Path(tmpdir) / "legacy"
            with (
                patch("committee.tools.sec_companyfacts.DEFAULT_CACHE_DIR", primary),
                patch("committee.tools.sec_companyfacts.LEGACY_CACHE_DIR", legacy),
            ):
                client = SecClient(user_agent="test-agent", offline=True)
                legacy.mkdir(parents=True, exist_ok=True)
                payload = {"cached": True}
                (legacy / "company_tickers.json").write_text(json.dumps(payload), encoding="utf-8")

                data = client.get_json("https://example.com/data", "company_tickers")

            self.assertEqual(data, payload)
            self.assertTrue((primary / "company_tickers.json").exists())

    def test_sec_client_rate_limits_back_to_back_requests(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = SecClient(user_agent="test-agent", cache_dir=tmpdir, min_interval_seconds=1.0, offline=False)
            client._last_request_ts = 100.0

            with (
                patch("committee.tools.sec_companyfacts.time.time", side_effect=[100.2, 100.3]),
                patch("committee.tools.sec_companyfacts.time.sleep") as mock_sleep,
                patch("committee.tools.sec_companyfacts.requests.get", return_value=FakeResponse({"ok": True})),
            ):
                client.get_json("https://example.com/data", "payload")

            mock_sleep.assert_called_once()
            self.assertAlmostEqual(mock_sleep.call_args.args[0], 0.8, places=6)

    def test_extract_companyfacts_evidence_builds_primary_facts(self) -> None:
        info = {
            "country": "United States",
            "quoteType": "EQUITY",
            "exchange": "NASDAQ",
            "currency": "USD",
            "financialCurrency": "USD",
        }

        items = extract_companyfacts_evidence("NVDA", info, _companyfacts_fixture(), cik="0001045810")

        self.assertIn("revenue", items)
        self.assertIn("revenue_history", items)
        self.assertIn("gross_margin", items)
        self.assertIn("operating_margin", items)
        self.assertIn("net_margin", items)
        self.assertIn("eps_history", items)
        self.assertIn("free_cash_flow", items)
        self.assertIn("cash_and_debt", items)
        self.assertIn("share_count", items)
        self.assertIn("share_dilution", items)

        self.assertEqual(items["revenue"].source, "sec_companyfacts")
        self.assertEqual(items["revenue"].source_type, "sec_companyfacts")
        self.assertEqual(items["revenue"].period_end, "2025-12-31")
        self.assertEqual(items["revenue"].taxonomy_tag, "RevenueFromContractWithCustomerExcludingAssessedTax")
        self.assertEqual(items["revenue"].filing_date, "2026-02-01")
        self.assertEqual(items["revenue"].unit, "USD")
        self.assertAlmostEqual(float(items["gross_margin"].value), 0.3, places=6)
        self.assertAlmostEqual(float(items["operating_margin"].value), 0.2, places=6)
        self.assertAlmostEqual(float(items["net_margin"].value), 0.15, places=6)
        self.assertAlmostEqual(float(items["free_cash_flow"].value), 220.0, places=6)
        self.assertEqual(items["cash_and_debt"].value[0]["label"], "cash")
        self.assertEqual(items["cash_and_debt"].value[1]["label"], "debt")
        self.assertEqual(items["share_count"].value[0]["value"], 250.0)
        self.assertAlmostEqual(float(items["share_dilution"].value["percent_change"]), 0.04, places=2)
        self.assertEqual(items["revenue_history"].value[0]["source"], "sec_companyfacts")

    def test_extract_companyfacts_skips_etf_and_index_like_names(self) -> None:
        info = {
            "country": "United States",
            "quoteType": "ETF",
            "exchange": "NYSE",
            "currency": "USD",
            "financialCurrency": "USD",
        }

        items = extract_companyfacts_evidence("SPY", info, _companyfacts_fixture(), cik="0000000000")

        self.assertEqual(items, {})

    def test_quant_reporter_prefers_sec_companyfacts_when_available(self) -> None:
        hist = _history_frame("2025-01-01", 100.0, 0.25)
        spy_hist = _history_frame("2025-01-01", 500.0, 0.08)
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
        sec_items = extract_companyfacts_evidence("NVDA", info, _companyfacts_fixture(), cik="0001045810")

        with patch("committee.tools.quant_reporter.yf.Ticker", side_effect=lambda symbol: FakeTicker(spy_hist)), patch(
            "committee.tools.quant_reporter.build_sec_companyfacts_evidence",
            return_value=(sec_items, {"status": "loaded", "item_count": len(sec_items)}),
        ):
            reporter = QuantReporter("NVDA", ticker, hist, info)
            bundle = reporter.build_evidence_bundle()

        self.assertIn("revenue", bundle.sec)
        self.assertEqual(bundle.sec["revenue"].source_type, "sec_companyfacts")
        self.assertIsNotNone(bundle.fundamental)
        self.assertEqual(bundle.fundamental.metrics["revenue_history"].source_type, "sec_companyfacts")
        self.assertEqual(bundle.fundamental.metrics["share_count"].source_type, "sec_companyfacts")


if __name__ == "__main__":
    unittest.main()
