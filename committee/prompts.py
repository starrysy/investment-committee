"""Shared prompt loader for committee agents.

Prompts live as Markdown templates under the project-root ``prompts/`` directory.
Templates use ``{{name}}`` placeholders; :func:`render` substitutes them with
exact-token replacement, which is safe alongside the single ``{`` braces and
``$`` signs that appear in markdown tables and JSON examples inside the prompts.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


@lru_cache(maxsize=None)
def load(name: str) -> str:
    """Return the raw template text for ``prompts/<name>``."""
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def render(text: str, **values: object) -> str:
    """Replace every ``{{key}}`` token in ``text`` with its value."""
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def load_rendered(name: str, **values: object) -> str:
    """Load ``prompts/<name>`` and render its ``{{key}}`` tokens."""
    return render(load(name), **values)
