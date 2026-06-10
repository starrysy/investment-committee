"""Markdown rendering for the personal portfolio policy.

Pure presentation layer over the policy engine in committee.portfolio_policy:
turns policy / execution / positions data into the human-readable summary.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from committee.portfolio_policy import (
    _as_text,
    _build_gate_buckets,
    _classify_policy_rules,
    _classify_position,
    _format_policy_pct,
    _incomplete_portfolio_scope_message,
    _is_active_position,
)


def _format_pct(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        return raw if raw.endswith("%") else f"{raw}%"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(amount) <= 1:
        amount *= 100
    return f"{amount:.1f}%"


def _format_rule_bullets(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items if item]


def _build_policy_gate_lines(
    policy: dict[str, Any],
    execution: dict[str, Any] | None,
) -> list[str]:
    gate_buckets = _build_gate_buckets(policy, execution)
    return [
        "- Policy gates are evaluated before the Chair makes the final decision.",
        (
            "Active Constraints are standing rules: broker minimum order, instrument bans, and portfolio risk caps."
        ),
        (
            "Triggered Warnings are runtime warnings for a specific action; the static snapshot below only lists scope-based warnings."
        ),
        (
            "Blocking Gates are only the rules that directly prevent the action; a static policy snapshot may show none."
        ),
        f"- Active Constraints currently listed: {len(gate_buckets['active_constraints'])}.",
        f"- Triggered Warnings currently listed: {len(gate_buckets['triggered_gates'])}.",
        f"- Blocking Gates currently listed: {len(gate_buckets['blocking_gates'])}.",
    ]


def _build_fired_gate_lines(
    policy: dict[str, Any],
    execution: dict[str, Any] | None,
) -> list[str]:
    buckets = _build_gate_buckets(policy, execution)

    lines = ["### Gate Evaluation", "", "#### Active Constraints"]
    lines.extend(
        _format_rule_bullets([item["message"] for item in buckets["active_constraints"]])
        if buckets["active_constraints"]
        else ["- None identified."]
    )
    lines += ["", "#### Triggered Warnings"]
    lines.extend(
        _format_rule_bullets([item["message"] for item in buckets["triggered_gates"]])
        if buckets["triggered_gates"]
        else ["- None currently triggered."]
    )
    lines += ["", "#### Blocking Gates"]
    lines.extend(
        _format_rule_bullets([item["message"] for item in buckets["blocking_gates"]])
        if buckets["blocking_gates"]
        else ["- None currently blocking."]
    )

    return lines


def build_portfolio_policy_summary(
    positions: list[dict[str, Any]] | None,
    policy: dict[str, Any] | None,
    execution: dict[str, Any] | None = None,
) -> str:
    policy = policy or {}
    execution = execution or {}
    positions = [p for p in (positions or []) if isinstance(p, dict) and _is_active_position(p)]

    profile = policy.get("profile", {})
    portfolio_scope = policy.get("portfolio_scope", {})
    risk_limits = policy.get("risk_limits", {})
    behaviour_rules = policy.get("behaviour_rules", {})
    rule_classification = _classify_policy_rules(policy, execution)

    scope_value = _as_text(portfolio_scope.get("scope"), "unknown").lower()
    scope_label = {
        "full_portfolio": "full portfolio",
        "declared_positions_only": "based on declared positions only",
        "unknown": "unknown scope",
    }.get(scope_value, scope_value)
    scope_complete = scope_value == "full_portfolio" and bool(portfolio_scope.get("total_portfolio_value_known", False))
    sizing_confidence = "exact GBP sizing allowed" if scope_complete else "indicative only"
    partial_scope_note = ""
    if not scope_complete:
        partial_scope_note = f"- {_incomplete_portfolio_scope_message()}"
    concentration_basis_note = (
        "- Concentration notes below are based on the declared positions snapshot only."
        if not scope_complete
        else "- Concentration notes below reflect the full portfolio."
    )

    lines = [
        "## Personal Portfolio Policy",
        "",
        "### Profile",
        f"- Base currency: {_as_text(profile.get('base_currency'), 'GBP')}",
        f"- Country: {_as_text(profile.get('country'), 'UK')}",
        f"- Account priority: {_as_text(profile.get('account_priority'), 'ISA > GIA')}",
        f"- Time horizon: {_as_text(profile.get('time_horizon'), '6-24 months')}",
        f"- Style: {_as_text(profile.get('style'), 'growth with risk control')}",
        "",
        "### Risk Limits",
        f"- Max single stock weight: {_format_policy_pct(risk_limits.get('max_single_stock_pct', 5.0))}",
        f"- Max initial new position weight: {_format_policy_pct(risk_limits.get('max_initial_new_position_pct', risk_limits.get('max_new_position_initial_pct', 1.0)))}",
        f"- Max semiconductor exposure: {_format_policy_pct(risk_limits.get('max_sector_semiconductor_pct', 15.0))}",
        f"- Max AI-related exposure: {_format_policy_pct(risk_limits.get('max_ai_related_pct', 25.0))}",
        f"- Max single-trade loss: {_as_text(risk_limits.get('max_single_trade_loss_gbp'), '£100')}",
        "",
        "### Policy Rule Classification",
        "",
        "#### Hard rules",
        *_format_rule_bullets(rule_classification["hard"]),
        "",
        "#### Soft rules",
        *_format_rule_bullets(rule_classification["soft"]),
        "",
        "#### Behavioural rules",
        *_format_rule_bullets(rule_classification["behavioural"]),
        "",
        "### Policy Gates (pre-Chair)",
        *_format_rule_bullets(_build_policy_gate_lines(policy, execution)),
        "",
        "### Gate Evaluation",
        *_format_rule_bullets(_build_fired_gate_lines(policy, execution)),
        "",
        "### Portfolio Scope",
        f"- Portfolio scope: {scope_label}",
        f"- Cash included: {'Yes' if portfolio_scope.get('cash_included', False) else 'No'}",
        f"- Total portfolio value known: {'Yes' if portfolio_scope.get('total_portfolio_value_known', False) else 'No'}",
        f"- Accounts included: {', '.join(portfolio_scope.get('accounts_included', [])) or 'None declared'}",
        f"- Sizing confidence: {sizing_confidence}",
        concentration_basis_note,
        *([partial_scope_note] if partial_scope_note else []),
        "",
        "### Behaviour Rules",
        f"- No chase after 20% one-month run: {'Yes' if behaviour_rules.get('no_chase_after_20pct_1m_run', True) else 'No'}",
        f"- Require earnings check before buying cyclicals: {'Yes' if behaviour_rules.get('require_earnings_check_before_buying_cyclicals', True) else 'No'}",
        f"- Prefer staggered entries: {'Yes' if behaviour_rules.get('prefer_staggered_entries', True) else 'No'}",
        f"- Avoid momentum-only buys: {'Yes' if behaviour_rules.get('avoid_buying_if_thesis_depends_only_on_momentum', True) else 'No'}",
    ]

    if execution:
        executable_sizing_basis = (
            "max notional (fractional shares allowed)"
            if execution.get("fractional_shares_allowed", False)
            else "whole-share count only"
        )
        lines += [
            "",
            "### Execution Constraints",
            f"- Broker: {_as_text(execution.get('broker'), 'Trading212')}",
            f"- Fractional shares allowed: {'Yes' if execution.get('fractional_shares_allowed', False) else 'No'}",
            f"- Whole-share only mode: {'Yes' if execution.get('whole_share_only_mode', not execution.get('fractional_shares_allowed', False)) else 'No'}",
            f"- Executable sizing basis: {executable_sizing_basis}",
            "- Whole-share affordability check: active when fractional shares are disabled",
            (
                f"- Minimum order value: £{execution.get('min_order_value_gbp', 0)} "
                "(below this, the action must be DO_NOT_BUY)"
            ),
            f"- Stocks allowed: {'Yes' if execution.get('allow_stocks', True) else 'No'}",
            f"- ETFs allowed: {'Yes' if execution.get('allow_etfs', True) else 'No'}",
            f"- Options allowed: {'Yes' if execution.get('allow_options', False) else 'No'}",
            (
                "- Options are disallowed: do not recommend calls, puts, or option spreads."
                if not execution.get("allow_options", False)
                else "- Options are allowed only when the broker permits them as executable trades."
            ),
            f"- CFDs allowed: {'Yes' if execution.get('allow_cfd', False) else 'No'}",
            f"- Leverage allowed: {'Yes' if execution.get('allow_leverage', False) else 'No'}",
            f"- Shorting allowed: {'Yes' if execution.get('allow_shorting', False) else 'No'}",
        ]

    if positions:
        currency_counts = Counter(_as_text(p.get("currency"), "GBP").upper() for p in positions)
        category_counts: Counter[str] = Counter()
        holding_lines: list[str] = []
        for pos in positions:
            symbol = _as_text(pos.get("symbol"), "").upper()
            notes = _as_text(pos.get("notes"), "")
            categories = _classify_position(symbol, notes)
            category_counts.update(categories)
            value = pos.get("market_value", pos.get("market_value_gbp"))
            holding_lines.append(f"- {symbol or 'POSITION'}: {notes or 'no notes'}")
            if value not in (None, ""):
                holding_lines[-1] += f" | market value: {value} {_as_text(pos.get('currency'), 'GBP')}"
            if pos.get("weight_pct", pos.get("weight")) not in (None, ""):
                holding_lines[-1] += f" | weight: {_format_pct(pos.get('weight_pct', pos.get('weight')))}"
            holding_lines[-1] += f" | exposure tags: {', '.join(categories)}"

        lines += [
            "",
            "### Current Portfolio Snapshot",
            f"- Holdings count: {len(positions)}",
            f"- Currency mix: {', '.join(f'{ccy} x{count}' for ccy, count in sorted(currency_counts.items()))}",
            f"- Semiconductor / AI-related holdings: {category_counts.get('semiconductor / AI supply chain', 0)}",
            f"- US tech / AI beta holdings: {category_counts.get('US tech / AI beta', 0)}",
            "",
            "### Holdings",
            *holding_lines,
        ]

        flags: list[str] = []
        if category_counts.get("semiconductor / AI supply chain", 0) >= 2:
            flags.append("Already carrying multiple semiconductor / AI supply chain exposures; new cyclical names should default to starter sizing.")
        if category_counts.get("US tech / AI beta", 0) >= 3:
            flags.append("Portfolio is already heavily loaded with US tech / AI beta; add-on trades should be treated as overlapping risk, not isolated ideas.")
        if currency_counts.get("USD", 0) >= max(1, len(positions) - 1):
            flags.append("USD exposure is already dominant; new USD trades should be checked against currency concentration.")
        if flags:
            lines += ["", "### Portfolio Guardrails", *[f"- {flag}" for flag in flags]]
    else:
        lines += [
            "",
            "### Current Portfolio Snapshot",
            "- No current positions configured.",
            "- Exposure calculations: not applicable.",
        ]

    return "\n".join(lines)
