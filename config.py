import os
from pathlib import Path
from typing import Any

from committee.portfolio_policy import build_fired_policy_gates_json, build_portfolio_policy_summary

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 compatibility
    import tomli as tomllib

_root = Path(__file__).parent

with open(_root / "settings.toml", "rb") as _f:
    _data = tomllib.load(_f)


def _load_background(key: str) -> str:
    path = _root / _data["analysts"][key]["background_file"]
    return path.read_text(encoding="utf-8").strip()


def _load_common_background() -> str:
    raw = _data["debate"].get("common_background_file", "").strip()
    if not raw:
        return ""
    return (_root / raw).read_text(encoding="utf-8").strip()


def _load_llm_settings() -> dict[str, Any]:
    llm = _data.get("llm", {})
    return llm if isinstance(llm, dict) else {}


def _load_provider_models(provider: str) -> dict[str, str]:
    models = _data.get("models", {})
    provider_models = models.get(provider, {}) if isinstance(models, dict) else {}
    if not isinstance(provider_models, dict):
        return {}
    return {str(key): str(value) for key, value in provider_models.items() if value not in (None, "")}


def _legacy_model(role: str, default: str) -> str:
    path = {
        "bull": ("analysts", "bull", "model"),
        "bear": ("analysts", "bear", "model"),
        "quant": ("analysts", "quant", "model"),
        "qual": ("analysts", "qual", "model"),
        "risk": ("analysts", "risk", "model"),
        "moderator": ("moderator", "model"),
        "judge": ("judge", "model"),
        "fact_checker": ("fact_checker", "model"),
    }.get(role)
    if path is None:
        return default

    cur: Any = _data
    try:
        for key in path:
            cur = cur[key]
        return str(cur)
    except Exception:
        return default


def _resolve_llm_provider() -> str:
    llm = _load_llm_settings()
    provider = str(llm.get("provider", "deepseek")).strip().lower()
    if provider not in {"deepseek", "openai"}:
        return "deepseek"
    return provider


def _resolve_provider_base_url(provider: str) -> str:
    llm = _load_llm_settings()
    providers = llm.get("providers", {})
    if not isinstance(providers, dict):
        return ""
    provider_block = providers.get(provider, {})
    if not isinstance(provider_block, dict):
        return ""
    return str(provider_block.get("base_url", "")).strip()


def _resolve_provider_api_key_env(provider: str) -> str:
    llm = _load_llm_settings()
    providers = llm.get("providers", {})
    if not isinstance(providers, dict):
        return "OPENAI_API_KEY"
    provider_block = providers.get(provider, {})
    if not isinstance(provider_block, dict):
        return "OPENAI_API_KEY"
    return str(provider_block.get("api_key_env", "OPENAI_API_KEY")).strip() or "OPENAI_API_KEY"


def _resolve_model(role: str, default: str) -> str:
    active_models = _load_provider_models(LLM_PROVIDER)
    if role in active_models:
        return active_models[role]
    return _legacy_model(role, default)


def _configure_runtime_llm_environment() -> None:
    try:
        from agents import set_default_openai_api, set_default_openai_key, set_tracing_disabled
    except Exception:
        set_default_openai_api = None
        set_default_openai_key = None
        set_tracing_disabled = None

    base_url = LLM_BASE_URL.strip()
    if base_url:
        os.environ["OPENAI_BASE_URL"] = base_url
    else:
        os.environ.pop("OPENAI_BASE_URL", None)

    api_key = os.environ.get(ACTIVE_API_KEY_ENV)
    if not api_key and ACTIVE_API_KEY_ENV != "OPENAI_API_KEY":
        api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key and ACTIVE_API_KEY_ENV != "DEEPSEEK_API_KEY":
        api_key = os.environ.get("DEEPSEEK_API_KEY")
    if api_key:
        os.environ["OPENAI_API_KEY"] = api_key
        if callable(set_default_openai_key):
            set_default_openai_key(api_key)

    if callable(set_default_openai_api):
        set_default_openai_api("chat_completions" if LLM_PROVIDER == "deepseek" else "responses")
    if callable(set_tracing_disabled):
        set_tracing_disabled(LLM_PROVIDER == "deepseek")


