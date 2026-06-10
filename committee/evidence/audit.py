from __future__ import annotations

from typing import Any

from committee.asset_routing import resolve_asset_template
from committee.evidence.freshness import _analysis_date, _collect_freshness
from committee.evidence.models import (
    DecisionContextResolver,
    EvidenceAuditTemplate,
    EvidenceBundle,
    EvidenceChecklistModule,
    EvidenceItem,
    ResolvedAsset,
    _collect_period_alignment_warnings,
    _item_has_value,
    make_evidence_item,
    normalize_asset_type,
    summarize_fundamental_source_quality,
)

_EVIDENCE_CHECKLIST_MODULES: tuple[EvidenceChecklistModule, ...] = (
    EvidenceChecklistModule(
        name="consumer_platform",
        label="Consumer platform",
        keywords=("user retention", "daily active users", "monthly active users", "network effect", "subscription"),
        missing_items=(
            ("user retention / engagement", ("user retention", "engagement", "daily active users", "monthly active users")),
            ("platform monetization", ("monetization", "arpu", "subscription revenue", "gross bookings")),
        ),
    ),
    EvidenceChecklistModule(
        name="capital_equipment_supplier",
        label="Capital equipment supplier",
        keywords=("capital equipment", "equipment supplier", "order book", "backlog", "tooling"),
        missing_items=(
            ("order book / backlog", ("order book", "backlog", "bookings")),
            ("customer capex cycle", ("capex", "customer capex", "spending cycle")),
        ),
    ),
)


def build_portfolio_bundle(
    asset: ResolvedAsset,
    positions: list[dict[str, Any]] | None,
    position_context: str = "",
    current_position: dict[str, Any] | None = None,
    portfolio_scope: dict[str, Any] | None = None,
) -> EvidenceBundle:
    portfolio: dict[str, EvidenceItem] = {}
    resolver = DecisionContextResolver(
        asset.ticker,
        positions=positions,
        current_position=current_position,
        portfolio_scope=portfolio_scope,
    )
    decision_context = resolver.to_dict()
    asset.resolution = decision_context["position_status"]
    portfolio["position_status"] = make_evidence_item(
        "position_status",
        decision_context["position_status"],
        "decision_context_resolver",
        "inferred",
        confidence=1.0,
    )
    if position_context:
        portfolio["position_context"] = make_evidence_item(
            "position_context",
            position_context,
            "settings.toml",
            "inferred",
            confidence=1.0,
        )

    if positions:
        for index, position in enumerate(positions):
            symbol = str(position.get("symbol", f"position_{index}")).strip().upper()
            key = f"position_{index}_{symbol}" if symbol else f"position_{index}"
            portfolio[key] = make_evidence_item(
                key,
                position,
                "settings.toml",
                "inferred",
                confidence=1.0,
            )

    diagnostics = {
        "portfolio": {
            "position_count": len(positions or []) + (1 if current_position else 0),
            "has_context": bool(position_context or current_position or positions),
        },
        "decision_context": decision_context,
    }
    return EvidenceBundle(asset=asset, portfolio=portfolio, diagnostics=diagnostics)


def _coverage_status(present: int, total: int) -> str | None:
    if total <= 0:
        return None
    if present <= 0:
        return "missing"
    if present >= total:
        return "complete"
    if present >= max(4, total - 1):
        return "sufficient"
    return "partial"


def _active_evidence_modules(
    audit_template: EvidenceAuditTemplate,
    routed_template: str,
    metadata_blob: str,
) -> list[EvidenceChecklistModule]:
    active: list[EvidenceChecklistModule] = []
    for module in _EVIDENCE_CHECKLIST_MODULES:
        if not module.missing_items:
            continue
        if module.templates and (audit_template in module.templates or routed_template in module.templates):
            active.append(module)
            continue
        if module.keywords and any(keyword in metadata_blob for keyword in module.keywords):
            active.append(module)
    return active


