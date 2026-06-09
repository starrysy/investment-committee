import unittest

from committee.tools.fundamentals import QualEvidenceBundle, _extract_uk_disclosure_sections
from committee.tools.qual_reporter import QualReporter


class UKDisclosureTests(unittest.TestCase):
    def test_extract_uk_annual_report_sections(self):
        text = (
            "Our business model focuses on retail banking and commercial banking. "
            "Principal risks and uncertainties include credit risk and operational risk. "
            "The financial review highlighted ROTE, CET1 and cost:income progress."
        )

        sections, diagnostics = _extract_uk_disclosure_sections("annual_report", text)

        self.assertIn("business model", sections["business"].lower())
        self.assertIn("principal risks", sections["risk_factors"].lower())
        self.assertIn("financial review", sections["mda"].lower())
        self.assertEqual(diagnostics["business"]["status"], "extracted")

    def test_qual_reporter_renders_uk_primary_documents(self):
        bundle = QualEvidenceBundle(
            company={
                "name": "NatWest Group",
                "description": "",
                "sector": "Financial Services",
                "industry": "Banks - Diversified",
                "country": "United Kingdom",
                "website": "https://www.natwestgroup.com",
                "employees": 59000,
            },
            management=[],
            holders={"institutional": [], "insider_pct": None, "inst_pct": None},
            news=[],
            filing_metadata={
                "annual_report": {"available": True, "filed_date": "2026-02-13", "filing_url": "https://investors.natwestgroup.com/annual-report.html"},
                "results": {"available": True, "filed_date": "2026-02-13", "filing_url": "https://www.natwestgroup.com/news-and-insights/latest-stories/financial-reporting/2026/feb/annual-results-2025.html"},
                "pillar3": {"available": True, "filed_date": "2026-02-13", "filing_url": "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/13022026/nwg-pillar-3-report.pdf"},
                "rns": {"available": True, "filed_date": "2026-02-13", "filing_url": "https://investors.natwestgroup.com/results-centre.aspx"},
            },
            source_links={
                "annual_report": "https://investors.natwestgroup.com/annual-report.html",
                "results": "https://www.natwestgroup.com/news-and-insights/latest-stories/financial-reporting/2026/feb/annual-results-2025.html",
                "pillar3": "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/13022026/nwg-pillar-3-report.pdf",
                "rns": "https://investors.natwestgroup.com/results-centre.aspx",
            },
            extracted_sections={
                "annual_report": {
                    "business": "Retail and Commercial business model.",
                    "risk_factors": "Principal risks include credit risk.",
                    "mda": "Financial review highlighted ROTE and CET1.",
                },
                "results": {
                    "highlights": "ROTE 19.2%, CET1 14.0%.",
                    "capital": "Capital generation and buyback update.",
                    "rns": "Annual results announcement.",
                },
                "pillar3": {
                    "capital": "CET1 ratio and RWA metrics.",
                    "liquidity": "LCR and NSFR metrics.",
                    "risk": "Credit and market risk disclosures.",
                },
                "rns": {
                    "announcement": "Annual results announcement.",
                },
            },
            extraction_diagnostics={
                "annual_report": {
                    "business": {"section": "Annual Report business / strategy", "status": "extracted", "chars": 38},
                    "risk_factors": {"section": "Annual Report principal risks", "status": "extracted", "chars": 34},
                    "mda": {"section": "Annual Report financial review", "status": "extracted", "chars": 40},
                },
                "results": {
                    "highlights": {"section": "Results highlights", "status": "extracted", "chars": 23},
                    "capital": {"section": "Capital and distributions", "status": "extracted", "chars": 33},
                    "rns": {"section": "Results / RNS announcement", "status": "extracted", "chars": 27},
                },
                "pillar3": {
                    "capital": {"section": "Pillar 3 capital", "status": "extracted", "chars": 27},
                    "liquidity": {"section": "Pillar 3 liquidity", "status": "extracted", "chars": 22},
                    "risk": {"section": "Pillar 3 risk profile", "status": "extracted", "chars": 34},
                },
                "rns": {
                    "announcement": {"section": "RNS / announcement", "status": "extracted", "chars": 27},
                },
            },
            evidence_quality_scores={
                "annual_report": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
                "results": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
                "pillar3": {"coverage_pct": 100.0, "present_sections": 3, "expected_sections": 3},
                "rns": {"coverage_pct": 100.0, "present_sections": 1, "expected_sections": 1},
                "overall": {"coverage_pct": 100.0},
            },
        )

        report = QualReporter("NWG.L", bundle).build()

        self.assertIn("Regulatory Coverage", report)
        self.assertIn("Annual Report", report)
        self.assertIn("Pillar 3", report)
        self.assertIn("RNS / Announcement", report)
        self.assertIn("UK bank", report)
        self.assertIn("**Asset template:** UK bank (`uk_bank`)", report)


if __name__ == "__main__":
    unittest.main()