def refresh_llm_runtime_environment() -> None:
    """Re-apply the active provider settings after .env has been loaded."""
    _configure_runtime_llm_environment()


def get_active_llm_api_key() -> str:
    for env_name in (ACTIVE_API_KEY_ENV, "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
        value = os.environ.get(env_name, "").strip()
        if value:
            return value
    return ""


def ensure_active_llm_api_key() -> None:
    if not get_active_llm_api_key():
        raise RuntimeError(
            f"Missing required environment variable for {LLM_PROVIDER}: {ACTIVE_API_KEY_ENV}"
        )


def get_llm_preflight() -> dict[str, str]:
    return {
        "provider": LLM_PROVIDER,
        "base_url": LLM_BASE_URL or "(default)",
        "api_key_env": ACTIVE_API_KEY_ENV,
    }


def format_llm_preflight() -> str:
    preflight = get_llm_preflight()
    return (
        f"provider={preflight['provider']}, "
        f"base_url={preflight['base_url']}, "
        f"api_key_env={preflight['api_key_env']}"
    )


def _load_personal_policy() -> dict[str, Any]:
    personal = _data.get("personal", {})
    portfolio_scope = _data.get("portfolio_scope", {})
    risk_limits = _data.get("risk_limits", {})
    behaviour_rules = _data.get("behaviour_rules", {})
    return {
        "profile": personal if isinstance(personal, dict) else {},
        "portfolio_scope": portfolio_scope if isinstance(portfolio_scope, dict) else {},
        "risk_limits": risk_limits if isinstance(risk_limits, dict) else {},
        "behaviour_rules": behaviour_rules if isinstance(behaviour_rules, dict) else {},
    }


def _load_portfolio_scope() -> dict[str, Any]:
    scope = _data.get("portfolio_scope", {})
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


def _load_execution_config() -> dict[str, Any]:
    execution = _data.get("execution", {})
    if not isinstance(execution, dict):
        execution = {}

    normalized = dict(execution)
    normalized["broker"] = str(execution.get("broker", "Trading212")).strip() or "Trading212"
    normalized["fractional_shares_allowed"] = bool(execution.get("fractional_shares_allowed", False))
    normalized["whole_share_only_mode"] = not normalized["fractional_shares_allowed"]
    normalized["min_order_value_gbp"] = _coerce_non_negative_money(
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


def _coerce_non_negative_money(value: Any, default: int | float = 0) -> int | float:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        amount = float(default)

    if amount < 0:
        amount = float(default)

    return int(amount) if amount.is_integer() else amount


def execution_order_meets_minimum(
    order_value_gbp: Any,
    execution: dict[str, Any] | None = None,
) -> bool:
    execution = execution or EXECUTION_CONFIG
    min_order_value = _coerce_non_negative_money(execution.get("min_order_value_gbp", 0), default=0)
    try:
        order_value = float(order_value_gbp)
    except (TypeError, ValueError):
        return False
    return order_value >= float(min_order_value)


def execution_order_can_afford_one_share(
    order_value_gbp: Any,
    share_price_gbp: Any,
    execution: dict[str, Any] | None = None,
) -> bool:
    execution = execution or EXECUTION_CONFIG
    if not execution_order_meets_minimum(order_value_gbp, execution):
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


def execution_instrument_is_allowed(
    instrument_kind: Any,
    execution: dict[str, Any] | None = None,
) -> bool:
    execution = execution or EXECUTION_CONFIG
    normalized_kind = str(instrument_kind).strip().lower()
    flag_name = _EXECUTION_KIND_TO_FLAG.get(normalized_kind)
    if not flag_name:
        return False
    return bool(execution.get(flag_name, False))


def _load_portfolio_position() -> dict[str, Any]:
    portfolio = _data.get("portfolio", {})
    current = portfolio.get("current_position", {})
    if not isinstance(current, dict):
        return {}

    status = str(current.get("status", "")).strip().lower()
    if status not in {"long", "short"}:
        return {}
    return current


def _load_portfolio_positions() -> list[dict[str, Any]]:
    portfolio = _data.get("portfolio", {})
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


def _format_money(value: Any, currency: str) -> str:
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


def _format_pct(value: Any) -> str:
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


def _load_portfolio_position_context() -> str:
    portfolio = _data.get("portfolio", {})
    raw_context = str(portfolio.get("position_context", "")).strip()
    if raw_context:
        return raw_context

    positions = _load_portfolio_positions()
    if positions:
        formatted = [_format_position(pos) for pos in positions]
        formatted = [item for item in formatted if item]
        if formatted:
            return "；".join(formatted)

    position = _load_portfolio_position()
    if not position:
        return "No current positions configured."

    formatted_position = _format_position(position)
    if formatted_position:
        return formatted_position

    return "No current positions configured."


def _load_personal_policy_context() -> str:
    return build_portfolio_policy_summary(
        _load_portfolio_positions(),
        _load_personal_policy(),
        _load_execution_config(),
    )


LLM_PROVIDER: str = _resolve_llm_provider()
LLM_BASE_URL: str = _resolve_provider_base_url(LLM_PROVIDER)
ACTIVE_API_KEY_ENV: str = _resolve_provider_api_key_env(LLM_PROVIDER)
OPENAI_API_KEY_ENV: str = "OPENAI_API_KEY"
DEEPSEEK_API_KEY_ENV: str = "DEEPSEEK_API_KEY"

_configure_runtime_llm_environment()


def _format_position(position: dict[str, Any]) -> str:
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
        parts.append(f"市值约 {_format_money(market_value, currency)}")

    shares = position.get("shares", position.get("quantity"))
    if shares not in (None, ""):
        parts.append(f"持有 {shares} 份额")

    avg_cost = position.get("average_cost", position.get("avg_cost", position.get("entry_price")))
    if avg_cost not in (None, ""):
        parts.append(f"均价 {_format_money(avg_cost, currency)}")

    weight_pct = position.get("weight_pct", position.get("weight"))
    if weight_pct not in (None, ""):
        parts.append(f"仓位权重 {_format_pct(weight_pct)}")

    notes = str(position.get("notes", "")).strip()
    if notes:
        parts.append(notes)

    return "；".join(parts)


BULL_ANALYST_NAME: str = _data["analysts"]["bull"]["name"]
BULL_MODEL: str = _resolve_model("bull", "deepseek-reasoner")
BULL_BACKGROUND: str = _load_background("bull")
BEAR_ANALYST_NAME: str = _data["analysts"]["bear"]["name"]
BEAR_MODEL: str = _resolve_model("bear", "deepseek-reasoner")
BEAR_BACKGROUND: str = _load_background("bear")
QUANT_MODEL: str = _resolve_model("quant", "deepseek-chat")
QUAL_MODEL: str = _resolve_model("qual", "deepseek-chat")
RISK_ANALYST_NAME: str = _data["analysts"].get("risk", {}).get("name", "Risk Analyst")
RISK_MODEL: str = _resolve_model("risk", "deepseek-reasoner")
RISK_BACKGROUND: str = _load_background("risk") if "risk" in _data.get("analysts", {}) else ""
MODERATOR_MODEL: str = _resolve_model("moderator", "deepseek-chat")
JUDGE_MODEL: str = _resolve_model("judge", "deepseek-reasoner")
FACT_CHECKER_MODEL: str = _resolve_model("fact_checker", "deepseek-chat")
MAX_ROUNDS: int = _data["debate"]["max_rounds"]
HISTORY_WINDOW: int = _data["debate"]["history_window"]
RESULTS_DIR: Path = Path(_data["debate"]["results_dir"])
COMMON_BACKGROUND: str = _load_common_background()
PERSONAL_POLICY: dict[str, Any] = _load_personal_policy()
PORTFOLIO_SCOPE: dict[str, Any] = _load_portfolio_scope()
EXECUTION_CONFIG: dict[str, Any] = _load_execution_config()
PORTFOLIO_POSITION: dict[str, Any] = _load_portfolio_position()
PORTFOLIO_POSITIONS: list[dict[str, Any]] = _load_portfolio_positions()
PORTFOLIO_POSITION_CONTEXT: str = _load_portfolio_position_context()
PERSONAL_POLICY_CONTEXT: str = _load_personal_policy_context()
FIRED_POLICY_GATES_JSON: str = build_fired_policy_gates_json(PERSONAL_POLICY, EXECUTION_CONFIG)
