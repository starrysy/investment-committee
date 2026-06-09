"""Qualitative data fetching — yfinance + SEC EDGAR 10-K / 10-Q."""
from __future__ import annotations

import io
import re
import warnings
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import requests
import yfinance as yf
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover - dependency is expected in normal runtime
    PdfReader = None

from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item
from committee.market_metadata import resolve_market_metadata

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

_HEADERS = {"User-Agent": "quant-report/1.0 research@example.com"}


@dataclass
class QualEvidenceBundle:
    company: dict[str, Any]
    management: list[dict[str, Any]]
    holders: dict[str, Any]
    news: list[dict[str, Any]]
    filing_metadata: dict[str, dict[str, Any]]
    source_links: dict[str, str]
    extracted_sections: dict[str, dict[str, str]]
    extraction_diagnostics: dict[str, dict[str, Any]]
    evidence_quality_scores: dict[str, Any]

    def to_evidence_bundle(self, ticker: str, info: dict[str, Any] | None = None) -> EvidenceBundle:
        company = self.company
        market = resolve_market_metadata(ticker, info or {"country": company.get("country", ""), "sector": company.get("sector", ""), "industry": company.get("industry", "")})
        asset = ResolvedAsset(
            ticker=ticker.upper(),
            display_name=str(company.get("name", ticker.upper())),
            asset_type=market.market_template,
            asset_templates=market.template_list(),
            exchange=market.exchange,
            currency=market.reporting_currency,
            country=str(company.get("country", "")),
            sector=str(company.get("sector", "")),
            industry=str(company.get("industry", "")),
        )

        qual: dict[str, Any] = {
            "company_name": make_evidence_item(
                "company_name",
                company.get("name", ticker.upper()),
                "yfinance profile",
                "yfinance",
                confidence=0.98,
                as_of=None,
                url=str(company.get("website", "")) or None,
            ),
            "description": make_evidence_item(
                "description",
                company.get("description", ""),
                "yfinance profile",
                "yfinance",
                confidence=0.95,
                as_of=None,
                url=str(company.get("website", "")) or None,
            ),
            "sector": make_evidence_item("sector", company.get("sector", ""), "yfinance profile", "yfinance", 0.98),
            "industry": make_evidence_item("industry", company.get("industry", ""), "yfinance profile", "yfinance", 0.98),
            "country": make_evidence_item("country", company.get("country", ""), "yfinance profile", "yfinance", 0.98),
            "website": make_evidence_item("website", company.get("website", ""), "yfinance profile", "yfinance", 0.98, url=str(company.get("website", "")) or None),
            "employees": make_evidence_item("employees", company.get("employees"), "yfinance profile", "yfinance", 0.9),
            "management": make_evidence_item("management", self.management, "yfinance profile", "yfinance", 0.9),
            "holders": make_evidence_item("holders", self.holders, "yfinance profile", "yfinance", 0.88),
            "news": make_evidence_item("news", self.news, "yfinance news", "news", 0.85),
        }

        sec: dict[str, Any] = {}
        for form, meta in self.filing_metadata.items():
            prefix = form.lower().replace("-", "")
            sec[f"{prefix}_metadata"] = make_evidence_item(
                f"{prefix}_metadata",
                meta,
                "SEC EDGAR submissions",
                "sec_filing",
                confidence=0.99 if meta.get("available") else 0.2,
                as_of=str(meta.get("filed_date") or "") or None,
                url=str(meta.get("filing_url", "")) or None,
            )
        for form, sections in self.extracted_sections.items():
            prefix = form.lower().replace("-", "")
            for section_name, text in sections.items():
                sec[f"{prefix}_{section_name}"] = make_evidence_item(
                    f"{prefix}_{section_name}",
                    text,
                    f"SEC EDGAR {form}",
                    "sec_filing",
                    confidence=0.95 if text else 0.1,
                    as_of=str(self.filing_metadata.get(form, {}).get("filed_date") or "") or None,
                    url=str(self.filing_metadata.get(form, {}).get("filing_url", "")) or None,
                )
        sec["source_links"] = make_evidence_item(
            "source_links",
            self.source_links,
            "SEC EDGAR",
            "sec_filing",
            confidence=0.99,
        )
        sec["diagnostics"] = make_evidence_item(
            "diagnostics",
            self.extraction_diagnostics,
            "SEC extraction diagnostics",
            "computed",
            confidence=0.95,
        )
        sec["quality_scores"] = make_evidence_item(
            "quality_scores",
            self.evidence_quality_scores,
            "SEC extraction diagnostics",
            "computed",
            confidence=0.95,
        )

        diagnostics = {
            "qual_bundle": {
                "news_count": len(self.news),
                "management_count": len(self.management),
                "holder_count": len(self.holders.get("institutional", [])),
            }
        }
        return EvidenceBundle(asset=asset, qual=qual, sec=sec, diagnostics=diagnostics)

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


