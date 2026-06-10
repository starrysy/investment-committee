from __future__ import annotations

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule

from committee.agents import TranscriptTurn, run_fact_checking_fast
from committee.evidence import EvidenceBundle


def run_verification_phase(
    topic: str,
    transcript: list[TranscriptTurn],
    background: str | dict | EvidenceBundle | None = "",
    *,
    console: Console,
    fact_checker_model: str,
) -> tuple[str, list]:
    console.print(Rule("[bold cyan]Phase 5 — Fact Check[/bold cyan]"))
    console.print(f"[dim]Fast single-pass fact check with {fact_checker_model}…[/dim]\n")

    fact_check_report, verified_claims = run_fact_checking_fast(
        topic, transcript, background=background
    )

    console.print(
        Panel(
            Markdown(fact_check_report),
            title=f"[cyan]Fact Check ({fact_checker_model})[/cyan]",
            border_style="cyan",
        )
    )
    return fact_check_report, verified_claims
