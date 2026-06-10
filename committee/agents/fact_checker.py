import json
from typing import Any, Literal, TypedDict, cast

from agents import Agent as SdkAgent
from agents import Runner

from committee.agents._base import TranscriptTurn, format_transcript
from committee.evidence import EvidenceBundle
from committee.prompts import load, render
from config import COMMON_BACKGROUND, FACT_CHECKER_MODEL

# ── Deduplication threshold ─────────────────────────────────────────────────────
# Claims whose normalised text shares a prefix of this length are considered duplicates.
_DEDUP_PREFIX_LEN = 60

ClaimType = Literal[
    "DATA_FACT",           # verifiable number, date, or stated fact
    "INFERENCE",           # logical conclusion drawn from facts
    "FORECAST",            # prediction about future events or performance
    "VALUATION_INFERENCE", # valuation conclusion drawn from data (e.g. "stock is cheap")
    "VALUE_JUDGEMENT",     # buy/sell/hold recommendation or opinion
]

VerificationStatus = Literal[
    "supported",           # data directly and fully supports the claim
    "partially supported", # partial evidence exists but extrapolation is too strong
    "unsupported",         # no evidence found in background materials
    "contradicted",        # claim conflicts with available evidence
    "inference",           # logical deduction — not directly verifiable as true/false
    "forecast",            # prediction about the future — inherently uncertain
]

ClaimSeverity = Literal[
    "minor",    # context only — true or false, doesn't move the investment case
    "major",    # materially supports one side but the thesis survives without it
    "decisive", # if false, the side's core thesis would materially weaken
]


class ExtractedClaim(TypedDict, total=False):
    speaker: str
    turn_index: int
    claim: str
    quote: str
    claim_type: ClaimType


class VerifiedClaim(ExtractedClaim, total=False):
    status: VerificationStatus
    evidence: str
    rationale: str
    severity: ClaimSeverity
    source: str
    source_type: str


# Single LLM turn for extraction + DATA_FACT verification combined.
# Non-DATA_FACT claims are handled entirely in Python (no LLM).
_FAST_TURNS = 1

# Legacy constants kept for backward compatibility with any external imports.
_EXTRACTOR_TURNS = 1
_VERIFIER_TURNS = 5
_TOOL_TURNS = 20

_ALLOWED_CLAIM_TYPES = {
    "DATA_FACT", "INFERENCE", "FORECAST", "VALUATION_INFERENCE", "VALUE_JUDGEMENT"
}
_ALLOWED_STATUSES = {
    "supported", "partially supported", "unsupported", "contradicted", "inference", "forecast"
}
_ALLOWED_SEVERITIES = {"minor", "major", "decisive"}

# Non-DATA_FACT types that are handled by pure Python — no LLM verification needed.
_PASSTHROUGH_TYPES = {"INFERENCE", "FORECAST", "VALUATION_INFERENCE", "VALUE_JUDGEMENT"}


# ── Slim extraction + DATA_FACT verification prompt ────────────────────────────
#
# Only DATA_FACT claims are sent to the LLM for verification.
# The prompt asks the model to:
#   1. Extract unique DATA_FACT claims from the transcript (skip everything else).
#   2. Immediately verify each one against the provided background.
#
# This keeps the output JSON small and the model focused.

_EXTRACT_AND_VERIFY_PROMPT = load("fact_checker_extract_verify.md")


# ── Parsing helpers ─────────────────────────────────────────────────────────────

def _json_object_from_text(content: str) -> dict:
    text = (content or "").strip()
    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]  # drop opening fence line
        if text.endswith("```"):
            text = text[: text.rfind("```")]
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


# ── Public API ──────────────────────────────────────────────────────────────────

def _parse_data_fact_claims(raw_claims: list) -> list[VerifiedClaim]:
    """Parse LLM output for DATA_FACT verified claims."""
    out: list[VerifiedClaim] = []
    for r in raw_claims:
        if not isinstance(r, dict):
            continue
        claim_text = str(r.get("claim", "")).strip()
        if not claim_text:
            continue
        raw_status = str(r.get("status", "unsupported")).strip().lower()
        status = cast(VerificationStatus, raw_status if raw_status in _ALLOWED_STATUSES else "unsupported")
        raw_severity = str(r.get("severity", "minor")).strip().lower()
        severity = cast(ClaimSeverity, raw_severity if raw_severity in _ALLOWED_SEVERITIES else "minor")
        out.append(cast(VerifiedClaim, {
            "speaker": str(r.get("speaker", "")).strip(),
            "claim": claim_text,
            "quote": str(r.get("evidence", "")).strip(),
            "claim_type": "DATA_FACT",
            "status": status,
            "severity": severity,
            "source": str(r.get("source", "unknown")).strip() or "unknown",
            "source_type": str(r.get("source_type", "missing")).strip() or "missing",
            "evidence": str(r.get("evidence", "none")).strip(),
            "rationale": "",
        }))
    return out


