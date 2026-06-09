from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

_SEMICONDUCTOR_SYMBOLS = {
    "AMD", "ASML", "AVGO", "INTC", "LRCX", "MU", "NVDA", "QCOM", "SMH", "TSM"
}

_AI_BETA_SYMBOLS = {
    "AAPL", "AMZN", "CNDX", "GOOG", "GOOGL", "META", "MSFT", "NVDA", "QQQ", "SMH", "TSLA"
}

_EXECUTION_KIND_TO_FLAG = {
    "stock": "allow_stocks",
    "stocks": "allow_stocks",
    "equity": "allow_stocks",
    "share": "allow_stocks",
    "shares": "allow_stocks",
    "adr": "allow_stocks",
    "hk_stock": "allow_stocks",
    "uk_stock": "allow_stocks",
    "us_bank": "allow_stocks",
    "uk_bank": "allow_stocks",
    "etf": "allow_etfs",
    "fund": "allow_etfs",
    "option": "allow_options",
    "options": "allow_options",
    "call": "allow_options",
    "put": "allow_options",
    "cfd": "allow_cfd",
    "contract_for_difference": "allow_cfd",
    "leverage": "allow_leverage",
    "leveraged": "allow_leverage",
    "margin": "allow_leverage",
    "short": "allow_shorting",
    "shorting": "allow_shorting",
}


def _as_text(value: Any, fallback: str = "") -> str:
    text = str(value).strip()
    return text if text else fallback


def _coerce_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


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


