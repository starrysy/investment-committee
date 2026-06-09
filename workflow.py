"""
Investment Committee Workflow
=============================

Six-phase pipeline that replaces the standalone debate.py:

  Phase 1 — Research   (parallel)
      QuantAnalyst  →  quant_report
      QualAnalyst   →  qual_report

  Phase 2 — Evidence Audit
      Audit bundle quality and surface critical missing evidence

  Phase 3 — Debate     (sequential, grounded in research + audit)
      Bull opens  →  Bear opens  →  N rounds  →  closings

  Phase 4 — Risk Review
      RiskAnalyst  →  risk_report + sizing / trigger guidance

  Phase 5 — Verification
      FactChecker  →  verified_claims + fact_check_report

  Phase 6 — Decision
      Committee Chair  →  Personal Action Memo

Usage
-----
    # With a ticker (full research pipeline):
    python main.py NVDA

    # Free-form topic (skips quant/qual research):
    python main.py "Should we buy NVIDIA given current AI capex cycle?"
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.spinner import Spinner
from rich.status import Status

from committee.agents import (
    BearAnalyst,
    BullAnalyst,
    QuantAnalyst,
    QualAnalyst,
    RiskAnalyst,
    TranscriptTurn,
    build_fact_check_report,
    extract_fact_claims,
    make_investment_decision,
    run_agent_text,
    run_fact_checking_fast,
    verify_fact_claims,
)
from committee.evidence import (
    EvidenceBundle,
    build_evidence_audit,
    build_portfolio_bundle,
    render_evidence_audit,
)
from committee.market_metadata import resolve_market_metadata
from config import (
    BEAR_ANALYST_NAME,
    BEAR_BACKGROUND,
    BEAR_MODEL,
    BULL_ANALYST_NAME,
    BULL_BACKGROUND,
    BULL_MODEL,
    COMMON_BACKGROUND,
    FACT_CHECKER_MODEL,
    JUDGE_MODEL,
    MAX_ROUNDS,
    MODERATOR_MODEL,
    QUAL_MODEL,
    QUANT_MODEL,
    RISK_ANALYST_NAME,
    RISK_MODEL,
    PORTFOLIO_POSITION_CONTEXT,
    PORTFOLIO_POSITIONS,
    RESULTS_DIR,
    FIRED_POLICY_GATES_JSON,
    PERSONAL_POLICY_CONTEXT,
    PORTFOLIO_POSITION,
    PORTFOLIO_SCOPE,
    format_llm_preflight,
    ensure_active_llm_api_key,
    refresh_llm_runtime_environment,
)

console = Console()

# ---------------------------------------------------------------------------
# Backwards-compat shims (used by tests that import from debate/workflow)
# ---------------------------------------------------------------------------
BULL_MODEL_NAME = BULL_MODEL
BEAR_MODEL_NAME = BEAR_MODEL


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

def ensure_openai_api_key() -> None:
    ensure_active_llm_api_key()


# ---------------------------------------------------------------------------
# Phase 1: Research
# ---------------------------------------------------------------------------

def _build_research_brief(evidence_bundle: EvidenceBundle | None, personal_policy: str | None = None) -> str:
    """Combine static background and structured evidence into a single prompt block."""
    policy_context = personal_policy if personal_policy is not None else PERSONAL_POLICY_CONTEXT
    parts: list[str] = []
    if COMMON_BACKGROUND:
        parts.append(COMMON_BACKGROUND)
    if policy_context:
        parts.append(policy_context)
    if evidence_bundle is not None:
        missing_drivers = []
        if evidence_bundle.fundamental is not None:
            missing_drivers = list(evidence_bundle.fundamental.missing_fundamental_drivers)
        parts.append(evidence_bundle.to_prompt_text())
        if missing_drivers:
            parts.append(
                "【缺失的基础驱动列表】\n"
                + "\n".join(f"- {driver}" for driver in missing_drivers)
            )
            parts.append("【证据边界】缺失项只能作为缺口或置信度折扣，不得补写成具体数值、百分比或份额。")
        audit = evidence_bundle.diagnostics.get("evidence_audit")
        if isinstance(audit, dict):
            parts.append(render_evidence_audit(audit))
        proxy_resolution = evidence_bundle.diagnostics.get("proxy_resolution")
        if isinstance(proxy_resolution, dict):
            proxy_lines = ["【可交易代理】"]
            analysis_target = str(proxy_resolution.get("analysis_target", "")).strip()
            execution_target = str(proxy_resolution.get("execution_target", "")).strip()
            options = proxy_resolution.get("tradable_proxy_options", [])
            note = str(proxy_resolution.get("note", "")).strip()
            if analysis_target:
                proxy_lines.append(f"- Analysis target: {analysis_target}")
            if options:
                proxy_lines.append(f"- Tradable proxy options: {', '.join(str(option) for option in options if str(option).strip())}")
            if execution_target:
                proxy_lines.append(f"- Execution target: {execution_target}")
            if note:
                proxy_lines.append(f"- Note: {note}")
            parts.append("\n".join(proxy_lines))
    return "\n\n---\n\n".join(parts)


def _extract_broker_execution_section(personal_policy: str) -> str:
    """Lift the broker execution constraints out of the policy context for the final memo."""
    if not personal_policy:
        return ""

    lines = personal_policy.splitlines()
    start_index: int | None = None
    for index, line in enumerate(lines):
        if line.strip() == "### Execution Constraints":
            start_index = index
            break

    if start_index is None:
        return ""

    section_lines = ["## Broker-aware execution", ""]
    for line in lines[start_index + 1 :]:
        if line.startswith("### "):
            break
        if line.strip():
            section_lines.append(line)

    if len(section_lines) <= 2:
        return ""
    return "\n".join(section_lines).strip()


def _remove_broker_execution_section(personal_policy: str) -> str:
    """Remove the broker execution block so the final report only renders it once."""
    if not personal_policy:
        return personal_policy

    lines = personal_policy.splitlines()
    start_index: int | None = None
    for index, line in enumerate(lines):
        if line.strip() == "### Execution Constraints":
            start_index = index
            break

    if start_index is None:
        return personal_policy

    end_index = len(lines)
    for index, line in enumerate(lines[start_index + 1 :], start=start_index + 1):
        if line.startswith("### "):
            end_index = index
            break

    remaining_lines = lines[:start_index] + lines[end_index:]
    while remaining_lines and not remaining_lines[-1].strip():
        remaining_lines.pop()
    return "\n".join(remaining_lines).strip()


def _extract_gate_evaluation_section(personal_policy: str) -> str:
    """Lift the gate evaluation block out of the policy context for the final memo."""
    if not personal_policy:
        return ""

    lines = personal_policy.splitlines()
    start_index: int | None = None
    for index, line in enumerate(lines):
        if line.strip() == "### Gate Evaluation":
            start_index = index
            break

    if start_index is None:
        return ""

    section_lines = ["### Gate Evaluation", ""]
    for line in lines[start_index + 1 :]:
        if line.startswith("### "):
            break
        if line.strip():
            section_lines.append(line)

    if len(section_lines) <= 2:
        return ""
    return "\n".join(section_lines).strip()


def _body_has_broker_execution_section(body: str) -> bool:
    """Detect whether the memo body already includes a broker-execution section."""
    lowered = body.casefold()
    return (
        "broker-aware execution" in lowered
        or "execution constraints" in lowered
        or "经纪商可执行约束" in body
    )


def _dedupe_memo_sections(body: str) -> str:
    """Keep only the first instance of each top-level memo section heading."""
    if not body:
        return body

    lines = body.splitlines()
    seen_headings: set[str] = set()
    result: list[str] = []
    index = 0

    while index < len(lines):
        line = lines[index]
        match = re.match(r"^(#{3,6})\s+(.+?)\s*$", line)
        if match and len(match.group(1)) == 3:
            heading = match.group(2).strip()
            if heading in seen_headings:
                index += 1
                while index < len(lines):
                    next_line = lines[index]
                    next_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", next_line)
                    if next_match and len(next_match.group(1)) <= 3:
                        break
                    index += 1
                continue
            seen_headings.add(heading)

        result.append(line)
        index += 1

    while result and not result[-1].strip():
        result.pop()
    return "\n".join(result)


def _extract_top_level_section(body: str, heading: str) -> str:
    """Return a single top-level memo section, preserving its heading and body."""
    if not body:
        return ""

    lines = body.splitlines()
    start_index: int | None = None
    target_heading = f"### {heading}"
    for index, line in enumerate(lines):
        if line.strip() == target_heading:
            start_index = index
            break

    if start_index is None:
        return ""

    section_lines = [lines[start_index]]
    for line in lines[start_index + 1 :]:
        next_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if next_match and len(next_match.group(1)) <= 3:
            break
        section_lines.append(line)

    while section_lines and not section_lines[-1].strip():
        section_lines.pop()
    return "\n".join(section_lines).strip()


def _strip_top_level_heading(section: str, heading: str) -> str:
    """Remove the leading top-level heading while preserving the section body."""
    if not section:
        return ""

    lines = section.splitlines()
    if lines and lines[0].strip() == f"### {heading}":
        return "\n".join(lines[1:]).lstrip()
    return section.strip()


def _remove_top_level_sections(body: str, headings: set[str]) -> str:
    """Remove one or more top-level memo sections from a markdown body."""
    if not body:
        return body

    lines = body.splitlines()
    result: list[str] = []
    index = 0

    while index < len(lines):
        line = lines[index]
        match = re.match(r"^(#{3,6})\s+(.+?)\s*$", line)
        if match and len(match.group(1)) == 3 and match.group(2).strip() in headings:
            index += 1
            while index < len(lines):
                next_line = lines[index]
                next_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", next_line)
                if next_match and len(next_match.group(1)) <= 3:
                    break
                index += 1
            continue

        result.append(line)
        index += 1

    while result and not result[-1].strip():
        result.pop()
    return "\n".join(result).strip()


def _wrap_detail_section(summary: str, body: str) -> list[str]:
    """Wrap a long markdown block in a collapsible details section."""
    if not body:
        return []
    return ["<details>", f"<summary>{summary}</summary>", "", body, "", "</details>", ""]


def _remove_gate_evaluation_section(personal_policy: str) -> str:
    """Remove the gate evaluation block so the final report only renders it once."""
    if not personal_policy:
        return personal_policy

    lines = personal_policy.splitlines()
    start_index: int | None = None
    for index, line in enumerate(lines):
        if line.strip() == "### Gate Evaluation":
            start_index = index
            break

    if start_index is None:
        return personal_policy

    end_index = len(lines)
    for index, line in enumerate(lines[start_index + 1 :], start=start_index + 1):
        if line.startswith("### "):
            end_index = index
            break

    remaining_lines = lines[:start_index] + lines[end_index:]
    while remaining_lines and not remaining_lines[-1].strip():
        remaining_lines.pop()
    return "\n".join(remaining_lines).strip()


def _extract_proxy_resolution_section(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None:
        return ""

    proxy_resolution = evidence_bundle.diagnostics.get("proxy_resolution")
    if not isinstance(proxy_resolution, dict):
        return ""

    analysis_target = str(proxy_resolution.get("analysis_target", "")).strip()
    execution_target = str(proxy_resolution.get("execution_target", "")).strip()
    options = [str(option).strip() for option in proxy_resolution.get("tradable_proxy_options", []) if str(option).strip()]
    note = str(proxy_resolution.get("note", "")).strip()
    if not any((analysis_target, execution_target, options, note)):
        return ""

    lines = ["## Tradable Proxy Resolution", ""]
    if analysis_target:
        lines.append(f"- Analysis target: {analysis_target}")
    if options:
        lines.append(f"- Tradable proxy options: {', '.join(options)}")
    if execution_target:
        lines.append(f"- Execution target: {execution_target}")
    if note:
        lines.append(f"- Note: {note}")
    return "\n".join(lines).strip()


def _decorate_final_memo(
    decision: str,
    personal_policy: str,
    proxy_resolution_section: str = "",
) -> str:
    """Ensure the final memo carries the broker and gate-evaluation sections."""
    if not decision or not personal_policy:
        return decision

    broker_section = _extract_broker_execution_section(personal_policy)
    gate_evaluation_section = _extract_gate_evaluation_section(personal_policy)
    if not broker_section and not gate_evaluation_section:
        return decision

    body = decision.strip()
    if not body:
        return decision

    metadata_line = ""
    body_lines = body.splitlines()
    if body_lines and body_lines[0].startswith("**Metadata:**"):
        metadata_line = body_lines[0].strip()
        body = "\n".join(body_lines[1:]).lstrip("\n")

    parts: list[str] = []
    if metadata_line:
        parts.append(metadata_line)
    if body:
        parts.append(body)
    sections: list[str] = []
    if broker_section and not _body_has_broker_execution_section(body):
        sections.append(broker_section)
    if gate_evaluation_section and gate_evaluation_section not in body:
        sections.append(gate_evaluation_section)
    if proxy_resolution_section and proxy_resolution_section not in body:
        sections.append(proxy_resolution_section)
    parts.extend(sections)
    return "\n\n".join(parts).strip()


def run_research_phase(
    ticker: str | None,
    asset_template: str | None = None,
    unconstrained: bool = False,
) -> tuple[str, str, EvidenceBundle | None]:
    """
    Run QuantAnalyst and QualAnalyst in parallel.

    Returns (quant_report, qual_report, evidence_bundle). If ticker is None, the
    bundle is None and the debate falls back to COMMON_BACKGROUND.
    """
    if not ticker:
        return "", "", None

    quant_report = qual_report = ""
    quant_bundle: EvidenceBundle | None = None
    qual_bundle: EvidenceBundle | None = None
    market = resolve_market_metadata(ticker)
    asset_template = asset_template or market.market_template

    console.print(Rule("[bold blue]Phase 1 — Research[/bold blue]"))
    console.print(f"[dim]Asset template routed before research: {asset_template}[/dim]")
    console.print(f"[dim]{market.metadata_line()}[/dim]")

    with Status(
        f"[blue]Running QuantAnalyst + QualAnalyst for {ticker.upper()} as {asset_template} (parallel)…[/blue]",
        console=console,
        spinner="dots",
    ):
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_quant = pool.submit(
                QuantAnalyst(model=QUANT_MODEL).research,
                ticker,
                "2y",
                extra_context=f"Asset template routed before research: {asset_template}",
            )
            fut_qual = pool.submit(
                QualAnalyst(model=QUAL_MODEL).research,
                ticker,
                extra_context=f"Asset template routed before research: {asset_template}",
            )
            for fut in as_completed([fut_quant, fut_qual]):
                if fut is fut_quant:
                    quant_report, quant_bundle = fut.result()
                else:
                    qual_report, qual_bundle = fut.result()

    asset_bundle = quant_bundle or qual_bundle
    if quant_bundle is not None and qual_bundle is not None and quant_bundle is not qual_bundle:
        asset_bundle = asset_bundle.merge(qual_bundle)

    if asset_bundle is not None:
        asset_bundle.diagnostics["asset_template"] = asset_template
        if not unconstrained:
            asset_bundle = asset_bundle.merge(
                build_portfolio_bundle(
                    asset_bundle.asset,
                    PORTFOLIO_POSITIONS,
                    PORTFOLIO_POSITION_CONTEXT,
                    current_position=PORTFOLIO_POSITION,
                    portfolio_scope=PORTFOLIO_SCOPE,
                )
            )
        asset_bundle.diagnostics["evidence_audit"] = build_evidence_audit(asset_bundle)

    console.print(
        Panel(
            f"Quant report: {len(quant_report):,} chars\n"
            f"Qual  report: {len(qual_report):,} chars",
            title="[blue]Research complete[/blue]",
            border_style="blue",
        )
    )
    if asset_bundle is not None:
        console.print(
            Panel(
                render_evidence_audit(asset_bundle.diagnostics["evidence_audit"]),
                title="[cyan]Phase 2 — Evidence Audit[/cyan]",
                border_style="cyan",
            )
        )
    return quant_report, qual_report, asset_bundle


# ---------------------------------------------------------------------------
# Phase 3: Debate
# ---------------------------------------------------------------------------

def should_continue(
    topic: str,
    last_two: list[TranscriptTurn],
    runner: Any | None = None,
) -> tuple[bool, str]:
    """Ask the moderator whether the debate should continue for another round."""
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


def run_debate_phase(
    topic: str,
    common_background: str,
) -> list[TranscriptTurn]:
    """
    Run the structured debate:
      - Bull opening
      - Bear opening
      - MAX_ROUNDS × (Bull rebuttal → Bear rebuttal)

    With max_rounds = 1 (default) this is exactly 4 turns.
    Increase max_rounds in settings.toml for deeper exchanges.
    No moderator check, no closing statements.
    """
    console.print(Rule("[bold yellow]Phase 3 — Debate[/bold yellow]"))

    bull_agent = BullAnalyst(
        BULL_ANALYST_NAME,
        BULL_MODEL,
        topic,
        BULL_BACKGROUND,
        common_background,
    )
    bear_agent = BearAnalyst(
        BEAR_ANALYST_NAME,
        BEAR_MODEL,
        topic,
        BEAR_BACKGROUND,
        common_background,
    )

    transcript: list[TranscriptTurn] = []

    # ── Turn 1: Bull opening ────────────────────────────────────────────────
    console.print(Rule("Opening — Bull", style="green"))
    bull_opening = bull_agent.open()
    transcript.append({"speaker": f"{BULL_ANALYST_NAME}（多头）", "message": bull_opening})
    console.print(Panel(
        bull_opening,
        title=f"[green]{BULL_ANALYST_NAME} — BULL Opening[/green]",
        border_style="green",
    ))

    # ── Turn 2: Bear opening ────────────────────────────────────────────────
    console.print(Rule("Opening — Bear", style="red"))
    bear_opening = bear_agent.open()
    transcript.append({"speaker": f"{BEAR_ANALYST_NAME}（空头）", "message": bear_opening})
    console.print(Panel(
        bear_opening,
        title=f"[red]{BEAR_ANALYST_NAME} — BEAR Opening[/red]",
        border_style="red",
    ))

    last_bull_message = bull_opening
    last_bear_message = bear_opening

    # ── Rebuttal rounds (controlled by MAX_ROUNDS in settings.toml) ─────────
    for round_num in range(1, MAX_ROUNDS + 1):
        label = f"Rebuttal Round {round_num}" if MAX_ROUNDS > 1 else "Rebuttal"

        console.print(Rule(f"{label} — Bull", style="green"))
        bull_rebuttal = bull_agent.respond(last_bear_message)
        transcript.append({
            "speaker": f"{BULL_ANALYST_NAME}（多头·反驳{' ' + str(round_num) if MAX_ROUNDS > 1 else ''}）",
            "message": bull_rebuttal,
        })
        console.print(Panel(
            bull_rebuttal,
            title=f"[green]{BULL_ANALYST_NAME} — BULL {label}[/green]",
            border_style="green",
        ))
        last_bull_message = bull_rebuttal

        console.print(Rule(f"{label} — Bear", style="red"))
        bear_rebuttal = bear_agent.respond(last_bull_message)
        transcript.append({
            "speaker": f"{BEAR_ANALYST_NAME}（空头·反驳{' ' + str(round_num) if MAX_ROUNDS > 1 else ''}）",
            "message": bear_rebuttal,
        })
        console.print(Panel(
            bear_rebuttal,
            title=f"[red]{BEAR_ANALYST_NAME} — BEAR {label}[/red]",
            border_style="red",
        ))
        last_bear_message = bear_rebuttal

    return transcript


# ---------------------------------------------------------------------------
# Phase 4: Risk Review
# ---------------------------------------------------------------------------

def run_risk_review_phase(
    topic: str,
    transcript: list[TranscriptTurn],
    common_background: str,
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    position_context: str = "",
    personal_policy: str = "",
) -> str:
    """Run the CRO-style risk review after the bull/bear debate."""
    console.print(Rule("[bold cyan]Phase 4 — Risk Review[/bold cyan]"))
    console.print(f"[dim]Risk Analyst synthesising with {RISK_MODEL}…[/dim]\n")

    risk_report = RiskAnalyst(model=RISK_MODEL).review(
        topic=topic,
        transcript=transcript,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        common_background=common_background,
        position_context=position_context,
        extra_context=personal_policy or PERSONAL_POLICY_CONTEXT,
    )

    console.print(Panel(
        risk_report,
        title=f"[cyan]{RISK_ANALYST_NAME} ({RISK_MODEL})[/cyan]",
        border_style="cyan",
    ))
    return risk_report


# ---------------------------------------------------------------------------
# Phase 5: Fact-check
# ---------------------------------------------------------------------------

def run_verification_phase(
    topic: str,
    transcript: list[TranscriptTurn],
    background: str | dict | EvidenceBundle | None = "",
) -> tuple[str, list]:
    """
    Extract and verify all factual claims from the debate transcript.

    Uses the fast single-pass checker: one LLM call, no tool calls, only
    DATA_FACT claims are evidence-verified, duplicates are dropped.

    Args:
        background: The evidence to verify against — should be an EvidenceBundle
                    or a serialized view of it so claims are checked against
                    live data, not just the static common.md file.

    Returns (fact_check_report_markdown, verified_claims_list).
    """
    console.print(Rule("[bold cyan]Phase 5 — Fact Check[/bold cyan]"))
    console.print(f"[dim]Fast single-pass fact check with {FACT_CHECKER_MODEL}…[/dim]\n")

    fact_check_report, verified_claims = run_fact_checking_fast(
        topic, transcript, background=background
    )

    console.print(Panel(
        fact_check_report,
        title=f"[cyan]Fact Check ({FACT_CHECKER_MODEL})[/cyan]",
        border_style="cyan",
    ))
    return fact_check_report, verified_claims


# ---------------------------------------------------------------------------
# Phase 6: Personal Action Memo
# ---------------------------------------------------------------------------

def run_decision_phase(
    topic: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str,
    verified_claims: list,
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    position_context: str = "",
    risk_report: str = "",
    personal_policy: str = "",
) -> str:
    """
    Ask the Committee Chair to synthesise all inputs and produce a Personal Action Memo.
    """
    console.print(Rule("[bold magenta]Phase 6 — Personal Action Memo[/bold magenta]"))
    console.print(f"[dim]Committee Chair synthesising with {JUDGE_MODEL}…[/dim]\n")

    decision = make_investment_decision(
        topic=topic,
        transcript=transcript,
        risk_report=risk_report,
        fact_check_report=fact_check_report,
        verified_claims=verified_claims,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=position_context,
        personal_policy=personal_policy or PERSONAL_POLICY_CONTEXT,
    )
    decision = _dedupe_memo_sections(
        _decorate_final_memo(
            decision,
            personal_policy or PERSONAL_POLICY_CONTEXT,
            _extract_proxy_resolution_section(evidence_bundle),
        )
    )
    console.print(Panel(
        decision,
        title=f"[magenta]Personal Action Memo ({JUDGE_MODEL})[/magenta]",
        border_style="magenta",
    ))
    return decision


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def save_results(
    topic: str,
    ticker: str | None,
    position_context: str,
    quant_report: str,
    qual_report: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str,
    decision: str,
    started_at: datetime,
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    timestamp = started_at.strftime("%Y%m%d_%H%M%S")
    path = RESULTS_DIR / f"{timestamp}.md"
    header_metadata_line = resolve_market_metadata(ticker).metadata_line() if ticker else ""

    header_lines = [
        "# Personal Action Memo",
        "",
        f"**投资议题：** {topic}",
    ]
    if ticker:
        header_lines.append(f"**标的代码：** {ticker.upper()}")
        header_lines.append(header_metadata_line)
    if position_context:
        header_lines.append(f"**当前持仓：** {position_context}")
    header_lines += [
        f"**时间：** {started_at.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "---",
        "",
    ]

    decorated_decision = _dedupe_memo_sections(
        _decorate_final_memo(
            decision,
            personal_policy,
            _extract_proxy_resolution_section(evidence_bundle),
        )
    )
    decision_metadata = ""
    decision_body = decorated_decision
    if decision_body.startswith("**Metadata:**"):
        split_index = decision_body.find("\n")
        if split_index != -1:
            decision_metadata = decision_body[:split_index].strip()
            decision_body = decision_body[split_index + 1 :].lstrip()
            if decision_metadata == header_metadata_line:
                decision_metadata = ""

    action_memo = _strip_top_level_heading(
        _extract_top_level_section(decision_body, "Personal Action Memo"),
        "Personal Action Memo",
    )
    gate_evaluation = _extract_top_level_section(decision_body, "Gate Evaluation")
    decision_details = _remove_top_level_sections(
        decision_body,
        {"Personal Action Memo", "Gate Evaluation"},
    )

    decision_lines: list[str] = []
    if decision_metadata:
        decision_lines += [decision_metadata, ""]
    if action_memo:
        decision_lines += [action_memo, ""]
    if gate_evaluation:
        decision_lines += [gate_evaluation, ""]
    if decision_details:
        decision_lines += ["## Decision Details", "", decision_details, "", "---", ""]
    else:
        decision_lines += ["---", ""]

    research_lines: list[str] = []
    if quant_report or qual_report or evidence_bundle is not None:
        research_lines += ["## Research Details", ""]
        if evidence_bundle is not None:
            audit = evidence_bundle.diagnostics.get("evidence_audit")
            if isinstance(audit, dict):
                research_lines += _wrap_detail_section("Evidence Audit", render_evidence_audit(audit))
        if quant_report:
            research_lines += _wrap_detail_section("定量研究报告", quant_report)
        if qual_report:
            research_lines += _wrap_detail_section("定性研究报告", qual_report)
        research_lines += ["---", ""]

    debate_body = "\n\n".join(f"### {turn['speaker']}\n\n{turn['message']}" for turn in transcript)
    debate_lines: list[str] = []
    if debate_body:
        debate_lines += ["## Debate Details", ""]
        debate_lines += _wrap_detail_section("Show debate transcript", debate_body)
        debate_lines += ["---", ""]

    risk_lines: list[str] = []
    if risk_report:
        risk_lines += ["## Risk Review Details", ""]
        risk_lines += _wrap_detail_section("Show risk review", risk_report)
        risk_lines += ["---", ""]

    fact_lines: list[str] = []
    if fact_check_report:
        fact_lines += ["## Fact-check Details", ""]
        fact_lines += _wrap_detail_section("Show fact-check report", fact_check_report)
        fact_lines += ["---", ""]

    policy_lines: list[str] = []
    if personal_policy:
        policy_context = _remove_broker_execution_section(personal_policy)
        policy_context = _remove_gate_evaluation_section(policy_context)
        if policy_context.startswith("## Personal Portfolio Policy"):
            policy_context = policy_context.split("\n\n", 1)[1].lstrip() if "\n\n" in policy_context else ""
        policy_lines += [
            "## Personal Portfolio Policy Details",
            "",
            "<details>",
            "<summary>Show full policy context</summary>",
            "",
            f"**个人组合政策：** {policy_context}",
            "",
            "</details>",
            "",
            "---",
            "",
        ]

    all_lines = header_lines + decision_lines + research_lines + debate_lines + risk_lines + fact_lines + policy_lines
    path.write_text("\n".join(all_lines), encoding="utf-8")
    if evidence_bundle is not None:
        evidence_path = RESULTS_DIR / f"{timestamp}_evidence.json"
        evidence_path.write_text(evidence_bundle.to_json(indent=2), encoding="utf-8")
    policy_gates_path = RESULTS_DIR / f"{timestamp}_policy_gates.json"
    policy_gates_path.write_text(FIRED_POLICY_GATES_JSON, encoding="utf-8")
    console.print(f"\n[dim]报告已保存至 {path}[/dim]")
    return path


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

def run_workflow(topic: str, ticker: str | None = None, unconstrained: bool = False) -> Path:
    """
    Run the full investment committee workflow.

    Args:
        topic:         The investment thesis or question (e.g. "Is NVDA a buy at current levels?").
        ticker:        Optional stock ticker. When provided, Phase 1 runs live quant + qual research
                       that grounds the debate. When omitted, the debate runs on COMMON_BACKGROUND only.
        unconstrained: When True, all portfolio positions, risk limits, execution constraints,
                       and behavioural rules are stripped. The committee debates the ticker/topic
                       on its merits alone with no personal-portfolio context.

    Returns:
        Path to the saved Markdown report.
    """
    load_dotenv()
    refresh_llm_runtime_environment()
    console.print(f"[dim]LLM preflight: {format_llm_preflight()}[/dim]")
    ensure_openai_api_key()
    started_at = datetime.now()

    console.print(Rule(f"[bold yellow]Investment Committee: {topic}[/bold yellow]"))
    if ticker:
        console.print(f"[dim]Ticker: {ticker.upper()}[/dim]\n")
    if unconstrained:
        console.print("[yellow]⚠ Unconstrained mode: positions, risk limits, and policy rules are ignored.[/yellow]\n")

    effective_policy = "" if unconstrained else PERSONAL_POLICY_CONTEXT
    effective_position_context = "" if unconstrained else PORTFOLIO_POSITION_CONTEXT

    # Phase 1 — Research
    quant_report, qual_report, evidence_bundle = run_research_phase(ticker, unconstrained=unconstrained)

    # Build the shared background: static common_background + live structured evidence
    common_background = _build_research_brief(evidence_bundle, personal_policy=effective_policy)

    # Phase 3 — Debate
    transcript = run_debate_phase(topic, common_background)

    # Phase 4 — Risk Review
    risk_report = run_risk_review_phase(
        topic,
        transcript,
        common_background,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=effective_position_context,
        personal_policy=effective_policy,
    )

    # Phase 5 — Verification
    fact_check_report, verified_claims = run_verification_phase(
        topic, transcript, background=evidence_bundle or common_background
    )

    # Phase 6 — Decision
    decision = run_decision_phase(
        topic=topic,
        transcript=transcript,
        risk_report=risk_report,
        fact_check_report=fact_check_report,
        verified_claims=verified_claims,
        quant_report=quant_report,
        qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        position_context=effective_position_context,
        personal_policy=effective_policy,
    )

    # Save
    return save_results(
        topic=topic,
        ticker=ticker,
        position_context=effective_position_context,
        quant_report=quant_report,
        qual_report=qual_report,
        transcript=transcript,
        risk_report=risk_report,
        fact_check_report=fact_check_report,
        decision=decision,
        started_at=started_at,
        evidence_bundle=evidence_bundle,
        personal_policy=effective_policy,
    )
