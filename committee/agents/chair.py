import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from agents import Agent as SdkAgent
from agents import Runner, function_tool

from committee.agents._base import TranscriptTurn, format_transcript
from committee.agents.fact_checker import _TOOL_TURNS, VerifiedClaim
from committee.evidence import EvidenceBundle, FundamentalMetric, summarize_fundamental_source_quality
from committee.market_metadata import resolve_market_metadata
from config import BEAR_ANALYST_NAME, BULL_ANALYST_NAME, JUDGE_MODEL, PERSONAL_POLICY_CONTEXT, RISK_ANALYST_NAME

_PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


@lru_cache(maxsize=None)
def _load_prompt(name: str) -> str:
    """Load a chair prompt template from the project-root prompts/ directory."""
    return (_PROMPTS_DIR / name).read_text(encoding="utf-8")


def _policy_instruction_section(personal_policy: str, include_personal_policy: bool) -> str:
    if not include_personal_policy:
        return ""

    policy_text = personal_policy.strip() or PERSONAL_POLICY_CONTEXT.strip()
    if not policy_text:
        return ""

    return (
        f"个人组合政策：{policy_text}\n"
        "在做最终裁定前，先读取个人组合政策中的 `### Policy Gates (pre-Chair)` 段，并把其中的门槛视为裁决前置条件。\n"
        "硬门槛是绝对约束：如果 `Policy Gates (pre-Chair)` 中的 hard gate、DO_NOT_BUY、工具禁用或最低订单金额规则被触发，主席不得用主观判断、风格偏好或叙事包装去覆盖它，只能在这些约束内选择更低风险的可执行动作。\n"
        "执行约束：必须遵守个人组合政策中的 broker / instrument 规则；如果 broker 不允许某类工具（options、CFD、leverage、shorting），不得把这些工具写成可执行建议、替代方案或买入方式；如果可执行仓位低于 broker 最低订单金额，必须落到 `DO_NOT_BUY`。最终动作必须落到 broker 可执行的标的与仓位上。"
    )


def _gate_evaluation_instruction(include_personal_policy: bool) -> str:
    if not include_personal_policy:
        return ""
    return (
        "### Gate Evaluation\n"
        "（2-4 句：把本次决策真正触发或生效的 policy gates 单独列出来，优先引用个人组合政策中的 `### Gate Evaluation`；如果没有额外触发，也要明确写“无额外 gate 触发”。不要把它们埋进别的段落里。）"
    )


def _strip_unconstrained_policy_sections(text: str) -> str:
    if not text:
        return text

    forbidden_tokens = (
        "个人组合政策",
        "Personal Portfolio Policy",
        "Policy Gates",
        "Execution Constraints",
        "Broker-aware execution",
        "get_personal_policy",
        "Gate Evaluation",
        "broker / instrument",
        "broker minimum order",
        "最低订单金额",
        "DO_NOT_BUY",
        "leverage",
        "shorting",
        "CFD",
        "options",
    )
    lines = [line for line in text.splitlines() if not any(token in line for token in forbidden_tokens)]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


_SCORING_BANDS = _load_prompt("chair_scoring_bands.md")


_CHAIR_INSTRUCTIONS = _load_prompt("chair_debate.md")

# ── Investment decision instructions (used by the full workflow) ───────────────

_DECISION_INSTRUCTIONS = _load_prompt("chair_decision.md")