def _module_checklist_entries(active_modules: list[EvidenceChecklistModule]) -> list[dict[str, Any]]:
    return [
        {
            "name": module.name,
            "label": module.label,
            "required_items": [
                {
                    "label": label,
                    "signals": list(needles),
                }
                for label, needles in module.missing_items
            ],
        }
        for module in active_modules
    ]


def _module_missing_checks(active_modules: list[EvidenceChecklistModule]) -> list[tuple[str, tuple[str, ...]]]:
    return [
        check
        for module in active_modules
        for check in module.missing_items
    ]


def _template_checklist(audit_template: EvidenceAuditTemplate) -> dict[str, Any]:
    base: dict[str, dict[str, Any]] = {
        "stock": {
            "label": "Listed operating company",
            "primary_source_frame": "SEC EDGAR 10-K / 10-Q",
            "required_documents": [
                {"name": "10-K", "sections": ["business", "risk_factors", "mda"]},
                {"name": "10-Q", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": True,
        },
        "us_bank": {
            "label": "US bank / SEC filer",
            "primary_source_frame": "SEC EDGAR 10-K / 10-Q",
            "required_documents": [
                {"name": "10-K", "sections": ["business", "risk_factors", "mda"]},
                {"name": "10-Q", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "capital",
                "profitability",
                "risk",
                "credit",
            ],
            "sec_applicable": True,
        },
        "adr": {
            "label": "ADR / foreign issuer",
            "primary_source_frame": "20-F / 6-K / issuer disclosure",
            "required_documents": [
                {"name": "20-F / annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "6-K / interim disclosure", "sections": ["risk_update", "mda"]},
            ],
            "required_metrics": [
                "valuation",
                "profitability",
                "risk",
                "country exposure",
            ],
            "sec_applicable": True,
        },
        "uk_stock": {
            "label": "UK-listed operating company",
            "primary_source_frame": "UK annual report / interim report / RNS",
            "required_documents": [
                {"name": "annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "interim report / results", "sections": ["highlights", "rns"]},
                {"name": "RNS / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": False,
        },
        "uk_bank": {
            "label": "UK bank / prudential regime",
            "primary_source_frame": "UK annual report / interim report / RNS / Pillar 3",
            "required_documents": [
                {"name": "annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "interim report / results", "sections": ["highlights", "capital", "rns"]},
                {"name": "Pillar 3 report", "sections": ["capital", "liquidity", "risk"]},
                {"name": "RNS / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "capital",
                "liquidity",
                "profitability",
                "risk",
                "credit",
            ],
            "sec_applicable": False,
        },
        "hk_stock": {
            "label": "HK-listed operating company",
            "primary_source_frame": "HKEX annual report / interim report / announcements",
            "required_documents": [
                {"name": "HKEX annual report", "sections": ["business", "risk_factors", "mda"]},
                {"name": "HKEX interim report", "sections": ["risk_update", "mda"]},
                {"name": "HKEX disclosure / announcement", "sections": ["announcement"]},
            ],
            "required_metrics": [
                "valuation",
                "growth",
                "profitability",
                "risk",
            ],
            "sec_applicable": False,
        },
        "etf": {
            "label": "Exchange-traded fund",
            "primary_source_frame": "Fund factsheet / prospectus / holdings",
            "required_documents": [
                {"name": "factsheet / prospectus", "sections": ["factsheet", "fees", "methodology"]},
                {"name": "holdings", "sections": ["top holdings", "sector weights"]},
            ],
            "required_metrics": [
                "fees",
                "aum",
                "holdings",
                "tracking",
            ],
            "sec_applicable": False,
        },
        "index": {
            "label": "Benchmark index",
            "primary_source_frame": "Index methodology / market data / benchmark factsheet",
            "required_documents": [
                {"name": "index methodology", "sections": ["constituents", "rebalancing", "weighting"]},
                {"name": "market data", "sections": ["price history", "benchmark performance"]},
            ],
            "required_metrics": [
                "price trend",
                "valuation proxy",
                "sector exposure",
                "macro sensitivity",
                "proxy options",
            ],
            "sec_applicable": False,
        },
    }
    checklist = base[audit_template].copy()
    checklist["asset_type"] = audit_template
    return checklist


def _position_status_checklist_overrides(position_status: str) -> dict[str, list[str]]:
    status = str(position_status or "").strip().lower()
    if status == "existing_position":
        return {
            "required_metrics": ["position maintenance", "exit risk"],
        }
    if status == "new_candidate":
        return {
            "required_metrics": ["entry timing"],
        }
    return {}


def _bundle_text(bundle: EvidenceBundle) -> str:
    parts = [
        bundle.asset.display_name,
        bundle.asset.ticker,
        bundle.asset.sector,
        bundle.asset.industry,
    ]
    parts.extend(str(bundle.qual.get(key).value) for key in ("description",) if bundle.qual.get(key))
    return " ".join(part for part in parts if part).lower()


def _bundle_metadata_blob(bundle: EvidenceBundle) -> str:
    parts = [
        bundle.asset.display_name,
        bundle.asset.ticker,
        bundle.asset.sector,
        bundle.asset.industry,
    ]
    return " ".join(part for part in parts if part).lower()


def build_evidence_audit(bundle: EvidenceBundle) -> dict[str, Any]:
    quant = bundle.quant
    sec = bundle.sec
    text_blob = _bundle_text(bundle)
    metadata_blob = _bundle_metadata_blob(bundle)
    analysis_date = _analysis_date(bundle)
    position_status = str(bundle.asset.resolution or "").strip().lower() or "ambiguous"
    fundamental = bundle.fundamental
    source_quality = summarize_fundamental_source_quality(fundamental)
    period_alignment_warnings = _collect_period_alignment_warnings(fundamental)
    period_alignment_penalty = round(min(0.15, 0.05 * len(period_alignment_warnings)), 2)
    audit_template = normalize_asset_type(
        bundle.asset.asset_type,
        bundle.asset.asset_templates,
        position_status=position_status,
    )
    routed_template = resolve_asset_template(
        bundle.asset.ticker,
        {
            "exchange": bundle.asset.exchange,
            "country": bundle.asset.country,
            "sector": bundle.asset.sector,
            "industry": bundle.asset.industry,
        },
    )
    checklist = _template_checklist(audit_template)
    checklist_overrides = _position_status_checklist_overrides(position_status)
    if checklist_overrides:
        for key, values in checklist_overrides.items():
            existing_values = list(checklist.get(key, []))
            for value in values:
                if value not in existing_values:
                    existing_values.append(value)
            checklist[key] = existing_values
    checklist["position_status"] = position_status
    active_modules = _active_evidence_modules(audit_template, routed_template, metadata_blob)
    checklist["modules"] = _module_checklist_entries(active_modules)
    checklist["required_evidence"] = {
        "documents": checklist.get("required_documents", []),
        "metrics": checklist.get("required_metrics", []),
        "module_items": [
            {
                "module": module.name,
                "module_label": module.label,
                "label": label,
                "signals": list(needles),
            }
            for module in active_modules
            for label, needles in module.missing_items
        ],
    }
    valuation_required = ["current_price", "market_cap", "trailing_pe", "forward_pe", "forward_eps", "profit_margin"]
    valuation_present = {key: _item_has_value(quant.get(key)) for key in valuation_required}
    valuation_inputs_reliable = all(valuation_present.values())

    base_missing_map: dict[EvidenceAuditTemplate, list[str]] = {
        "stock": ["SEC Item 1 business", "SEC Item 1A risk factors", "SEC Item 7 MD&A"],
        "us_bank": ["US bank annual report", "US bank risk factors", "US bank MD&A"],
        "adr": ["Foreign issuer annual report / 20-F", "20-F risk factors", "20-F MD&A"],
        "index": ["Index price trend", "Index valuation proxy", "Index sector exposure", "Index macro sensitivity", "Tradable proxy options"],
        "uk_stock": ["UK annual report", "UK interim report", "RNS / FCA disclosures"],
        "uk_bank": ["UK bank annual report", "UK bank interim report", "Pillar 3 capital disclosures", "PRA/FCA updates"],
        "hk_stock": ["HKEX annual report", "HKEX interim report", "HKEX risk disclosures"],
        "etf": ["prospectus / factsheet", "expense ratio", "AUM", "top holdings", "tracking error / index methodology"],
    }
    rule = {
        "sec_applicable": checklist["sec_applicable"],
        "sec_section_required": ["10k_business", "10k_risk_factors", "10k_mda", "10q_risk_update", "10q_mda"]
        if checklist["sec_applicable"]
        else [],
        "sec_metadata_required": ["10k_metadata", "10q_metadata"] if checklist["sec_applicable"] else [],
        "base_missing": base_missing_map[audit_template],
        "label": checklist["label"],
    }

    sec_section_present = {key: _item_has_value(sec.get(key)) for key in rule["sec_section_required"]}
    sec_metadata_present = {key: _item_has_value(sec.get(key)) for key in rule["sec_metadata_required"]}
    critical_missing: list[str] = []
    expected_missing: list[str] = []
    coverage_pct: float | None = None

    if audit_template in {"uk_bank", "uk_stock"}:
        doc_labels = {
            "annual_report": "UK annual report",
            "results": "Latest results / RNS",
            "pillar3": "Pillar 3 capital disclosures",
            "rns": "RNS / announcement",
        }
        section_keys = {
            "annual_report": ["business", "risk_factors", "mda"],
            "results": ["highlights", "capital", "rns"],
            "pillar3": ["capital", "liquidity", "risk"],
            "rns": ["announcement"],
        }
        doc_meta_present = {doc: _item_has_value(sec.get(f"{doc}_metadata")) for doc in doc_labels}
        doc_section_present = {
            f"{doc}_{section}": _item_has_value(sec.get(f"{doc}_{section}"))
            for doc, sections in section_keys.items()
            for section in sections
        }

        for doc, label in doc_labels.items():
            if not doc_meta_present.get(doc):
                critical_missing.append(label)

        if not doc_section_present.get("annual_report_business", False):
            critical_missing.append("UK annual report business / strategy")
        if not doc_section_present.get("annual_report_risk_factors", False):
            critical_missing.append("UK annual report principal risks")
        if not doc_section_present.get("annual_report_mda", False):
            critical_missing.append("UK annual report financial review")
        if not doc_section_present.get("results_highlights", False):
            critical_missing.append("Latest results highlights")
        if not doc_section_present.get("pillar3_capital", False):
            critical_missing.append("Pillar 3 capital ratios / RWA")
        if not doc_section_present.get("pillar3_liquidity", False):
            critical_missing.append("Pillar 3 liquidity coverage / funding")
        if not doc_section_present.get("pillar3_risk", False):
            critical_missing.append("Pillar 3 risk profile")
        if not doc_section_present.get("rns_announcement", False):
            critical_missing.append("RNS / announcement text")

        bank_core_checks = [
            ("RoTE / ROE", ["rote", "roe", "return on equity"]),
            ("CET1 ratio", ["cet1", "common equity tier 1"]),
            ("P/TBV", ["ptbv", "price to tangible book", "tangible book"]),
            ("Net interest margin", ["nim", "net interest margin"]),
            ("Impairment charge / provisions", ["impairment", "loan loss", "provision"]),
        ]
        for label, needles in bank_core_checks:
            if not any(needle in text_blob for needle in needles):
                critical_missing.append(label)

        required_data_present = valuation_inputs_reliable and not critical_missing
        sec_section_present_count = sum(1 for v in doc_section_present.values() if v)
        sec_section_total = len(doc_section_present)
        sec_extraction_status = _coverage_status(sec_section_present_count, sec_section_total)
        sec_metadata_status = _coverage_status(sum(1 for v in doc_meta_present.values() if v), len(doc_meta_present))
        risk_coverage_status = _coverage_status(
            sum(1 for key in ("annual_report_risk_factors", "pillar3_risk") if doc_section_present.get(key)),
            2,
        )
        business_coverage_status = _coverage_status(1 if doc_section_present.get("annual_report_business") else 0, 1)
        mda_coverage_status = _coverage_status(
            sum(1 for key in ("annual_report_mda", "results_highlights", "pillar3_capital") if doc_section_present.get(key)),
            3,
        )
        asset_type_appropriate = True

        confidence_penalty = 0.0
        for present in doc_meta_present.values():
            if not present:
                confidence_penalty += 0.08
        for present in doc_section_present.values():
            if not present:
                confidence_penalty += 0.02
        if not valuation_inputs_reliable:
            confidence_penalty += 0.1
        confidence_penalty = min(confidence_penalty, 0.5)
        coverage_pct = round((sec_section_present_count / sec_section_total * 100) if sec_section_total else 0.0, 1)
    else:
        if rule["sec_applicable"]:
            if audit_template == "adr" and not sec_metadata_present.get("10k_metadata", False):
                critical_missing.append("Foreign issuer annual report / 20-F")
            if audit_template == "adr" and not sec_section_present.get("10k_business", False):
                critical_missing.append("Foreign issuer business overview / 20-F Item 4")
            if audit_template == "adr" and not sec_section_present.get("10k_mda", False):
                critical_missing.append("Foreign issuer MD&A / 20-F Item 5")
            if not sec_section_present.get("10k_risk_factors", False):
                critical_missing.append("20-F risk factors" if audit_template == "adr" else "SEC Item 1A risk factors")
            if audit_template == "stock" and not sec_section_present.get("10k_business", False):
                critical_missing.append("SEC Item 1 business")
            if audit_template == "stock" and not sec_section_present.get("10k_mda", False):
                critical_missing.append("SEC Item 7 MD&A")
            if not sec_section_present.get("10q_risk_update", False):
                critical_missing.append("SEC interim risk update / 10-Q Item 1A")
            if not sec_section_present.get("10q_mda", False):
                critical_missing.append("SEC interim MD&A / 10-Q Item 2")
        else:
            critical_missing.extend(rule["base_missing"])

        if audit_template in {"uk_bank", "us_bank"}:
            bank_checks = [
                ("RoTE / ROE", ["rote", "roe", "return on equity"]),
                ("CET1 ratio", ["cet1", "common equity tier 1"]),
                ("P/TBV", ["ptbv", "price to tangible book", "tangible book"]),
                ("Net interest margin", ["nim", "net interest margin"]),
                ("Cost-income ratio", ["cost-income", "cost income", "efficiency ratio"]),
                ("Impairment charge / provisions", ["impairment", "loan loss", "provision"]),
                ("Loan growth", ["loan growth", "lending growth"]),
                ("Deposit beta", ["deposit beta"]),
                ("Capital return coverage", ["capital return", "capital buffer"]),
                ("Dividend payout ratio", ["payout ratio", "dividend payout"]),
                ("Buyback size", ["buyback", "share repurchase"]),
                ("Regulatory capital buffer", ["regulatory capital buffer", "capital buffer", "buffer"]),
            ]
            for label, needles in bank_checks:
                if not any(needle in text_blob for needle in needles):
                    critical_missing.append(label)

        for label, needles in _module_missing_checks(active_modules):
            if not any(needle in text_blob for needle in needles):
                expected_missing.append(label)

        required_data_present = valuation_inputs_reliable and not critical_missing
        sec_section_present_count = sum(1 for v in sec_section_present.values() if v)
        sec_section_total = len(rule["sec_section_required"])
        sec_extraction_status = _coverage_status(sec_section_present_count, sec_section_total) if rule["sec_applicable"] else None
        sec_metadata_status = _coverage_status(sum(1 for v in sec_metadata_present.values() if v), len(sec_metadata_present)) if sec_metadata_present else None
        risk_coverage_status = None
        business_coverage_status = None
        mda_coverage_status = None
        if rule["sec_applicable"]:
            risk_coverage_status = _coverage_status(
                sum(1 for k in ("10k_risk_factors", "10q_risk_update") if sec_section_present.get(k)),
                2,
            )
            if audit_template in {"stock", "adr"}:
                business_coverage_status = _coverage_status(1 if sec_section_present.get("10k_business") else 0, 1)
            mda_coverage_status = _coverage_status(
                sum(1 for k in ("10k_mda", "10q_mda") if sec_section_present.get(k)),
                2,
            )
        asset_type_appropriate = audit_template in {"stock", "adr", "hk_stock", "etf", "index"}

        confidence_penalty = 0.0
        if rule["sec_applicable"]:
            if audit_template == "stock":
                if not sec_section_present.get("10k_risk_factors", False):
                    confidence_penalty += 0.15
                if not sec_section_present.get("10k_business", False):
                    confidence_penalty += 0.05
                if not sec_section_present.get("10k_mda", False):
                    confidence_penalty += 0.05
            if audit_template == "adr":
                if not sec_section_present.get("10k_risk_factors", False):
                    confidence_penalty += 0.15
                if not sec_section_present.get("10k_business", False):
                    confidence_penalty += 0.05
                if not sec_section_present.get("10k_mda", False):
                    confidence_penalty += 0.05
            if not sec_section_present.get("10q_risk_update", False):
                confidence_penalty += 0.03
            if not sec_section_present.get("10q_mda", False):
                confidence_penalty += 0.03
        else:
            confidence_penalty += 0.04
        if not asset_type_appropriate:
            confidence_penalty += 0.05
            if not valuation_inputs_reliable:
                confidence_penalty += 0.1
        confidence_penalty = min(confidence_penalty, 0.5)
        coverage_pct = round((sec_section_present_count / sec_section_total * 100) if sec_section_total else 0.0, 1) if rule["sec_applicable"] else None

    freshness = _collect_freshness(bundle, analysis_date)

    return {
        "required_data_present": required_data_present,
        "checklist": checklist,
        "checklist_used": [doc["name"] for doc in checklist.get("required_documents", [])],
        "primary_source_frame": checklist.get("primary_source_frame", "N/A"),
        "sec_extracted": sec_extraction_status if rule["sec_applicable"] else None,
        "sec_coverage_pct": coverage_pct,
        "sec_metadata_status": sec_metadata_status,
        "risk_coverage_status": risk_coverage_status,
        "business_coverage_status": business_coverage_status,
        "mda_coverage_status": mda_coverage_status,
        "valuation_inputs_reliable": valuation_inputs_reliable,
        "asset_type_appropriate": asset_type_appropriate,
        "audit_template": audit_template,
        "position_status": position_status,
        "regulatory_label": rule["label"],
        "critical_missing": critical_missing,
        "expected_missing": expected_missing,
        "confidence_penalty": round(min(confidence_penalty + period_alignment_penalty, 0.5), 2),
        "source_quality": source_quality,
        "source_quality_warning": source_quality["warning"] if source_quality is not None else None,
        "action_strength_cap": source_quality.get("action_strength_cap", "normal") if source_quality is not None else "normal",
        "period_alignment_warnings": period_alignment_warnings,
        "period_alignment_penalty": period_alignment_penalty,
        "analysis_date": analysis_date.isoformat(),
        "freshness": freshness,
        "checks": {
            "sec_section_present": sec_section_present,
            "sec_metadata_present": sec_metadata_present,
            "valuation_present": valuation_present,
            "freshness": freshness,
        },
        "active_modules": [module.name for module in active_modules],
        "asset_templates": list(bundle.asset.asset_templates or (audit_template,)),
    }


def render_evidence_audit(audit: dict[str, Any]) -> str:
    sec_extracted = audit.get("sec_extracted")
    sec_coverage_pct = audit.get("sec_coverage_pct")
    if sec_extracted is None:
        sec_extracted_text = "N/A"
    else:
        sec_extracted_text = str(sec_extracted).replace("_", " ").title()
    freshness = audit.get("freshness") or {}
    lines = [
        "## Evidence Audit",
        "",
        f"- Asset template: {audit.get('audit_template', 'stock')}",
        f"- Regulatory frame: {audit.get('regulatory_label', 'N/A')}",
        f"- Primary source frame: {audit.get('primary_source_frame', 'N/A')}",
        f"- Checklist used: {', '.join(audit.get('checklist_used', [])) or 'N/A'}",
        f"- Active evidence modules: {', '.join(audit.get('active_modules', [])) or 'N/A'}",
        f"- Required data present: {'Yes' if audit.get('required_data_present') else 'No'}",
        f"- SEC extraction status: {sec_extracted_text}" + (f" ({sec_coverage_pct:.1f}% section coverage)" if isinstance(sec_coverage_pct, (int, float)) else ""),
        f"- SEC business coverage: {str(audit.get('business_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- SEC risk coverage: {str(audit.get('risk_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- SEC MD&A coverage: {str(audit.get('mda_coverage_status', 'N/A')).replace('_', ' ').title()}",
        f"- Valuation inputs reliable: {'Yes' if audit.get('valuation_inputs_reliable') else 'No'}",
        f"- Asset-type appropriate: {'Yes' if audit.get('asset_type_appropriate') else 'No'}",
        f"- Decision confidence penalty: {float(audit.get('confidence_penalty', 0.0)):.2f}",
    ]
    analysis_date = freshness.get("analysis_date") or audit.get("analysis_date")
    if analysis_date:
        lines.append(f"- Analysis date: {analysis_date}")

    def _append_freshness_issue(title: str, records: dict[str, Any], issue_status: str) -> None:
        issue_records = [record for record in records.values() if record.get("status") == issue_status]
        if not issue_records:
            return

        lines.append(f"⚠️ {title}")
        for record in issue_records:
            lines.append(f"- {record.get('label', 'data point')}: {record.get('display', 'Data freshness issue')}")

    _append_freshness_issue("Market data freshness issue", freshness.get("market_data", {}), "stale")
    _append_freshness_issue("Fundamental data freshness issue", freshness.get("fundamental_data", {}), "expired")

    source_quality = audit.get("source_quality") or {}
    if source_quality:
        lines.append(f"- Source mix: {source_quality.get('source_mix', 'N/A')}")
        lines.append(f"- Primary source share: {float(source_quality.get('primary_share', 0.0)):.2f}")
        lines.append(f"- Action strength cap: {source_quality.get('action_strength_cap', 'normal').replace('_', ' ').title()}")
        warning = source_quality.get("warning") or audit.get("source_quality_warning")
        if warning:
            lines.append(f"- Source quality warning: {warning}")
    elif audit.get("source_quality_warning"):
        lines.append(f"- Source quality warning: {audit.get('source_quality_warning')}")
    period_alignment_warnings = audit.get("period_alignment_warnings", [])
    if period_alignment_warnings:
        lines.append(f"- Period alignment warning: {'; '.join(period_alignment_warnings)}")
        lines.append(f"- Period alignment penalty: {float(audit.get('period_alignment_penalty', 0.0)):.2f}")
    lines.extend([
        "",
        "Hard missing evidence:",
    ])
    missing = audit.get("critical_missing", [])
    if missing:
        lines.extend(f"- {item}" for item in missing)
    else:
        lines.append("- None")
    expected_missing = audit.get("expected_missing", [])
    lines.extend([
        "",
        "Expected but not publicly evidenced:",
    ])
    if expected_missing:
        lines.extend(f"- {item}" for item in expected_missing)
    else:
        lines.append("- None")
    lines += [
        "",
        "_Hard missing evidence should reduce confidence. Expected-but-unpublished items are context, not thesis gaps._",
    ]
    return "\n".join(lines)
