from __future__ import annotations

from importlib import import_module
from pathlib import Path  # noqa: F401  # re-exported as workflow.Path for tests

from rich.console import Console

from committee.agents import BearAnalyst, BullAnalyst, QualAnalyst, QuantAnalyst
from config import ensure_active_llm_api_key, format_llm_preflight, get_settings, refresh_llm_runtime_environment

from .context import WorkflowContext

console = Console()


def should_continue(topic, last_two, runner=None):
    return import_module(".debate", __name__).should_continue(
        topic,
        last_two,
        runner=runner,
        console=console,
        moderator_model=get_settings().moderator_model,
    )


def default_context(**overrides) -> WorkflowContext:
    """Assemble the production WorkflowContext, with any dependency overridable.

    Each phase callable defaults to a closure bound to the resolved dependencies
    (analyst classes, models, dirs, console, policy contexts); tests pass overrides
    — either a dependency (e.g. ``bull_analyst_cls=Fake``, ``results_dir=tmp``) or a
    whole phase (e.g. ``run_risk_review_phase=lambda *a, **k: "..."``) — instead of
    monkeypatching this module.
    """
    o = overrides.get
    s = get_settings()
    console_ = o("console", console)
    bull_cls = o("bull_analyst_cls", BullAnalyst)
    bear_cls = o("bear_analyst_cls", BearAnalyst)
    quant_cls = o("quant_analyst_cls", QuantAnalyst)
    qual_cls = o("qual_analyst_cls", QualAnalyst)
    results_dir = o("results_dir", s.results_dir)
    research_cache_dir = o("research_cache_dir", s.research_cache_dir)
    research_cache_mode = o("research_cache_mode", s.research_cache_mode)
    personal_policy_context = o("personal_policy_context", s.personal_policy_context)
    portfolio_position_context = o("portfolio_position_context", s.portfolio_position_context)

    def _research(ticker, asset_template=None, unconstrained=False, cache_timestamp=None):
        return import_module(".research", __name__).run_research_phase(
            ticker,
            asset_template=asset_template,
            unconstrained=unconstrained,
            cache_timestamp=cache_timestamp,
            console=console_,
            quant_model=s.quant_model,
            qual_model=s.qual_model,
            research_cache_dir_base=research_cache_dir,
            research_cache_mode=research_cache_mode,
            quant_analyst_cls=quant_cls,
            qual_analyst_cls=qual_cls,
        )

    def _debate(topic, common_background):
        return import_module(".debate", __name__).run_debate_phase(
            topic,
            common_background,
            console=console_,
            bull_analyst_cls=bull_cls,
            bear_analyst_cls=bear_cls,
            bull_name=s.bull_analyst_name,
            bear_name=s.bear_analyst_name,
            bull_model=s.bull_model,
            bear_model=s.bear_model,
            bull_background=s.bull_background,
            bear_background=s.bear_background,
            max_rounds=s.max_rounds,
            moderator_model=s.moderator_model,
        )

    def _risk(topic, transcript, common_background, *, quant_report="", qual_report="",
              evidence_bundle=None, position_context="", personal_policy=""):
        return import_module(".risk", __name__).run_risk_review_phase(
            topic,
            transcript,
            common_background,
            quant_report=quant_report,
            qual_report=qual_report,
            evidence_bundle=evidence_bundle,
            position_context=position_context,
            personal_policy=personal_policy,
            console=console_,
            risk_model=s.risk_model,
            risk_analyst_name=s.risk_analyst_name,
        )

    def _verify(topic, transcript, background=""):
        return import_module(".verification", __name__).run_verification_phase(
            topic,
            transcript,
            background=background,
            console=console_,
            fact_checker_model=s.fact_checker_model,
        )

    def _decision(topic, transcript, fact_check_report, verified_claims, *, quant_report="",
                  qual_report="", evidence_bundle=None, position_context="", risk_report="",
                  personal_policy="", include_personal_policy=True):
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
            console=console_,
            judge_model=s.judge_model,
            personal_policy_context=personal_policy_context,
        )

    def _save(topic, ticker, position_context, quant_report, qual_report, transcript,
              fact_check_report, decision, started_at, *, evidence_bundle=None, risk_report="",
              personal_policy="", include_policy_artifacts=True):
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
            results_dir=results_dir,
            console=console_,
            personal_policy_context=personal_policy_context,
            fired_policy_gates_json=s.fired_policy_gates_json,
        )

    return WorkflowContext(
        console=console_,
        run_research_phase=o("run_research_phase", _research),
        run_debate_phase=o("run_debate_phase", _debate),
        run_risk_review_phase=o("run_risk_review_phase", _risk),
        run_verification_phase=o("run_verification_phase", _verify),
        run_decision_phase=o("run_decision_phase", _decision),
        save_results=o("save_results", _save),
        ensure_openai_api_key=o("ensure_api_key", ensure_active_llm_api_key),
        refresh_llm_runtime_environment=o("refresh_llm_runtime_environment", refresh_llm_runtime_environment),
        format_llm_preflight=o("format_llm_preflight", format_llm_preflight),
        personal_policy_context=personal_policy_context,
        portfolio_position_context=portfolio_position_context,
    )


def run_workflow(topic: str, ticker: str | None = None, unconstrained: bool = False, *, ctx: WorkflowContext | None = None):
    ctx = ctx if ctx is not None else default_context()
    return import_module(".orchestrator", __name__).run_workflow(
        topic,
        ticker,
        unconstrained=unconstrained,
        ctx=ctx,
    )


__all__ = ["console", "should_continue", "default_context", "run_workflow"]
