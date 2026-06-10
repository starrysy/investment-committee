from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from committee._util import coerce_float as _coerce_float
from committee.tools.http import http_get

ALPHAVANTAGE_API_KEY_ENV = "ALPHAVANTAGE_API_KEY"
ALPHAVANTAGE_OFFLINE_ENV = "ALPHAVANTAGE_OFFLINE"
ALPHAVANTAGE_NEWS_URL = "https://www.alphavantage.co/query"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[2] / "committee/data/cache/alpha_vantage_news"
DEFAULT_MIN_INTERVAL_SECONDS = 12.0
DEFAULT_USER_AGENT = "investment-committee/1.0"


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _safe_text(value: Any) -> str:
    return str(value or "").strip()


def _normalize_ticker(ticker: str) -> str:
    return _safe_text(ticker).upper()


def _cache_key(ticker: str, limit: int, topics: str | None) -> str:
    topic_slug = _safe_text(topics).replace(",", "_").replace(" ", "_").lower()
    if topic_slug:
        return f"news_sentiment_{_normalize_ticker(ticker)}_{limit}_{topic_slug}"
    return f"news_sentiment_{_normalize_ticker(ticker)}_{limit}"


def _parse_published_at(time_published: str | None) -> str:
    raw = _safe_text(time_published)
    if len(raw) >= 14 and raw[:14].isdigit():
        try:
            return datetime.strptime(raw[:14], "%Y%m%d%H%M%S").strftime("%Y-%m-%d")
        except ValueError:
            return raw[:10]
    return raw[:10] if len(raw) >= 10 else ""


def _normalize_article(article: dict[str, Any], ticker: str) -> dict[str, Any] | None:
    title = _safe_text(article.get("title"))
    if not title:
        return None

    publisher = _safe_text(article.get("source") or article.get("source_name") or "Alpha Vantage")
    sentiment_score = _coerce_float(article.get("overall_sentiment_score"))
    sentiment_label = _safe_text(article.get("overall_sentiment_label"))
    if not sentiment_label:
        if sentiment_score is None:
            sentiment_label = "Neutral"
        elif sentiment_score > 0:
            sentiment_label = "Positive"
        elif sentiment_score < 0:
            sentiment_label = "Negative"
        else:
            sentiment_label = "Neutral"
    else:
        sentiment_label = sentiment_label.title()

    relevance = _coerce_float(article.get("relevance_score"))
    topics = article.get("topics") if isinstance(article.get("topics"), list) else []

    return {
        "title": title,
        "publisher": publisher,
        "source": "Alpha Vantage",
        "provider": "alpha_vantage",
        "ticker": _normalize_ticker(ticker),
        "date": _parse_published_at(article.get("time_published")),
        "time_published": _safe_text(article.get("time_published")),
        "sentiment_score": sentiment_score if sentiment_score is not None else 0.0,
        "sentiment": sentiment_label,
        "relevance_score": relevance,
        "url": _safe_text(article.get("url")),
        "topics": topics,
    }


@dataclass
class AlphaVantageClient:
    api_key: str | None = None
    cache_dir: str | Path | None = None
    min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS
    offline: bool | None = None
    user_agent: str = DEFAULT_USER_AGENT

    def __post_init__(self) -> None:
        self.api_key = _safe_text(self.api_key or os.environ.get(ALPHAVANTAGE_API_KEY_ENV, ""))
        self.cache_dir = Path(self.cache_dir) if self.cache_dir is not None else DEFAULT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval_seconds = max(0.0, float(self.min_interval_seconds))
        self.offline = _env_flag(ALPHAVANTAGE_OFFLINE_ENV) if self.offline is None else bool(self.offline)
        self._last_request_ts = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def get_json(self, url: str, cache_key: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        cache_path = self.cache_dir / f"{cache_key}.json"
        if cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))
        if not self.configured:
            raise RuntimeError("ALPHAVANTAGE_API_KEY is not set")
        if self.offline:
            raise RuntimeError(f"Alpha Vantage is offline and cache miss for {cache_key}")

        elapsed = time.time() - self._last_request_ts if self._last_request_ts else None
        if elapsed is not None and elapsed < self.min_interval_seconds:
            time.sleep(self.min_interval_seconds - elapsed)

        response = http_get(
            url,
            params=params,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
            timeout=30,
        )
        self._last_request_ts = time.time()
        response.raise_for_status()
        data = response.json()
        cache_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        return data


def fetch_news_sentiment(
    ticker: str,
    *,
    limit: int = 12,
    topics: str | None = None,
    client: AlphaVantageClient | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    client = client or AlphaVantageClient(api_key=api_key)
    if not client.configured:
        return []

    params: dict[str, Any] = {
        "function": "NEWS_SENTIMENT",
        "tickers": _normalize_ticker(ticker),
        "limit": max(1, int(limit)),
        "apikey": client.api_key,
    }
    if topics:
        params["topics"] = topics

    payload = client.get_json(ALPHAVANTAGE_NEWS_URL, _cache_key(ticker, limit, topics), params=params)
    feed = payload.get("feed", []) if isinstance(payload, dict) else []
    if not isinstance(feed, list):
        return []

    articles: list[dict[str, Any]] = []
    for article in feed[: max(1, int(limit))]:
        if not isinstance(article, dict):
            continue
        normalized = _normalize_article(article, ticker)
        if normalized is not None:
            articles.append(normalized)
    return articles


def fetch_news_sentiment_with_metadata(
    ticker: str,
    *,
    limit: int = 12,
    topics: str | None = None,
    client: AlphaVantageClient | None = None,
    api_key: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    client = client or AlphaVantageClient(api_key=api_key)
    diagnostics: dict[str, Any] = {
        "enabled": client.configured,
        "cache_dir": str(client.cache_dir),
        "ticker": _normalize_ticker(ticker),
        "limit": max(1, int(limit)),
        "topics": topics,
    }

    if not client.configured:
        diagnostics.update({"status": "skipped", "reason": "ALPHAVANTAGE_API_KEY is not set"})
        return [], diagnostics

    try:
        items = fetch_news_sentiment(ticker, limit=limit, topics=topics, client=client)
        diagnostics.update({"status": "loaded" if items else "empty", "item_count": len(items)})
        return items, diagnostics
    except Exception as exc:
        diagnostics.update({"status": "unavailable", "reason": str(exc)})
        return [], diagnostics
