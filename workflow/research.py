from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.status import Status

from committee.agents import QualAnalyst, QuantAnalyst
from committee.evidence import EvidenceBundle, build_evidence_audit, build_portfolio_bundle, render_evidence_audit
from committee.market_metadata import resolve_market_metadata
from config import (
    PORTFOLIO_POSITION,
    PORTFOLIO_POSITION_CONTEXT,
    PORTFOLIO_POSITIONS,
    PORTFOLIO_SCOPE,
    QUAL_MODEL,
    QUANT_MODEL,
    RESEARCH_CACHE_DIR,
    RESEARCH_CACHE_MODE,
    ensure_active_llm_api_key,
    format_llm_preflight,
    refresh_llm_runtime_environment,
)

from .cache import load_research_cache, normalize_research_cache_mode, research_cache_dir, save_research_cache


def run_research_phase(
    ticker: str | None,
    asset_template: str | None = None,
    unconstrained: bool = False,
    cache_timestamp: datetime | None = None,
    *,
    console: Console,
    quant_model: str,
    qual_model: str,
    research_cache_dir_base: Path,
    research_cache_mode: str,
    quant_analyst_cls: type[QuantAnalyst] = QuantAnalyst,
    qual_analyst_cls: type[QualAnalyst] = QualAnalyst,
) -> tuple[str, str, EvidenceBundle | None]:
    if not ticker:
        return "", "", None

    quant_report = qual_report = ""
    asset_bundle: EvidenceBundle | None = None
    market = resolve_market_metadata(ticker)
    asset_template = asset_template or market.market_template
    cache_timestamp = cache_timestamp or datetime.now()
    cache_dir = research_cache_dir(research_cache_dir_base, ticker)

    console.print(Rule("[bold blue]Phase 1 — Research[/bold blue]"))
    console.print(f"[dim]Asset template routed before research: {asset_template}[/dim]")
    console.print(f"[dim]{market.metadata_line()}[/dim]")

    cached_research = load_research_cache(cache_dir, ticker)
    if cached_research is None:
        with Status(
            f"[blue]Running QuantAnalyst + QualAnalyst for {ticker.upper()} as {asset_template} (parallel)…[/blue]",
            console=console,
            spinner="dots",
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_quant = pool.submit(
                    quant_analyst_cls(model=quant_model).research,
                    ticker,
                    "2y",
                    extra_context=f"Asset template routed before research: {asset_template}",
                )
                fut_qual = pool.submit(
                    qual_analyst_cls(model=qual_model).research,
                    ticker,
                    extra_context=f"Asset template routed before research: {asset_template}",
                )
                quant_bundle: EvidenceBundle | None = None
                qual_bundle: EvidenceBundle | None = None
                for fut in as_completed([fut_quant, fut_qual]):
                    if fut is fut_quant:
                        quant_report, quant_bundle = fut.result()
                    else:
                        qual_report, qual_bundle = fut.result()

        asset_bundle = quant_bundle or qual_bundle
        if quant_bundle is not None and qual_bundle is not None and quant_bundle is not qual_bundle:
            asset_bundle = asset_bundle.merge(qual_bundle)
        if asset_bundle is not None:
            save_research_cache(
                cache_dir,
                ticker,
                quant_report,
                qual_report,
                asset_bundle,
                cache_timestamp,
                research_cache_mode,
            )
    else:
        quant_report, qual_report, asset_bundle = cached_research
        console.print(
            Panel(
                f"Loaded cached quant/qual research for {ticker.upper()}\n"
                f"Cache mode: {normalize_research_cache_mode(research_cache_mode)}",
                title="[blue]Research cache hit[/blue]",
                border_style="blue",
            )
        )

    if asset_bundle is not None:
        asset_bundle.diagnostics["asset_template"] = asset_template
        if not unconstrained:
            asset_bundle = asset_bundle.merge(
                build_portfolio_bundle(
                    asset_bundle.asset,
                    PORTFOLIO_POSITIONS,
                    PORTFOLIO_POSITION_CONTEXT,
                    current_position=PORTFOLIO_POSITION,
                    portfolio_scope=PORTFOLIO_SCOPE,
                )
            )
        asset_bundle.diagnostics["evidence_audit"] = build_evidence_audit(asset_bundle)

    console.print(
        Panel(
            f"Quant report: {len(quant_report):,} chars\n"
            f"Qual  report: {len(qual_report):,} chars",
            title="[blue]Research complete[/blue]",
            border_style="blue",
        )
    )
    if asset_bundle is not None:
        console.print(
            Panel(
                render_evidence_audit(asset_bundle.diagnostics["evidence_audit"]),
                title="[cyan]Phase 2 — Evidence Audit[/cyan]",
                border_style="cyan",
            )
        )
        sec_diag = asset_bundle.diagnostics.get("sec_companyfacts")
        if isinstance(sec_diag, dict):
            sec_lines = [
                f"Enabled: {sec_diag.get('enabled', False)}",
                f"Status: {sec_diag.get('status', 'unknown')}",
            ]
            if sec_diag.get("cik"):
                sec_lines.append(f"CIK: {sec_diag['cik']}")
            if sec_diag.get("item_count") is not None:
                sec_lines.append(f"Items: {sec_diag.get('item_count')}")
            if sec_diag.get("cache_dir"):
                sec_lines.append(f"Cache: {sec_diag.get('cache_dir')}")
            if sec_diag.get("reason"):
                sec_lines.append(f"Reason: {sec_diag.get('reason')}")
            console.print(
                Panel(
                    "\n".join(sec_lines),
                    title="[green]SEC Company Facts[/green]",
                    border_style="green",
                )
            )
    return quant_report, qual_report, asset_bundle


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the research phase for a ticker.")
    parser.add_argument("ticker", help="Ticker symbol to research, e.g. NVDA or 0700.HK")
    parser.add_argument(
        "--unconstrained",
        "-u",
        action="store_true",
        help="Skip portfolio position and policy merging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    load_dotenv(override=True)
    refresh_llm_runtime_environment()

    console = Console()
    console.print(f"[dim]LLM preflight: {format_llm_preflight()}[/dim]")
    ensure_active_llm_api_key()

    run_research_phase(
        args.ticker,
        unconstrained=args.unconstrained,
        console=console,
        quant_model=QUANT_MODEL,
        qual_model=QUAL_MODEL,
        research_cache_dir_base=RESEARCH_CACHE_DIR,
        research_cache_mode=RESEARCH_CACHE_MODE,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
