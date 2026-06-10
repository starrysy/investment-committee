"""Execution config loading from settings.

The broker decision rules themselves live in :mod:`committee.execution`; this
module only normalises the raw ``[execution]`` TOML block. The public
``execution_*`` wrappers (bound to the active config) are exposed from the
``config`` package facade.
"""
from __future__ import annotations

from typing import Any

from committee.execution import coerce_non_negative_money


def load_execution_config(data: dict[str, Any]) -> dict[str, Any]:
    execution = data.get("execution", {})
    if not isinstance(execution, dict):
        execution = {}

    normalized = dict(execution)
    normalized["broker"] = str(execution.get("broker", "Trading212")).strip() or "Trading212"
    normalized["fractional_shares_allowed"] = bool(execution.get("fractional_shares_allowed", False))
    normalized["whole_share_only_mode"] = not normalized["fractional_shares_allowed"]
    normalized["min_order_value_gbp"] = coerce_non_negative_money(
        execution.get("min_order_value_gbp", 0),
        default=0,
    )
    normalized["allow_stocks"] = bool(execution.get("allow_stocks", True))
    normalized["allow_etfs"] = bool(execution.get("allow_etfs", True))
    normalized["allow_options"] = bool(execution.get("allow_options", False))
    normalized["allow_cfd"] = bool(execution.get("allow_cfd", False))
    normalized["allow_leverage"] = bool(execution.get("allow_leverage", False))
    normalized["allow_shorting"] = bool(execution.get("allow_shorting", False))
    return normalized


def load_research_cache_mode(data: dict[str, Any]) -> str:
    debate = data.get("debate", {})
    if not isinstance(debate, dict):
        return "latest"
    mode = str(debate.get("research_cache_mode", "latest")).strip().lower()
    return mode if mode in {"latest", "timestamped"} else "latest"