# ── SEC EDGAR helpers ─────────────────────────────────────────────────────────

def _get_cik(ticker: str) -> Optional[str]:
    try:
        resp = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers=_HEADERS, timeout=15,
        )
        for entry in resp.json().values():
            if entry.get("ticker", "").upper() == ticker.upper():
                return str(entry["cik_str"])
    except Exception:
        pass
    return None


def _get_latest_filing(cik: str, target_form: str) -> Optional[dict]:
    try:
        cik_padded = cik.zfill(10)
        resp = requests.get(
            f"https://data.sec.gov/submissions/CIK{cik_padded}.json",
            headers=_HEADERS, timeout=15,
        )
        recent = resp.json()["filings"]["recent"]
        for i, filing_form in enumerate(recent.get("form", [])):
            if filing_form == target_form:
                acc = recent["accessionNumber"][i]
                primary_doc = recent.get("primaryDocument", [""])[i]
                return {
                    "accession_dash":  acc,
                    "accession_clean": acc.replace("-", ""),
                    "filed_date":      recent["filingDate"][i],
                    "primary_doc":     primary_doc,
                    "form":            filing_form,
                    "filing_url": (
                        f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                        f"{acc.replace('-', '')}/{primary_doc}"
                    ),
                }
    except Exception:
        pass
    return None


def _empty_filing(form: str) -> dict[str, Any]:
    return {
        "form": form,
        "accession_dash": "",
        "accession_clean": "",
        "filed_date": "",
        "primary_doc": "",
        "filing_url": "",
        "available": False,
    }


def _download_filing(cik: str, filing: dict) -> Optional[BeautifulSoup]:
    url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik}/"
        f"{filing['accession_clean']}/{filing['primary_doc']}"
    )
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=30)
        resp.raise_for_status()
        return BeautifulSoup(resp.content, "lxml")
    except Exception:
        return None


def _section_patterns_for_form(form: str) -> dict[str, list[str]]:
    if form == "10-Q":
        return {
            "risk_update": [
                r"\bPart\s+II[\.\s]+Item\s+1A[\.\s]+(Risk\s+Factors?)\b",
                r"\bItem\s+1A[\.\s]+(Risk\s+Factors?)\b",
            ],
            "mda": [
                r"\bItem\s+2[\.\s]+(Management.{0,4}s\s+Discussion)\b",
                r"\bItem\s+2[\.\s]+Management.{0,4}s\s+Discussion\b",
            ],
            "item3": [r"\bItem\s+3\b"],
        }

    return {
        "business":     [r"\bItem\s+1[\.\s]+(Business)\b"],
        "risk_factors": [r"\bItem\s+1A[\.\s]+(Risk\s+Factors?)\b"],
        "mda":          [r"\bItem\s+7[\.\s]+Management.{0,4}s\s+Discussion\b"],
        "item7a":       [r"\bItem\s+7A\b"],
    }


def _find_offsets(full_text: str, patterns: dict[str, list[str]]) -> dict[str, int]:
    skip_to = int(len(full_text) * 0.15)
    _xref_pat = re.compile(
        r"^[ \t]*[\"\',;:(]"
        r"|^[ \t]+(for|in|from|to|of|regarding|related|about|see)\b",
        re.IGNORECASE,
    )
    _XREF_LEAD = set("–—''\"" + '«»-\',;:(')

    def _is_xref(m: re.Match) -> bool:
        following = full_text[m.end():m.end() + 40]
        stripped = following.lstrip()
        if stripped and stripped[0] in _XREF_LEAD:
            return True
        return bool(_xref_pat.match(following))

    offsets: dict[str, int] = {}
    for key, pats in patterns.items():
        for pat in pats:
            matches = list(re.finditer(pat, full_text, re.IGNORECASE))
            candidates = [m for m in matches if m.start() >= skip_to and not _is_xref(m)]
            if candidates:
                offsets[key] = candidates[0].start()
                break
            past_toc = [m for m in matches if m.start() >= skip_to]
            if past_toc:
                offsets[key] = past_toc[0].start()
                break
            if matches:
                offsets[key] = matches[-1].start()
                break
    return offsets


def _section_status(text: str, form: str, label: str, pattern: str) -> dict[str, Any]:
    return {
        "form": form,
        "section": label,
        "pattern": pattern,
        "status": "extracted" if text else "missing",
        "chars": len(text),
    }


def _score_coverage(extracted_sections: dict[str, dict[str, str]]) -> dict[str, Any]:
    scores: dict[str, Any] = {}
    total_sections = 0
    total_present = 0
    for form, sections in extracted_sections.items():
        expected = len(sections)
        present = sum(1 for text in sections.values() if text)
        total_sections += expected
        total_present += present
        scores[form] = {
            "coverage_pct": round((present / expected * 100) if expected else 0.0, 1),
            "present_sections": present,
            "expected_sections": expected,
        }
    scores["overall"] = {
        "coverage_pct": round((total_present / total_sections * 100) if total_sections else 0.0, 1)
    }
    return scores