def _make_chair_tools(
    transcript: list[TranscriptTurn],
    fact_check_report: str,
    verified_claims: list[VerifiedClaim],
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    include_personal_policy: bool = True,
) -> list:
    decisive_claims_allowed = bool(
        evidence_bundle is not None
        and evidence_bundle.fundamental is not None
        and evidence_bundle.fundamental.decisive_claims_allowed
    )
    effective_personal_policy = personal_policy or (PERSONAL_POLICY_CONTEXT if include_personal_policy else "")

    @function_tool
    def get_quant_report() -> str:
        """Return the quantitative research report (technical indicators, valuation, risk metrics)."""
        return quant_report or "（未生成定量研究报告）"

    @function_tool
    def get_qual_report() -> str:
        """Return the qualitative research report (management, moat, 10-K risks, news sentiment)."""
        return qual_report or "（未生成定性研究报告）"

    @function_tool
    def get_evidence_audit() -> str:
        """Return the evidence audit summary as JSON."""
        if evidence_bundle is None:
            return "（未生成证据审计）"
        audit = evidence_bundle.diagnostics.get("evidence_audit")
        if not isinstance(audit, dict):
            return "（未生成证据审计）"
        return json.dumps(audit, ensure_ascii=False, indent=2, default=str)

    @function_tool
    def get_evidence_bundle() -> str:
        """Return the structured EvidenceBundle as JSON."""
        if evidence_bundle is None:
            return "（未生成结构化证据包）"
        return evidence_bundle.to_decisive_prompt_json()

    @function_tool
    def get_evidence_item(namespace: str, key: str) -> str:
        """Return a single evidence item from the EvidenceBundle as JSON."""
        if evidence_bundle is None:
            return "（未生成结构化证据包）"
        item = evidence_bundle.get(namespace, key)
        if item is None:
            return f"Namespace '{namespace}' or key '{key}' not found."
        if namespace == "fundamental" and isinstance(item, FundamentalMetric) and item.validation_status in {"suspect", "invalid"}:
            return (
                f"Fundamental metric '{key}' is {item.validation_status} "
                "and withheld from decisive prompt-facing evidence."
            )
        return json.dumps(item.to_dict(), ensure_ascii=False, indent=2, default=str)

    @function_tool
    def get_transcript(indexed: bool = False) -> str:
        """Return the full debate transcript. Pass indexed=True to include turn numbers."""
        return format_transcript(transcript, indexed=indexed)

    @function_tool
    def get_turn(index: int) -> str:
        """Return a single turn from the transcript by its zero-based index."""
        if 0 <= index < len(transcript):
            t = transcript[index]
            return f"[{t['speaker']}]: {t['message']}"
        return f"Index {index} out of range. Transcript has {len(transcript)} turns (0–{len(transcript) - 1})."

    @function_tool
    def get_fact_check_report() -> str:
        """Return the full fact-checking report as a markdown string."""
        return fact_check_report or "（未运行事实核验）"

    @function_tool
    def get_risk_report() -> str:
        """Return the risk review report as a markdown string."""
        return risk_report or "（未运行风险审视）"

    @function_tool
    def get_personal_policy() -> str:
        """Return the personal portfolio policy and guardrails as markdown."""
        return effective_personal_policy or "（未配置个人组合政策）"

    @function_tool
    def get_claims_by_status(status: str) -> str:
        """Return all verified claims filtered by status as JSON. Valid values: supported, partially supported, unsupported, contradicted, inference, forecast."""
        filtered = [c for c in verified_claims if c.get("status", "") == status]
        return json.dumps(filtered, ensure_ascii=False, indent=2)

    @function_tool
    def get_decisive_claims() -> str:
        """Return only the claims marked as severity=decisive as JSON."""
        if not decisive_claims_allowed:
            return "[]"
        decisive = [c for c in verified_claims if c.get("severity") == "decisive"]
        return json.dumps(decisive, ensure_ascii=False, indent=2)

    tools = [
        get_quant_report,
        get_qual_report,
        get_evidence_audit,
        get_evidence_bundle,
        get_evidence_item,
        get_transcript,
        get_turn,
        get_fact_check_report,
        get_risk_report,
        get_claims_by_status,
        get_decisive_claims,
    ]
    if include_personal_policy:
        tools.insert(9, get_personal_policy)
    return tools


