# Evidence Surfacing

This repository keeps evidence compact on purpose. The goal is not to store every raw fetch in the analyst prompt, but to surface the highest-signal evidence in a stable, machine-readable shape that Bull, Bear, Risk, and Chair can all consume.

## How Evidence Moves

1. `QuantReporter` and `QualDataFetcher` build `EvidenceItem` objects from live data.
2. Those items are assembled into an `EvidenceBundle` with four namespaces:
   - `quant` for market and valuation data
   - `qual` for company/disclosure data
   - `sec` for SEC filing and Company Facts evidence
   - `portfolio` for position context
3. `EvidenceBundle` derives `FundamentalEvidence` from the existing items.
4. `build_evidence_audit()` turns the bundle into an audit layer: coverage, missing drivers, freshness, and confidence penalties.
5. `workflow/memo.py` renders the bundle into markdown for the debate and chair prompts.

## What Analysts Actually See

The analysts do not read raw APIs. They read a markdown brief built from:

- the prompt-facing JSON form of the evidence bundle
- the evidence audit summary
- the portfolio and policy context
- the cached research reports when available

This keeps the prompt readable while still preserving source labels and provenance.

## Source Precedence

The fundamental builder prefers stronger evidence first:

`sec_companyfacts` / `sec_filing` / `company_ir` -> `qual` -> `quant` -> `portfolio`

That means a primary disclosure will win over a yfinance snapshot when both are available. It also means the bundle stays useful even when a source is partially missing.

## Missing Evidence Is Explicit

Missing data should not be treated as a thesis point by itself. The current design tries to distinguish:

- unavailable source
- parser failure
- not disclosed
- out of scope

The audit layer should surface gaps as confidence reductions, not as fabricated facts.

## Where To Change Things

- `committee/evidence.py`
  - core evidence types
  - source precedence
  - fundamental builder
  - audit generation
- `committee/tools/quant_reporter.py`
  - market and SEC Company Facts evidence for single-name U.S. equities
- `committee/tools/fundamentals.py`
  - qualitative disclosure extraction
- `committee/tools/sec_companyfacts.py`
  - SEC Company Facts client and extraction logic
- `workflow/memo.py`
  - final markdown shaping for analyst prompts

## Design Rule

Keep the bundle small, explicit, and source-labelled. If a value cannot be traced to a clear source, it should be marked missing or inferred, not smuggled into the evidence layer as if it were primary fact.
