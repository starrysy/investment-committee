"""Configuration facade.

Importing ``config`` parses ``settings.toml`` once (cheap, no network) and
nothing else: no environment mutation, no prompt-file reads, no policy assembly.
Those happen lazily on first attribute access (see :func:`__getattr__`) or when a
function is explicitly called. This keeps ``import config`` side-effect-free and
test-friendly while preserving the historical ``config.NAME`` public API.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import _settings
from . import execution as _execution
from . import llm as _llm
from . import portfolio as _portfolio

# Single eager read: the parsed settings table. Kept as a real module global so
# tests can ``patch.object(config, "_data", ...)`` and have the loaders below see
# the patched value at call time.
_data: dict[str, Any] = _settings.load_settings()


def _value(name: str) -> Any:
    """Fetch a lazy constant from inside a function (bare-name globals do not
    trigger module ``__getattr__``)."""
    try:
        return globals()[name]
    except KeyError:
        return __getattr__(name)


# ── Runtime LLM environment (explicit, never at import) ────────────────────────
def refresh_llm_runtime_environment() -> None:
    """Re-apply the active provider settings (e.g. after ``.env`` is loaded)."""
    provider = _llm.resolve_provider(_data)
    _llm.configure_runtime_environment(
        provider,
        _llm.resolve_provider_base_url(_data, provider),
        _llm.resolve_provider_api_key_env(_data, provider),
    )


def get_active_llm_api_key() -> str:
    return _llm.get_active_api_key(_value("ACTIVE_API_KEY_ENV"))


def ensure_active_llm_api_key() -> None:
    if not get_active_llm_api_key():
        raise RuntimeError(
            f"Missing required environment variable for {_value('LLM_PROVIDER')}: "
            f"{_value('ACTIVE_API_KEY_ENV')}"
        )


def get_llm_preflight() -> dict[str, str]:
    return {
        "provider": _value("LLM_PROVIDER"),
        "base_url": _value("LLM_BASE_URL") or "(default)",
        "api_key_env": _value("ACTIVE_API_KEY_ENV"),
    }


def format_llm_preflight() -> str:
    preflight = get_llm_preflight()
    return (
        f"provider={preflight['provider']}, "
        f"base_url={preflight['base_url']}, "
        f"api_key_env={preflight['api_key_env']}"
    )


# ── Execution rule wrappers bound to the active EXECUTION_CONFIG ────────────────
def execution_order_meets_minimum(order_value_gbp: Any, execution: dict[str, Any] | None = None) -> bool:
    return _execution_rules.order_meets_minimum(order_value_gbp, execution or _value("EXECUTION_CONFIG"))


def execution_order_can_afford_one_share(
    order_value_gbp: Any,
    share_price_gbp: Any,
    execution: dict[str, Any] | None = None,
) -> bool:
    return _execution_rules.order_can_afford_one_share(
        order_value_gbp, share_price_gbp, execution or _value("EXECUTION_CONFIG")
    )


def execution_instrument_is_allowed(instrument_kind: Any, execution: dict[str, Any] | None = None) -> bool:
    return _execution_rules.instrument_is_allowed(instrument_kind, execution or _value("EXECUTION_CONFIG"))


# Imported here (not at top) only to keep the wrapper bodies readable.
from committee import execution as _execution_rules  # noqa: E402


# ── Legacy private accessors still referenced by tests ─────────────────────────
def _load_portfolio_position_context() -> str:
    return _portfolio.load_portfolio_position_context(_data)


# ── Lazy module constants ──────────────────────────────────────────────────────
_LAZY: dict[str, Callable[[], Any]] = {
    "LLM_PROVIDER": lambda: _llm.resolve_provider(_data),
    "LLM_BASE_URL": lambda: _llm.resolve_provider_base_url(_data, _value("LLM_PROVIDER")),
    "ACTIVE_API_KEY_ENV": lambda: _llm.resolve_provider_api_key_env(_data, _value("LLM_PROVIDER")),
    "OPENAI_API_KEY_ENV": lambda: "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY_ENV": lambda: "DEEPSEEK_API_KEY",
    "BULL_ANALYST_NAME": lambda: _data["analysts"]["bull"]["name"],
    "BULL_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "bull", "deepseek-v4-pro"),
    "BULL_BACKGROUND": lambda: _settings.load_background(_data, "bull"),
    "BEAR_ANALYST_NAME": lambda: _data["analysts"]["bear"]["name"],
    "BEAR_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "bear", "deepseek-v4-pro"),
    "BEAR_BACKGROUND": lambda: _settings.load_background(_data, "bear"),
    "QUANT_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "quant", "deepseek-v4-flash"),
    "QUAL_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "qual", "deepseek-v4-flash"),
    "RISK_ANALYST_NAME": lambda: _data["analysts"].get("risk", {}).get("name", "Risk Analyst"),
    "RISK_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "risk", "deepseek-v4-pro"),
    "RISK_BACKGROUND": lambda: (
        _settings.load_background(_data, "risk") if "risk" in _data.get("analysts", {}) else ""
    ),
    "MODERATOR_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "moderator", "deepseek-v4-flash"),
    "JUDGE_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "judge", "deepseek-v4-pro"),
    "FACT_CHECKER_MODEL": lambda: _llm.resolve_model(_data, _value("LLM_PROVIDER"), "fact_checker", "deepseek-v4-flash"),
    "NEWS_LIMIT": lambda: max(1, int(_data.get("news", {}).get("news_limit", 50))),
    "MAX_ROUNDS": lambda: _data["debate"]["max_rounds"],
    "HISTORY_WINDOW": lambda: _data["debate"]["history_window"],
    "RESULTS_DIR": lambda: Path(_data["debate"]["results_dir"]),
    "COMMON_BACKGROUND": lambda: _settings.load_common_background(_data),
    "PERSONAL_POLICY": lambda: _portfolio.load_personal_policy(_data),
    "PORTFOLIO_SCOPE": lambda: _portfolio.load_portfolio_scope(_data),
    "EXECUTION_CONFIG": lambda: _execution.load_execution_config(_data),
    "RESEARCH_CACHE_MODE": lambda: _execution.load_research_cache_mode(_data),
    "RESEARCH_CACHE_DIR": lambda: _settings.PROJECT_ROOT / "committee/data/cache/research",
    "PORTFOLIO_POSITION": lambda: _portfolio.load_portfolio_position(_data),
    "PORTFOLIO_POSITIONS": lambda: _portfolio.load_portfolio_positions(_data),
    "PORTFOLIO_POSITION_CONTEXT": lambda: _portfolio.load_portfolio_position_context(_data),
    "PERSONAL_POLICY_CONTEXT": lambda: _portfolio.load_personal_policy_context(_data, _value("EXECUTION_CONFIG")),
    "FIRED_POLICY_GATES_JSON": lambda: _portfolio.load_fired_policy_gates_json(_data, _value("EXECUTION_CONFIG")),
}


def __getattr__(name: str) -> Any:
    loader = _LAZY.get(name)
    if loader is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = loader()
    globals()[name] = value  # cache so subsequent access is a direct global lookup
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY))
