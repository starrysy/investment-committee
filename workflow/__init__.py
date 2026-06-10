from __future__ import annotations

from importlib import import_module
from pathlib import Path  # noqa: F401  # re-exported as workflow.Path for tests

from rich.console import Console

from committee.agents import BearAnalyst, BullAnalyst, QualAnalyst, QuantAnalyst
from committee.market_metadata import resolve_market_metadata
from config import (
    BEAR_ANALYST_NAME,
    BEAR_BACKGROUND,
    BEAR_MODEL,
    BULL_ANALYST_NAME,
    BULL_BACKGROUND,
    BULL_MODEL,
    FACT_CHECKER_MODEL,
    FIRED_POLICY_GATES_JSON,
    JUDGE_MODEL,
    MAX_ROUNDS,
    MODERATOR_MODEL,
    PERSONAL_POLICY_CONTEXT,
    PORTFOLIO_POSITION_CONTEXT,
    QUAL_MODEL,
    QUANT_MODEL,
    RESEARCH_CACHE_DIR,
    RESEARCH_CACHE_MODE,
    RESULTS_DIR,
    RISK_ANALYST_NAME,
    RISK_MODEL,
    ensure_active_llm_api_key,
    format_llm_preflight,
    refresh_llm_runtime_environment,
)

from .cache import normalize_research_cache_mode, research_cache_dir, research_cache_slug, save_research_cache
from .context import WorkflowContext
from .memo import (
    _build_research_brief,
    body_has_broker_execution_section,
    decorate_final_memo,
    dedupe_memo_sections,
    extract_broker_execution_section,
    extract_gate_evaluation_section,
    extract_proxy_resolution_section,
    extract_top_level_section,
    remove_broker_execution_section,
    remove_gate_evaluation_section,
    remove_top_level_sections,
    strip_top_level_heading,
    wrap_detail_section,
)

console = Console()

# Backwards-compatible aliases for older tests and scripts.
BULL_MODEL_NAME = BULL_MODEL
BEAR_MODEL_NAME = BEAR_MODEL
MODERATOR_MODEL_NAME = MODERATOR_MODEL
JUDGE_MODEL_NAME = JUDGE_MODEL


def ensure_openai_api_key() -> None:
    ensure_active_llm_api_key()


def run_research_phase(ticker: str | None, asset_template: str | None = None, unconstrained: bool = False, cache_timestamp=None):
    return import_module(".research", __name__).run_research_phase(
        ticker,
        asset_template=asset_template,
        unconstrained=unconstrained,
        cache_timestamp=cache_timestamp,
        console=console,
        quant_model=QUANT_MODEL,
        qual_model=QUAL_MODEL,
        research_cache_dir_base=RESEARCH_CACHE_DIR,
        research_cache_mode=RESEARCH_CACHE_MODE,
        quant_analyst_cls=QuantAnalyst,
        qual_analyst_cls=QualAnalyst,
    )


def should_continue(topic, last_two, runner=None):
    return import_module(".debate", __name__).should_continue(
        topic,
        last_two,
        runner=runner,
        console=console,
        moderator_model=MODERATOR_MODEL,
    )


def run_debate_phase(topic: str, common_background: str):
    return import_module(".debate", __name__).run_debate_phase(
        topic,
        common_background,
        console=console,
        bull_analyst_cls=BullAnalyst,
        bear_analyst_cls=BearAnalyst,
        bull_name=BULL_ANALYST_NAME,
        bear_name=BEAR_ANALYST_NAME,
        bull_model=BULL_MODEL,
        bear_model=BEAR_MODEL,
        bull_background=BULL_BACKGROUND,
        bear_background=BEAR_BACKGROUND,
        max_rounds=MAX_ROUNDS,
        moderator_model=MODERATOR_MODEL,
    )


