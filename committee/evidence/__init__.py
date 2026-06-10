"""Structured evidence package (split from the former evidence.py module)."""
from __future__ import annotations

from committee.evidence.audit import build_evidence_audit, build_portfolio_bundle, render_evidence_audit
from committee.evidence.freshness import is_expired, is_stale
from committee.evidence.fundamental import FundamentalEvidenceBuilder
from committee.evidence.models import (
    DecisionContextResolver,
    DecisionPositionStatus,
    EvidenceAuditTemplate,
    EvidenceBundle,
    EvidenceChecklistModule,
    EvidenceItem,
    EvidenceSourceType,
    FundamentalEvidence,
    FundamentalMetric,
    FundamentalMetricStatus,
    ResolvedAsset,
    infer_asset_type,
    make_evidence_item,
    normalize_asset_type,
    summarize_fundamental_source_quality,
)

__all__ = [
    "DecisionContextResolver", "DecisionPositionStatus", "EvidenceAuditTemplate", "EvidenceBundle",
    "EvidenceChecklistModule", "EvidenceItem", "EvidenceSourceType", "FundamentalEvidence",
    "FundamentalEvidenceBuilder", "FundamentalMetric", "FundamentalMetricStatus", "ResolvedAsset",
    "build_evidence_audit", "build_portfolio_bundle", "infer_asset_type", "is_expired", "is_stale",
    "make_evidence_item", "normalize_asset_type", "render_evidence_audit", "summarize_fundamental_source_quality",
]
