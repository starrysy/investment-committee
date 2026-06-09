import unittest

from committee.evidence import (
    EvidenceBundle,
    DecisionContextResolver,
    ResolvedAsset,
    build_evidence_audit,
    build_portfolio_bundle,
    make_evidence_item,
    normalize_asset_type,
    render_evidence_audit,
)
from committee.tools.fundamentals import QualEvidenceBundle


class EvidenceBundleTests(unittest.TestCase):
    def test_bundle_serializes_source_types(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "current_price": make_evidence_item(
                    "current_price",
                    864.01,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.99,
                    as_of="2026-06-06",
                )
            },
        )

        payload = bundle.to_json()

        self.assertIn('"current_price"', payload)
        self.assertIn('"source_type": "yfinance"', payload)
        self.assertIn('"ticker": "NVDA"', payload)

    def test_forward_eps_serialization_surfaces_source_count(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "forward_eps": make_evidence_item(
                    "forward_eps",
                    5.2,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                )
            },
        )

        raw_payload = bundle.to_json()
        prompt_payload = bundle.to_prompt_json()

        self.assertIn('"forward_eps"', raw_payload)
        self.assertIn('"source_count": 1', raw_payload)
        self.assertIn('"source_count": 1', prompt_payload)

    def test_prompt_serialization_omits_invalid_fundamental_metrics(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    180.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-06-06",
                )
            },
        )

        raw_payload = bundle.to_json()
        prompt_payload = bundle.to_prompt_json()

        self.assertIn('"gross_margin"', raw_payload)
        self.assertIn('"validation_status": "invalid"', raw_payload)
        self.assertNotIn('"gross_margin"', prompt_payload)
        self.assertNotIn('"validation_status": "invalid"', prompt_payload)

    def test_source_quality_warning_is_rendered_for_secondary_only_fundamentals(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                ),
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    0.68,
                    "computed from yfinance snapshot",
                    "computed",
                    confidence=0.7,
                    formula="gross_margin = gross_profit / revenue",
                    raw_inputs={"gross_profit": 680.0, "revenue": 1000.0},
                ),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertIsNotNone(audit["source_quality"])
        self.assertIn("secondary or computed data", audit["source_quality_warning"])
        self.assertEqual(audit["action_strength_cap"], "starter_only")
        self.assertIn("Source quality warning", rendered)
        self.assertIn("Primary source share", rendered)
        self.assertIn("Action strength cap", rendered)

    def test_period_alignment_warning_is_rendered_for_sequential_comparison(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    0.32,
                    "computed from quarterly statements",
                    "computed",
                    confidence=0.88,
                    as_of="2026-03-31",
                    formula="gross_margin = gross_profit / revenue",
                    raw_inputs={"gross_profit": 320.0, "revenue": 1000.0},
                    source_periods=["2026-03-31", "2025-12-31"],
                    source_types=["sec_filing"],
                ),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertTrue(audit["period_alignment_warnings"])
        self.assertGreater(audit["period_alignment_penalty"], 0.0)
        self.assertGreater(audit["confidence_penalty"], 0.0)
        self.assertIn("Period alignment warning", rendered)
        self.assertIn("sequential comparison window", rendered)
        self.assertIn("not a true year-over-year comparison", rendered)

    def test_freshness_warnings_are_rendered_for_stale_market_and_expired_fundamentals(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "current_price": make_evidence_item(
                    "current_price",
                    864.01,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.99,
                    as_of="2026-06-04",
                ),
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    0.68,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.95,
                    as_of="2026-02-01",
                ),
            },
            diagnostics={"analysis_date": "2026-06-09"},
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["analysis_date"], "2026-06-09")
        self.assertEqual(audit["freshness"]["market_data"]["current_price"]["status"], "stale")
        self.assertEqual(audit["freshness"]["fundamental_data"]["gross_margin"]["status"], "expired")
        self.assertIn("⚠️ Market data freshness issue", rendered)
        self.assertIn("⚠️ Fundamental data freshness issue", rendered)
        self.assertIn("Data as of 2026-06-04 (3 business days stale)", rendered)
        self.assertIn("Data as of 2026-02-01 (128 days expired)", rendered)

    def test_portfolio_bundle_captures_position_context(self):
        bundle = build_portfolio_bundle(
            ResolvedAsset(ticker="CNDX", display_name="CNDX"),
            [
                {
                    "status": "long",
                    "symbol": "CNDX",
                    "market_value": 500,
                    "currency": "GBP",
                }
            ],
            "Existing long position in CNDX, market value about £500.",
        )

        self.assertIn("position_context", bundle.portfolio)
        self.assertIn("position_status", bundle.portfolio)
        self.assertEqual(bundle.portfolio["position_status"].value, "existing_position")
        self.assertEqual(bundle.asset.resolution, "existing_position")
        self.assertEqual(bundle.portfolio["position_context"].source_type, "inferred")
        self.assertEqual(bundle.portfolio["position_context"].source, "settings.toml")
        payload = bundle.to_json()
        self.assertIn('"resolution": "existing_position"', payload)
        self.assertIn("CNDX", payload)

    def test_position_status_biases_audit_template_selection(self):
        self.assertEqual(
            normalize_asset_type("equity", ["index", "stock"], position_status="existing_position"),
            "stock",
        )
        self.assertEqual(
            normalize_asset_type("equity", ["index", "stock"], position_status="new_candidate"),
            "index",
        )

    def test_index_audit_uses_benchmark_checks_not_sec_penalties(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NDX",
                display_name="Nasdaq 100",
                asset_type="index",
                asset_templates=("index",),
                exchange="INDEX",
                country="usa",
            ),
            quant={
                "current_price": make_evidence_item("current_price", 20000, "market data", "market_data", 0.95),
                "beta": make_evidence_item("beta", 1.0, "market data", "market_data", 0.9),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "index")
        self.assertTrue(audit["checklist"]["asset_type"] == "index")
        self.assertTrue(audit["asset_type_appropriate"])
        self.assertNotIn("SEC Item 1 business", audit["critical_missing"])
        self.assertNotIn("SEC Item 1A risk factors", audit["critical_missing"])
        self.assertNotIn("SEC Item 7 MD&A", audit["critical_missing"])
        self.assertIn("Index price trend", audit["critical_missing"])
        self.assertIn("Tradable proxy options", audit["critical_missing"])
        self.assertIn("Benchmark index", rendered)
        self.assertIn("Index price trend", rendered)

    def test_position_status_changes_audit_checklist_requirements(self):
        new_candidate_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                asset_type="stock",
                asset_templates=("stock",),
                resolution="new_candidate",
            ),
        )
        existing_position_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                asset_type="stock",
                asset_templates=("stock",),
                resolution="existing_position",
            ),
        )

        new_candidate_audit = build_evidence_audit(new_candidate_bundle)
        existing_position_audit = build_evidence_audit(existing_position_bundle)

        self.assertEqual(new_candidate_audit["checklist"]["position_status"], "new_candidate")
        self.assertEqual(existing_position_audit["checklist"]["position_status"], "existing_position")
        self.assertIn("entry timing", new_candidate_audit["checklist"]["required_metrics"])
        self.assertIn("position maintenance", existing_position_audit["checklist"]["required_metrics"])
        self.assertIn("exit risk", existing_position_audit["checklist"]["required_metrics"])
        self.assertNotEqual(
            new_candidate_audit["checklist"]["required_metrics"],
            existing_position_audit["checklist"]["required_metrics"],
        )

    def test_decision_context_resolver_distinguishes_position_status(self):
        existing = DecisionContextResolver(
            "NVDA",
            positions=[{"status": "long", "symbol": "NVDA"}],
            portfolio_scope={"scope": "declared_positions_only"},
        )
        new_candidate = DecisionContextResolver(
            "MU",
            positions=[{"status": "long", "symbol": "NVDA"}],
            portfolio_scope={"scope": "declared_positions_only"},
        )
        unknown = DecisionContextResolver(
            "MU",
            positions=[],
            portfolio_scope={"scope": "unknown"},
        )

        self.assertEqual(existing.resolve_position_status(), "existing_position")
        self.assertEqual(existing.allowed_action_labels(), ["HOLD", "HOLD_NO_ADD", "ADD", "TRIM", "EXIT_REVIEW"])
        self.assertEqual(new_candidate.resolve_position_status(), "new_candidate")
        self.assertEqual(new_candidate.allowed_action_labels(), ["BUY", "WAIT", "WATCHLIST", "DO_NOT_BUY"])
        self.assertEqual(unknown.resolve_position_status(), "unknown")
        self.assertEqual(unknown.allowed_action_labels(), ["WAIT", "WATCHLIST", "DO_NOT_BUY"])

    def test_memory_semis_audit_flags_cycle_specific_missing_items(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                sector="Technology",
                industry="Semiconductors",
            ),
            sec={
                "10k_risk_factors": make_evidence_item("10k_risk_factors", "risk text", "SEC EDGAR 10-K", "sec_filing", 0.9),
                "10k_mda": make_evidence_item("10k_mda", "mda text", "SEC EDGAR 10-K", "sec_filing", 0.9),
                "10q_mda": make_evidence_item("10q_mda", "quarterly md&a text", "SEC EDGAR 10-Q", "sec_filing", 0.9),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertFalse(audit["required_data_present"])
        self.assertEqual(audit["sec_extracted"], "partial")
        self.assertEqual(audit["sec_coverage_pct"], 60.0)
        self.assertEqual(audit["risk_coverage_status"], "partial")
        self.assertEqual(audit["business_coverage_status"], "missing")
        self.assertEqual(audit["mda_coverage_status"], "complete")
        self.assertIn("DRAM/NAND pricing data", audit["critical_missing"])
        self.assertIn("HBM supply / allocation data", audit["critical_missing"])
        self.assertIn("inventory trend", audit["critical_missing"])
        self.assertIn("customer concentration", audit["critical_missing"])
        self.assertIn("competitor supply response", audit["critical_missing"])
        self.assertIn("SEC Item 1 business", audit["critical_missing"])
        self.assertIn("SEC interim risk update / 10-Q Item 1A", audit["critical_missing"])
        self.assertIn("SEC extraction status: Partial (60.0% section coverage)", rendered)
        self.assertIn("SEC business coverage: Missing", rendered)
        self.assertIn("SEC risk coverage: Partial", rendered)
        self.assertIn("SEC MD&A coverage: Complete", rendered)
        self.assertIn("Decision confidence penalty", rendered)
        self.assertIn("Missing evidence (confidence only):", rendered)
        self.assertIn("Missing evidence should reduce confidence", rendered)

    def test_nvda_audit_avoids_dram_nand_wording(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NVDA",
                display_name="NVIDIA",
                sector="Technology",
                industry="Semiconductors",
            ),
            sec={
                "10k_risk_factors": make_evidence_item("10k_risk_factors", "risk text", "SEC EDGAR 10-K", "sec_filing", 0.9),
                "10k_mda": make_evidence_item("10k_mda", "mda text", "SEC EDGAR 10-K", "sec_filing", 0.9),
                "10q_mda": make_evidence_item("10q_mda", "quarterly md&a text", "SEC EDGAR 10-Q", "sec_filing", 0.9),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertNotIn("DRAM/NAND pricing data", audit["critical_missing"])
        self.assertIn("GPU supply / allocation data", audit["critical_missing"])
        self.assertNotIn("DRAM/NAND", rendered)
        self.assertIn("GPU supply / allocation data", rendered)

    def test_mu_audit_uses_sec_10k_and_10q(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                sector="Technology",
                industry="Semiconductors",
            ),
            sec={
                "10k_business": make_evidence_item("10k_business", "Micron designs and sells memory and storage products.", "SEC EDGAR 10-K", "sec_filing", 0.95),
                "10k_risk_factors": make_evidence_item("10k_risk_factors", "DRAM and NAND pricing are cyclical.", "SEC EDGAR 10-K", "sec_filing", 0.95),
                "10k_mda": make_evidence_item("10k_mda", "Management discussion covers margin and demand.", "SEC EDGAR 10-K", "sec_filing", 0.95),
                "10q_risk_update": make_evidence_item("10q_risk_update", "Quarterly risks include inventory and pricing pressure.", "SEC EDGAR 10-Q", "sec_filing", 0.95),
                "10q_mda": make_evidence_item("10q_mda", "Quarterly MD&A updates demand and margin trends.", "SEC EDGAR 10-Q", "sec_filing", 0.95),
            },
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "stock")
        self.assertEqual(bundle.sec["10q_risk_update"].source, "SEC EDGAR 10-Q")
        self.assertEqual(bundle.sec["10q_mda"].source, "SEC EDGAR 10-Q")
        self.assertEqual(
            audit["checklist"]["required_documents"],
            [
                {"name": "10-K", "sections": ["business", "risk_factors", "mda"]},
                {"name": "10-Q", "sections": ["risk_update", "mda"]},
            ],
        )
        self.assertEqual(audit["sec_extracted"], "complete")
        self.assertEqual(audit["business_coverage_status"], "complete")
        self.assertEqual(audit["risk_coverage_status"], "complete")
        self.assertEqual(audit["mda_coverage_status"], "complete")
        self.assertIn("SEC extraction status: Complete (100.0% section coverage)", rendered)
        self.assertIn("SEC business coverage: Complete", rendered)
        self.assertIn("SEC risk coverage: Complete", rendered)
        self.assertIn("SEC MD&A coverage: Complete", rendered)

    def test_generic_stock_audit_uses_neutral_label(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="ABC",
                display_name="Example Corp",
                asset_type="stock",
                country="Canada",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["regulatory_label"], "Listed operating company")
        self.assertNotIn("US-listed operating company", rendered)
        self.assertIn("Regulatory frame: Listed operating company", rendered)

    def test_generic_stock_audit_does_not_pick_up_sector_modules(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="ABC",
                display_name="Example Corp",
                asset_type="stock",
                country="Canada",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["active_modules"], [])
        self.assertEqual(audit["checklist"]["modules"], [])
        self.assertEqual(audit["checklist"]["required_evidence"]["module_items"], [])
        self.assertNotIn("DRAM/NAND pricing data", audit["critical_missing"])
        self.assertNotIn("HBM supply / allocation data", audit["critical_missing"])
        self.assertNotIn("export control / licensing constraints", audit["critical_missing"])
        self.assertIn("Active evidence modules: N/A", rendered)

    def test_generic_stock_audit_ignores_keyword_only_sector_module_text(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="ABC",
                display_name="Example Corp",
                asset_type="stock",
                sector="Technology",
                industry="Software",
            ),
            qual={
                "description": make_evidence_item(
                    "description",
                    "A subscription platform with strong customer concentration and a backlog-driven sales model.",
                    "company profile",
                    "company_ir",
                    0.9,
                )
            },
            sec={
                "10k_business": make_evidence_item(
                    "10k_business",
                    "The business references order book growth, backlog execution, supply chain resilience, and user retention.",
                    "SEC EDGAR 10-K",
                    "sec_filing",
                    0.9,
                )
            },
        )

        audit = build_evidence_audit(bundle)

        self.assertEqual(audit["active_modules"], [])
        self.assertEqual(audit["checklist"]["modules"], [])
        self.assertEqual(audit["checklist"]["required_evidence"]["module_items"], [])
        self.assertNotIn("user retention / engagement", audit["critical_missing"])
        self.assertNotIn("platform monetization", audit["critical_missing"])
        self.assertNotIn("order book / backlog", audit["critical_missing"])
        self.assertNotIn("customer concentration", audit["critical_missing"])
        self.assertNotIn("HBM supply / allocation data", audit["critical_missing"])

    def test_hk_stock_audit_uses_hk_template(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="0700.HK",
                display_name="Tencent",
                asset_type="hk_stock",
                exchange="HKEX",
                country="Hong Kong",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "hk_stock")
        self.assertIsNone(audit["sec_extracted"])
        self.assertIn("HKEX annual report", audit["critical_missing"])
        self.assertNotIn("SEC Item 1A risk factors", audit["critical_missing"])
        self.assertIn("Regulatory frame: HK-listed operating company", rendered)
        self.assertIn("SEC extraction status: N/A", rendered)

    def test_etf_audit_uses_fund_template(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="CNDX",
                display_name="iShares NASDAQ 100 UCITS ETF",
                asset_type="etf",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "etf")
        self.assertIsNone(audit["sec_extracted"])
        self.assertIn("prospectus / factsheet", audit["critical_missing"])
        self.assertIn("expense ratio", audit["critical_missing"])
        self.assertNotIn("SEC Item 1A risk factors", audit["critical_missing"])
        self.assertIn("Regulatory frame: Exchange-traded fund", rendered)

    def test_adr_audit_uses_foreign_issuer_template(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="BABA",
                display_name="Alibaba Group",
                asset_type="adr",
                exchange="NYQ",
                country="China",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "adr")
        self.assertIn("Foreign issuer annual report / 20-F", audit["critical_missing"])
        self.assertIn("20-F risk factors", audit["critical_missing"])
        self.assertIn("Regulatory frame: ADR / foreign issuer", rendered)
        self.assertNotIn("SEC Item 1A risk factors", audit["critical_missing"])

    def test_uk_bank_audit_uses_bank_template(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NWG.L",
                display_name="NatWest Group",
                asset_type="uk_bank",
                asset_templates=("uk_bank", "uk_stock"),
                exchange="LSE",
                country="United Kingdom",
                currency="GBP",
            ),
        )

        audit = build_evidence_audit(bundle)
        rendered = render_evidence_audit(audit)

        self.assertEqual(audit["audit_template"], "uk_bank")
        self.assertEqual(audit["regulatory_label"], "UK bank / prudential regime")
        self.assertIn("RoTE / ROE", audit["critical_missing"])
        self.assertIn("CET1 ratio", audit["critical_missing"])
        self.assertIn("Pillar 3 capital disclosures", audit["critical_missing"])
        self.assertIn("Regulatory frame: UK bank / prudential regime", rendered)
        self.assertIn("Primary source frame: UK annual report / interim report / RNS / Pillar 3", rendered)
        self.assertIn("Checklist used: annual report, interim report / results, Pillar 3 report, RNS / announcement", rendered)
        self.assertIn("SEC extraction status: N/A", rendered)

    def test_multi_template_asset_routing_prefers_bank_checklist(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NWG.L",
                display_name="NatWest Group",
                asset_type="uk_stock",
                asset_templates=("uk_bank", "uk_stock"),
            ),
        )

        audit = build_evidence_audit(bundle)

        self.assertEqual(audit["audit_template"], "uk_bank")
        self.assertEqual(audit["asset_templates"], ["uk_bank", "uk_stock"])
        self.assertEqual(audit["primary_source_frame"], "UK annual report / interim report / RNS / Pillar 3")

    def test_uk_bank_audit_recognizes_primary_source_documents(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NWG.L",
                display_name="NatWest Group",
                asset_type="uk_bank",
                exchange="LSE",
                country="United Kingdom",
                currency="GBP",
            ),
            sec={
                "annual_report_metadata": make_evidence_item("annual_report_metadata", {"available": True}, "NatWest IR", "company_ir", 0.99),
                "annual_report_business": make_evidence_item("annual_report_business", "Retail and Commercial business model.", "Annual Report", "company_ir", 0.95),
                "annual_report_risk_factors": make_evidence_item("annual_report_risk_factors", "Principal risks include credit risk.", "Annual Report", "company_ir", 0.95),
                "annual_report_mda": make_evidence_item("annual_report_mda", "Financial review highlights ROTE and CET1.", "Annual Report", "company_ir", 0.95),
                "results_metadata": make_evidence_item("results_metadata", {"available": True}, "NatWest IR", "company_ir", 0.99),
                "results_highlights": make_evidence_item("results_highlights", "ROTE 19.2%, CET1 14.0%.", "Results", "company_ir", 0.95),
                "pillar3_metadata": make_evidence_item("pillar3_metadata", {"available": True}, "NatWest IR", "company_ir", 0.99),
                "pillar3_capital": make_evidence_item("pillar3_capital", "CET1 ratio and RWA metrics.", "Pillar 3", "company_ir", 0.95),
                "pillar3_liquidity": make_evidence_item("pillar3_liquidity", "LCR and NSFR metrics.", "Pillar 3", "company_ir", 0.95),
                "pillar3_risk": make_evidence_item("pillar3_risk", "Credit and market risk disclosures.", "Pillar 3", "company_ir", 0.95),
                "rns_metadata": make_evidence_item("rns_metadata", {"available": True}, "NatWest IR", "company_ir", 0.99),
                "rns_announcement": make_evidence_item("rns_announcement", "Latest results announcement.", "RNS", "company_ir", 0.95),
            },
        )

        audit = build_evidence_audit(bundle)

        self.assertEqual(audit["audit_template"], "uk_bank")
        self.assertEqual(bundle.sec["annual_report_business"].source, "Annual Report")
        self.assertLess(len(audit["critical_missing"]), 6)
        self.assertIn("UK bank / prudential regime", audit["regulatory_label"])
        self.assertGreater(audit["sec_coverage_pct"], 0)

    def test_checklist_differs_by_asset_type(self):
        uk_bank_audit = build_evidence_audit(
            EvidenceBundle(
                asset=ResolvedAsset(
                    ticker="NWG.L",
                    display_name="NatWest Group",
                    asset_type="uk_bank",
                    exchange="LSE",
                    country="United Kingdom",
                    currency="GBP",
                ),
            )
        )
        etf_audit = build_evidence_audit(
            EvidenceBundle(
                asset=ResolvedAsset(
                    ticker="CNDX",
                    display_name="iShares NASDAQ 100 UCITS ETF",
                    asset_type="etf",
                ),
            )
        )

        self.assertEqual(uk_bank_audit["checklist"]["asset_type"], "uk_bank")
        self.assertEqual(etf_audit["checklist"]["asset_type"], "etf")
        self.assertNotEqual(
            uk_bank_audit["checklist"]["required_documents"],
            etf_audit["checklist"]["required_documents"],
        )
        self.assertIn("Pillar 3 report", render_evidence_audit(uk_bank_audit))
        self.assertIn("factsheet / prospectus", render_evidence_audit(etf_audit))

    def test_mu_audit_builds_checklist_from_active_modules(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                sector="Technology",
                industry="Semiconductors",
            ),
        )

        audit = build_evidence_audit(bundle)

        self.assertEqual(
            [module["name"] for module in audit["checklist"]["modules"]],
            [
                "commodity_pricing_exposed",
                "customer_concentration_sensitive",
                "inventory_cycle_sensitive",
                "supply_chain_sensitive",
            ],
        )
        self.assertNotIn("platform_moat", [module["name"] for module in audit["checklist"]["modules"]])
        self.assertIn("DRAM/NAND pricing data", [item["label"] for item in audit["checklist"]["required_evidence"]["module_items"]])
        self.assertIn("HBM supply / allocation data", [item["label"] for item in audit["checklist"]["required_evidence"]["module_items"]])
        self.assertNotIn("GPU supply / allocation data", [item["label"] for item in audit["checklist"]["required_evidence"]["module_items"]])
        self.assertNotIn("export control / licensing constraints", [item["label"] for item in audit["checklist"]["required_evidence"]["module_items"]])

    def test_mu_audit_excludes_irrelevant_module_items(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                sector="Technology",
                industry="Semiconductors",
            ),
        )

        audit = build_evidence_audit(bundle)
        module_item_labels = [item["label"] for item in audit["checklist"]["required_evidence"]["module_items"]]

        self.assertIn("DRAM/NAND pricing data", module_item_labels)
        self.assertIn("HBM supply / allocation data", module_item_labels)
        self.assertNotIn("user retention / engagement", module_item_labels)
        self.assertNotIn("platform monetization", module_item_labels)
        self.assertNotIn("order book / backlog", module_item_labels)
        self.assertNotIn("customer capex cycle", module_item_labels)
        self.assertNotIn("export control / licensing constraints", module_item_labels)
        self.assertNotIn("platform monetization", module_item_labels)

    def test_qual_bundle_conversion_accepts_yfinance_info(self):
        qual_bundle = QualEvidenceBundle(
            company={
                "name": "Micron Technology",
                "description": "Memory and storage company.",
                "sector": "Technology",
                "industry": "Semiconductors",
                "country": "USA",
                "website": "https://www.micron.com",
                "employees": 50000,
            },
            management=[],
            holders={"institutional": [], "insider_pct": None, "inst_pct": None},
            news=[],
            filing_metadata={"10-K": {"available": False}, "10-Q": {"available": False}},
            source_links={},
            extracted_sections={"10-K": {"business": "", "risk_factors": "", "mda": ""}, "10-Q": {"risk_update": "", "mda": ""}},
            extraction_diagnostics={"10-K": {}, "10-Q": {}},
            evidence_quality_scores={},
        )

        bundle = qual_bundle.to_evidence_bundle("MU", {"quoteType": "EQUITY", "exchange": "NYQ", "country": "USA"})
        audit = build_evidence_audit(bundle)

        self.assertEqual(bundle.asset.ticker, "MU")
        self.assertEqual(bundle.asset.asset_type, "semiconductor_memory_cyclical")
        self.assertIn("company_name", bundle.qual)
        self.assertEqual(
            [doc["name"] for doc in audit["checklist"]["required_documents"]],
            ["10-K", "10-Q"],
        )
        self.assertIn("SEC Item 1A risk factors", audit["critical_missing"])
        self.assertIn("SEC interim MD&A / 10-Q Item 2", audit["critical_missing"])
        self.assertIn("HBM supply / allocation data", audit["critical_missing"])


if __name__ == "__main__":
    unittest.main()
