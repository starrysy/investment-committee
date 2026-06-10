"""Risk Analyst agent — CRO-style risk review for the investment committee."""
from __future__ import annotations

import os
from typing import Any

from agents import Agent as SdkAgent
from agents import Runner

from committee.agents._base import format_transcript
from committee.evidence import EvidenceBundle, render_evidence_audit
from config import RISK_ANALYST_NAME, RISK_BACKGROUND, RISK_MODEL

_RISK_INSTRUCTIONS = """\
You are the Risk Analyst for an investment committee.

Your role is not to be bullish or bearish.
Your role is to identify, classify, size, and monitor risks.

You must:
1. Identify the top decision-relevant risks.
2. Separate actual negative evidence from missing evidence.
3. Explain which risks affect valuation, earnings durability, timing, or portfolio sizing.
4. Assess whether the bull and bear analysts are overstating or understating risks.
5. Recommend position sizing and monitoring triggers.
6. Apply confidence penalties for evidence gaps, volatility, valuation dependence, and portfolio concentration.

Important:
- Do not automatically side with the bear.
- Absence of evidence is not evidence of absence.
- Missing evidence should reduce confidence or position size, not automatically produce a bearish verdict.
- Treat "expected but not publicly evidenced" items as context for uncertainty, not as direct negative evidence.
- If the evidence bundle or missing driver list does not contain a field, do not invent a specific value for it; treat it as a gap, not a fact.
- You must NOT invent claims or sourcing not present in the provided evidence. If a number is not in the evidence bundle, do not cite it.
- If risk is high but upside is also high, recommend smaller sizing rather than outright rejection.

Return a concise but structured markdown report with the following sections:
1. Risk taxonomy
2. Top 5 decision-relevant risks
3. Which risks are already priced in?
4. Which risks are not sufficiently evidenced?
5. Risk triggers
6. Position sizing recommendation
7. Confidence adjustment
"""


class RiskAnalyst:
    """CRO-style risk reviewer that turns research + debate into risk actionability."""

    def __init__(self, model: str = RISK_MODEL, runner: Any = Runner):
        self.model = model
        self.runner = runner
        self._sdk_agent = SdkAgent(
            name=RISK_ANALYST_NAME,
            instructions=f"{RISK_BACKGROUND}\n\n{_RISK_INSTRUCTIONS}".strip(),
            model=model,
        )

    def review(
        self,
        topic: str,
        transcript: list[dict[str, str]],
        quant_report: str = "",
        qual_report: str = "",
        evidence_bundle: EvidenceBundle | None = None,
        common_background: str = "",
        position_context: str = "",
        extra_context: str = "",
    ) -> str:
        """Return a structured risk review markdown report."""
        blocks: list[str] = [
            f"投资议题：{topic}",
        ]
        if position_context.strip():
            blocks.append(f"当前持仓：{position_context.strip()}")
        if common_background.strip():
            blocks.append("【共同研究材料】\n" + common_background.strip())
        if evidence_bundle is not None:
            blocks.append("【结构化 EvidenceBundle】\n" + evidence_bundle.to_prompt_json(indent=2))
            audit = evidence_bundle.diagnostics.get("evidence_audit")
            if isinstance(audit, dict):
                blocks.append("【Evidence Audit】\n" + render_evidence_audit(audit))
        if quant_report.strip():
            blocks.append("【定量研究报告】\n" + quant_report.strip())
        if qual_report.strip():
            blocks.append("【定性研究报告】\n" + qual_report.strip())
        if transcript:
            blocks.append("【辩论记录】\n" + format_transcript(transcript))
        if extra_context.strip():
            blocks.append("【补充要求】\n" + extra_context.strip())

        prompt = "\n\n---\n\n".join(blocks)
        result = self.runner.run_sync(self._sdk_agent, prompt, max_turns=1)
        return str(result.final_output or "").strip()

    analyse = review

    def save_report(self, report: str, ticker: str, output_dir: str = "reports") -> str:
        """Save a report string to a Markdown file. Returns the output path."""
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, f"{ticker.upper()}_Risk.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(report)
        return path
