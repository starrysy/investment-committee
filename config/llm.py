"""LLM provider resolution, model selection, and runtime environment wiring.

Pure helpers parameterised by the parsed settings ``data``; the only
side-effecting function is :func:`configure_runtime_environment`, which is called
explicitly (never at import time).
"""
from __future__ import annotations

import os
from typing import Any

_LEGACY_MODEL_PATHS: dict[str, tuple[str, ...]] = {
    "bull": ("analysts", "bull", "model"),
    "bear": ("analysts", "bear", "model"),
    "quant": ("analysts", "quant", "model"),
    "qual": ("analysts", "qual", "model"),
    "risk": ("analysts", "risk", "model"),
    "moderator": ("moderator", "model"),
    "judge": ("judge", "model"),
    "fact_checker": ("fact_checker", "model"),
}


def load_llm_settings(data: dict[str, Any]) -> dict[str, Any]:
    llm = data.get("llm", {})
    return llm if isinstance(llm, dict) else {}


def load_provider_models(data: dict[str, Any], provider: str) -> dict[str, str]:
    models = data.get("models", {})
    provider_models = models.get(provider, {}) if isinstance(models, dict) else {}
    if not isinstance(provider_models, dict):
        return {}
    return {str(key): str(value) for key, value in provider_models.items() if value not in (None, "")}


def resolve_provider(data: dict[str, Any]) -> str:
    provider = str(load_llm_settings(data).get("provider", "deepseek")).strip().lower()
    return provider if provider in {"deepseek", "openai"} else "deepseek"


def resolve_provider_base_url(data: dict[str, Any], provider: str) -> str:
    providers = load_llm_settings(data).get("providers", {})
    if not isinstance(providers, dict):
        return ""
    block = providers.get(provider, {})
    if not isinstance(block, dict):
        return ""
    return str(block.get("base_url", "")).strip()


def resolve_provider_api_key_env(data: dict[str, Any], provider: str) -> str:
    providers = load_llm_settings(data).get("providers", {})
    if not isinstance(providers, dict):
        return "OPENAI_API_KEY"
    block = providers.get(provider, {})
    if not isinstance(block, dict):
        return "OPENAI_API_KEY"
    return str(block.get("api_key_env", "OPENAI_API_KEY")).strip() or "OPENAI_API_KEY"


def legacy_model(data: dict[str, Any], role: str, default: str) -> str:
    path = _LEGACY_MODEL_PATHS.get(role)
    if path is None:
        return default
    cur: Any = data
    try:
        for key in path:
            cur = cur[key]
        return str(cur)
    except (KeyError, TypeError):
        return default


def resolve_model(data: dict[str, Any], provider: str, role: str, default: str) -> str:
    active_models = load_provider_models(data, provider)
    if role in active_models:
        return active_models[role]
    return legacy_model(data, role, default)


def configure_runtime_environment(provider: str, base_url: str, api_key_env: str) -> None:
    """Apply the active provider settings to ``os.environ`` and the agents SDK."""
    try:
        from agents import set_default_openai_api, set_default_openai_key, set_tracing_disabled
    except Exception:
        set_default_openai_api = None
        set_default_openai_key = None
        set_tracing_disabled = None

    base_url = (base_url or "").strip()
    if base_url:
        os.environ["OPENAI_BASE_URL"] = base_url
    else:
        os.environ.pop("OPENAI_BASE_URL", None)

    api_key = os.environ.get(api_key_env)
    if not api_key and api_key_env != "OPENAI_API_KEY":
        api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key and api_key_env != "DEEPSEEK_API_KEY":
        api_key = os.environ.get("DEEPSEEK_API_KEY")
    if api_key:
        os.environ["OPENAI_API_KEY"] = api_key
        if callable(set_default_openai_key):
            set_default_openai_key(api_key)

    if callable(set_default_openai_api):
        set_default_openai_api("chat_completions" if provider == "deepseek" else "responses")
    if callable(set_tracing_disabled):
        set_tracing_disabled(provider == "deepseek")


def get_active_api_key(api_key_env: str) -> str:
    for env_name in (api_key_env, "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
        value = os.environ.get(env_name, "").strip()
        if value:
            return value
    return ""
