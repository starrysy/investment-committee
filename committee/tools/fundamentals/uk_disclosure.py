from __future__ import annotations

from typing import Any

from committee.tools.fundamentals.documents import _clean_text, _snippet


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
