from __future__ import annotations

import re

from committee.evidence import EvidenceBundle


def _build_research_brief(evidence_bundle: EvidenceBundle | None, personal_policy: str | None = None) -> str:
    from config import get_settings

    settings = get_settings()
    policy_context = personal_policy if personal_policy is not None else settings.personal_policy_context
    parts: list[str] = []
    if settings.common_background:
        parts.append(settings.common_background)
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
            from committee.evidence import render_evidence_audit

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


def body_has_broker_execution_section(body: str) -> bool:
    lowered = body.casefold()
    return (
        "broker-aware execution" in lowered
        or "execution constraints" in lowered
        or "经纪商可执行约束" in body
    )


def extract_broker_execution_section(personal_policy: str) -> str:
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


def remove_broker_execution_section(personal_policy: str) -> str:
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


def remove_gate_evaluation_section(personal_policy: str) -> str:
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


def extract_gate_evaluation_section(personal_policy: str) -> str:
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


def dedupe_memo_sections(body: str) -> str:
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


def extract_top_level_section(body: str, heading: str) -> str:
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


def strip_top_level_heading(section: str, heading: str) -> str:
    if not section:
        return ""

    lines = section.splitlines()
    if lines and lines[0].strip() == f"### {heading}":
        return "\n".join(lines[1:]).lstrip()
    return section.strip()


def remove_top_level_sections(body: str, headings: set[str]) -> str:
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


def wrap_detail_section(summary: str, body: str) -> list[str]:
    if not body:
        return []
    return ["<details>", f"<summary>{summary}</summary>", "", body, "", "</details>", ""]


def extract_proxy_resolution_section(evidence_bundle: EvidenceBundle | None) -> str:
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


def decorate_final_memo(
    decision: str,
    personal_policy: str,
    proxy_resolution_section: str = "",
) -> str:
    if not decision or not personal_policy:
        return decision

    broker_section = extract_broker_execution_section(personal_policy)
    gate_evaluation_section = extract_gate_evaluation_section(personal_policy)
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
    if broker_section and not body_has_broker_execution_section(body):
        sections.append(broker_section)
    if gate_evaluation_section and gate_evaluation_section not in body:
        sections.append(gate_evaluation_section)
    if proxy_resolution_section and proxy_resolution_section not in body:
        sections.append(proxy_resolution_section)
    parts.extend(sections)
    return "\n\n".join(parts).strip()
