from __future__ import annotations

from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule

from committee.agents import TranscriptTurn, make_investment_decision
from committee.evidence import EvidenceBundle, render_evidence_audit

from .memo import (
    decorate_final_memo,
    dedupe_memo_sections,
    extract_proxy_resolution_section,
    extract_top_level_section,
    remove_broker_execution_section,
    remove_gate_evaluation_section,
    remove_top_level_sections,
    strip_top_level_heading,
    wrap_detail_section,
)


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
    include_personal_policy: bool = True,
    *,
    console: Console,
    judge_model: str,
    personal_policy_context: str,
) -> str:
    console.print(Rule("[bold magenta]Phase 6 — Personal Action Memo[/bold magenta]"))
    console.print(f"[dim]Committee Chair synthesising with {judge_model}…[/dim]\n")
    effective_personal_policy = (personal_policy or personal_policy_context) if include_personal_policy else ""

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
        personal_policy=effective_personal_policy,
        include_personal_policy=include_personal_policy,
    )
    decision = dedupe_memo_sections(
        decorate_final_memo(
            decision,
            effective_personal_policy,
            extract_proxy_resolution_section(evidence_bundle),
        )
    )
    console.print(
        Panel(
            Markdown(decision),
            title=f"[magenta]Personal Action Memo ({judge_model})[/magenta]",
            border_style="magenta",
        )
    )
    return decision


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
    *,
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    include_policy_artifacts: bool = True,
    results_dir: Path,
    console: Console,
    personal_policy_context: str,
    fired_policy_gates_json: str,
) -> Path:
    results_dir.mkdir(exist_ok=True)
    timestamp = started_at.strftime("%Y%m%d_%H%M%S")
    path = results_dir / f"{timestamp}.md"
    from committee.market_metadata import resolve_market_metadata

    header_metadata_line = resolve_market_metadata(ticker).metadata_line() if ticker else ""
    effective_personal_policy = personal_policy if include_policy_artifacts else ""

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

    decorated_decision = dedupe_memo_sections(
        decorate_final_memo(
            decision,
            effective_personal_policy,
            extract_proxy_resolution_section(evidence_bundle),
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
    if not include_policy_artifacts:
        decision_body = remove_top_level_sections(decision_body, {"Gate Evaluation"})

    action_memo = strip_top_level_heading(
        extract_top_level_section(decision_body, "Personal Action Memo"),
        "Personal Action Memo",
    )
    gate_evaluation = extract_top_level_section(decision_body, "Gate Evaluation") if include_policy_artifacts else ""
    decision_details = remove_top_level_sections(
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
                research_lines += wrap_detail_section("Evidence Audit", render_evidence_audit(audit))
        if quant_report:
            research_lines += wrap_detail_section("定量研究报告", quant_report)
        if qual_report:
            research_lines += wrap_detail_section("定性研究报告", qual_report)
        research_lines += ["---", ""]

    debate_body = "\n\n".join(f"### {turn['speaker']}\n\n{turn['message']}" for turn in transcript)
    debate_lines: list[str] = []
    if debate_body:
        debate_lines += ["## Debate Details", ""]
        debate_lines += wrap_detail_section("Show debate transcript", debate_body)
        debate_lines += ["---", ""]

    risk_lines: list[str] = []
    if risk_report:
        risk_lines += ["## Risk Review Details", ""]
        risk_lines += wrap_detail_section("Show risk review", risk_report)
        risk_lines += ["---", ""]

    fact_lines: list[str] = []
    if fact_check_report:
        fact_lines += ["## Fact-check Details", ""]
        fact_lines += wrap_detail_section("Show fact-check report", fact_check_report)
        fact_lines += ["---", ""]

    policy_lines: list[str] = []
    if include_policy_artifacts and effective_personal_policy:
        policy_context = remove_broker_execution_section(effective_personal_policy)
        policy_context = remove_gate_evaluation_section(policy_context)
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
        evidence_path = results_dir / f"{timestamp}_evidence.json"
        evidence_path.write_text(evidence_bundle.to_json(indent=2), encoding="utf-8")
    if include_policy_artifacts:
        policy_gates_path = results_dir / f"{timestamp}_policy_gates.json"
        policy_gates_path.write_text(fired_policy_gates_json, encoding="utf-8")
    console.print(f"\n[dim]报告已保存至 {path}[/dim]")
    return path
