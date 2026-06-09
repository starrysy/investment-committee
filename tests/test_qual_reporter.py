import unittest

from committee.tools.fundamentals import QualEvidenceBundle
from committee.tools.qual_reporter import QualReporter


class QualReporterTests(unittest.TestCase):
    def test_build_includes_sec_filing_snapshot(self):
        bundle = QualEvidenceBundle(
            company={
                "name": "NVIDIA Corporation",
                "description": "AI and accelerated computing company.",
                "sector": "Technology",
                "industry": "Semiconductors",
                "country": "USA",
                "website": "https://www.nvidia.com",
                "employees": 30000,
            },
            management=[],
            holders={"institutional": [], "insider_pct": None, "inst_pct": None},
            news=[],
            filing_metadata={
                "10-K": {
                    "form": "10-K",
                    "available": True,
                    "filed_date": "2025-02-26",
                    "accession_dash": "0001045810-25-000012",
                    "accession_clean": "000104581025000012",
                    "primary_doc": "nvda-20250126.htm",
                    "filing_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000012/nvda-20250126.htm",
                },
                "10-Q": {
                    "form": "10-Q",
                    "available": True,
                    "filed_date": "2025-05-02",
                    "accession_dash": "0001045810-25-000045",
                    "accession_clean": "000104581025000045",
                    "primary_doc": "nvda-20250427.htm",
                    "filing_url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000045/nvda-20250427.htm",
                },
            },
            source_links={
                "10-K": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000012/nvda-20250126.htm",
                "10-Q": "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000045/nvda-20250427.htm",
            },
            extracted_sections={
                "10-K": {
                    "business": "NVIDIA designs GPUs and AI accelerators.",
                    "risk_factors": "Supply chain disruptions. Competitive pressure.",
                    "mda": "Management expects continued demand.",
                },
                "10-Q": {
                    "risk_update": "No material changes.",
                    "mda": "Quarterly commentary indicates continued demand.",
                },
            },
            extraction_diagnostics={
                "10-K": {
                    "business": {"section": "Item 1 Business", "status": "extracted", "chars": 42},
                    "risk_factors": {"section": "Item 1A Risk Factors", "status": "extracted", "chars": 45},
                    "mda": {"section": "Item 7 MD&A", "status": "extracted", "chars": 35},
                },
                "10-Q": {
                    "risk_update": {"section": "Part II Item 1A Risk Update", "status": "extracted", "chars": 20},
                    "mda": {"section": "Item 2 MD&A", "status": "extracted", "chars": 46},
                },
            },
            evidence_quality_scores={
                "10-K": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
                "10-Q": {"coverage_pct": 100.0, "present_sections": 2, "expected_sections": 2},
                "overall": {"coverage_pct": 100.0},
            },
        )

        report = QualReporter("NVDA", bundle).build()

        self.assertIn("SEC Filing Coverage", report)
        self.assertIn("SEC Section Extraction Status", report)
        self.assertIn("2025-02-26", report)
        self.assertIn("2025-05-02", report)
        self.assertIn("0001045810-25-000012", report)
        self.assertIn("0001045810-25-000045", report)
        self.assertIn("10-K", report)
        self.assertIn("10-Q", report)
        self.assertIn("Evidence Quality Audit", report)
        self.assertIn("**Metadata:** exchange=NMS", report)


if __name__ == "__main__":
    unittest.main()