def _dedup_claims(claims: list[VerifiedClaim]) -> list[VerifiedClaim]:
    """Remove duplicate claims — keep first occurrence by normalised prefix."""
    seen: set[str] = set()
    unique: list[VerifiedClaim] = []
    for c in claims:
        key = c.get("claim", "").lower().strip()[:_DEDUP_PREFIX_LEN]
        if key and key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


def _markdown_cell(value: str) -> str:
    return value.replace("\n", " ").replace("|", "\\|").strip()


def build_fact_check_report(claims: list[VerifiedClaim]) -> str:
    """Build a compact Markdown report — DATA_FACT summary table only."""
    data_facts = [c for c in claims if c.get("claim_type") == "DATA_FACT"]
    if not data_facts:
        return "## Fact-checking report\n\nNo verifiable DATA_FACT claims found."

    verifiable_statuses = ["supported", "partially supported", "unsupported", "contradicted"]
    counts: dict[str, int] = {s: 0 for s in verifiable_statuses}
    for c in data_facts:
        s = c.get("status", "unsupported")
        if s in counts:
            counts[s] += 1

    lines = [
        "## Fact-checking report",
        "",
        "| Status | Count |",
        "|--------|------:|",
    ]
    lines.extend(f"| {s} | {counts[s]} |" for s in verifiable_statuses)
    lines.extend([
        "",
        "| Speaker | Claim | Status | Severity | Source | Source Type | Evidence |",
        "|---------|-------|--------|----------|--------|-------------|----------|",
    ])
    for c in data_facts:
        lines.append(
            "| {speaker} | {claim} | {status} | {severity} | {source} | {source_type} | {evidence} |".format(
                speaker=_markdown_cell(c.get("speaker", "")),
                claim=_markdown_cell(c.get("claim", "")),
                status=_markdown_cell(c.get("status", "unsupported")),
                severity=_markdown_cell(c.get("severity", "minor")),
                source=_markdown_cell(c.get("source", "unknown")),
                source_type=_markdown_cell(c.get("source_type", "missing")),
                evidence=_markdown_cell(c.get("evidence", "none")),
            )
        )
    return "\n".join(lines)


