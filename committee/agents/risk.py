"""Risk Analyst agent — CRO-style risk review for the investment committee."""
from __future__ import annotations

import os

from committee.agents._base import format_transcript
from committee.agents.llm import DEFAULT_RUNNER, LLMRunner, build_agent, run_text
from committee.evidence import EvidenceBundle, render_evidence_audit
from committee.prompts import load
from config import get_settings

_RISK_INSTRUCTIONS = load("risk_instructions.md")


class RiskAnalyst:
    """CRO-style risk reviewer that turns research + debate into risk actionability."""

    def __init__(self, model: str = "", runner: LLMRunner = DEFAULT_RUNNER):
        s = get_settings()
        self.model = model or s.risk_model
        self.runner = runner
        self._sdk_agent = build_agent(
            s.risk_analyst_name,
            f"{s.risk_background}\n\n{_RISK_INSTRUCTIONS}".strip(),
            self.model,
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
        return run_text(self.runner, self._sdk_agent, prompt, max_turns=1)

    analyse = review

    def save_report(self, report: str, ticker: str, output_dir: str = "reports") -> str:
        """Save a report string to a Markdown file. Returns the output path."""
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, f"{ticker.upper()}_Risk.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(report)
        return path