def _extract_filing_sections(soup: BeautifulSoup, form: str) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    full_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    patterns = _section_patterns_for_form(form)
    offsets = _find_offsets(full_text, patterns)

    sections: dict[str, str] = {}
    diagnostics: dict[str, dict[str, Any]] = {}

    if form == "10-Q":
        risk_update = _slice_section(full_text, offsets, "risk_update", "mda", max_chars=8000)
        mda = _slice_section(full_text, offsets, "mda", "item3", max_chars=4500)
        sections = {
            "risk_update": risk_update,
            "mda": mda,
        }
        diagnostics = {
            "risk_update": _section_status(
                risk_update,
                form,
                "Part II Item 1A Risk Update",
                patterns["risk_update"][0],
            ),
            "mda": _section_status(
                mda,
                form,
                "Item 2 MD&A",
                patterns["mda"][0],
            ),
        }
        return sections, diagnostics

    business = _slice_section(full_text, offsets, "business", "risk_factors", max_chars=4000)
    risk_factors = _slice_section(full_text, offsets, "risk_factors", "mda", max_chars=12000)
    mda = _slice_section(full_text, offsets, "mda", "item7a", max_chars=3500)

    sections = {
        "business": business,
        "risk_factors": risk_factors,
        "mda": mda,
    }
    diagnostics = {
        "business": _section_status(business, form, "Item 1 Business", patterns["business"][0]),
        "risk_factors": _section_status(risk_factors, form, "Item 1A Risk Factors", patterns["risk_factors"][0]),
        "mda": _section_status(mda, form, "Item 7 MD&A", patterns["mda"][0]),
    }
    return sections, diagnostics


def _section_offsets(full_text: str) -> dict[str, int]:
    """
    Find character offsets of major 10-K sections, skipping the TOC.

    10-K documents have a table of contents near the top that lists all Item
    numbers. We skip the first 15% of the text to avoid matching those TOC
    entries and instead land on the actual section content.

    Among matches past the TOC, we prefer ones that look like real section
    headers (not cross-references).  Cross-references typically have a dash,
    quote, comma, or words like "for"/"in"/"of" right after the item title.
    """
    skip_to = int(len(full_text) * 0.15)

    # Suffix pattern that indicates a cross-reference (not a section header).
    _xref_pat = re.compile(
        r"^[ \t]*[\"\',;:(]"
        r"|^[ \t]+(for|in|from|to|of|regarding|related|about|see)\b",
        re.IGNORECASE,
    )

    _XREF_LEAD = set("–—''\"" + '«»-\',;:(')

    def _is_xref(m: re.Match) -> bool:
        following = full_text[m.end():m.end() + 40]
        stripped = following.lstrip()
        if stripped and stripped[0] in _XREF_LEAD:
            return True
        return bool(_xref_pat.match(following))

    patterns: dict[str, list[str]] = {
        "business":     [r"\bItem\s+1[\.\s]+(Business)\b"],
        "risk_factors": [r"\bItem\s+1A[\.\s]+(Risk\s+Factors?)\b"],
        "mda":          [r"\bItem\s+7[\.\s]+Management.{0,4}s\s+Discussion\b"],
        "item7a":       [r"\bItem\s+7A\b"],
    }

    offsets: dict[str, int] = {}
    for key, pats in patterns.items():
        for pat in pats:
            matches = list(re.finditer(pat, full_text, re.IGNORECASE))
            candidates = [m for m in matches if m.start() >= skip_to and not _is_xref(m)]
            if candidates:
                offsets[key] = candidates[0].start()
                break
            past_toc = [m for m in matches if m.start() >= skip_to]
            if past_toc:
                offsets[key] = past_toc[0].start()
                break
            if matches:
                offsets[key] = matches[-1].start()
                break
    return offsets


def _slice_section(full_text: str, offsets: dict, key: str, end_key: str, max_chars: int) -> str:
    start = offsets.get(key)
    if start is None:
        return ""
    end = offsets.get(end_key, start + max_chars * 2)
    chunk = full_text[start : min(end, start + max_chars)]
    chunk = re.sub(
        r"^Item\s+[\dA-Za-z]+[\.\s]+"
        r"(?:(?:[A-Z][a-z\x27]{1,}|(?:and|of|&))\s*){1,15}",
        "", chunk, count=1,
    ).strip()
    return chunk


