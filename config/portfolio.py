"""Portfolio positions, personal-policy assembly, and money/percent formatting.

Pure helpers parameterised by the parsed settings ``data`` and (where needed)
the normalised execution config.
"""
from __future__ import annotations

from typing import Any

from committee.portfolio_policy import build_fired_policy_gates_json
from committee.portfolio_policy_render import build_portfolio_policy_summary


def load_personal_policy(data: dict[str, Any]) -> dict[str, Any]:
    personal = data.get("personal", {})
    portfolio_scope = data.get("portfolio_scope", {})
    risk_limits = data.get("risk_limits", {})
    behaviour_rules = data.get("behaviour_rules", {})
    return {
        "profile": personal if isinstance(personal, dict) else {},
        "portfolio_scope": portfolio_scope if isinstance(portfolio_scope, dict) else {},
        "risk_limits": risk_limits if isinstance(risk_limits, dict) else {},
        "behaviour_rules": behaviour_rules if isinstance(behaviour_rules, dict) else {},
    }


def load_portfolio_scope(data: dict[str, Any]) -> dict[str, Any]:
    scope = data.get("portfolio_scope", {})
    if not isinstance(scope, dict):
        return {}

    normalized = dict(scope)
    normalized["cash_included"] = bool(scope.get("cash_included", False))
    normalized["total_portfolio_value_known"] = bool(scope.get("total_portfolio_value_known", False))
    accounts_included = scope.get("accounts_included", [])
    if isinstance(accounts_included, list):
        normalized["accounts_included"] = [
            str(account).strip().upper() for account in accounts_included if str(account).strip()
        ]
    else:
        normalized["accounts_included"] = []
    return normalized


def load_portfolio_position(data: dict[str, Any]) -> dict[str, Any]:
    portfolio = data.get("portfolio", {})
    current = portfolio.get("current_position", {})
    if not isinstance(current, dict):
        return {}

    status = str(current.get("status", "")).strip().lower()
    if status not in {"long", "short"}:
        return {}
    return current


def load_portfolio_positions(data: dict[str, Any]) -> list[dict[str, Any]]:
    portfolio = data.get("portfolio", {})
    positions = portfolio.get("positions", [])
    if not isinstance(positions, list):
        return []
    active_positions: list[dict[str, Any]] = []
    for position in positions:
        if not isinstance(position, dict):
            continue
        status = str(position.get("status", "")).strip().lower()
        if status not in {"long", "short"}:
            continue
        active_positions.append(position)
    return active_positions


def _currency_symbol(code: str) -> str:
    return {"GBP": "£", "USD": "$", "EUR": "€"}.get(code.upper(), f"{code} ")


def format_money(value: Any, currency: str) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return ""
        return raw
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{_currency_symbol(currency)}{amount:,.2f}"


def format_pct(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return ""
        return raw if raw.endswith("%") else f"{raw}%"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(amount) <= 1:
        amount *= 100
    return f"{amount:.1f}%"


def format_position(position: dict[str, Any]) -> str:
    status = str(position.get("status", "")).strip().lower()
    if status in {"", "none", "flat", "no_position"}:
        return ""

    status_label = {
        "long": "现有多头仓位",
        "short": "现有空头仓位",
    }.get(status, f"当前仓位状态：{status}")

    symbol = str(position.get("symbol", "")).strip().upper()
    currency = str(position.get("currency", "GBP")).strip() or "GBP"
    parts: list[str] = [f"{status_label}{f'：{symbol}' if symbol else ''}"]

    market_value = position.get("market_value", position.get("market_value_gbp"))
    if market_value not in (None, ""):
        parts.append(f"市值约 {format_money(market_value, currency)}")

    shares = position.get("shares", position.get("quantity"))
    if shares not in (None, ""):
        parts.append(f"持有 {shares} 份额")

    avg_cost = position.get("average_cost", position.get("avg_cost", position.get("entry_price")))
    if avg_cost not in (None, ""):
        parts.append(f"均价 {format_money(avg_cost, currency)}")

    weight_pct = position.get("weight_pct", position.get("weight"))
    if weight_pct not in (None, ""):
        parts.append(f"仓位权重 {format_pct(weight_pct)}")

    notes = str(position.get("notes", "")).strip()
    if notes:
        parts.append(notes)

    return "；".join(parts)


def load_portfolio_position_context(data: dict[str, Any]) -> str:
    portfolio = data.get("portfolio", {})
    raw_context = str(portfolio.get("position_context", "")).strip()
    if raw_context:
        return raw_context

    positions = load_portfolio_positions(data)
    if positions:
        formatted = [format_position(pos) for pos in positions]
        formatted = [item for item in formatted if item]
        if formatted:
            return "；".join(formatted)

    position = load_portfolio_position(data)
    if not position:
        return "No current positions configured."

    formatted_position = format_position(position)
    if formatted_position:
        return formatted_position

    return "No current positions configured."


def load_personal_policy_context(data: dict[str, Any], execution_config: dict[str, Any]) -> str:
    return build_portfolio_policy_summary(
        load_portfolio_positions(data),
        load_personal_policy(data),
        execution_config,
    )


def load_fired_policy_gates_json(data: dict[str, Any], execution_config: dict[str, Any]) -> str:
    return build_fired_policy_gates_json(load_personal_policy(data), execution_config)