def run_risk_review_phase(
    topic: str,
    transcript,
    common_background: str,
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle=None,
    position_context: str = "",
    personal_policy: str = "",
):
    return import_module(".risk", __name__).run_risk_review_phase(
        topic,
        transcript,
        common_background,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=position_context,
        personal_policy=personal_policy,
        console=console,
        risk_model=RISK_MODEL,
        risk_analyst_name=RISK_ANALYST_NAME,
    )


def run_verification_phase(topic: str, transcript, background=""):
    return import_module(".verification", __name__).run_verification_phase(
        topic,
        transcript,
        background=background,
        console=console,
        fact_checker_model=FACT_CHECKER_MODEL,
    )


def run_decision_phase(
    topic: str,
    transcript,
    fact_check_report: str,
    verified_claims,
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle=None,
    position_context: str = "",
    risk_report: str = "",
    personal_policy: str = "",
    include_personal_policy: bool = True,
):
    return import_module(".decision", __name__).run_decision_phase(
        topic,
        transcript,
        fact_check_report,
        verified_claims,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=position_context,
        risk_report=risk_report,
        personal_policy=personal_policy,
        include_personal_policy=include_personal_policy,
        console=console,
        judge_model=JUDGE_MODEL,
        personal_policy_context=PERSONAL_POLICY_CONTEXT,
    )


def save_results(
    topic: str,
    ticker: str | None,
    position_context: str,
    quant_report: str,
    qual_report: str,
    transcript,
    fact_check_report: str,
    decision: str,
    started_at,
    evidence_bundle=None,
    risk_report: str = "",
    personal_policy: str = "",
    include_policy_artifacts: bool = True,
):
    return import_module(".decision", __name__).save_results(
        topic,
        ticker,
        position_context,
        quant_report,
        qual_report,
        transcript,
        fact_check_report,
        decision,
        started_at,
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=personal_policy,
        include_policy_artifacts=include_policy_artifacts,
        results_dir=RESULTS_DIR,
        console=console,
        personal_policy_context=PERSONAL_POLICY_CONTEXT,
        fired_policy_gates_json=FIRED_POLICY_GATES_JSON,
    )


def run_workflow(topic: str, ticker: str | None = None, unconstrained: bool = False):
    # Built fresh each call so test patches on the workflow module's phase
    # functions / console are captured here.
    ctx = WorkflowContext(
        console=console,
        run_research_phase=run_research_phase,
        run_debate_phase=run_debate_phase,
        run_risk_review_phase=run_risk_review_phase,
        run_verification_phase=run_verification_phase,
        run_decision_phase=run_decision_phase,
        save_results=save_results,
        ensure_openai_api_key=ensure_openai_api_key,
        refresh_llm_runtime_environment=refresh_llm_runtime_environment,
        format_llm_preflight=format_llm_preflight,
        personal_policy_context=PERSONAL_POLICY_CONTEXT,
        portfolio_position_context=PORTFOLIO_POSITION_CONTEXT,
    )
    return import_module(".orchestrator", __name__).run_workflow(
        topic,
        ticker,
        unconstrained=unconstrained,
        ctx=ctx,
    )


__all__ = [
    "console",
    "BULL_MODEL_NAME",
    "BEAR_MODEL_NAME",
    "MODERATOR_MODEL_NAME",
    "JUDGE_MODEL_NAME",
    "ensure_openai_api_key",
    "run_research_phase",
    "should_continue",
    "run_debate_phase",
    "run_risk_review_phase",
    "run_verification_phase",
    "run_decision_phase",
    "save_results",
    "run_workflow",
    "resolve_market_metadata",
    "_build_research_brief",
    "body_has_broker_execution_section",
    "decorate_final_memo",
    "dedupe_memo_sections",
    "extract_broker_execution_section",
    "extract_gate_evaluation_section",
    "extract_proxy_resolution_section",
    "extract_top_level_section",
    "remove_broker_execution_section",
    "remove_gate_evaluation_section",
    "remove_top_level_sections",
    "research_cache_dir",
    "research_cache_slug",
    "normalize_research_cache_mode",
    "save_research_cache",
    "strip_top_level_heading",
    "wrap_detail_section",
]
