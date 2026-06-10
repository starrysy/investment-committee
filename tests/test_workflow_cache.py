from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from committee.evidence import EvidenceBundle, ResolvedAsset, make_evidence_item
from workflow.cache import load_research_cache, save_research_cache


class WorkflowCacheTests(unittest.TestCase):
    def test_legacy_cache_without_manifest_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "NVDA"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / "quant_latest.md").write_text("quant", encoding="utf-8")
            (cache_dir / "qual_latest.md").write_text("qual", encoding="utf-8")
            (cache_dir / "bundle_latest.json").write_text(
                EvidenceBundle(asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA")).to_json(indent=2),
                encoding="utf-8",
            )

            cached = load_research_cache(cache_dir, "NVDA")

        self.assertIsNone(cached)

    def test_research_cache_roundtrip_writes_manifest(self) -> None:
        bundle = EvidenceBundle(
            asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA"),
            quant={
                "current_price": make_evidence_item(
                    "current_price",
                    100.0,
                    "yfinance snapshot",
                    "yfinance",
                    confidence=0.99,
                    as_of="2026-06-09",
                )
            },
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "NVDA"
            save_research_cache(
                cache_dir,
                "NVDA",
                "quant report",
                "qual report",
                bundle,
                datetime(2026, 6, 9, 12, 0, 0),
                "latest",
            )

            cached = load_research_cache(cache_dir, "NVDA")

        self.assertIsNotNone(cached)
        quant_report, qual_report, loaded_bundle = cached
        self.assertEqual(quant_report, "quant report")
        self.assertEqual(qual_report, "qual report")
        self.assertEqual(loaded_bundle.diagnostics["research_cache_ticker"], "NVDA")
        self.assertEqual(loaded_bundle.diagnostics["research_cache_schema_version"], 3)

    def test_cache_with_stale_schema_version_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "NVDA"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / "quant_latest.md").write_text("quant", encoding="utf-8")
            (cache_dir / "qual_latest.md").write_text("qual", encoding="utf-8")
            (cache_dir / "bundle_latest.json").write_text(
                EvidenceBundle(asset=ResolvedAsset(ticker="NVDA", display_name="NVIDIA")).to_json(indent=2),
                encoding="utf-8",
            )
            (cache_dir / "cache_manifest.json").write_text(
                "{\"schema_version\": 2, \"ticker\": \"NVDA\", \"cache_mode\": \"latest\"}",
                encoding="utf-8",
            )

            cached = load_research_cache(cache_dir, "NVDA")

        self.assertIsNone(cached)


if __name__ == "__main__":
    unittest.main()
