"""Single HTTP boundary for outbound requests.

All outbound ``requests.get`` calls in the tools layer funnel through
:func:`http_get`, so tests have one place to patch
(``committee.tools.http.requests.get``) instead of each call site's module.
"""
from __future__ import annotations

from typing import Any

import requests


def http_get(url: str, **kwargs: Any) -> requests.Response:
    """Thin passthrough to ``requests.get`` (headers/timeout/params via kwargs)."""
    return requests.get(url, **kwargs)
