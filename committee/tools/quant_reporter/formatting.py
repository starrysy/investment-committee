"""Stateless formatting helpers for the quantitative report builder."""
from __future__ import annotations

import pandas as pd


def _pct(v: float, dec: int = 1) -> str:
    return f"{v:+.{dec}f}%"

def _d(ts) -> str:
    try:
        return pd.Timestamp(ts).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)

def _safe(info: dict, key: str, default=None):
    v = info.get(key, default)
    return default if v is None else v

def _table(headers: list, rows: list) -> str:
    h = "| " + " | ".join(str(x) for x in headers) + " |"
    sep = "| " + " | ".join("---" for _ in headers) + " |"
    body = "\n".join("| " + " | ".join(str(c) for c in row) + " |" for row in rows)
    return f"{h}\n{sep}\n{body}"

def _section(num: str, title: str, body: str) -> str:
    return f"## {num}. {title}\n\n{body.strip()}"

def _sub(title: str, body: str) -> str:
    return f"### {title}\n\n{body.strip()}"
