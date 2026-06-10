from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup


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
    if form == "8-K":
        return {
            "item_1_01": [r"\bItem\s+1\.01\b"],
            "item_2_02": [r"\bItem\s+2\.02\b"],
            "item_7_01": [r"\bItem\s+7\.01\b"],
            "item_8_01": [r"\bItem\s+8\.01\b"],
            "item_9_01": [r"\bItem\s+9\.01\b"],
        }
    if form == "20-F":
        return {
            "business": [
                r"\bItem\s+4[A-Z]?[\.\s]+(Information\s+on\s+the\s+Company)\b",
                r"\bItem\s+4[\.\s]+(Business)\b",
                r"\bItem\s+4\b",
            ],
            "risk_factors": [
                r"\bItem\s+3D[\.\s]+(Risk\s+Factors?)\b",
                r"\bItem\s+3\.D[\.\s]+(Risk\s+Factors?)\b",
                r"\bItem\s+3[\.\s]+(Risk\s+Factors?)\b",
                r"\bRisk\s+Factors?\b",
            ],
            "mda": [
                r"\bItem\s+5[\.\s]+(Operating\s+and\s+Financial\s+Review)\b",
                r"\bItem\s+5[\.\s]+(Management.{0,4}s\s+Discussion)\b",
                r"\bItem\s+5\b",
            ],
            "item6": [r"\bItem\s+6\b"],
        }
    if form == "6-K":
        return {
            "disclosure": [
                r"\b(Results?\s+of\s+Operations?|Earnings?\s+Release|Interim\s+Report)\b",
                r"\b(Revenue|Net\s+Revenue|Net\s+Sales)\b",
            ],
            "highlights": [
                r"\b(Key\s+(Metrics?|Highlights?|Financials?|Results?))\b",
                r"\b(Operating\s+(Profit|Income|Results?)|Gross\s+Profit)\b",
            ],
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
    if form == "8-K":
        item_1_01 = _slice_section(full_text, offsets, "item_1_01", "item_2_02", max_chars=2600)
        item_2_02 = _slice_section(full_text, offsets, "item_2_02", "item_7_01", max_chars=2600)
        item_7_01 = _slice_section(full_text, offsets, "item_7_01", "item_8_01", max_chars=2600)
        item_8_01 = _slice_section(full_text, offsets, "item_8_01", "item_9_01", max_chars=2200)
        item_9_01 = _slice_section(full_text, offsets, "item_9_01", "item_9_01", max_chars=2200)
        sections = {
            "item_1_01": item_1_01,
            "item_2_02": item_2_02,
            "item_7_01": item_7_01,
            "item_8_01": item_8_01,
            "item_9_01": item_9_01,
        }
        diagnostics = {
            "item_1_01": _section_status(item_1_01, form, "Item 1.01 Entry Into a Material Definitive Agreement", patterns["item_1_01"][0]),
            "item_2_02": _section_status(item_2_02, form, "Item 2.02 Results of Operations and Financial Condition", patterns["item_2_02"][0]),
            "item_7_01": _section_status(item_7_01, form, "Item 7.01 Regulation FD Disclosure", patterns["item_7_01"][0]),
            "item_8_01": _section_status(item_8_01, form, "Item 8.01 Other Events", patterns["item_8_01"][0]),
            "item_9_01": _section_status(item_9_01, form, "Item 9.01 Financial Statements and Exhibits", patterns["item_9_01"][0]),
        }
        return sections, diagnostics

    if form == "20-F":
        # Document order: Item 3D (risk) → Item 4 (business) → Item 5 (mda) → Item 6
        risk_factors = _slice_section(full_text, offsets, "risk_factors", "business", max_chars=12000)
        business = _slice_section(full_text, offsets, "business", "mda", max_chars=4000)
        mda = _slice_section(full_text, offsets, "mda", "item6", max_chars=3500)
        sections = {
            "business": business,
            "risk_factors": risk_factors,
            "mda": mda,
        }
        diagnostics = {
            "business": _section_status(business, form, "Item 4 Information on the Company", patterns["business"][0]),
            "risk_factors": _section_status(risk_factors, form, "Item 3D Risk Factors", patterns["risk_factors"][0]),
            "mda": _section_status(mda, form, "Item 5 Operating and Financial Review", patterns["mda"][0]),
        }
        return sections, diagnostics

    if form == "6-K":
        disclosure = _slice_section(full_text, offsets, "disclosure", "highlights", max_chars=3500)
        highlights = _slice_section(full_text, offsets, "highlights", "highlights", max_chars=2500)
        sections = {
            "disclosure": disclosure,
            "highlights": highlights,
        }
        diagnostics = {
            "disclosure": _section_status(disclosure, form, "6-K Results / Earnings Disclosure", patterns["disclosure"][0]),
            "highlights": _section_status(highlights, form, "6-K Financial Highlights", patterns["highlights"][0]),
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
    end = offsets.get(end_key, start + max_chars * 2) if end_key != key else start + max_chars * 2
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
