"""settings.toml loading and project-root path resolution.

Pure helpers: every function takes the already-parsed settings ``data`` (or
none at all), so importing this module performs no I/O on its own.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11 compatibility
    import tomli as tomllib

# The ``config`` package lives directly under the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_settings() -> dict[str, Any]:
    """Parse ``settings.toml`` from the project root."""
    with open(PROJECT_ROOT / "settings.toml", "rb") as f:
        return tomllib.load(f)


def load_background(data: dict[str, Any], key: str) -> str:
    path = PROJECT_ROOT / data["analysts"][key]["background_file"]
    return path.read_text(encoding="utf-8").strip()


def load_common_background(data: dict[str, Any]) -> str:
    raw = data["debate"].get("common_background_file", "").strip()
    if not raw:
        return ""
    return (PROJECT_ROOT / raw).read_text(encoding="utf-8").strip()