def _normalize_personal_action_memo_body(body: str) -> str:
    """Collapse malformed top-level memo wrappers into the canonical body."""
    if not body:
        return body

    lines = body.splitlines()
    if not lines:
        return body

    first_line = lines[0].strip()
    if not re.match(r"^##\s+Personal Action Memo\s*$", first_line):
        return body

    marker = "\n\n### Personal Action Memo"
    next_section_index = body.find(marker)
    if next_section_index != -1:
        return body[next_section_index + len("\n\n") :].lstrip()

    return re.sub(r"^##\s+", "### ", body, count=1)


def _prepend_metadata_line(report: str, evidence_bundle: EvidenceBundle | None) -> str:
    if not evidence_bundle:
        return report

    asset = evidence_bundle.asset
    if not getattr(asset, "ticker", ""):
        return report

    market = resolve_market_metadata(
        asset.ticker,
        {
            "exchange": getattr(asset, "exchange", ""),
            "country": getattr(asset, "country", ""),
            "currency": getattr(asset, "currency", ""),
            "financialCurrency": getattr(asset, "currency", ""),
            "quoteType": "ETF" if str(getattr(asset, "asset_type", "")).lower() == "etf" else "EQUITY",
            "sector": getattr(asset, "sector", ""),
            "industry": getattr(asset, "industry", ""),
        },
    )
    metadata_line = market.metadata_line()
    body = _normalize_personal_action_memo_body(report.strip())
    if metadata_line and "**Metadata:**" not in body:
        fundamental_section = _fundamental_evidence_summary(evidence_bundle)
        if body.startswith("### Personal Action Memo"):
            next_section_index = body.find("\n\n### ", len("### Personal Action Memo"))
            if next_section_index != -1:
                action_card = body[:next_section_index].rstrip()
                remainder = body[next_section_index:].lstrip()
                sections = [section for section in (action_card, metadata_line, fundamental_section) if section]
                if remainder:
                    return "\n\n".join(sections) + "\n\n" + remainder
                return "\n\n".join(sections)

        sections = [section for section in (fundamental_section, body) if section]
        return f"{metadata_line}\n\n" + "\n\n".join(sections) if sections else metadata_line
    return report


