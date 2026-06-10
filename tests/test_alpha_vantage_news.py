from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from committee.tools.alpha_vantage_news import AlphaVantageClient, fetch_news_sentiment
from committee.tools.fundamentals import QualDataFetcher


class FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def json(self) -> dict[str, object]:
        return self.payload

    def raise_for_status(self) -> None:  # pragma: no cover - trivial
        return None


class FakeTicker:
    def __init__(self, news: list[dict[str, object]]) -> None:
        self._news = news
        self.info = {
            "longName": "Example Corp",
            "country": "United States",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

    @property
    def news(self) -> list[dict[str, object]]:  # pragma: no cover - trivial
        return self._news


class AlphaVantageNewsTests(unittest.TestCase):
    def test_client_caches_news_and_sends_user_agent(self) -> None:
        payload = {
            "feed": [
                {
                    "title": "Example headline",
                    "source": "Alpha Vantage",
                    "time_published": "20260608120000",
                    "overall_sentiment_score": "0.4",
                    "overall_sentiment_label": "Positive",
                    "relevance_score": "0.9",
                    "url": "https://example.com/news",
                }
            ]
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            client = AlphaVantageClient(api_key="demo-key", cache_dir=tmpdir, min_interval_seconds=0.0, offline=False)

            with patch("committee.tools.alpha_vantage_news.requests.get", return_value=FakeResponse(payload)) as mock_get:
                items = fetch_news_sentiment("AAPL", limit=5, client=client)
                cached = fetch_news_sentiment("AAPL", limit=5, client=client)

        self.assertEqual(mock_get.call_count, 1)
        self.assertEqual(mock_get.call_args.kwargs["headers"]["User-Agent"], "investment-committee/1.0")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["source"], "Alpha Vantage")
        self.assertEqual(items[0]["provider"], "alpha_vantage")
        self.assertEqual(items[0]["date"], "2026-06-08")
        self.assertEqual(cached, items)

    def test_qual_data_fetcher_merges_alpha_vantage_news(self) -> None:
        yfinance_news = [
            {
                "content": {
                    "title": "YF headline",
                    "provider": {"displayName": "Yahoo Finance"},
                    "pubDate": "2026-06-08T12:00:00Z",
                    "url": "https://example.com/yf",
                }
            }
        ]
        alpha_news = [
            {
                "title": "AV headline",
                "publisher": "Alpha Vantage",
                "date": "2026-06-07",
                "sentiment_score": 1.0,
                "sentiment": "Positive",
                "source": "Alpha Vantage",
                "provider": "alpha_vantage",
                "url": "https://example.com/av",
            }
        ]

        with patch("committee.tools.fundamentals.yf.Ticker", side_effect=lambda symbol: FakeTicker(yfinance_news)), patch(
            "committee.tools.fundamentals.fetch_news_sentiment_with_metadata",
            return_value=(alpha_news, {"status": "loaded", "item_count": 1}),
        ):
            fetcher = QualDataFetcher("NVDA")
            items = fetcher.news(max_items=10)

        self.assertTrue(any(item.get("provider") == "yfinance" for item in items))
        self.assertTrue(any(item.get("provider") == "alpha_vantage" for item in items))
        self.assertEqual(fetcher._alpha_vantage_news_diagnostics["status"], "loaded")


if __name__ == "__main__":
    unittest.main()
