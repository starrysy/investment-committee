import unittest

from committee.evidence import EvidenceBundle, FundamentalEvidenceBuilder, ResolvedAsset, make_evidence_item, summarize_fundamental_source_quality


def _full_semiconductor_quant() -> dict[str, object]:
    return {
        "revenue_ttm": make_evidence_item("revenue_ttm", 1000, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "revenue_growth": make_evidence_item("revenue_growth", 0.12, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "gross_margin": make_evidence_item("gross_margin", 0.68, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "operating_margin": make_evidence_item("operating_margin", 0.31, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "net_margin": make_evidence_item("net_margin", 0.25, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "dividend_yield": make_evidence_item("dividend_yield", 0.0, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "trailing_eps": make_evidence_item("trailing_eps", 5.4, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "free_cash_flow": make_evidence_item("free_cash_flow", 850, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "capex": make_evidence_item("capex", 120, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "cash": make_evidence_item("cash", 500, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "debt": make_evidence_item("debt", 75, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "shares_outstanding": make_evidence_item("shares_outstanding", 2450, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "share_dilution": make_evidence_item("share_dilution", 0.03, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "inventory": make_evidence_item("inventory", 180, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
        "customer_concentration": make_evidence_item(
            "customer_concentration",
            "Top 5 customers represent 62% of revenue",
            "Company IR",
            "company_ir",
            confidence=0.92,
        ),
        "segment_revenue": make_evidence_item(
            "segment_revenue",
            {"data_center": 700, "gaming": 300},
            "Company IR",
            "company_ir",
            confidence=0.92,
        ),
        "segment_margin": make_evidence_item(
            "segment_margin",
            {"data_center": 0.45},
            "Company IR",
            "company_ir",
            confidence=0.92,
        ),
    }


class FundamentalEvidenceBuilderTests(unittest.TestCase):
    def test_builder_prefers_primary_sources_and_tracks_missing_drivers(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                )
            },
            sec={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1100,
                    "SEC EDGAR 10-K",
                    "sec_filing",
                    confidence=0.99,
                    as_of="2026-05-30",
                ),
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    "68%",
                    "Company IR",
                    "company_ir",
                    confidence=0.95,
                    as_of="2026-05-30",
                ),
            },
        )

        self.assertIsNotNone(bundle.fundamental)
        self.assertEqual(bundle.fundamental.metrics["revenue_history"].source_type, "sec_filing")
        self.assertEqual(bundle.get("fundamental", "revenue_history").source_type, "sec_filing")

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.ticker, "NVDA")
        self.assertEqual(evidence.metrics["revenue_history"].source_type, "sec_filing")
        self.assertEqual(evidence.metrics["gross_margin"].source_type, "company_ir")
        self.assertEqual(evidence.metrics["gross_margin"].source_name, "Company IR")
        self.assertIn("customer_concentration", evidence.missing_drivers)
        self.assertGreaterEqual(evidence.completeness_score, 0.1)

    def test_builder_marks_single_source_forward_eps_suspect_and_counts_sources(self):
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

        evidence = FundamentalEvidenceBuilder(bundle).build()
        metric = evidence.metrics["eps_history"]

        self.assertEqual(metric.source_count, 1)
        self.assertEqual(metric.validation_status, "suspect")
        self.assertIn("forward EPS requires 2+ independent sources", metric.warnings)

    def test_builder_marks_out_of_range_margin_invalid(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    180.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["gross_margin"]
        self.assertEqual(metric.validation_status, "invalid")
        self.assertIn("margin outside the -100% to +100% range", metric.warnings)

    def test_builder_attaches_root_cause_to_mismatched_period_margin(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    180.0,
                    "computed from SEC EDGAR 10-Q",
                    "computed",
                    confidence=0.88,
                    as_of="2026-06-06",
                    formula="gross_margin = gross_profit / revenue",
                    raw_inputs={"gross_profit": 1800.0, "revenue": 1000.0},
                    source_periods=["2026-03-31", "latest"],
                    source_types=["sec_filing"],
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()
        metric = evidence.metrics["gross_margin"]

        self.assertEqual(metric.validation_status, "invalid")
        self.assertEqual(metric.diagnostic_category, "period mismatch")
        self.assertIn("multiple periods", metric.diagnostic_reason or "")

    def test_builder_disables_decisive_claims_when_a_core_metric_is_invalid(self):
        quant = _full_semiconductor_quant()
        quant["gross_margin"] = make_evidence_item("gross_margin", 180.0, "SEC EDGAR 10-K", "sec_filing", confidence=0.95)
        bundle = EvidenceBundle(asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"), quant=quant)

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertGreater(evidence.completeness_score, 0.85)
        self.assertEqual(evidence.metrics["gross_margin"].validation_status, "invalid")
        self.assertFalse(evidence.decisive_claims_allowed)

    def test_builder_disables_decisive_claims_when_all_core_metrics_are_yfinance_only(self):
        quant = {
            key: make_evidence_item(value.key, value.value, "yfinance snapshot", "yfinance", confidence=0.9)
            for key, value in _full_semiconductor_quant().items()
        }
        bundle = EvidenceBundle(asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"), quant=quant)

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertLessEqual(evidence.completeness_score, 0.65)
        self.assertFalse(any(metric.is_primary_source for metric in evidence.metrics.values()))
        self.assertFalse(evidence.decisive_claims_allowed)

    def test_builder_caps_action_strength_when_primary_share_is_low_but_completeness_is_high(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            sec={
                "revenue_ttm": make_evidence_item("revenue_ttm", 1000, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
                "customer_concentration": make_evidence_item(
                    "customer_concentration",
                    "Top 5 customers represent 62% of revenue",
                    "Company IR",
                    "company_ir",
                    confidence=0.92,
                ),
                "segment_revenue": make_evidence_item(
                    "segment_revenue",
                    {"data_center": 700, "gaming": 300},
                    "Company IR",
                    "company_ir",
                    confidence=0.92,
                ),
                "segment_margin": make_evidence_item(
                    "segment_margin",
                    {"data_center": 0.45},
                    "Company IR",
                    "company_ir",
                    confidence=0.92,
                ),
            },
            quant={
                "revenue_growth": make_evidence_item("revenue_growth", 0.12, "yfinance snapshot", "yfinance", confidence=0.9),
                "gross_margin": make_evidence_item("gross_margin", 0.68, "yfinance snapshot", "yfinance", confidence=0.9),
                "operating_margin": make_evidence_item("operating_margin", 0.31, "yfinance snapshot", "yfinance", confidence=0.9),
                "net_margin": make_evidence_item("net_margin", 0.25, "yfinance snapshot", "yfinance", confidence=0.9),
                "dividend_yield": make_evidence_item("dividend_yield", 0.0, "yfinance snapshot", "yfinance", confidence=0.9),
                "trailing_eps": make_evidence_item("trailing_eps", 5.4, "yfinance snapshot", "yfinance", confidence=0.9),
                "free_cash_flow": make_evidence_item("free_cash_flow", 850, "yfinance snapshot", "yfinance", confidence=0.9),
                "capex": make_evidence_item("capex", 120, "yfinance snapshot", "yfinance", confidence=0.9),
                "cash": make_evidence_item("cash", 500, "yfinance snapshot", "yfinance", confidence=0.9),
                "debt": make_evidence_item("debt", 75, "yfinance snapshot", "yfinance", confidence=0.9),
                "shares_outstanding": make_evidence_item("shares_outstanding", 2450, "yfinance snapshot", "yfinance", confidence=0.9),
                "share_dilution": make_evidence_item("share_dilution", 0.03, "yfinance snapshot", "yfinance", confidence=0.9),
                "inventory": make_evidence_item("inventory", 180, "yfinance snapshot", "yfinance", confidence=0.9),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()
        source_quality = summarize_fundamental_source_quality(evidence)

        self.assertLess(source_quality["primary_share"], 0.5)
        self.assertEqual(evidence.completeness_score, 0.74)
        self.assertFalse(evidence.decisive_claims_allowed)
        self.assertEqual(evidence.action_strength_cap, "starter_only")
        self.assertIn("secondary or computed data", source_quality["warning"])

    def test_builder_marks_out_of_range_segment_margin_invalid(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "segment_margin": make_evidence_item(
                    "segment_margin",
                    {"data_center": 1.45, "gaming": 0.32},
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        parent_metric = evidence.metrics["segment_margin"]
        child_metric = evidence.segment_metrics["segment_margin"][0]
        self.assertEqual(parent_metric.validation_status, "invalid")
        self.assertEqual(child_metric.validation_status, "invalid")
        self.assertIn("margin outside the -100% to +100% range", parent_metric.warnings)
        self.assertIn("segment-level metric invalid", child_metric.warnings)

    def test_builder_marks_high_dividend_yield_suspect_or_invalid_for_non_primary_sources(self):
        suspect_bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "dividend_yield": make_evidence_item(
                    "dividend_yield",
                    18.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                ),
            },
        )
        suspect_evidence = FundamentalEvidenceBuilder(suspect_bundle).build()
        suspect_metric = suspect_evidence.metrics["dividend_yield"]

        invalid_bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "dividend_yield": make_evidence_item(
                    "dividend_yield",
                    27.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                    as_of="2026-06-06",
                ),
            },
        )
        invalid_evidence = FundamentalEvidenceBuilder(invalid_bundle).build()
        invalid_metric = invalid_evidence.metrics["dividend_yield"]

        primary_bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            sec={
                "dividend_yield": make_evidence_item(
                    "dividend_yield",
                    27.0,
                    "Annual Report",
                    "company_ir",
                    confidence=0.95,
                    as_of="2026-06-06",
                ),
            },
        )
        primary_evidence = FundamentalEvidenceBuilder(primary_bundle).build()
        primary_metric = primary_evidence.metrics["dividend_yield"]

        self.assertEqual(suspect_metric.validation_status, "suspect")
        self.assertIn("dividend yield above 15% should be treated as suspect", suspect_metric.warnings)
        self.assertEqual(invalid_metric.validation_status, "invalid")
        self.assertIn("dividend yield above 25% should be treated as invalid", invalid_metric.warnings)
        self.assertEqual(primary_metric.validation_status, "valid")
        self.assertEqual(primary_metric.warnings, [])

    def test_builder_exposes_fundamental_completeness_score_alias(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000,
                    "yfinance financial statements",
                    "yfinance",
                    confidence=0.92,
                    as_of="2026-06-06",
                )
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()
        payload = evidence.to_dict()

        self.assertEqual(evidence.fundamental_completeness_score, evidence.completeness_score)
        self.assertEqual(payload["fundamental_completeness_score"], evidence.completeness_score)

    def test_builder_scores_same_field_set_lower_when_sources_are_secondary_only(self):
        primary_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NVDA",
                display_name="NVIDIA",
                asset_type="semiconductor_ai_accelerator_platform",
            ),
            quant=_full_semiconductor_quant(),
        )
        secondary_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NVDA",
                display_name="NVIDIA",
                asset_type="semiconductor_ai_accelerator_platform",
            ),
            quant={
                key: make_evidence_item(
                    value.key,
                    value.value,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.9,
                )
                for key, value in _full_semiconductor_quant().items()
            },
        )

        primary = FundamentalEvidenceBuilder(primary_bundle).build()
        secondary = FundamentalEvidenceBuilder(secondary_bundle).build()

        self.assertEqual(primary.completeness_score, 1.0)
        self.assertLess(secondary.completeness_score, primary.completeness_score)
        self.assertLessEqual(secondary.completeness_score, 0.65)
        self.assertFalse(secondary.decisive_claims_allowed)

    def test_builder_weights_nvda_core_drivers_more_than_raw_field_count(self):
        with_core_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NVDA",
                display_name="NVIDIA",
                asset_type="semiconductor_ai_accelerator_platform",
            ),
            quant=_full_semiconductor_quant(),
        )
        without_core_quant = {
            key: value
            for key, value in _full_semiconductor_quant().items()
            if key not in {"customer_concentration", "segment_revenue", "segment_margin"}
        }
        without_core_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="NVDA",
                display_name="NVIDIA",
                asset_type="semiconductor_ai_accelerator_platform",
            ),
            quant=without_core_quant,
        )

        with_core = FundamentalEvidenceBuilder(with_core_bundle).build()
        without_core = FundamentalEvidenceBuilder(without_core_bundle).build()

        self.assertEqual(with_core.completeness_score, 1.0)
        self.assertLess(without_core.completeness_score, 0.7)
        self.assertGreater(with_core.completeness_score - without_core.completeness_score, 0.25)
        self.assertIn("customer_concentration", without_core.missing_drivers)
        self.assertIn("segment_revenue", without_core.missing_drivers)
        self.assertIn("segment_margin", without_core.missing_drivers)

    def test_builder_weights_mu_core_drivers_more_than_raw_field_count(self):
        base_quant = _full_semiconductor_quant()
        with_core_quant = {
            **base_quant,
            "hbm_share": make_evidence_item(
                "hbm_share",
                0.42,
                "SEC EDGAR 10-K",
                "sec_filing",
                confidence=0.95,
            ),
            "inventory_cycle": make_evidence_item(
                "inventory_cycle",
                112,
                "SEC EDGAR 10-K",
                "sec_filing",
                confidence=0.95,
            ),
            "normalized_eps": make_evidence_item(
                "normalized_eps",
                5.15,
                "SEC EDGAR 10-K",
                "sec_filing",
                confidence=0.95,
            ),
        }
        without_core_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                asset_type="semiconductor_memory_cyclical",
            ),
            quant=base_quant,
        )
        with_core_bundle = EvidenceBundle(
            asset=ResolvedAsset(
                ticker="MU",
                display_name="Micron Technology",
                asset_type="semiconductor_memory_cyclical",
            ),
            quant=with_core_quant,
        )

        without_core = FundamentalEvidenceBuilder(without_core_bundle).build()
        with_core = FundamentalEvidenceBuilder(with_core_bundle).build()

        self.assertEqual(with_core.completeness_score, 1.0)
        self.assertLess(without_core.completeness_score, 0.7)
        self.assertGreater(with_core.completeness_score - without_core.completeness_score, 0.25)
        self.assertIn("hbm_share", without_core.missing_drivers)
        self.assertIn("inventory_cycle", without_core.missing_drivers)
        self.assertIn("normalized_eps", without_core.missing_drivers)

    def test_builder_preserves_sec_10q_source_tags(self):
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
            },
            sec={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1100,
                    "SEC EDGAR 10-Q",
                    "sec_filing",
                    confidence=0.98,
                    as_of="2026-05-31",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.metrics["revenue_history"].source_type, "sec_filing")
        self.assertEqual(evidence.metrics["revenue_history"].source_name, "SEC EDGAR 10-Q")

    def test_builder_preserves_annual_report_source_tags(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NWG.L", display_name="NatWest Group"),
            sec={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1200,
                    "Annual Report",
                    "company_ir",
                    confidence=0.96,
                    as_of="2025-12-31",
                ),
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    0.35,
                    "Annual Report",
                    "company_ir",
                    confidence=0.95,
                    as_of="2025-12-31",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.metrics["revenue_history"].source_type, "company_ir")
        self.assertEqual(evidence.metrics["revenue_history"].source_name, "Annual Report")
        self.assertEqual(evidence.metrics["gross_margin"].source_type, "company_ir")
        self.assertEqual(evidence.metrics["gross_margin"].source_name, "Annual Report")
        self.assertTrue(evidence.metrics["revenue_history"].is_primary_source)

    def test_builder_preserves_yfinance_source_tags(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1200,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.96,
                    as_of="2026-05-30",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["revenue_history"]
        self.assertEqual(metric.source_type, "yfinance")
        self.assertEqual(metric.source_name, "yfinance snapshot")
        self.assertFalse(metric.is_primary_source)

    def test_builder_exposes_fundamental_completeness_score(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1200,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.96,
                    as_of="2026-05-30",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.fundamental_completeness_score, evidence.completeness_score)
        self.assertGreater(evidence.fundamental_completeness_score, 0.0)

    def test_builder_exposes_missing_fundamental_drivers(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1200,
                    "SEC EDGAR 10-K",
                    "sec_filing",
                    confidence=0.96,
                    as_of="2026-05-30",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.missing_fundamental_drivers, evidence.missing_drivers)
        self.assertEqual(
            evidence.to_dict()["missing_fundamental_drivers"],
            evidence.missing_drivers,
        )

    def test_builder_preserves_inferred_source_tags_for_gross_margin(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            sec={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    0.71,
                    "analyst model",
                    "inferred",
                    confidence=0.62,
                    as_of="2026-05-30",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["gross_margin"]
        self.assertEqual(metric.source_type, "inferred")
        self.assertEqual(metric.source_name, "analyst model")
        self.assertFalse(metric.is_primary_source)
        self.assertIn("non-primary source", metric.warnings)

    def test_builder_disables_decisive_claims_when_customer_concentration_missing(self):
        quant = {
            "revenue_ttm": make_evidence_item("revenue_ttm", 1000, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "revenue_growth": make_evidence_item("revenue_growth", 0.12, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "gross_margin": make_evidence_item("gross_margin", 0.68, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "operating_margin": make_evidence_item("operating_margin", 0.31, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "net_margin": make_evidence_item("net_margin", 0.25, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "dividend_yield": make_evidence_item("dividend_yield", 0.0, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "trailing_eps": make_evidence_item("trailing_eps", 5.4, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "free_cash_flow": make_evidence_item("free_cash_flow", 850, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "capex": make_evidence_item("capex", 120, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "cash": make_evidence_item("cash", 500, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "debt": make_evidence_item("debt", 75, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "shares_outstanding": make_evidence_item("shares_outstanding", 2450, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "share_dilution": make_evidence_item("share_dilution", 0.03, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "inventory": make_evidence_item("inventory", 180, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
            "segment_revenue": make_evidence_item(
                "segment_revenue",
                {"data_center": 700, "gaming": 300},
                "Company IR",
                "company_ir",
                confidence=0.92,
            ),
            "segment_margin": make_evidence_item(
                "segment_margin",
                {"data_center": 0.45},
                "Company IR",
                "company_ir",
                confidence=0.92,
            ),
        }
        bundle = EvidenceBundle(asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"), quant=quant)

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertLessEqual(evidence.completeness_score, 0.74)
        self.assertFalse(evidence.decisive_claims_allowed)
        self.assertIn("customer_concentration", evidence.missing_drivers)
        self.assertIn("share_dilution", evidence.metrics)
        self.assertIn("segment_revenue", evidence.segment_metrics)
        self.assertGreaterEqual(len(evidence.segment_metrics["segment_revenue"]), 2)

    def test_builder_preserves_inferred_source_tags_for_customer_concentration(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item("revenue_ttm", 1000, "SEC EDGAR 10-K", "sec_filing", confidence=0.95),
                "customer_concentration": make_evidence_item(
                    "customer_concentration",
                    "Estimated top 5 customers represent 62% of revenue",
                    "Internal estimate",
                    "inferred",
                    confidence=0.4,
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.metrics["customer_concentration"].source_type, "inferred")
        self.assertEqual(evidence.metrics["customer_concentration"].source_name, "Internal estimate")
        self.assertFalse(evidence.metrics["customer_concentration"].is_primary_source)
        self.assertIn("non-primary source", evidence.metrics["customer_concentration"].warnings)

    def test_builder_exposes_fundamental_completeness_score_alias_for_quant_bundle(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item("revenue_ttm", 1000, "yfinance snapshot", "yfinance", confidence=0.9),
                "gross_margin": make_evidence_item("gross_margin", 0.68, "yfinance snapshot", "yfinance", confidence=0.9),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        self.assertEqual(evidence.fundamental_completeness_score, evidence.completeness_score)
        self.assertEqual(
            bundle.to_dict()["fundamental"]["fundamental_completeness_score"],
            evidence.completeness_score,
        )

    def test_builder_preserves_10q_source_tags(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            sec={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1200,
                    "SEC EDGAR 10-Q",
                    "sec_filing",
                    confidence=0.97,
                    as_of="2026-05-01",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["revenue_history"]
        self.assertEqual(metric.source_name, "SEC EDGAR 10-Q")
        self.assertEqual(metric.source_type, "sec_filing")
        self.assertTrue(metric.is_primary_source)

    def test_builder_preserves_annual_report_source_tags_for_uk_bank(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NWG.L", display_name="NatWest Group"),
            sec={
                "gross_margin": make_evidence_item(
                    "gross_margin",
                    "54%",
                    "Annual Report",
                    "company_ir",
                    confidence=0.96,
                    as_of="2026-03-31",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["gross_margin"]
        self.assertEqual(metric.source_name, "Annual Report")
        self.assertEqual(metric.source_type, "company_ir")
        self.assertTrue(metric.is_primary_source)

    def test_builder_preserves_yfinance_source_tags_for_revenue_history(self):
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "revenue_ttm": make_evidence_item(
                    "revenue_ttm",
                    1000,
                    "yfinance financial statements",
                    "yfinance",
                    confidence=0.92,
                    as_of="2026-06-06",
                ),
            },
        )

        evidence = FundamentalEvidenceBuilder(bundle).build()

        metric = evidence.metrics["revenue_history"]
        self.assertEqual(metric.source_name, "yfinance financial statements")
        self.assertEqual(metric.source_type, "yfinance")
        self.assertFalse(metric.is_primary_source)

if __name__ == "__main__":
    unittest.main()
