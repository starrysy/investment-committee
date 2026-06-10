from __future__ import annotations

from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rich.rule import Rule

from .context import WorkflowContext
from .memo import _build_research_brief


def run_workflow(
    topic: str,
    ticker: str | None = None,
    unconstrained: bool = False,
    *,
    ctx: WorkflowContext,
) -> Path:
    load_dotenv(override=True)
    ctx.refresh_llm_runtime_environment()
    ctx.console.print(f"[dim]LLM preflight: {ctx.format_llm_preflight()}[/dim]")
    ctx.ensure_openai_api_key()
    started_at = datetime.now()

    ctx.console.print(Rule(f"[bold yellow]Investment Committee: {topic}[/bold yellow]"))
    if ticker:
        ctx.console.print(f"[dim]Ticker: {ticker.upper()}[/dim]\n")
    if unconstrained:
        ctx.console.print("[yellow]⚠ Unconstrained mode enabled.[/yellow]\n")

    effective_policy = "" if unconstrained else ctx.personal_policy_context
    effective_position_context = "" if unconstrained else ctx.portfolio_position_context

    quant_report, qual_report, evidence_bundle = ctx.run_research_phase(
        ticker,
        unconstrained=unconstrained,
        cache_timestamp=started_at,
    )

    common_background_full = _build_research_brief(evidence_bundle, personal_policy=effective_policy)
    transcript = ctx.run_debate_phase(topic, common_background_full)
    risk_report = ctx.run_risk_review_phase(
        topic,
        transcript,
        common_background_full,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=effective_position_context,
        personal_policy=effective_policy,
    )
    fact_check_report, verified_claims = ctx.run_verification_phase(
        topic,
        transcript,
        background=evidence_bundle if evidence_bundle is not None else common_background_full,
    )
    decision = ctx.run_decision_phase(
        topic,
        transcript,
        fact_check_report,
        verified_claims,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=effective_position_context,
        risk_report=risk_report,
        personal_policy=effective_policy,
        include_personal_policy=not unconstrained,
    )
    return ctx.save_results(
        topic,
        ticker,
        effective_position_context,
        quant_report,
        qual_report,
        transcript,
        fact_check_report,
        decision,
        started_at,
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=effective_policy,
        include_policy_artifacts=not unconstrained,
    )
