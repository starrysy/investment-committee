from __future__ import annotations

import io
import re

import requests
from bs4 import BeautifulSoup

from committee.tools.http import http_get

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover - dependency is expected in normal runtime
    PdfReader = None

_HEADERS = {"User-Agent": "quant-report/1.0 research@example.com"}

# ── sentiment keyword lists ───────────────────────────────────────────────────
_POS = {
    "beat", "beats", "record", "growth", "strong", "exceed", "exceeds",
    "raises", "upgrade", "upgraded", "launch", "wins", "partnership",
    "expansion", "profit", "surge", "rally", "bullish", "dividend",
    "buyback", "momentum", "outperform", "approval", "approved",
}
_NEG = {
    "miss", "misses", "decline", "loss", "losses", "cut", "disappoints",
    "lowers", "recall", "probe", "investigation", "lawsuit", "fine",
    "downgrade", "downgraded", "concern", "warning", "fail",
    "fails", "layoff", "layoffs", "bearish", "slowdown", "shortage",
}


def _sentiment(text: str) -> tuple[int, str]:
    words = set(re.sub(r"[^a-z ]", "", text.lower()).split())
    pos = len(words & _POS)
    neg = len(words & _NEG)
    score = pos - neg
    label = "Positive" if score > 0 else ("Negative" if score < 0 else "Neutral")
    return score, label


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _is_pdf_url(url: str, content_type: str = "") -> bool:
    lowered = url.lower()
    return lowered.endswith(".pdf") or "pdf" in content_type.lower()


def _fetch_url(url: str) -> tuple[requests.Response | None, str]:
    try:
        resp = http_get(url, headers=_HEADERS, timeout=25)
        resp.raise_for_status()
        return resp, resp.headers.get("content-type", "")
    except Exception:
        return None, ""


def _html_soup_from_response(resp: requests.Response) -> BeautifulSoup:
    return BeautifulSoup(resp.text, "lxml")


def _pdf_text_from_bytes(data: bytes) -> str:
    if PdfReader is None:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages: list[str] = []
        for page in reader.pages[:40]:
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                continue
        return _clean_text("\n".join(pages))
    except Exception:
        return ""


def _snippet(text: str, keywords: list[str], window: int = 900) -> str:
    haystack = text or ""
    lowered = haystack.lower()
    for keyword in keywords:
        pos = lowered.find(keyword.lower())
        if pos >= 0:
            start = max(0, pos - window // 3)
            end = min(len(haystack), pos + window)
            return _clean_text(haystack[start:end])
    return ""
