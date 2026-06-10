from __future__ import annotations

import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from committee.tools.fundamentals import QualDataFetcher, QualEvidenceBundle
from committee.tools.qual_reporter import QualReporter


class FakeTicker:
    def __init__(self) -> None:
        self.info = {
            "longName": "Example Corp",
            "country": "United States",
            "sector": "Technology",
            "industry": "Semiconductors",
        }

    @property
    def news(self):  # pragma: no cover - trivial
        return []


class Sec8KTests(unittest.TestCase):
    def test_fetch_sec_filings_includes_8k(self) -> None:
        with patch("committee.tools.fundamentals.yf.Ticker", return_value=FakeTicker()):
            fetcher = QualDataFetcher("NVDA")

        with patch("committee.tools.fundamentals._get_cik", return_value="1045810"), patch(
            "committee.tools.fundamentals.QualDataFetcher._is_uk_disclosure_target",
            return_value=False,
        ), patch(
            "committee.tools.fundamentals._get_latest_filing",
            side_effect=lambda cik, form: {
                "accession_dash": f"000000-{form}",
                "accession_clean": f"000000{form.replace('-', '')}",
                "filed_date": "2026-06-08",
                "primary_doc": f"{form}.htm",
                "form": form,
                "filing_url": f"https://sec.example/{form}",
            },
        ):
            filings = QualDataFetcher.fetch_sec_filings(fetcher)

        self.assertIn("8-K", filings)
        self.assertTrue(filings["8-K"]["available"])
        self.assertEqual(filings["8-K"]["filed_date"], "2026-06-08")
        self.assertEqual(filings["8-K"]["filing_url"], "https://sec.example/8-K")

    def test_extract_sec_sections_handles_8k_items(self) -> None:
        with patch("committee.tools.fundamentals.yf.Ticker", return_value=FakeTicker()):
            fetcher = QualDataFetcher("NVDA")
        text = """
        Item 2.02 Results of Operations and Financial Condition
        The company reported a revenue update and guidance.

        Item 7.01 Regulation FD Disclosure
        Investor presentation and conference call details.

        Item 9.01 Financial Statements and Exhibits
        Exhibit 99.1 earnings release.
        """
        soup = BeautifulSoup(text, "lxml")
        filings = {"8-K": {"available": True, "filed_date": "2026-06-08", "filing_url": "https://sec.example/8-K"}}

        sections, diagnostics, scores = QualDataFetcher.extract_sec_sections(fetcher, {"8-K": soup}, filings)

        self.assertIn("8-K", sections)
        self.assertIn("item_2_02", sections["8-K"])
        self.assertTrue(sections["8-K"]["item_2_02"])
        self.assertEqual(diagnostics["8-K"]["item_2_02"]["status"], "extracted")
        self.assertGreater(scores["8-K"]["present_sections"], 0)

    def test_qual_reporter_surfaces_8k_in_coverage(self) -> None:
        bundle = QualEvidenceBundle(
            company={
                "name": "Example Corp",
                "description": "",
                "sector": "Technology",
                "industry": "Semiconductors",
                "country": "United States",
                "website": "https://example.com",
                "employees": 1000,
            },
            management=[],
            holders={"institutional": [], "insider_pct": None, "inst_pct": None},
            news=[],
            filing_metadata={
                "10-K": {"available": True, "filed_date": "2026-02-01", "filing_url": "https://sec.example/10-K", "accession_dash": "0000-10K"},
                "10-Q": {"available": True, "filed_date": "2026-05-01", "filing_url": "https://sec.example/10-Q", "accession_dash": "0000-10Q"},
                "8-K": {"available": True, "filed_date": "2026-06-08", "filing_url": "https://sec.example/8-K", "accession_dash": "0000-8K"},
            },
            source_links={
                "10-K": "https://sec.example/10-K",
                "10-Q": "https://sec.example/10-Q",
                "8-K": "https://sec.example/8-K",
            },
            extracted_sections={
                "10-K": {"business": "Business overview", "risk_factors": "Risk text", "mda": "MD&A text"},
                "10-Q": {"risk_update": "Risk update", "mda": "Quarterly MD&A"},
                "8-K": {"item_1_01": "", "item_2_02": "Results update", "item_7_01": "", "item_8_01": "", "item_9_01": "Exhibits"},
            },
            extraction_diagnostics={
                "10-K": {},
                "10-Q": {},
                "8-K": {"item_2_02": {"section": "Item 2.02", "status": "extracted", "chars": 14}},
            },
            evidence_quality_scores={
                "10-K": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
                "10-Q": {"coverage_pct": 100.0, "present_sections": 2, "expected_sections": 2},
                "8-K": {"coverage_pct": 40.0, "present_sections": 2, "expected_sections": 5},
                "overall": {"coverage_pct": 80.0},
            },
        )

        report = QualReporter("NVDA", bundle).build()

        self.assertIn("8-K Filing", report)
        self.assertIn("8-K", report)
        self.assertIn("Latest current report filed 2026-06-08", report)


if __name__ == "__main__":
    unittest.main()