def _extract_risk_titles(soup: BeautifulSoup, risk_start: int, mda_start: int, full_text: str) -> list[str]:
    """
    Extract risk factor titles from the actual risk factors section.

    Tries three strategies in order:
    1. Bold/strong HTML tags (traditional 10-K formatting)
    2. Bullet-point items — common in modern iXBRL 10-Ks
    3. First sentence of each paragraph as a fallback
    """
    titles: list[str] = []
    risk_raw = _slice_section(full_text, {"risk_factors": risk_start, "mda": mda_start},
                               "risk_factors", "mda", max_chars=12000)

    # Strategy 1: bold/strong tags within the risk section
    for tag in soup.find_all(["b", "strong"]):
        raw = re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip()
        if not raw or len(raw) < 20 or len(raw) > 280:
            continue
        pos = full_text.find(raw[:50])
        if risk_start < pos < mda_start:
            if raw not in titles:
                titles.append(raw)
        if len(titles) >= 12:
            break

    # Strategy 2: bullet-point items in the risk section text
    if not titles:
        for m in re.finditer(r"[•‣◦⁃\*]\s+([A-Z][^•\n]{20,200}?)(?=[.!?])\s*[.!?]", risk_raw):
            title = m.group(0).lstrip("•‣◦⁃* ").strip()
            if title and title not in titles:
                titles.append(title)
            if len(titles) >= 12:
                break

    # Strategy 3 (fallback): first sentence of each paragraph
    if not titles:
        paras = re.split(r"(?<=[.!?])\s{2,}", risk_raw)
        for para in paras:
            first = re.split(r"(?<=[.!?])\s", para.strip())[0].strip()
            if 30 < len(first) < 200 and first[0].isupper() and not first.lower().startswith("item"):
                titles.append(first if first.endswith(".") else first + ".")
            if len(titles) >= 12:
                break

    return titles


def _extract_sec_sections(soup: BeautifulSoup) -> dict:
    full_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    offsets = _section_offsets(full_text)

    business = _slice_section(full_text, offsets, "business",     "risk_factors", max_chars=4000)
    mda      = _slice_section(full_text, offsets, "mda",          "item7a",       max_chars=3500)

    risk_start = offsets.get("risk_factors", 0)
    mda_start  = offsets.get("mda", len(full_text))
    risk_titles = _extract_risk_titles(soup, risk_start, mda_start, full_text)

    return {"business": business, "risk_titles": risk_titles, "mda": mda}


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _is_pdf_url(url: str, content_type: str = "") -> bool:
    lowered = url.lower()
    return lowered.endswith(".pdf") or "pdf" in content_type.lower()


def _fetch_url(url: str) -> tuple[requests.Response | None, str]:
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=25)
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


def _extract_uk_disclosure_sections(doc_kind: str, text: str) -> tuple[dict[str, str], dict[str, Any]]:
    text = _clean_text(text)
    if not text:
        return {}, {"status": "missing", "chars": 0}

    if doc_kind == "annual_report":
        sections = {
            "business": _snippet(text, ["business model", "how we create value", "strategic report", "principal activities", "our strategy"]),
            "risk_factors": _snippet(text, ["principal risks", "principal risks and uncertainties", "risk and capital management", "credit risk", "operational risk"]),
            "mda": _snippet(text, ["financial review", "performance review", "strategic report", "chief executive", "operating profit", "return on tangible equity"]),
        }
        diagnostics = {
            "business": {"section": "Annual Report business / strategy", "status": "extracted" if sections["business"] else "missing", "chars": len(sections["business"])},
            "risk_factors": {"section": "Annual Report principal risks", "status": "extracted" if sections["risk_factors"] else "missing", "chars": len(sections["risk_factors"])},
            "mda": {"section": "Annual Report financial review", "status": "extracted" if sections["mda"] else "missing", "chars": len(sections["mda"])},
        }
        return sections, diagnostics

    if doc_kind == "results":
        sections = {
            "highlights": _snippet(text, ["rote", "cet1", "cost:income", "dividend", "buyback", "impairment", "income", "profit", "guidance"]),
            "capital": _snippet(text, ["cet1", "capital", "capital generation", "buyback", "dividend"]),
            "rns": _snippet(text, ["results", "annual results", "half-year", "interim results", "q1", "q3", "update"]),
        }
        diagnostics = {
            "highlights": {"section": "Results highlights", "status": "extracted" if sections["highlights"] else "missing", "chars": len(sections["highlights"])},
            "capital": {"section": "Capital and distributions", "status": "extracted" if sections["capital"] else "missing", "chars": len(sections["capital"])},
            "rns": {"section": "Results / RNS announcement", "status": "extracted" if sections["rns"] else "missing", "chars": len(sections["rns"])},
        }
        return sections, diagnostics

    if doc_kind == "pillar3":
        sections = {
            "capital": _snippet(text, ["cet1", "tier 1", "capital ratio", "capital resources", "rwa", "risk weighted assets"]),
            "liquidity": _snippet(text, ["lcr", "liquidity coverage", "nsfr", "funding", "liquidity"]),
            "risk": _snippet(text, ["credit risk", "market risk", "operational risk", "counterparty", "stress test"]),
        }
        diagnostics = {
            "capital": {"section": "Pillar 3 capital", "status": "extracted" if sections["capital"] else "missing", "chars": len(sections["capital"])},
            "liquidity": {"section": "Pillar 3 liquidity", "status": "extracted" if sections["liquidity"] else "missing", "chars": len(sections["liquidity"])},
            "risk": {"section": "Pillar 3 risk profile", "status": "extracted" if sections["risk"] else "missing", "chars": len(sections["risk"])},
        }
        return sections, diagnostics

    if doc_kind == "rns":
        sections = {
            "announcement": _snippet(text, ["announcement", "results", "dividend", "buyback", "guidance", "update"]),
        }
        diagnostics = {
            "announcement": {"section": "RNS / announcement", "status": "extracted" if sections["announcement"] else "missing", "chars": len(sections["announcement"])},
        }
        return sections, diagnostics

    return {}, {"status": "missing", "chars": 0}


