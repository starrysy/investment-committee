"""Typed configuration.

``import config`` is side-effect-free: it only wires up the loaders. The settings
table (``settings.toml`` parse, prompt-file reads, policy assembly) is built lazily
on the first :func:`get_settings` call and cached. Consumers read fields off the
frozen :class:`Settings` object (``get_settings().quant_model``); tests can inject a
table with :func:`reload_settings`.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from committee import execution as _execution_rules

from . import _settings
from . import execution as _execution
from . import llm as _llm
from . import portfolio as _portfolio


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_base_url: str
    active_api_key_env: str
    openai_api_key_env: str
    deepseek_api_key_env: str
    bull_analyst_name: str
    bull_model: str
    bull_background: str
    bear_analyst_name: str
    bear_model: str
    bear_background: str
    quant_model: str
    qual_model: str
    risk_analyst_name: str
    risk_model: str
    risk_background: str
    moderator_model: str
    judge_model: str
    fact_checker_model: str
    news_limit: int
    max_rounds: int
    history_window: int
    results_dir: Path
    common_background: str
    personal_policy: dict[str, Any]
    portfolio_scope: dict[str, Any]
    execution_config: dict[str, Any]
    research_cache_mode: str
    research_cache_dir: Path
    portfolio_position: dict[str, Any]
    portfolio_positions: list[dict[str, Any]]
    portfolio_position_context: str
    personal_policy_context: str
    fired_policy_gates_json: str


def build_settings(data: dict[str, Any]) -> Settings:
    """Assemble a :class:`Settings` from a parsed settings table."""
    provider = _llm.resolve_provider(data)
    execution_config = _execution.load_execution_config(data)
    has_risk = "risk" in data.get("analysts", {})
    return Settings(
        llm_provider=provider,
        llm_base_url=_llm.resolve_provider_base_url(data, provider),
        active_api_key_env=_llm.resolve_provider_api_key_env(data, provider),
        openai_api_key_env="OPENAI_API_KEY",
        deepseek_api_key_env="DEEPSEEK_API_KEY",
        bull_analyst_name=data["analysts"]["bull"]["name"],
        bull_model=_llm.resolve_model(data, provider, "bull", "deepseek-v4-pro"),
        bull_background=_settings.load_background(data, "bull"),
        bear_analyst_name=data["analysts"]["bear"]["name"],
        bear_model=_llm.resolve_model(data, provider, "bear", "deepseek-v4-pro"),
        bear_background=_settings.load_background(data, "bear"),
        quant_model=_llm.resolve_model(data, provider, "quant", "deepseek-v4-flash"),
        qual_model=_llm.resolve_model(data, provider, "qual", "deepseek-v4-flash"),
        risk_analyst_name=data["analysts"].get("risk", {}).get("name", "Risk Analyst"),
        risk_model=_llm.resolve_model(data, provider, "risk", "deepseek-v4-pro"),
        risk_background=_settings.load_background(data, "risk") if has_risk else "",
        moderator_model=_llm.resolve_model(data, provider, "moderator", "deepseek-v4-flash"),
        judge_model=_llm.resolve_model(data, provider, "judge", "deepseek-v4-pro"),
        fact_checker_model=_llm.resolve_model(data, provider, "fact_checker", "deepseek-v4-flash"),
        news_limit=max(1, int(data.get("news", {}).get("news_limit", 50))),
        max_rounds=data["debate"]["max_rounds"],
        history_window=data["debate"]["history_window"],
        results_dir=Path(data["debate"]["results_dir"]),
        common_background=_settings.load_common_background(data),
        personal_policy=_portfolio.load_personal_policy(data),
        portfolio_scope=_portfolio.load_portfolio_scope(data),
        execution_config=execution_config,
        research_cache_mode=_execution.load_research_cache_mode(data),
        research_cache_dir=_settings.PROJECT_ROOT / "committee/data/cache/research",
        portfolio_position=_portfolio.load_portfolio_position(data),
        portfolio_positions=_portfolio.load_portfolio_positions(data),
        portfolio_position_context=_portfolio.load_portfolio_position_context(data),
        personal_policy_context=_portfolio.load_personal_policy_context(data, execution_config),
        fired_policy_gates_json=_portfolio.load_fired_policy_gates_json(data, execution_config),
    )


_cache: Settings | None = None


def get_settings() -> Settings:
    """Return the cached settings, building them from ``settings.toml`` on first use."""
    global _cache
    if _cache is None:
        _cache = build_settings(_settings.load_settings())
    return _cache


def reload_settings(data: dict[str, Any] | None = None) -> Settings:
    """Rebuild and cache settings (from ``data`` if given, else ``settings.toml``)."""
    global _cache
    _cache = build_settings(data if data is not None else _settings.load_settings())
    return _cache


# ── Runtime LLM environment (explicit, never at import) ────────────────────────
def refresh_llm_runtime_environment() -> None:
    """Re-apply the active provider settings (e.g. after ``.env`` is loaded)."""
    s = get_settings()
    _llm.configure_runtime_environment(s.llm_provider, s.llm_base_url, s.active_api_key_env)


def get_active_llm_api_key() -> str:
    return _llm.get_active_api_key(get_settings().active_api_key_env)


def ensure_active_llm_api_key() -> None:
    if not get_active_llm_api_key():
        s = get_settings()
        raise RuntimeError(
            f"Missing required environment variable for {s.llm_provider}: {s.active_api_key_env}"
        )


def get_llm_preflight() -> dict[str, str]:
    s = get_settings()
    return {
        "provider": s.llm_provider,
        "base_url": s.llm_base_url or "(default)",
        "api_key_env": s.active_api_key_env,
    }


def format_llm_preflight() -> str:
    preflight = get_llm_preflight()
    return (
        f"provider={preflight['provider']}, "
        f"base_url={preflight['base_url']}, "
        f"api_key_env={preflight['api_key_env']}"
    )


# ── Execution rule wrappers bound to the active execution config ───────────────
def execution_order_meets_minimum(order_value_gbp: Any, execution: dict[str, Any] | None = None) -> bool:
    return _execution_rules.order_meets_minimum(order_value_gbp, execution or get_settings().execution_config)


def execution_order_can_afford_one_share(
    order_value_gbp: Any,
    share_price_gbp: Any,
    execution: dict[str, Any] | None = None,
) -> bool:
    return _execution_rules.order_can_afford_one_share(
        order_value_gbp, share_price_gbp, execution or get_settings().execution_config
    )


def execution_instrument_is_allowed(instrument_kind: Any, execution: dict[str, Any] | None = None) -> bool:
    return _execution_rules.instrument_is_allowed(instrument_kind, execution or get_settings().execution_config)
