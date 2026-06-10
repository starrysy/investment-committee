from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule

from committee.agents import BearAnalyst, BullAnalyst, TranscriptTurn, run_agent_text


def should_continue(
    topic: str,
    last_two: list[TranscriptTurn],
    runner: Any | None = None,
    *,
    console: Console,
    moderator_model: str,
) -> tuple[bool, str]:
    formatted = "\n\n".join(f"[{t['speaker']}]: {t['message']}" for t in last_two)
    instructions = (
        "You are an investment committee moderator. Decide whether the bull/bear "
        "analyst discussion should continue. Stop if arguments are becoming "
        "repetitive, either side has clearly conceded, or the exchange has drifted "
        "away from investment risk/reward. Respond with JSON only: "
        '{"continue": true/false, "reason": "one sentence"}'
    )
    prompt = (
        f'Investment topic: "{topic}"\n\n'
        f"Here are the two most recent analyst exchanges:\n\n{formatted}"
    )
    content = run_agent_text(
        "Investment Committee Moderator",
        moderator_model,
        instructions,
        prompt,
        runner,
    )
    try:
        data = json.loads(content or "{}")
    except json.JSONDecodeError:
        return True, "Moderator returned invalid JSON; continuing debate."

    keep_going = data.get("continue", True)
    reason = data.get("reason", "")
    return keep_going if isinstance(keep_going, bool) else True, str(reason)


def run_debate_phase(
    topic: str,
    common_background: str,
    *,
    console: Console,
    bull_analyst_cls: type[BullAnalyst],
    bear_analyst_cls: type[BearAnalyst],
    bull_name: str,
    bear_name: str,
    bull_model: str,
    bear_model: str,
    bull_background: str,
    bear_background: str,
    max_rounds: int,
    moderator_model: str,
) -> list[TranscriptTurn]:
    console.print(Rule("[bold yellow]Phase 3 — Debate[/bold yellow]"))

    bull_agent = bull_analyst_cls(
        bull_name,
        bull_model,
        topic,
        bull_background,
        common_background,
    )
    bear_agent = bear_analyst_cls(
        bear_name,
        bear_model,
        topic,
        bear_background,
        common_background,
    )

    transcript: list[TranscriptTurn] = []

    console.print(Rule("Opening — Bull", style="green"))
    bull_opening = bull_agent.open()
    transcript.append({"speaker": f"{bull_name}（多头）", "message": bull_opening})
    console.print(Panel(Markdown(bull_opening), title=f"[green]{bull_name} — BULL Opening[/green]", border_style="green"))

    console.print(Rule("Opening — Bear", style="red"))
    bear_opening = bear_agent.open()
    transcript.append({"speaker": f"{bear_name}（空头）", "message": bear_opening})
    console.print(Panel(Markdown(bear_opening), title=f"[red]{bear_name} — BEAR Opening[/red]", border_style="red"))

    last_bull_message = bull_opening
    last_bear_message = bear_opening

    for round_num in range(1, max_rounds + 1):
        label = f"Rebuttal Round {round_num}" if max_rounds > 1 else "Rebuttal"

        console.print(Rule(f"{label} — Bull", style="green"))
        bull_rebuttal = bull_agent.respond(last_bear_message)
        transcript.append({
            "speaker": f"{bull_name}（多头·反驳{' ' + str(round_num) if max_rounds > 1 else ''}）",
            "message": bull_rebuttal,
        })
        console.print(Panel(Markdown(bull_rebuttal), title=f"[green]{bull_name} — BULL {label}[/green]", border_style="green"))
        last_bull_message = bull_rebuttal

        console.print(Rule(f"{label} — Bear", style="red"))
        bear_rebuttal = bear_agent.respond(last_bull_message)
        transcript.append({
            "speaker": f"{bear_name}（空头·反驳{' ' + str(round_num) if max_rounds > 1 else ''}）",
            "message": bear_rebuttal,
        })
        console.print(Panel(Markdown(bear_rebuttal), title=f"[red]{bear_name} — BEAR {label}[/red]", border_style="red"))
        last_bear_message = bear_rebuttal

        if round_num < max_rounds:
            keep_going, reason = should_continue(
                topic,
                transcript[-2:],
                console=console,
                moderator_model=moderator_model,
            )
            if not keep_going:
                console.print(f"\n[dim]主持人终止讨论：{reason}[/dim]\n")
                break

    return transcript