# ── public fetcher ────────────────────────────────────────────────────────────

class QualDataFetcher:
    """Fetch qualitative company data from yfinance and SEC EDGAR."""

    def __init__(self, ticker: str):
        self.ticker = ticker.upper()
        self.t = yf.Ticker(self.ticker)
        try:
            self.info: dict = self.t.info or {}
        except Exception:
            self.info = {}
        self.market = resolve_market_metadata(self.ticker, self.info)

    def _website_base(self) -> str:
        website = str(self.info.get("website", "") or "").strip()
        if website:
            return website.rstrip("/")
        if self.ticker.endswith(".L"):
            return "https://www.natwestgroup.com"
        return ""

    def _is_uk_disclosure_target(self) -> bool:
        return self.market.has_template("uk_bank") or self.market.has_template("uk_stock")

    def _candidate_pages(self) -> list[str]:
        base = self._website_base()
        if not base:
            return []

        candidates = [
            base,
            f"{base}/investors",
            f"{base}/investor-relations",
            f"{base}/annual-report.html",
            f"{base}/annual-report-2024.aspx",
            f"{base}/annual-report-2025.aspx",
            f"{base}/financial-reporting.html",
            f"{base}/results-centre.aspx",
            f"{base}/results-centre",
            f"{base}/results-archive",
            f"{base}/reports",
            f"{base}/news-and-insights/latest-stories/financial-reporting.html",
        ]
        unique: list[str] = []
        for url in candidates:
            if url not in unique:
                unique.append(url)
        return unique

    def _discover_uk_documents(self) -> dict[str, dict[str, Any]]:
        docs: dict[str, dict[str, Any]] = {
            "annual_report": self._empty_disclosure("annual_report", "Annual Report and Accounts"),
            "results": self._empty_disclosure("results", "Latest Results / RNS"),
            "pillar3": self._empty_disclosure("pillar3", "Pillar 3 Report"),
            "rns": self._empty_disclosure("rns", "Latest RNS / announcement"),
        }

        for page_url in self._candidate_pages():
            resp, content_type = _fetch_url(page_url)
            if resp is None:
                continue

            if _is_pdf_url(resp.url, content_type):
                kind = self._classify_uk_document(resp.url, _clean_text(resp.url))
                if kind and docs[kind]["available"] is False:
                    docs[kind] = self._build_uk_disclosure_meta(kind, resp.url, resp.url, _clean_text(resp.url), None)
                continue

            soup = _html_soup_from_response(resp)
            page_text = _clean_text(soup.get_text(" ", strip=True))
            page_title = _clean_text(soup.title.get_text(" ", strip=True)) if soup.title else ""
            page_meta_date = self._page_date(soup)

            for a in soup.find_all("a", href=True):
                href = urljoin(resp.url, a.get("href", ""))
                text = _clean_text(a.get_text(" ", strip=True))
                kind = self._classify_uk_document(href, f"{text} {page_title} {page_text}")
                if not kind:
                    continue
                if self._prefer_uk_candidate(docs[kind], href, text):
                    docs[kind] = self._build_uk_disclosure_meta(kind, href, resp.url, text or page_title, page_meta_date)

        # Fallback: if the site exposes no obvious links, use direct NatWest pages for NWG.L.
        if self.ticker.endswith(".L") and self._website_base().endswith("natwestgroup.com"):
            fallback = {
                "annual_report": (
                    "https://investors.natwestgroup.com/annual-report.html",
                    "Annual Report and Accounts",
                ),
                "results": (
                    "https://www.natwestgroup.com/news-and-insights/latest-stories/financial-reporting/2026/feb/annual-results-2025.html",
                    "Annual Results 2025",
                ),
                "pillar3": (
                    "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/13022026/nwg-pillar-3-report.pdf",
                    "2025 Pillar 3 Report",
                ),
                "rns": (
                    "https://investors.natwestgroup.com/results-centre.aspx",
                    "Results centre",
                ),
            }
            for kind, (url, title) in fallback.items():
                if not docs[kind]["available"]:
                    docs[kind] = self._build_uk_disclosure_meta(kind, url, url, title, None)

        return docs

    def _empty_disclosure(self, kind: str, title: str) -> dict[str, Any]:
        return {
            "form": kind,
            "title": title,
            "filed_date": "",
            "accession_dash": "",
            "accession_clean": "",
            "primary_doc": "",
            "filing_url": "",
            "available": False,
            "document_type": kind,
            "source_page": "",
        }

    def _page_date(self, soup: BeautifulSoup) -> str:
        for selector, attr in (("meta[property='article:published_time']", "content"), ("meta[name='pubdate']", "content"), ("meta[name='date']", "content"), ("time[datetime]", "datetime")):
            tag = soup.select_one(selector)
            if tag and tag.get(attr):
                value = str(tag.get(attr))
                if len(value) >= 10:
                    return value[:10]
        text = _clean_text(soup.get_text(" ", strip=True))
        m = re.search(r"Published\s*[:\-]\s*(\d{4}-\d{2}-\d{2})", text)
        if m:
            return m.group(1)
        return ""

    def _classify_uk_document(self, url: str, text: str) -> str:
        haystack = f"{url} {text}".lower()
        if "pillar 3" in haystack or "pillar-3" in haystack:
            return "pillar3"
        if "annual report" in haystack or "annual report and accounts" in haystack or "annual-report" in haystack:
            return "annual_report"
        if "results centre" in haystack or "financial reporting" in haystack or "annual results" in haystack or "half-year" in haystack or "interim results" in haystack or "q1 results" in haystack or "q3 results" in haystack:
            return "results"
        if "rns" in haystack or "result of agm" in haystack or "agm" in haystack or "announcement" in haystack:
            return "rns"
        return ""

    def _prefer_uk_candidate(self, current: dict[str, Any], url: str, text: str) -> bool:
        if not current.get("available"):
            return True
        current_score = (1 if str(current.get("filing_url", "")).lower().endswith(".pdf") else 0, len(str(current.get("title", ""))))
        new_score = (1 if url.lower().endswith(".pdf") else 0, len(text))
        return new_score > current_score

    def _build_uk_disclosure_meta(self, kind: str, url: str, source_page: str, title: str, published_date: str | None) -> dict[str, Any]:
        return {
            "form": kind,
            "title": title,
            "available": True,
            "filed_date": published_date or "",
            "accession_dash": published_date or "",
            "accession_clean": (published_date or "").replace("-", ""),
            "primary_doc": urlparse(url).path.split("/")[-1],
            "filing_url": url,
            "document_type": kind,
            "source_page": source_page,
        }

    def _extract_document_text(self, url: str) -> str:
        resp, content_type = _fetch_url(url)
        if resp is None:
            return ""
        if _is_pdf_url(resp.url, content_type):
            return _pdf_text_from_bytes(resp.content)
        return _clean_text(_html_soup_from_response(resp).get_text(" ", strip=True))

    def _extract_uk_documents(self, documents: dict[str, str], filings: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, Any]], dict[str, Any]]:
        extracted_sections: dict[str, dict[str, str]] = {}
        diagnostics: dict[str, dict[str, Any]] = {}

        for kind, text in documents.items():
            sections, diag = _extract_uk_disclosure_sections(kind, text)
            extracted_sections[kind] = sections
            diagnostics[kind] = diag

        if filings.get("annual_report", {}).get("available") and not documents.get("annual_report"):
            diagnostics.setdefault("annual_report", {})["document"] = {"form": "annual_report", "section": "download", "status": "unavailable", "chars": 0}
        if filings.get("results", {}).get("available") and not documents.get("results"):
            diagnostics.setdefault("results", {})["document"] = {"form": "results", "section": "download", "status": "unavailable", "chars": 0}
        if filings.get("pillar3", {}).get("available") and not documents.get("pillar3"):
            diagnostics.setdefault("pillar3", {})["document"] = {"form": "pillar3", "section": "download", "status": "unavailable", "chars": 0}
        if filings.get("rns", {}).get("available") and not documents.get("rns"):
            diagnostics.setdefault("rns", {})["document"] = {"form": "rns", "section": "download", "status": "unavailable", "chars": 0}

        scores = _score_coverage({kind: sections for kind, sections in extracted_sections.items()})
        return extracted_sections, diagnostics, scores

    def company_info(self) -> dict:
        i = self.info
        return {
            "name":        i.get("longName") or i.get("shortName", self.ticker),
            "description": i.get("longBusinessSummary", ""),
            "sector":      i.get("sector", ""),
            "industry":    i.get("industry", ""),
            "country":     i.get("country", ""),
            "website":     i.get("website", ""),
            "employees":   i.get("fullTimeEmployees"),
        }

    def management(self) -> list[dict]:
        return [
            {
                "name":  o.get("name", ""),
                "title": o.get("title", ""),
                "age":   o.get("age"),
                "pay":   o.get("totalPay"),
            }
            for o in self.info.get("companyOfficers", [])
        ]

    def holders(self) -> dict:
        out: dict = {"institutional": [], "insider_pct": None, "inst_pct": None}

        try:
            mh = self.t.major_holders
            if mh is not None and not mh.empty:
                if "Value" in mh.columns:
                    idx = mh.index.tolist()
                    for key in idx:
                        val = mh.at[key, "Value"]
                        lk = str(key).lower()
                        if "insiderspercent" in lk:
                            out["insider_pct"] = float(val)
                        elif "institutionspercent" in lk and "float" not in lk:
                            out["inst_pct"] = float(val)
                else:
                    for _, row in mh.iterrows():
                        val, label = row.iloc[0], str(row.iloc[1]).lower()
                        if "insider" in label:
                            out["insider_pct"] = float(val)
                        elif "institution" in label and "float" not in label:
                            out["inst_pct"] = float(val)
        except Exception:
            pass

        try:
            ih = self.t.institutional_holders
            if ih is not None and not ih.empty:
                for _, row in ih.head(8).iterrows():
                    name    = row.get("Holder",        row.get("Holder Name", str(row.iloc[0])))
                    shares  = row.get("Shares",        row.get("Shares Held", row.iloc[1]))
                    pct     = row.get("% Out",         row.get("% Held",      row.iloc[2]))
                    quarter = row.get("Date Reported", row.get("Quarter",     row.iloc[-1]))
                    out["institutional"].append({
                        "name":    str(name),
                        "shares":  shares,
                        "pct":     pct,
                        "quarter": str(quarter)[:10],
                    })
        except Exception:
            pass
        return out

    def news(self, max_items: int = 12) -> list[dict]:
        try:
            items = self.t.news or []
        except Exception:
            items = []

        result = []
        for item in items[:max_items]:
            content = item.get("content", item)
            title   = content.get("title", "")
            if not title:
                continue

            publisher = (
                content.get("provider", {}).get("displayName", "")
                or content.get("publisher", "")
            )
            pub_date = content.get("pubDate") or content.get("displayTime") or ""
            if pub_date and "T" in pub_date:
                date_str = pub_date[:10]
            elif content.get("providerPublishTime"):
                from datetime import datetime
                date_str = datetime.fromtimestamp(int(content["providerPublishTime"])).strftime("%Y-%m-%d")
            else:
                date_str = ""

            score, label = _sentiment(title)
            result.append({
                "title":           title,
                "publisher":       publisher,
                "date":            date_str,
                "sentiment_score": score,
                "sentiment":       label,
            })
        return result

    def fetch_sec_filings(self) -> dict[str, dict[str, Any]]:
        if self._is_uk_disclosure_target():
            return self._discover_uk_documents()

        cik = _get_cik(self.ticker)
        filings = {"10-K": _empty_filing("10-K"), "10-Q": _empty_filing("10-Q")}
        if not cik:
            return filings

        latest_10k = _get_latest_filing(cik, "10-K")
        latest_10q = _get_latest_filing(cik, "10-Q")

        for form, raw in (("10-K", latest_10k), ("10-Q", latest_10q)):
            if raw:
                filings[form] = {
                    "form": form,
                    "accession_dash": raw["accession_dash"],
                    "accession_clean": raw["accession_clean"],
                    "filed_date": raw["filed_date"],
                    "primary_doc": raw["primary_doc"],
                    "filing_url": raw["filing_url"],
                    "available": True,
                }
            else:
                filings[form]["available"] = False

        return filings

    def download_primary_documents(self, filings: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if self._is_uk_disclosure_target():
            docs: dict[str, str] = {}
            for kind, meta in filings.items():
                if not meta or not meta.get("available"):
                    continue
                url = meta.get("filing_url", "")
                if not url:
                    continue
                text = self._extract_document_text(url)
                if text:
                    docs[kind] = text
            return docs  # type: ignore[return-value]

        cik = _get_cik(self.ticker)
        if not cik:
            return {}

        docs: dict[str, BeautifulSoup] = {}
        for form, filing in filings.items():
            if not filing or not filing.get("available"):
                continue
            soup = _download_filing(cik, filing)
            if soup:
                docs[form] = soup
        return docs

    def extract_sec_sections(
        self,
        documents: dict[str, Any],
        filings: dict[str, dict[str, Any]],
    ) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, Any]], dict[str, Any]]:
        if self._is_uk_disclosure_target():
            return self._extract_uk_documents(documents, filings)

        extracted_sections: dict[str, dict[str, str]] = {
            "10-K": {"business": "", "risk_factors": "", "mda": ""},
            "10-Q": {"risk_update": "", "mda": ""},
        }
        diagnostics: dict[str, dict[str, Any]] = {"10-K": {}, "10-Q": {}}

        for form, soup in documents.items():
            sections, diag = _extract_filing_sections(soup, form)
            extracted_sections[form] = sections
            diagnostics[form] = diag

        if filings.get("10-K", {}).get("available") and not documents.get("10-K"):
            diagnostics["10-K"]["document"] = {
                "form": "10-K",
                "section": "download",
                "status": "unavailable",
                "chars": 0,
            }
        if filings.get("10-Q", {}).get("available") and not documents.get("10-Q"):
            diagnostics["10-Q"]["document"] = {
                "form": "10-Q",
                "section": "download",
                "status": "unavailable",
                "chars": 0,
            }

        scores = _score_coverage(extracted_sections)
        return extracted_sections, diagnostics, scores

    def build_evidence_bundle(self) -> QualEvidenceBundle:
        company = self.company_info()
        management = self.management()
        holders = self.holders()
        news = self.news()
        filings = self.fetch_sec_filings()
        documents = self.download_primary_documents(filings)
        extracted_sections, diagnostics, scores = self.extract_sec_sections(documents, filings)

        source_links = {
            form: meta.get("filing_url", "")
            for form, meta in filings.items()
            if meta.get("filing_url")
        }

        return QualEvidenceBundle(
            company=company,
            management=management,
            holders=holders,
            news=news,
            filing_metadata=filings,
            source_links=source_links,
            extracted_sections=extracted_sections,
            extraction_diagnostics=diagnostics,
            evidence_quality_scores=scores,
        )

    def sec_sections(self) -> dict:
        bundle = self.build_evidence_bundle()
        if self._is_uk_disclosure_target():
            return {
                "business": bundle.extracted_sections.get("annual_report", {}).get("business", ""),
                "risk_titles": [],
                "mda": bundle.extracted_sections.get("annual_report", {}).get("mda", ""),
                "filed_date_10k": bundle.filing_metadata.get("annual_report", {}).get("filed_date", ""),
                "accession_dash_10k": bundle.filing_metadata.get("annual_report", {}).get("accession_dash", ""),
                "accession_clean_10k": bundle.filing_metadata.get("annual_report", {}).get("accession_clean", ""),
                "filing_url_10k": bundle.filing_metadata.get("annual_report", {}).get("filing_url", ""),
                "filed_date_10q": bundle.filing_metadata.get("results", {}).get("filed_date", ""),
                "accession_dash_10q": bundle.filing_metadata.get("results", {}).get("accession_dash", ""),
                "accession_clean_10q": bundle.filing_metadata.get("results", {}).get("accession_clean", ""),
                "filing_url_10q": bundle.filing_metadata.get("results", {}).get("filing_url", ""),
                "error": "",
                "source_links": bundle.source_links,
                "extracted_sections": bundle.extracted_sections,
                "extraction_diagnostics": bundle.extraction_diagnostics,
                "evidence_quality_scores": bundle.evidence_quality_scores,
            }

        legacy: dict[str, Any] = {
            "business": bundle.extracted_sections.get("10-K", {}).get("business", ""),
            "risk_titles": [],
            "mda": bundle.extracted_sections.get("10-K", {}).get("mda", ""),
            "filed_date_10k": bundle.filing_metadata.get("10-K", {}).get("filed_date", ""),
            "accession_dash_10k": bundle.filing_metadata.get("10-K", {}).get("accession_dash", ""),
            "accession_clean_10k": bundle.filing_metadata.get("10-K", {}).get("accession_clean", ""),
            "filing_url_10k": bundle.filing_metadata.get("10-K", {}).get("filing_url", ""),
            "filed_date_10q": bundle.filing_metadata.get("10-Q", {}).get("filed_date", ""),
            "accession_dash_10q": bundle.filing_metadata.get("10-Q", {}).get("accession_dash", ""),
            "accession_clean_10q": bundle.filing_metadata.get("10-Q", {}).get("accession_clean", ""),
            "filing_url_10q": bundle.filing_metadata.get("10-Q", {}).get("filing_url", ""),
            "error": "",
            "source_links": bundle.source_links,
            "extracted_sections": bundle.extracted_sections,
            "extraction_diagnostics": bundle.extraction_diagnostics,
            "evidence_quality_scores": bundle.evidence_quality_scores,
        }
        return legacy
