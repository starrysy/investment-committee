"""Tests for ADR 20-F and 6-K SEC filing fetch, extraction, and reporter rendering."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from committee.tools.fundamentals import QualDataFetcher, QualEvidenceBundle
from committee.tools.qual_reporter import QualReporter


class _FakeADRTicker:
    def __init__(self) -> None:
        self.info = {
            "longName": "Taiwan Semiconductor Manufacturing",
            "country": "Taiwan",
            "sector": "Technology",
            "industry": "Semiconductors",
            "quoteType": "EQUITY",
            "exchange": "NMS",
        }

    @property
    def news(self):
        return []


def _adr_fetcher(ticker: str = "TSM") -> QualDataFetcher:
    with patch("committee.tools.fundamentals.yf.Ticker", return_value=_FakeADRTicker()):
        return QualDataFetcher(ticker)


def _filing_stub(form: str) -> dict:
    return {
        "accession_dash": f"0001046179-24-{form.replace('-', '')}",
        "accession_clean": f"0001046179-24-{form.replace('-', '')}".replace("-", ""),
        "filed_date": "2024-04-30",
        "primary_doc": f"{form.lower().replace('-', '')}.htm",
        "form": form,
        "filing_url": f"https://sec.example/{form}",
    }


# ─── Fetch pipeline ───────────────────────────────────────────────────────────

class FetchAdrFilingsTests(unittest.TestCase):

    def test_fetch_returns_20f_and_6k_not_domestic_forms(self):
        fetcher = _adr_fetcher()
        with patch("committee.tools.fundamentals._get_cik", return_value="1046179"), \
             patch("committee.tools.fundamentals._get_latest_filing",
                   side_effect=lambda _cik, form: _filing_stub(form) if form in ("20-F", "6-K") else None):
            filings = fetcher.fetch_sec_filings()

        self.assertIn("20-F", filings)
        self.assertIn("6-K", filings)
        self.assertNotIn("10-K", filings)
        self.assertNotIn("10-Q", filings)
        self.assertNotIn("8-K", filings)
        self.assertTrue(filings["20-F"]["available"])
        self.assertTrue(filings["6-K"]["available"])
        self.assertEqual(filings["20-F"]["filed_date"], "2024-04-30")
        self.assertEqual(filings["6-K"]["filing_url"], "https://sec.example/6-K")

    def test_fetch_marks_unavailable_when_cik_not_found(self):
        fetcher = _adr_fetcher()
        with patch("committee.tools.fundamentals._get_cik", return_value=None):
            filings = fetcher.fetch_sec_filings()

        self.assertFalse(filings["20-F"]["available"])
        self.assertFalse(filings["6-K"]["available"])

    def test_fetch_marks_unavailable_when_form_absent_from_recent(self):
        # Simulates overflow: company filed > 1000 6-Ks; 20-F not in recent block.
        fetcher = _adr_fetcher()
        with patch("committee.tools.fundamentals._get_cik", return_value="1046179"), \
             patch("committee.tools.fundamentals._get_latest_filing", return_value=None):
            filings = fetcher.fetch_sec_filings()

        self.assertFalse(filings["20-F"]["available"])
        self.assertFalse(filings["6-K"]["available"])

    def test_fetch_filing_url_built_from_cik_and_accession(self):
        fetcher = _adr_fetcher()
        stub = _filing_stub("20-F")
        with patch("committee.tools.fundamentals._get_cik", return_value="1046179"), \
             patch("committee.tools.fundamentals._get_latest_filing",
                   side_effect=lambda _cik, form: stub if form == "20-F" else None):
            filings = fetcher.fetch_sec_filings()

        self.assertEqual(filings["20-F"]["filing_url"], "https://sec.example/20-F")


# ─── Section extraction ───────────────────────────────────────────────────────

_20F_HTML = """
<html><body>
<p>ANNUAL REPORT ON FORM 20-F</p>
<p>Item 3. Key Information</p>
<p>Item 3D. Risk Factors</p>
<p>Geopolitical risk from Taiwan Strait tensions may affect production continuity.</p>
<p>Item 4. Information on the Company</p>
<p>We are the world's largest dedicated semiconductor foundry,
manufacturing chips for fabless companies worldwide.</p>
<p>Item 5. Operating and Financial Review and Prospects</p>
<p>Revenue increased to NT$2.16 trillion. Gross margin was 53.0%.</p>
<p>Item 6. Directors and Senior Management</p>
<p>Board composition details.</p>
</body></html>
"""

_6K_HTML = """
<html><body>
<p>REPORT OF FOREIGN PRIVATE ISSUER ON FORM 6-K</p>
<p>Results of Operations</p>
<p>Net revenue for Q4 2024 was NT$868.5 billion, up 38.8% year-over-year.</p>
<p>Key Metrics</p>
<p>Operating profit margin: 49.1%. Return on equity: 32.4%.</p>
</body></html>
"""


class ExtractAdrSectionsTests(unittest.TestCase):

    def _filings(self, forms_available: list[str]) -> dict:
        out: dict = {
            "20-F": {"available": "20-F" in forms_available, "filed_date": "2024-04-30"},
            "6-K":  {"available": "6-K" in forms_available,  "filed_date": "2025-01-16"},
        }
        return out

    def test_20f_sections_extracted_from_realistic_html(self):
        fetcher = _adr_fetcher()
        soup = BeautifulSoup(_20F_HTML, "lxml")
        sections, diagnostics, scores = fetcher.extract_sec_sections(
            {"20-F": soup}, self._filings(["20-F"])
        )

        self.assertIn("20-F", sections)
        self.assertTrue(sections["20-F"]["business"], "business section should be non-empty")
        self.assertTrue(sections["20-F"]["risk_factors"], "risk_factors section should be non-empty")
        self.assertTrue(sections["20-F"]["mda"], "mda section should be non-empty")
        self.assertEqual(diagnostics["20-F"]["business"]["status"], "extracted")
        self.assertEqual(diagnostics["20-F"]["risk_factors"]["status"], "extracted")
        self.assertEqual(diagnostics["20-F"]["mda"]["status"], "extracted")

    def test_6k_sections_extracted_from_realistic_html(self):
        fetcher = _adr_fetcher()
        soup = BeautifulSoup(_6K_HTML, "lxml")
        sections, diagnostics, scores = fetcher.extract_sec_sections(
            {"6-K": soup}, self._filings(["6-K"])
        )

        self.assertIn("6-K", sections)
        self.assertTrue(sections["6-K"]["disclosure"], "disclosure section should be non-empty")
        self.assertTrue(sections["6-K"]["highlights"], "highlights section should be non-empty")
        self.assertEqual(diagnostics["6-K"]["disclosure"]["status"], "extracted")
        self.assertEqual(diagnostics["6-K"]["highlights"]["status"], "extracted")

    def test_missing_6k_sections_marked_missing(self):
        fetcher = _adr_fetcher()
        soup = BeautifulSoup("<html><body><p>No standard headings here.</p></body></html>", "lxml")
        sections, diagnostics, _ = fetcher.extract_sec_sections(
            {"6-K": soup}, self._filings(["6-K"])
        )

        self.assertEqual(diagnostics["6-K"]["disclosure"]["status"], "missing")
        self.assertEqual(diagnostics["6-K"]["highlights"]["status"], "missing")
        self.assertEqual(sections["6-K"]["disclosure"], "")
        self.assertEqual(sections["6-K"]["highlights"], "")

    def test_unavailable_20f_creates_download_diagnostic(self):
        fetcher = _adr_fetcher()
        # 20-F listed as available in filings but no document was downloaded.
        filings = {"20-F": {"available": True, "filed_date": "2024-04-30"}, "6-K": {"available": False}}
        sections, diagnostics, _ = fetcher.extract_sec_sections({}, filings)

        self.assertIn("document", diagnostics["20-F"])
        self.assertEqual(diagnostics["20-F"]["document"]["status"], "unavailable")

    def test_extract_returns_no_domestic_keys(self):
        fetcher = _adr_fetcher()
        soup = BeautifulSoup(_20F_HTML, "lxml")
        sections, diagnostics, _ = fetcher.extract_sec_sections(
            {"20-F": soup}, self._filings(["20-F"])
        )

        self.assertNotIn("10-K", sections)
        self.assertNotIn("10-Q", sections)
        self.assertNotIn("8-K", sections)


# ─── Reporter rendering ───────────────────────────────────────────────────────

def _adr_bundle(
    business: str = "We manufacture chips.",
    risk_factors: str = "Geopolitical risk from Taiwan Strait tensions.",
    mda: str = "Revenue grew 38% year-over-year.",
    disclosure: str = "Q4 net revenue NT$868.5B up 38.8% YoY.",
    highlights: str = "Operating margin 49.1%.",
) -> QualEvidenceBundle:
    return QualEvidenceBundle(
        company={
            "name": "Taiwan Semiconductor Manufacturing",
            "description": "",
            "sector": "Technology",
            "industry": "Semiconductors",
            "country": "Taiwan",
            "website": "https://www.tsmc.com",
            "employees": 73000,
        },
        management=[],
        holders={"institutional": [], "insider_pct": None, "inst_pct": None},
        news=[],
        filing_metadata={
            "20-F": {
                "available": True,
                "filed_date": "2024-04-30",
                "filing_url": "https://sec.example/20-F",
                "accession_dash": "0001046179-24-20F",
            },
            "6-K": {
                "available": True,
                "filed_date": "2025-01-16",
                "filing_url": "https://sec.example/6-K",
                "accession_dash": "0001046179-25-6K",
            },
        },
        source_links={
            "20-F": "https://sec.example/20-F",
            "6-K": "https://sec.example/6-K",
        },
        extracted_sections={
            "20-F": {"business": business, "risk_factors": risk_factors, "mda": mda},
            "6-K": {"disclosure": disclosure, "highlights": highlights},
        },
        extraction_diagnostics={
            "20-F": {
                "business":      {"section": "Item 4 Information on the Company", "status": "extracted", "chars": len(business)},
                "risk_factors":  {"section": "Item 3D Risk Factors",               "status": "extracted", "chars": len(risk_factors)},
                "mda":           {"section": "Item 5 Operating and Financial Review", "status": "extracted", "chars": len(mda)},
            },
            "6-K": {
                "disclosure": {"section": "6-K Results / Earnings Disclosure", "status": "extracted", "chars": len(disclosure)},
                "highlights": {"section": "6-K Financial Highlights",          "status": "extracted", "chars": len(highlights)},
            },
        },
        evidence_quality_scores={
            "20-F": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
            "6-K":  {"coverage_pct": 100.0, "present_sections": 2, "expected_sections": 2},
            "overall": {"coverage_pct": 100.0},
        },
    )


class AdrReporterTests(unittest.TestCase):

    def _report(self, **kwargs) -> str:
        return QualReporter("TSM", _adr_bundle(**kwargs)).build()

    def test_reporter_shows_20f_in_filing_coverage(self):
        report = self._report()
        self.assertIn("20-F", report)
        self.assertIn("2024-04-30", report)

    def test_reporter_shows_6k_in_filing_coverage(self):
        report = self._report()
        self.assertIn("6-K", report)
        self.assertIn("2025-01-16", report)

    def test_reporter_does_not_show_domestic_forms_in_coverage_table(self):
        report = self._report()
        # The coverage table rows should not show 10-K/10-Q/8-K as unavailable
        # for an ADR ticker that only files 20-F and 6-K.
        self.assertNotIn("10-K Filing", report)
        self.assertNotIn("10-Q Filing", report)
        self.assertNotIn("8-K Filing", report)

    def test_reporter_renders_20f_risk_factors(self):
        report = self._report(risk_factors="Geopolitical risk from Taiwan Strait tensions.")
        self.assertIn("Geopolitical risk from Taiwan Strait tensions.", report)

    def test_reporter_renders_20f_mda(self):
        report = self._report(mda="Revenue grew 38% year-over-year in fiscal 2024.")
        self.assertIn("Revenue grew 38%", report)

    def test_reporter_renders_6k_disclosure(self):
        report = self._report(disclosure="Q4 net revenue NT$868.5B up 38.8% YoY.")
        self.assertIn("NT$868.5B", report)

    def test_reporter_renders_20f_business_in_business_model(self):
        report = self._report(business="World's largest dedicated semiconductor foundry.")
        self.assertIn("largest dedicated semiconductor foundry", report)

    def test_reporter_section_status_covers_20f_and_6k_diagnostics(self):
        report = self._report()
        self.assertIn("Item 3D Risk Factors", report)
        self.assertIn("Item 5 Operating and Financial Review", report)
        self.assertIn("6-K Results / Earnings Disclosure", report)


if __name__ == "__main__":
    unittest.main()