def _format_policy_pct(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        return raw if raw.endswith("%") else f"{raw}%"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{amount:.1f}%"


def _format_rule_bullets(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items if item]


def _classify_position(symbol: str, notes: str) -> list[str]:
    tokens = f"{symbol} {notes}".upper()
    labels: list[str] = []
    if any(term in tokens for term in ("SEMICONDUCTOR", "SEMI")) or symbol in _SEMICONDUCTOR_SYMBOLS:
        labels.append("semiconductor / AI supply chain")
    if symbol in _AI_BETA_SYMBOLS or any(term in tokens for term in ("AI BETA", "TECH BETA")):
        labels.append("US tech / AI beta")
    if any(term in tokens for term in (".HK", "HONG KONG", "HKEX")):
        labels.append("HK exposure")
    if not labels:
        labels.append("single-name equity / other")
    return labels


def _is_active_position(position: dict[str, Any]) -> bool:
    status = _as_text(position.get("status"), "").lower()
    return status in {"long", "short"}


def _execution_instrument_is_allowed(
    instrument_kind: Any,
    execution: dict[str, Any],
) -> bool:
    normalized_kind = str(instrument_kind).strip().lower()
    flag_name = _EXECUTION_KIND_TO_FLAG.get(normalized_kind)
    if not flag_name:
        return False
    return bool(execution.get(flag_name, False))


def _execution_order_meets_minimum(
    order_value_gbp: Any,
    execution: dict[str, Any],
) -> bool:
    try:
        order_value = float(order_value_gbp)
        minimum = float(execution.get("min_order_value_gbp", 0))
    except (TypeError, ValueError):
        return False
    return order_value >= minimum


def _policy_has_soft_scope_breach(policy: dict[str, Any]) -> bool:
    portfolio_scope = policy.get("portfolio_scope") or {}
    if not portfolio_scope:
        return False
    scope_value = _as_text(portfolio_scope.get("scope"), "unknown").lower()
    return scope_value != "full_portfolio" or not bool(portfolio_scope.get("total_portfolio_value_known", False))


def _is_new_order_action(action: Any) -> bool:
    return _as_text(action, "").upper() in {"BUY", "STRONG_BUY", "ADD"}


def _incomplete_portfolio_scope_message() -> str:
    return (
        "Portfolio scope is based on declared positions only; "
        "use indicative sizing until the full portfolio value is known."
    )


def _classify_policy_rules(
    policy: dict[str, Any],
    execution: dict[str, Any] | None,
) -> dict[str, list[str]]:
    risk_limits = policy.get("risk_limits", {})
    portfolio_scope = policy.get("portfolio_scope", {})
    execution = execution or {}

    has_execution_rules = bool(execution)

    hard_rules = [
        f"Max single stock weight: {_format_policy_pct(risk_limits.get('max_single_stock_pct', 5.0))}",
        (
            "Max initial new position weight: "
            f"{_format_policy_pct(risk_limits.get('max_initial_new_position_pct', risk_limits.get('max_new_position_initial_pct', 1.0)))}"
        ),
        f"Max single-trade loss: {_as_text(risk_limits.get('max_single_trade_loss_gbp'), '£100')}",
        (
            "Allowed instruments: stocks and ETFs only; options, CFD, leverage, and shorting are disallowed."
            if has_execution_rules
            and (
                not execution.get("allow_options", False)
                or not execution.get("allow_cfd", False)
                or not execution.get("allow_leverage", False)
                or not execution.get("allow_shorting", False)
            )
            else (
                "Allowed instruments: all configured instruments are executable."
                if has_execution_rules
                else "Allowed instruments: execution rules not provided."
            )
        ),
        (
            f"Broker minimum order: £{execution.get('min_order_value_gbp', 0)}"
            " (below this, the action must be DO_NOT_BUY)"
            if has_execution_rules
            else "Broker minimum order: execution rules not provided."
        ),
    ]

    soft_rules = [
        f"Max semiconductor exposure: {_format_policy_pct(risk_limits.get('max_sector_semiconductor_pct', 15.0))}",
        f"Max AI-related exposure: {_format_policy_pct(risk_limits.get('max_ai_related_pct', 25.0))}",
        (
            _incomplete_portfolio_scope_message()
            if _as_text(portfolio_scope.get("scope"), "unknown").lower() != "full_portfolio"
            or not bool(portfolio_scope.get("total_portfolio_value_known", False))
            else "Portfolio scope is complete; exact GBP sizing is allowed."
        ),
        "USD exposure should be treated as a concentration check, not an automatic hard block.",
        "Valuation uncertainty should soften confidence, not automatically block a trade.",
    ]

    behavioural_rules = [
        "No chase after 20% one-month run.",
        "Require earnings check before buying cyclicals.",
        "Prefer staggered entries.",
        "Avoid momentum-only buys.",
    ]

    return {
        "hard": hard_rules,
        "soft": soft_rules,
        "behavioural": behavioural_rules,
    }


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


def _build_behavioural_gate_items(policy: dict[str, Any]) -> list[dict[str, Any]]:
    behaviour_rules = policy.get("behaviour_rules", {})
    behavioural_rules = [
        (
            "no_chase_after_20pct_1m_run",
            "cooling-off warning: no chase after a 20% one-month run.",
        ),
        (
            "require_earnings_check_before_buying_cyclicals",
            "cooling-off warning: require an earnings check before buying cyclicals.",
        ),
        (
            "prefer_staggered_entries",
            "cooling-off warning: prefer staggered entries.",
        ),
        (
            "avoid_buying_if_thesis_depends_only_on_momentum",
            "cooling-off warning: avoid momentum-only buys.",
        ),
    ]

    gate_items: list[dict[str, Any]] = []
    if not _is_new_order_action(policy.get("proposed_action")):
        return gate_items

    warning_context = policy.get("warning_context", {})
    if not isinstance(warning_context, dict):
        warning_context = {}

    one_month_return_pct = _coerce_float(
        warning_context.get("one_month_return_pct", warning_context.get("one_month_run_pct"))
    )
    is_broad_index = bool(warning_context.get("is_broad_index", False))
    is_cyclical = bool(warning_context.get("is_cyclical", False))
    momentum_only = bool(warning_context.get("momentum_only", False))
    prefer_staggered_entries_trigger = bool(warning_context.get("prefer_staggered_entries_trigger", False))

    for rule_name, message in behavioural_rules:
        if not behaviour_rules.get(rule_name, True):
            continue
        if rule_name == "no_chase_after_20pct_1m_run":
            if one_month_return_pct is None or one_month_return_pct < 20:
                continue
        elif rule_name == "require_earnings_check_before_buying_cyclicals":
            if not is_cyclical or is_broad_index:
                continue
        elif rule_name == "prefer_staggered_entries":
            if not prefer_staggered_entries_trigger:
                continue
        elif rule_name == "avoid_buying_if_thesis_depends_only_on_momentum":
            if not momentum_only:
                continue

        gate_items.append(
            {
                "severity": "warning",
                "rule": rule_name,
                "source": "behaviour_rules",
                "message": message,
            }
        )
    return gate_items


def _build_gate_buckets(
    policy: dict[str, Any],
    execution: dict[str, Any] | None,
) -> dict[str, list[dict[str, Any]]]:
    risk_limits = policy.get("risk_limits", {})
    portfolio_scope = policy.get("portfolio_scope", {})
    execution = execution or {}

    scope_value = _as_text(portfolio_scope.get("scope"), "unknown").lower()
    scope_complete = scope_value == "full_portfolio" and bool(portfolio_scope.get("total_portfolio_value_known", False))

    active_constraints: list[dict[str, Any]] = [
        {
            "severity": "constraint",
            "rule": "broker_minimum_order",
            "source": "execution.min_order_value_gbp",
            "message": (
                "broker minimum order is "
                f"£{execution.get('min_order_value_gbp', 0)}; any sub-minimum trade must resolve to DO_NOT_BUY."
            ),
        },
        {
            "severity": "constraint",
            "rule": "options_disallowed",
            "source": "execution.allow_options",
            "message": "options are disallowed, so calls / puts / option spreads are not executable.",
        },
        {
            "severity": "constraint",
            "rule": "cfd_disallowed",
            "source": "execution.allow_cfd",
            "message": "CFDs are disallowed.",
        },
        {
            "severity": "constraint",
            "rule": "leverage_disallowed",
            "source": "execution.allow_leverage",
            "message": "leverage is disallowed.",
        },
        {
            "severity": "constraint",
            "rule": "shorting_disallowed",
            "source": "execution.allow_shorting",
            "message": "shorting is disallowed.",
        },
        {
            "severity": "constraint",
            "rule": "max_initial_new_position_pct",
            "source": "risk_limits.max_initial_new_position_pct",
            "message": (
                "max initial new position is "
                f"{_format_policy_pct(risk_limits.get('max_initial_new_position_pct', risk_limits.get('max_new_position_initial_pct', 1.0)))}."
            ),
        },
        {
            "severity": "constraint",
            "rule": "max_single_stock_pct",
            "source": "risk_limits.max_single_stock_pct",
            "message": (
                "max single-stock weight is "
                f"{_format_policy_pct(risk_limits.get('max_single_stock_pct', 5.0))}."
            ),
        },
        {
            "severity": "constraint",
            "rule": "max_single_trade_loss_gbp",
            "source": "risk_limits.max_single_trade_loss_gbp",
            "message": (
                "max single-trade loss is "
                f"{_as_text(risk_limits.get('max_single_trade_loss_gbp'), '£100')}."
            ),
        },
    ]

    triggered_gates: list[dict[str, Any]] = []
    if not scope_complete:
        triggered_gates.append(
            {
                "severity": "warning",
                "rule": "portfolio_scope_declared_positions_only",
                "source": "portfolio_scope",
                "message": _incomplete_portfolio_scope_message(),
            }
        )

    blocking_gates: list[dict[str, Any]] = []

    return {
        "active_constraints": active_constraints,
        "triggered_gates": triggered_gates,
        "blocking_gates": blocking_gates,
    }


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


def _build_fired_gate_items(
    policy: dict[str, Any],
    execution: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    buckets = _build_gate_buckets(policy, execution)
    return buckets["triggered_gates"] + buckets["blocking_gates"]


@dataclass(frozen=True)
class PolicyGateResult:
    hard_block: bool
    downgraded: bool
    warnings: list[str]
    fired_rules: list[str]
    max_action_allowed: str
    max_confidence_allowed: float | None


def evaluate_policy_gate(
    proposed_action: Any,
    policy: dict[str, Any] | None = None,
    execution: dict[str, Any] | None = None,
    instrument_kind: Any = None,
    order_value_gbp: Any = None,
    proposed_position_pct: Any = None,
) -> PolicyGateResult:
    policy = policy or {}
    execution = execution or {}
    policy = {**policy, "proposed_action": proposed_action}
    warnings: list[str] = []
    fired_rules: list[str] = []
    hard_block = False
    soft_breach = _policy_has_soft_scope_breach(policy)
    portfolio_scope = policy.get("portfolio_scope", {})
    scope_value = _as_text(portfolio_scope.get("scope"), "unknown").lower()
    scope_complete = scope_value == "full_portfolio" and bool(portfolio_scope.get("total_portfolio_value_known", False))
    normalized_action = _as_text(proposed_action, "DO_NOT_BUY").upper()

    if _is_new_order_action(normalized_action) and instrument_kind not in (None, "") and not _execution_instrument_is_allowed(instrument_kind, execution):
        hard_block = True
        fired_rules.append(f"execution.{str(instrument_kind).strip().lower()}")
        warnings.append(
            f"{_as_text(instrument_kind, 'instrument')} is disallowed by the broker execution rules."
        )

    if _is_new_order_action(normalized_action) and order_value_gbp not in (None, "") and not _execution_order_meets_minimum(order_value_gbp, execution):
        hard_block = True
        fired_rules.append("execution.min_order_value_gbp")
        warnings.append(
            (
                f"Order value £{order_value_gbp} is below the broker minimum of "
                f"£{execution.get('min_order_value_gbp', 0)}."
            )
        )

    if _is_new_order_action(normalized_action) and proposed_position_pct not in (None, ""):
        proposed_position = _coerce_float(proposed_position_pct)
        risk_limits = policy.get("risk_limits", {})
        breached_limits: list[tuple[str, str, float]] = []

        max_initial_new_position_pct = _coerce_float(
            risk_limits.get("max_initial_new_position_pct", risk_limits.get("max_new_position_initial_pct", 1.0))
        )
        if proposed_position is not None and max_initial_new_position_pct is not None and proposed_position > max_initial_new_position_pct:
            breached_limits.append(
                (
                    "risk_limits.max_initial_new_position_pct",
                    "max initial new position weight",
                    max_initial_new_position_pct,
                )
            )

        max_single_stock_pct = _coerce_float(risk_limits.get("max_single_stock_pct", 5.0))
        if proposed_position is not None and max_single_stock_pct is not None and proposed_position > max_single_stock_pct:
            breached_limits.append(
                (
                    "risk_limits.max_single_stock_pct",
                    "max single-stock weight",
                    max_single_stock_pct,
                )
            )

        if breached_limits:
            exposure_breach_text = "; ".join(
                f"{label} of {_format_policy_pct(limit)}" for _, label, limit in breached_limits
            )
            for rule_name, _, _ in breached_limits:
                fired_rules.append(rule_name)
            if not scope_complete:
                warnings.append(
                    _incomplete_portfolio_scope_message()
                    + f" Proposed position {_format_policy_pct(proposed_position)} exceeds the "
                    + f"{exposure_breach_text}."
                )
            else:
                hard_block = True
                warnings.append(
                    f"Proposed position {_format_policy_pct(proposed_position)} exceeds the {exposure_breach_text}."
                )

    if soft_breach:
        fired_rules.append("portfolio_scope.declared_positions_only")
        warnings.append(_incomplete_portfolio_scope_message())

    behavioural_gate_items = _build_behavioural_gate_items(policy)
    behavioural_breach = bool(behavioural_gate_items)
    if behavioural_breach:
        for gate_item in behavioural_gate_items:
            fired_rules.append(f"behavioural.{gate_item['rule']}")
        warnings.append("Behavioural gate triggered a cooling-off warning before taking this action.")
        warnings.extend(item["message"] for item in behavioural_gate_items)

    max_action_allowed = "DO_NOT_BUY" if hard_block else normalized_action
    max_confidence_allowed = 0.0 if hard_block else None

    return PolicyGateResult(
        hard_block=hard_block,
        downgraded=False,
        warnings=warnings,
        fired_rules=fired_rules,
        max_action_allowed=max_action_allowed,
        max_confidence_allowed=max_confidence_allowed,
    )


def build_fired_policy_gates_payload(
    policy: dict[str, Any] | None,
    execution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    policy = policy or {}
    execution = execution or {}
    portfolio_scope = policy.get("portfolio_scope", {})

    scope_value = _as_text(portfolio_scope.get("scope"), "unknown").lower()
    scope_label = {
        "full_portfolio": "full portfolio",
        "declared_positions_only": "based on declared positions only",
        "unknown": "unknown scope",
    }.get(scope_value, scope_value)
    scope_complete = scope_value == "full_portfolio" and bool(portfolio_scope.get("total_portfolio_value_known", False))
    gate_buckets = _build_gate_buckets(policy, execution)
    fired_gate_items = gate_buckets["triggered_gates"] + gate_buckets["blocking_gates"]

    return {
        "scope": {
            "value": scope_value,
            "label": scope_label,
            "complete": scope_complete,
        },
        "execution": {
            "broker": _as_text(execution.get("broker"), "Trading212"),
            "fractional_shares_allowed": bool(execution.get("fractional_shares_allowed", False)),
            "whole_share_only_mode": bool(execution.get("whole_share_only_mode", not execution.get("fractional_shares_allowed", False))),
            "min_order_value_gbp": execution.get("min_order_value_gbp", 0),
            "allow_stocks": bool(execution.get("allow_stocks", True)),
            "allow_etfs": bool(execution.get("allow_etfs", True)),
            "allow_options": bool(execution.get("allow_options", False)),
            "allow_cfd": bool(execution.get("allow_cfd", False)),
            "allow_leverage": bool(execution.get("allow_leverage", False)),
            "allow_shorting": bool(execution.get("allow_shorting", False)),
        },
        "active_constraint_count": len(gate_buckets["active_constraints"]),
        "triggered_gate_count": len(gate_buckets["triggered_gates"]),
        "blocking_gate_count": len(gate_buckets["blocking_gates"]),
        "active_constraints": gate_buckets["active_constraints"],
        "triggered_gates": gate_buckets["triggered_gates"],
        "blocking_gates": gate_buckets["blocking_gates"],
        "fired_gate_count": len(fired_gate_items),
        "hard_gate_count": len(gate_buckets["blocking_gates"]),
        "soft_gate_count": len(gate_buckets["triggered_gates"]),
        "fired_gates": fired_gate_items,
        "status_message": (
            "No blocking gates are currently identified in the static policy snapshot."
            if not gate_buckets["blocking_gates"]
            else ""
        ),
    }


def build_fired_policy_gates_json(
    policy: dict[str, Any] | None,
    execution: dict[str, Any] | None = None,
    indent: int = 2,
) -> str:
    return json.dumps(
        build_fired_policy_gates_payload(policy, execution),
        ensure_ascii=False,
        indent=indent,
        default=str,
    )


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
