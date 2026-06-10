"""Broker execution rules: instrument permissions and order-size checks.

These are pure functions over an ``execution`` config dict and deliberately do
not import the global ``config`` module, so both ``config`` and
``committee.portfolio_policy`` can depend on them without an import cycle.
"""
from __future__ import annotations

from typing import Any

# Maps a free-form instrument label to the execution-config permission flag that
# governs whether it may be traded.
EXECUTION_KIND_TO_FLAG: dict[str, str] = {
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


def coerce_non_negative_money(value: Any, default: int | float = 0) -> int | float:
    """Coerce ``value`` to a non-negative amount, falling back to ``default``.

    Whole amounts are returned as ``int`` so formatted output stays clean.
    """
    try:
        amount = float(value)
    except (TypeError, ValueError):
        amount = float(default)

    if amount < 0:
        amount = float(default)

    return int(amount) if amount.is_integer() else amount


def instrument_is_allowed(instrument_kind: Any, execution: dict[str, Any]) -> bool:
    """Return whether ``instrument_kind`` may be traded under ``execution``."""
    flag_name = EXECUTION_KIND_TO_FLAG.get(str(instrument_kind).strip().lower())
    if not flag_name:
        return False
    return bool(execution.get(flag_name, False))


def order_meets_minimum(order_value_gbp: Any, execution: dict[str, Any]) -> bool:
    """Return whether an order clears the broker minimum order value."""
    min_order_value = coerce_non_negative_money(execution.get("min_order_value_gbp", 0), default=0)
    try:
        order_value = float(order_value_gbp)
    except (TypeError, ValueError):
        return False
    return order_value >= float(min_order_value)


def order_can_afford_one_share(
    order_value_gbp: Any,
    share_price_gbp: Any,
    execution: dict[str, Any],
) -> bool:
    """Return whether the order is executable for at least one (whole) share.

    Always requires clearing the broker minimum. When fractional shares are
    disabled, the order value must also cover one whole share.
    """
    if not order_meets_minimum(order_value_gbp, execution):
        return False

    try:
        order_value = float(order_value_gbp)
        share_price = float(share_price_gbp)
    except (TypeError, ValueError):
        return False

    if order_value <= 0 or share_price <= 0:
        return False

    if execution.get("fractional_shares_allowed", False):
        return True

    return order_value >= share_price
