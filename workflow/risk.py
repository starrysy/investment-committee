from __future__ import annotations

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule

from committee.agents import RiskAnalyst, TranscriptTurn
from committee.evidence import EvidenceBundle


def run_risk_review_phase(
    topic: str,
    transcript: list[TranscriptTurn],
    common_background: str,
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    position_context: str = "",
    personal_policy: str = "",
    *,
    console: Console,
    risk_model: str,
    risk_analyst_name: str,
) -> str:
    console.print(Rule("[bold cyan]Phase 4 — Risk Review[/bold cyan]"))
    console.print(f"[dim]Risk Analyst synthesising with {risk_model}…[/dim]\n")

    risk_report = RiskAnalyst(model=risk_model).review(
        topic=topic,
        transcript=transcript,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        common_background=common_background,
        position_context=position_context,
        extra_context=personal_policy,
    )

    console.print(
        Panel(
            Markdown(risk_report),
            title=f"[cyan]{risk_analyst_name} ({risk_model})[/cyan]",
            border_style="cyan",
        )
    )
    return risk_report