def _serialize_background(background: str | dict | EvidenceBundle | None) -> str:
    if isinstance(background, EvidenceBundle):
        return background.to_prompt_text()
    if isinstance(background, dict):
        return "EvidenceBundle JSON:\n" + json.dumps(
            _prompt_safe_background_dict(background),
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    if background is None:
        return ""
    return str(background)


def _prompt_safe_background_dict(background: dict[str, Any]) -> dict[str, Any]:
    """Drop invalid fundamental metrics from bundle-shaped dict backgrounds."""
    safe = json.loads(json.dumps(background, ensure_ascii=False, default=str))
    if not isinstance(safe, dict):
        return {}

    invalid_metric_names = _invalid_metric_names_from_background(safe)
    if not invalid_metric_names:
        return safe

    fundamental = safe.get("fundamental")
    if isinstance(fundamental, dict):
        metrics = fundamental.get("metrics")
        if isinstance(metrics, dict):
            fundamental["metrics"] = {
                key: value
                for key, value in metrics.items()
                if not _is_invalid_metric_value(key, value, invalid_metric_names)
            }

        segment_metrics = fundamental.get("segment_metrics")
        if isinstance(segment_metrics, dict):
            cleaned_segments: dict[str, list[Any]] = {}
            for key, values in segment_metrics.items():
                if not isinstance(values, list):
                    continue
                cleaned_values = [
                    value
                    for value in values
                    if not _is_invalid_segment_metric_value(value)
                ]
                if cleaned_values:
                    cleaned_segments[key] = cleaned_values
            fundamental["segment_metrics"] = cleaned_segments

    for namespace in ("quant", "qual", "sec", "portfolio"):
        bucket = safe.get(namespace)
        if not isinstance(bucket, dict):
            continue
        safe[namespace] = {
            key: value
            for key, value in bucket.items()
            if not _is_invalid_metric_value(key, value, invalid_metric_names)
        }

    return safe


def _invalid_metric_names_from_background(background: dict[str, Any]) -> set[str]:
    invalid_metric_names: set[str] = set()
    fundamental = background.get("fundamental")
    if not isinstance(fundamental, dict):
        return invalid_metric_names

    metrics = fundamental.get("metrics")
    if isinstance(metrics, dict):
        for metric_name, metric in metrics.items():
            if _is_invalid_fundamental_entry(metric):
                invalid_metric_names.add(str(metric_name))

    segment_metrics = fundamental.get("segment_metrics")
    if isinstance(segment_metrics, dict):
        for metric_name, metrics_list in segment_metrics.items():
            if isinstance(metrics_list, list) and any(_is_invalid_fundamental_entry(metric) for metric in metrics_list):
                invalid_metric_names.add(str(metric_name))

    return invalid_metric_names


def _is_invalid_fundamental_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    return str(entry.get("validation_status", "")).strip().lower() == "invalid"


def _is_invalid_segment_metric_value(entry: Any) -> bool:
    return _is_invalid_fundamental_entry(entry)


def _is_invalid_metric_value(key: str, value: Any, invalid_metric_names: set[str]) -> bool:
    if key in invalid_metric_names:
        return True
    if not isinstance(value, dict):
        return False
    if _is_invalid_fundamental_entry(value):
        return True
    metric_key = str(value.get("key", "")).strip()
    if metric_key and metric_key in invalid_metric_names:
        return True
    return False


def run_fact_checking_fast(
    topic: str,
    transcript: list[TranscriptTurn],
    runner: Any | None = None,
    background: str | dict | EvidenceBundle | None = None,
) -> tuple[str, list[VerifiedClaim]]:
    """
    Fast hybrid fact checking.

    Single LLM call (FACT_CHECKER_MODEL, not JUDGE_MODEL) that:
      - Only extracts and verifies DATA_FACT claims.
      - Deduplicates repeated claims (opening / round / closing repeats).
      - Skips INFERENCE / FORECAST / VALUATION_INFERENCE / VALUE_JUDGEMENT entirely
        — they are not in scope for fact verification.

    Returns (fact_check_report_markdown, verified_claims_list).
    """
    evidence = _serialize_background(background if background is not None else COMMON_BACKGROUND)
    if not evidence:
        evidence = "（未配置背景材料）"

    indexed_transcript = format_transcript(transcript, indexed=True)

    sdk_agent = SdkAgent(
        name="Investment Fact Checker",
        instructions=render(
            _EXTRACT_AND_VERIFY_PROMPT,
            topic=topic,
            transcript=indexed_transcript,
            background=evidence,
        ),
        model=FACT_CHECKER_MODEL,
    )
    active_runner = runner or Runner
    result = active_runner.run_sync(
        sdk_agent,
        "Return JSON only.",
        max_turns=_FAST_TURNS,
    )
    data = _json_object_from_text(str(result.final_output or "").strip())
    raw = _parse_data_fact_claims(data.get("claims", []))
    verified_claims = _dedup_claims(raw)
    report = build_fact_check_report(verified_claims)
    return report, verified_claims


# ── Legacy API (kept for test compatibility) ────────────────────────────────────

def extract_fact_claims(
    topic: str, transcript: list[TranscriptTurn], runner: Any | None = None
) -> list[ExtractedClaim]:
    """Legacy — delegates to run_fact_checking_fast and returns DATA_FACT claims as ExtractedClaim."""
    _, verified = run_fact_checking_fast(topic, transcript, runner)
    return [cast(ExtractedClaim, {
        "speaker": c.get("speaker", ""),
        "claim": c.get("claim", ""),
        "quote": c.get("evidence", ""),
        "claim_type": "DATA_FACT",
    }) for c in verified]


def verify_fact_claims(
    topic: str,
    transcript: list[TranscriptTurn],
    claims: list[ExtractedClaim],
    runner: Any | None = None,
    background: str | None = None,
) -> list[VerifiedClaim]:
    """Legacy — claims already verified in extract step, returns them as VerifiedClaim."""
    return [cast(VerifiedClaim, {
        **c,
        "status": "unsupported",
        "severity": "minor",
        "evidence": "none",
        "rationale": "",
    }) for c in claims]


def run_fact_checking(
    topic: str,
    transcript: list[TranscriptTurn],
    runner: Any | None = None,
    background: str | None = None,
) -> str:
    """Legacy — delegates to run_fact_checking_fast."""
    report, _ = run_fact_checking_fast(topic, transcript, runner, background)
    return report
