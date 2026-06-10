"""Runtime dependencies for the workflow orchestrator.

The orchestrator used to take ~40 keyword arguments, most of which it never
referenced (the per-phase callables already close over their own config). This
bundles the dependencies it actually uses into one object.

``WorkflowContext`` is assembled fresh on every ``run_workflow`` call from the
``workflow`` package's module-level names, so test patches applied with
``patch.object(workflow, ...)`` are captured at call time.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from rich.console import Console


@dataclass(frozen=True)
class WorkflowContext:
    console: Console
    run_research_phase: Callable[..., Any]
    run_debate_phase: Callable[..., Any]
    run_risk_review_phase: Callable[..., Any]
    run_verification_phase: Callable[..., Any]
    run_decision_phase: Callable[..., Any]
    save_results: Callable[..., Any]
    ensure_openai_api_key: Callable[[], None]
    refresh_llm_runtime_environment: Callable[[], None]
    format_llm_preflight: Callable[[], str]
    personal_policy_context: str
    portfolio_position_context: str