def _fundamental_evidence_summary(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return ""

    fundamental = evidence_bundle.fundamental
    lines = ["### Fundamental Evidence Summary", ""]
    lines.append(f"- Completeness: {fundamental.fundamental_completeness_score:.2f}")
    lines.append(f"- Decisive claims allowed: {'Yes' if fundamental.decisive_claims_allowed else 'No'}")
    lines.append(f"- Action strength cap: {fundamental.action_strength_cap.replace('_', ' ').title()}")
    if fundamental.missing_drivers:
        missing = ", ".join(fundamental.missing_drivers[:5])
        if len(fundamental.missing_drivers) > 5:
            missing += ", ..."
        lines.append(f"- Missing drivers: {missing}")
    else:
        lines.append("- Missing drivers: none")

    if fundamental.metrics:
        source_counts = Counter(metric.source_type for metric in fundamental.metrics.values())
        source_mix = ", ".join(f"{source}={count}" for source, count in sorted(source_counts.items()))
        lines.append(f"- Source mix: {source_mix}")
        source_quality = summarize_fundamental_source_quality(fundamental)
        if source_quality is not None:
            lines.append(f"- Primary source share: {float(source_quality.get('primary_share', 0.0)):.2f}")
        forward_eps = fundamental.metrics.get("forward_eps")
        if forward_eps is not None and forward_eps.source_count is not None:
            lines.append(f"- Forward EPS source count: {forward_eps.source_count}")

    return "\n".join(lines)


def _decision_context_summary(evidence_bundle: EvidenceBundle | None) -> tuple[str, str, str]:
    ticker = "（未提供标的）"
    position_status = "unknown"
    action_labels = ["WAIT", "WATCHLIST", "DO_NOT_BUY"]

    if evidence_bundle is None:
        return ticker, position_status, " / ".join(action_labels)

    asset_ticker = str(getattr(evidence_bundle.asset, "ticker", "")).strip().upper()
    if asset_ticker:
        ticker = asset_ticker

    decision_context = evidence_bundle.diagnostics.get("decision_context")
    if isinstance(decision_context, dict):
        context_ticker = str(decision_context.get("ticker", "")).strip().upper()
        if context_ticker:
            ticker = context_ticker
        context_status = str(decision_context.get("position_status", "")).strip().lower()
        if context_status:
            position_status = context_status
        context_labels = decision_context.get("allowed_action_labels")
        if isinstance(context_labels, list) and context_labels:
            action_labels = [str(label).strip() for label in context_labels if str(label).strip()]
    else:
        status_item = evidence_bundle.portfolio.get("position_status")
        if status_item is not None:
            position_status = str(status_item.value).strip().lower() or "unknown"
            if position_status == "existing_position":
                action_labels = ["HOLD", "HOLD_NO_ADD", "ADD", "TRIM", "EXIT_REVIEW"]
            elif position_status == "unknown":
                action_labels = ["WAIT", "WATCHLIST", "DO_NOT_BUY"]
            else:
                action_labels = ["BUY", "WAIT", "WATCHLIST", "DO_NOT_BUY"]

    return ticker, position_status, " / ".join(action_labels)


def _missing_fundamental_drivers_summary(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return "无"

    missing = [driver for driver in evidence_bundle.fundamental.missing_fundamental_drivers if driver]
    if not missing:
        return "无"
    return " / ".join(missing)


def _decisive_claims_gate(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return "Unknown（未提供结构化证据包）"

    if evidence_bundle.fundamental.decisive_claims_allowed:
        return "Yes"

    suspect_or_invalid = [
        metric.name
        for metric in evidence_bundle.fundamental.metrics.values()
        if metric.validation_status in {"suspect", "invalid"}
    ]
    if suspect_or_invalid:
        preview = ", ".join(suspect_or_invalid[:3])
        if len(suspect_or_invalid) > 3:
            preview += ", ..."
        return (
            "No。存在 suspect / invalid 基础指标（"
            f"{preview}），这些数值不能支撑 decisive claim。若当前已有持仓，主席不得把结论写成 ADD / 加仓，"
            "必须改写为 HOLD_NO_ADD、减持、退出或 DO_NOT_BUY。"
        )

    return "No。若当前已有持仓，主席不得把结论写成 ADD / 加仓，必须改写为 HOLD_NO_ADD、减持、退出或 DO_NOT_BUY。"


def _chair_tool_prompt(
    verb: str,
    tail: str,
    *,
    include_quant_qual: bool,
    include_personal_policy: bool,
) -> str:
    """Build the tool-usage prompt shared by both chair entry points."""
    calls = ["get_evidence_audit()", "get_evidence_bundle()"]
    if include_quant_qual:
        calls += ["get_quant_report()", "get_qual_report()"]
    calls += ["get_transcript()", "get_fact_check_report()", "get_risk_report()"]
    if include_personal_policy:
        calls.append("get_personal_policy()")
    calls.append("get_decisive_claims()")
    listed = ", ".join(calls[:-1]) + ", and " + calls[-1]
    return f"{verb} {listed}{tail}"


def _run_chair(
    instructions: str,
    tools: list,
    tool_prompt: str,
    *,
    include_personal_policy: bool,
    evidence_bundle: EvidenceBundle | None,
    runner: Any | None,
) -> str:
    """Create the chair agent, run it, and decorate the output."""
    if not include_personal_policy:
        instructions = _strip_unconstrained_policy_sections(instructions)
    sdk_agent = SdkAgent(
        name="Investment Committee Chair",
        instructions=instructions,
        model=JUDGE_MODEL,
        tools=tools,
    )
    active_runner = runner or Runner
    result = active_runner.run_sync(sdk_agent, tool_prompt, max_turns=_TOOL_TURNS)
    return _prepend_metadata_line(str(result.final_output or "").strip(), evidence_bundle)


def judge_debate(
    topic: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str = "",
    verified_claims: list[VerifiedClaim] | None = None,
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    include_personal_policy: bool = True,
    runner: Any | None = None,
) -> str:
    """Score a bull/bear debate. Used standalone (no research reports required)."""
    tools = _make_chair_tools(
        transcript,
        fact_check_report,
        verified_claims or [],
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=personal_policy,
        include_personal_policy=include_personal_policy,
    )
    ticker, position_status, position_action_labels = _decision_context_summary(evidence_bundle)
    effective_personal_policy = personal_policy or (PERSONAL_POLICY_CONTEXT if include_personal_policy else "")
    instructions = _CHAIR_INSTRUCTIONS.format(
        topic=topic,
        bull_name=BULL_ANALYST_NAME,
        bear_name=BEAR_ANALYST_NAME,
        risk_name=RISK_ANALYST_NAME,
        policy_section=_policy_instruction_section(effective_personal_policy, include_personal_policy),
        ticker=ticker,
        position_status=position_status,
        position_action_labels=position_action_labels,
        missing_fundamental_drivers=_missing_fundamental_drivers_summary(evidence_bundle),
        scoring_bands=_SCORING_BANDS,
    )
    tool_prompt = _chair_tool_prompt(
        "Use",
        " to score the debate.",
        include_quant_qual=False,
        include_personal_policy=include_personal_policy,
    )
    return _run_chair(
        instructions,
        tools,
        tool_prompt,
        include_personal_policy=include_personal_policy,
        evidence_bundle=evidence_bundle,
        runner=runner,
    )


def make_investment_decision(
    topic: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str = "",
    verified_claims: list[VerifiedClaim] | None = None,
    quant_report: str = "",
    qual_report: str = "",
    position_context: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    include_personal_policy: bool = True,
    runner: Any | None = None,
) -> str:
    """
    Produce a full Personal Action Memo by synthesising research reports,
    debate quality, fact-check results, and personal portfolio policy.

    Used by the investment workflow package. Requires quant_report and
    qual_report to be populated for full signal coverage.
    """
    tools = _make_chair_tools(
        transcript, fact_check_report, verified_claims or [],
        quant_report=quant_report, qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=personal_policy,
        include_personal_policy=include_personal_policy,
    )
    ticker, position_status, position_action_labels = _decision_context_summary(evidence_bundle)
    effective_personal_policy = personal_policy or (PERSONAL_POLICY_CONTEXT if include_personal_policy else "")
    instructions = _DECISION_INSTRUCTIONS.format(
        topic=topic,
        bull_name=BULL_ANALYST_NAME,
        bear_name=BEAR_ANALYST_NAME,
        position_context=position_context or "（未配置持仓信息）",
        ticker=ticker,
        position_status=position_status,
        position_action_labels=position_action_labels,
        risk_name=RISK_ANALYST_NAME,
        policy_section=_policy_instruction_section(effective_personal_policy, include_personal_policy),
        decisive_claims_gate=_decisive_claims_gate(evidence_bundle),
        missing_fundamental_drivers=_missing_fundamental_drivers_summary(evidence_bundle),
        gate_evaluation_section=_gate_evaluation_instruction(include_personal_policy),
        scoring_bands=_SCORING_BANDS,
    )
    tool_prompt = _chair_tool_prompt(
        "Read",
        ", then produce the full Personal Action Memo following the required output format.",
        include_quant_qual=True,
        include_personal_policy=include_personal_policy,
    )
    return _run_chair(
        instructions,
        tools,
        tool_prompt,
        include_personal_policy=include_personal_policy,
        evidence_bundle=evidence_bundle,
        runner=runner,
    )
