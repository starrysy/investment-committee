from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from committee.evidence import EvidenceBundle

RESEARCH_CACHE_SCHEMA_VERSION = 3


def normalize_research_cache_mode(mode: str | None = None) -> str:
    value = str(mode or "").strip().lower()
    if value in {"latest", "timestamped"}:
        return value
    return "latest"


def research_cache_slug(ticker: str) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "_", ticker.upper()).strip("_")
    return slug or "UNKNOWN"


def research_cache_dir(base_dir: Path, ticker: str) -> Path:
    return base_dir / research_cache_slug(ticker)


def latest_cache_file(cache_dir: Path, prefix: str, suffix: str) -> Path | None:
    latest = cache_dir / f"{prefix}_latest.{suffix}"
    if latest.exists():
        return latest

    candidates = sorted(
        path
        for path in cache_dir.glob(f"{prefix}_*.{suffix}")
        if path.name != latest.name
    )
    return candidates[-1] if candidates else None


def _cache_manifest_path(cache_dir: Path) -> Path:
    return cache_dir / "cache_manifest.json"


def load_research_cache(cache_dir: Path, ticker: str) -> tuple[str, str, EvidenceBundle] | None:
    manifest_path = _cache_manifest_path(cache_dir)
    if not manifest_path.exists():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    try:
        schema_version = int(manifest.get("schema_version", 0))
    except Exception:
        return None
    if schema_version != RESEARCH_CACHE_SCHEMA_VERSION:
        return None

    quant_path = latest_cache_file(cache_dir, "quant", "md")
    qual_path = latest_cache_file(cache_dir, "qual", "md")
    bundle_path = latest_cache_file(cache_dir, "bundle", "json")
    if quant_path is None or qual_path is None or bundle_path is None:
        return None

    quant_report = quant_path.read_text(encoding="utf-8")
    qual_report = qual_path.read_text(encoding="utf-8")
    asset_bundle = EvidenceBundle.from_json(bundle_path.read_text(encoding="utf-8"))
    asset_bundle.diagnostics.setdefault("research_cache_ticker", ticker.upper())
    asset_bundle.diagnostics.setdefault("research_cache_schema_version", RESEARCH_CACHE_SCHEMA_VERSION)
    return quant_report, qual_report, asset_bundle


def save_research_cache(
    cache_dir: Path,
    ticker: str,
    quant_report: str,
    qual_report: str,
    asset_bundle: EvidenceBundle,
    cache_timestamp: datetime,
    cache_mode: str,
) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    stamp = cache_timestamp.strftime("%Y%m%d_%H%M%S")

    files = {
        "quant_latest.md": quant_report,
        "qual_latest.md": qual_report,
        "bundle_latest.json": asset_bundle.to_json(indent=2),
    }
    if normalize_research_cache_mode(cache_mode) == "timestamped":
        files.update(
            {
                f"quant_{stamp}.md": quant_report,
                f"qual_{stamp}.md": qual_report,
                f"bundle_{stamp}.json": asset_bundle.to_json(indent=2),
            }
        )

    for filename, content in files.items():
        (cache_dir / filename).write_text(content, encoding="utf-8")

    manifest = {
        "schema_version": RESEARCH_CACHE_SCHEMA_VERSION,
        "ticker": ticker.upper(),
        "cache_mode": normalize_research_cache_mode(cache_mode),
        "timestamp": cache_timestamp.isoformat(),
    }
    _cache_manifest_path(cache_dir).write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
