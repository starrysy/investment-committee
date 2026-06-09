import json
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

from committee.agents import (
    BearAnalyst,
    BullAnalyst,
    TranscriptTurn,
    build_fact_check_report,
    extract_fact_claims,
    judge_debate,
    run_agent_text,
    run_fact_checking,
    verify_fact_claims,
)
from config import (
    BEAR_ANALYST_NAME,
    BEAR_BACKGROUND,
    BEAR_MODEL,
    BULL_ANALYST_NAME,
    BULL_BACKGROUND,
    BULL_MODEL,
    COMMON_BACKGROUND,
    JUDGE_MODEL,
    MAX_ROUNDS,
    MODERATOR_MODEL,
    ensure_active_llm_api_key,
    RESULTS_DIR,
)

console = Console()

# Backwards-compatible names used by older tests/scripts.
BULL_MODEL_NAME = BULL_MODEL
BEAR_MODEL_NAME = BEAR_MODEL


def ensure_openai_api_key() -> None:
    ensure_active_llm_api_key()


def should_continue(
    topic: str, last_two: list[TranscriptTurn], runner: Any | None = None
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
        MODERATOR_MODEL,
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


def save_results(
    topic: str,
    transcript: list[TranscriptTurn],
    verdict: str,
    started_at: datetime,
    fact_check_report: str = "",
) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    timestamp = started_at.strftime("%Y%m%d_%H%M%S")
    path = RESULTS_DIR / f"{timestamp}.md"

    lines = [
        "# 投资委员会讨论记录",
        "",
        f"**投资议题：** {topic}",
        f"**时间：** {started_at.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "---",
        "",
    ]
    for turn in transcript:
        lines += [f"### {turn['speaker']}", "", turn["message"], ""]
    if fact_check_report:
        lines += ["---", "", fact_check_report, ""]
    lines += ["---", "", "## 委员会主席点评", "", verdict]

    path.write_text("\n".join(lines), encoding="utf-8")
    console.print(f"\n[dim]结果已保存至 {path}[/dim]")
    return path


def run_debate(topic: str):
    ensure_openai_api_key()
    started_at = datetime.now()

    bull_agent = BullAnalyst(
        BULL_ANALYST_NAME,
        BULL_MODEL,
        topic,
        BULL_BACKGROUND,
        COMMON_BACKGROUND,
    )
    bear_agent = BearAnalyst(
        BEAR_ANALYST_NAME,
        BEAR_MODEL,
        topic,
        BEAR_BACKGROUND,
        COMMON_BACKGROUND,
    )

    transcript: list[TranscriptTurn] = []

    console.print(Rule(f"[bold yellow]Investment Topic: {topic}"))
    console.print()

    # --- Initial theses (no opponent argument exists yet) ---
    console.print(Rule("初始投资 Thesis", style="yellow"))
    bull_opening = bull_agent.open()
    transcript.append({"speaker": f"{BULL_ANALYST_NAME}（多头）", "message": bull_opening})
    console.print(
        Panel(
            bull_opening,
            title=f"[green]{BULL_ANALYST_NAME} — BULL[/green]",
            border_style="green",
        )
    )

    bear_opening = bear_agent.open()
    transcript.append({"speaker": f"{BEAR_ANALYST_NAME}（空头）", "message": bear_opening})
    console.print(
        Panel(
            bear_opening,
            title=f"[red]{BEAR_ANALYST_NAME} — BEAR[/red]",
            border_style="red",
        )
    )

    last_message = bear_opening

    # --- Main analyst rounds ---
    for round_num in range(1, MAX_ROUNDS + 1):
        console.print(Rule(f"Round {round_num}", style="dim"))

        bull_reply = bull_agent.respond(last_message)
        transcript.append({"speaker": f"{BULL_ANALYST_NAME}（多头）", "message": bull_reply})
        console.print(
            Panel(
                bull_reply,
                title=f"[green]{BULL_ANALYST_NAME} — BULL[/green]",
                border_style="green",
            )
        )
        last_message = bull_reply

        bear_reply = bear_agent.respond(last_message)
        transcript.append({"speaker": f"{BEAR_ANALYST_NAME}（空头）", "message": bear_reply})
        console.print(
            Panel(
                bear_reply,
                title=f"[red]{BEAR_ANALYST_NAME} — BEAR[/red]",
                border_style="red",
            )
        )
        last_message = bear_reply

        if round_num < MAX_ROUNDS:
            keep_going, reason = should_continue(topic, transcript[-2:])
            if not keep_going:
                console.print(f"\n[dim]主持人终止讨论：{reason}[/dim]\n")
                break

    # --- Closing views ---
    console.print(Rule("结论陈述", style="yellow"))
    transcript_text = "\n\n".join(
        f"[{t['speaker']}]: {t['message']}" for t in transcript
    )

    bull_close = bull_agent.close(transcript_text)
    transcript.append({"speaker": f"{BULL_ANALYST_NAME}（多头·结论）", "message": bull_close})
    console.print(
        Panel(
            bull_close,
            title=f"[green]{BULL_ANALYST_NAME} — 结论陈述[/green]",
            border_style="green",
        )
    )

    bear_close = bear_agent.close(transcript_text)
    transcript.append({"speaker": f"{BEAR_ANALYST_NAME}（空头·结论）", "message": bear_close})
    console.print(
        Panel(
            bear_close,
            title=f"[red]{BEAR_ANALYST_NAME} — 结论陈述[/red]",
            border_style="red",
        )
    )

    # --- Fact check ---
    console.print(Rule("[bold cyan]Fact Check[/bold cyan]"))
    console.print(f"[dim]正在等待 {JUDGE_MODEL} 抽取并核验事实 claim，请稍候…[/dim]\n")
    claims = extract_fact_claims(topic, transcript)
    verified_claims = verify_fact_claims(topic, transcript, claims)
    fact_check_report = build_fact_check_report(verified_claims)
    console.print(
        Panel(
            fact_check_report,
            title=f"[cyan]Fact Check ({JUDGE_MODEL})[/cyan]",
            border_style="cyan",
        )
    )

    # --- Chair ---
    console.print(Rule("[bold magenta]Judge's Verdict[/bold magenta]"))
    console.print(f"[dim]正在等待 {JUDGE_MODEL} 委员会主席评分，请稍候…[/dim]\n")
    verdict = judge_debate(topic, transcript, fact_check_report, verified_claims)
    console.print(
        Panel(
            verdict,
            title=f"[magenta]Judge ({JUDGE_MODEL})[/magenta]",
            border_style="magenta",
        )
    )

    save_results(topic, transcript, verdict, started_at, fact_check_report)
