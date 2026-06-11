# Investment Committee Agents

A multi-agent personal portfolio decision pipeline. Given a stock ticker or investment topic, seven agents collaborate across six phases to produce a grounded, fact-checked Personal Action Memo.

```
Phase 1 — Research    QuantAnalyst ─┐  (parallel)
                      QualAnalyst  ─┘

Phase 2 — Evidence Audit  Audit bundle quality → surface critical gaps

Phase 3 — Debate      Bull opens → Bear opens → N rounds → closings

Phase 4 — Risk Review  Risk Analyst turns evidence gaps + debate into sizing / trigger guidance

Phase 5 — Verify      FactChecker extracts + verifies all claims

Phase 6 — Personal Action Memo  Committee Chair synthesises everything → action memo
```

**All agents are built on the OpenAI Agents SDK**, accessed through a single adapter (`committee/agents/llm.py`) that exposes a typed `LLMRunner` protocol plus `build_agent` / `run_text` helpers — so the SDK is imported in exactly one place.

---

## Agents

| Agent | Role |
|-------|------|
| **Quant Analyst** | Fetches live price data; computes RSI, MACD, Bollinger Bands, VaR, CAPM alpha, Sharpe; runs peer comparison |
| **Qual Analyst** | Builds a structured evidence bundle from yfinance, Alpha Vantage news sentiment, SEC EDGAR, and SEC Company Facts, then emits a qualitative report with filing coverage, extraction diagnostics, and news sentiment |
| **Bull Analyst** | Argues the buy/add case; grounded in the research reports |
| **Bear Analyst** | Argues the avoid/reduce case; grounded in the research reports |
| **Risk Analyst** | CRO-style risk reviewer; classifies risks, maps them to sizing / triggers / confidence, and does not function as a third bearish voice |
| **Fact Checker** | Extracts every investment claim from the debate; labels each as `supported`, `partially supported`, `unsupported`, `contradicted`, `inference`, or `forecast` against the research material |
| **Committee Chair** | Reads structured evidence plus all five inputs (quant report, qual report, debate transcript, risk review, fact-check); scores the debate on a 100-point rubric; issues a final Personal Action Memo with explicit action, size, entry plan, and review triggers |

---

## Setup

**Requires Python 3.12+**

1. Install dependencies:
   ```bash
   uv sync
   ```

2. Install the git hooks:
   ```bash
   pre-commit install
   ```

3. Copy `.env.example` to `.env` and add the API key for the active provider:
   ```bash
   cp .env.example .env
   # if [llm].provider = "deepseek", set DEEPSEEK_API_KEY=sk-...
   # if [llm].provider = "openai", set OPENAI_API_KEY=sk-...
   # for Alpha Vantage news sentiment, set ALPHAVANTAGE_API_KEY=...
   ```

---

## Usage

### Full pipeline — ticker input

Pass a stock ticker as the first argument. The workflow runs live quant and qual research before the debate, so the analysts argue from real data.

```bash
uv run python main.py NVDA
uv run python main.py TSM
uv run python main.py AAPL
uv run python main.py 0700
uv run python main.py 0700.HK
```

### Research-only CLI

Run just Phase 1 research for a ticker. The quant/qual output and evidence bundle are cached in `committee/data/cache/research/<TICKER>/`, and the full workflow will reuse that cache on later runs.

```bash
uv run python -m workflow.research NVDA
uv run python -m workflow.research 0700.HK
uv run python -m workflow.research -u NVDA
```

### Ticker + custom topic

Provide both a ticker and a specific question. The research is still run for the ticker; the debate focuses on your question.

```bash
uv run python main.py NVDA "Is NVDA a buy given the current AI capex cycle?"
uv run python main.py TSM "Does TSMC's geopolitical risk outweigh its AI tailwind?"
uv run python main.py 0700 "Is Tencent attractive at current HKEX levels?"
```

### Free debate — topic only (no live research)

Pass a topic string without a ticker. Phases 1–2 (quant/qual research and evidence audit) are skipped; the debate, risk review, fact-check, and Personal Action Memo all still run, grounded entirely in whatever you have written in `prompts/common.md`.

```bash
uv run python main.py "Should we buy semis into a potential US-China tariff escalation?"
uv run python main.py "Is gold a better hedge than short-dated T-bills right now?"
uv run python main.py "UK housebuilders: re-rate or value trap?"
```

**When to use it:** macro themes, sectors, asset-class comparisons, pre-earnings positioning — anything where you already have the research and want the committee to debate it.

**How to ground the debate:** paste your own notes into `prompts/common.md` before running. The file is given to both Bull and Bear as shared background. Good things to include:
- Earnings call highlights or slide deck summaries
- Sector valuation tables (P/E, EV/EBITDA comps)
- Macro data points you want tested (CPI prints, yield curves, PMIs)
- News articles or analyst excerpts you want fact-checked

Leave `prompts/common.md` empty and the analysts argue from general knowledge only — useful for a quick sanity-check debate but fact-checking will have nothing to verify against.

### Interactive mode

Run with no arguments to be prompted:

```bash
uv run python main.py
# Enter ticker or topic: NVDA
```

---

## Output

Each run saves a Markdown report to `results/YYYYMMDD_HHMMSS.md` containing:

- Collapsible quant and qual research reports
- Full debate transcript (opening → rounds → closing statements)
- Risk review summary with sizing / trigger guidance
- Fact-check table (every claim, its type, status, and rationale)
- Personal Action Memo with action, position sizing, entry style, failure modes, and review triggers

---

## Configuration

All settings live in `settings.toml`:

```toml
[llm]
provider = "deepseek"  # change to "openai" to switch back to ChatGPT

[llm.providers.deepseek]
base_url = "https://api.deepseek.com"
api_key_env = "DEEPSEEK_API_KEY"

[llm.providers.openai]
base_url = ""
api_key_env = "OPENAI_API_KEY"

[models.deepseek]
bull = "deepseek-v4-pro"
bear = "deepseek-v4-pro"
quant = "deepseek-v4-flash"
qual = "deepseek-v4-flash"
risk = "deepseek-v4-pro"
moderator = "deepseek-v4-flash"
judge = "deepseek-v4-pro"
fact_checker = "deepseek-v4-flash"

[models.openai]
bull = "gpt-5.4-mini"
bear = "gpt-5.4-mini"
quant = "gpt-4o"
qual = "gpt-4o"
risk = "gpt-5.4-mini"
moderator = "gpt-4o"
judge = "gpt-5.4"
fact_checker = "gpt-4.1-mini"

[analysts.bull]
model = "deepseek-v4-pro"
background_file = "prompts/bull.md"   # analyst persona

[analysts.bear]
model = "deepseek-v4-pro"
background_file = "prompts/bear.md"

[analysts.quant]
model = "deepseek-v4-flash"   # legacy fallback

[analysts.qual]
model = "deepseek-v4-flash"   # legacy fallback

[analysts.risk]
name = "Risk Analyst"
model = "deepseek-v4-pro"  # legacy fallback
background_file = "prompts/risk.md"

[personal]
base_currency = "GBP"
country = "UK"
account_priority = "ISA > GIA"
time_horizon = "6-24 months"
style = "growth with risk control"

[risk_limits]
max_single_stock_pct = 5
max_new_position_initial_pct = 1
max_sector_semiconductor_pct = 15
max_ai_related_pct = 25
max_single_trade_loss_gbp = "£100"

[behaviour_rules]
no_chase_after_20pct_1m_run = true
require_earnings_check_before_buying_cyclicals = true
prefer_staggered_entries = true
avoid_buying_if_thesis_depends_only_on_momentum = true

[moderator]
model = "deepseek-v4-flash"   # legacy fallback

[judge]
model = "deepseek-v4-pro"  # legacy fallback

[debate]
max_rounds = 1         # increase for deeper back-and-forth
history_window = 8     # past messages each analyst sees
results_dir = "results"
common_background_file = "prompts/common.md"
research_cache_mode = "latest"  # or "timestamped"

[[portfolio.positions]]
status = "long"
symbol = "NVDA"
market_value = 250
currency = "USD"
notes = "少量"

[[portfolio.positions]]
status = "long"
symbol = "TSLA"
market_value = 150
currency = "USD"
notes = "少量"

[[portfolio.positions]]
status = "long"
symbol = "CNDX"
market_value = 500
currency = "GBP"
notes = "少量"
```

`portfolio.positions` is converted into a short context string and passed to the Committee Chair so the final decision is interpreted correctly in context: if you already hold the name, `买入` means add / increase, `持有观望` means keep the existing size unchanged, and `减持` means reduce the current position.

Quant and qual research are cached under `committee/data/cache/research/<TICKER>/`. Use `research_cache_mode = "latest"` to keep the current cache files hot, or `"timestamped"` to keep an audit copy of each run as well.
The research cache is versioned, so older cache bundles are ignored after major evidence-surface changes and the research phase will rerun to refresh them.

SEC Company Facts data is cached under `committee/data/cache/sec_companyfacts/`. Set `SEC_USER_AGENT` before running live SEC requests, and leave `SEC_COMPANYFACTS_OFFLINE=1` to force cache-only mode.

### Prompts

All prompt text lives under `prompts/` (no prompt strings are hard-coded in Python). They split into two groups.

**Persona / background — wired through `settings.toml`, edit freely:**

| File | Purpose |
|------|---------|
| `prompts/bull.md` | Persona and reasoning style for the Bull Analyst (`[analysts.bull].background_file`) |
| `prompts/bear.md` | Persona and reasoning style for the Bear Analyst |
| `prompts/risk.md` | Persona and reasoning style for the Risk Analyst |
| `prompts/common.md` | Shared background given to both analysts (`[debate].common_background_file`) — the primary grounding source in free-debate mode; supplemented by live research when a ticker is provided |

`bull.md` and `bear.md` are intentionally parallel in structure to avoid role bias.

`common.md` is the key file for free debates: paste in earnings call highlights, valuation tables, macro data points, or analyst excerpts before running a topic-only query. Both Bull and Bear see this file; the Fact Checker uses it as the reference corpus for verifying claims. When a ticker is provided, `common.md` is prepended to the live research bundle — it does not replace live data but can supplement it with context yfinance and EDGAR do not cover.

**Agent prompt templates — loaded via `committee/prompts.py` (`{{token}}` substitution):**

| File(s) | Used by |
|---------|---------|
| `analyst_opening.md`, `analyst_debate.md`, `analyst_closing.md`, `analyst_stance_reminder.md` | Bull/Bear analyst system prompts |
| `_cot_framework.md`, `_cyclical_semiconductor_lens.md` | Shared partials composed into the analyst prompts |
| `qual_instructions.md`, `risk_instructions.md`, `fact_checker_extract_verify.md` | Qual / Risk / Fact-Checker agents |
| `chair_debate.md`, `chair_decision.md`, `chair_scoring_bands.md` | Committee Chair (debate scoring / decision memo) |

---

## How It Works

### Phase 1 — Research (parallel)

**With a ticker:** `QuantAnalyst` and `QualAnalyst` run simultaneously via `ThreadPoolExecutor`. Each agent returns both a full Markdown report and a machine-readable `EvidenceBundle`. The research phase preserves structured evidence for downstream analysts.

**Without a ticker (free debate):** Phase 1 and Phase 2 are skipped entirely. The shared context for all analysts is built from `prompts/common.md` alone. Phases 3–6 (debate, risk review, fact-check, Personal Action Memo) run as normal.

**Quant report covers:** price history + moving averages, RSI, MACD, Bollinger Bands, drawdown, returns distribution, CAPM alpha/beta, VaR/CVaR, ADF stationarity, ARCH volatility clustering, peer fundamentals and return comparison, signal dashboard, overall verdict.

**Qual report covers:** company overview, SEC filing coverage, SEC section extraction status, products and business model (from SEC 10-K / 10-Q when available), management team and compensation, institutional and insider ownership, key risk factors (from 10-K / 10-Q when available), MD&A highlights, 8-K update coverage, recent news with sentiment scoring, evidence quality audit, qualitative signal scorecard.

The two research bundles are merged, audited, then serialized into the shared background that Bull and Bear receive as context. Fact-check and the Committee Chair also consume the structured bundle directly.

### Phase 2 — Evidence Audit

Before debate starts, the workflow runs an evidence-quality gate. It checks whether the key research inputs are present, whether SEC sections were extracted, whether valuation inputs are usable, whether the asset type matches the analysis pattern, and what critical evidence is still missing. Missing evidence lowers confidence; it does not automatically count as a bear point.

### Phase 3 — Debate

Each analyst sees the combined research brief. The debate follows a structured format enforced by system prompts:

- **Opening thesis** — investment framework, two independent evidence-backed arguments, pre-emptive risk acknowledgment
- **Debate rounds** — each turn: **rebuttal** (attack opponent's specific data/assumptions) → **new investment argument** (institution + year + exact figure) → **risk adjustment** (one sentence on position sizing impact)
- **Closing statement** — restates the strongest evidence, identifies opponent's key flaw, gives final recommendation

The moderator checks after each round and can stop early if arguments become repetitive or drift off-topic.

### Phase 4 — Risk Review

The Risk Analyst consumes the evidence bundle, audit, research reports, and debate transcript. The report is not a third bullish or bearish thesis; it is a CRO-style view that identifies the most decision-relevant risks, what is already priced in, what remains insufficiently evidenced, and how those risks should affect position sizing and confidence.

### Phase 5 — Fact-check

Two agents run sequentially:

1. **Claim extractor** — reads the transcript and pulls out every verifiable investment claim, classifying each as `DATA_FACT`, `INFERENCE`, `FORECAST`, `VALUATION_INFERENCE`, or `VALUE_JUDGEMENT`
2. **Evidence verifier** — checks each `DATA_FACT` against the structured evidence bundle; marks it `supported`, `partially supported`, `unsupported`, or `contradicted`; assigns `decisive` or `minor` severity based on how central the claim is to that analyst's thesis

### Phase 6 — Personal Action Memo

The Committee Chair reads the structured evidence bundle plus all five inputs via function tools (`get_evidence_bundle`, `get_quant_report`, `get_qual_report`, `get_transcript`, `get_risk_report`, `get_personal_policy`, `get_fact_check_report`, `get_decisive_claims`) and produces a Personal Action Memo:

- Quant signal summary
- Qual signal summary
- Debate scorecard (100-point weighted rubric)
- Fact-check summary (decisive claims and their status)
- Risk/reward assessment
- **今日动作:** `买入 / 不买 / 观察 / 加仓 / 减仓`
- **建议仓位:** starter / normal / reduced / trim
- **买入方式:** 一次性 / 分批 / 等财报 / 等回调
- **我为什么可能错**
- **触发复核的信号**
- **如果已经持有，应该怎么处理**
- **和我现有组合的关系**
- **Thesis Card**

#### Debate scoring rubric

| Criterion | Weight |
|-----------|:------:|
| Thesis quality | 20 |
| Rebuttal quality | 20 |
| Strategic progression | 15 |
| Evidence relevance | 15 |
| Evidence grounding (fact-check anchored) | 25 |
| Style | 5 |

`unsupported` or `contradicted` decisive claims penalise the grounding score heavily. Inferences and forecasts cannot be counted as verified evidence.

---

## Project Structure

```
investment-committee/
├── main.py                        # CLI entrypoint — ticker detection + argument parsing
├── workflow/                      # six-phase pipeline package
│   ├── __init__.py                # default_context() DI factory + run_workflow()
│   ├── context.py                 # WorkflowContext — injected dependency bundle
│   ├── orchestrator.py            # six-phase pipeline orchestrator
│   ├── research.py                # Phase 1 research + cache
│   ├── debate.py                  # Phase 3 debate module
│   ├── risk.py                    # Phase 4 risk review
│   ├── verification.py            # Phase 5 fact check
│   ├── decision.py                # Phase 6 memo + report persistence
│   ├── memo.py                    # memo composition helpers
│   └── cache.py                   # research cache helpers
├── config/                        # typed configuration
│   ├── __init__.py                # Settings dataclass + lazy get_settings()
│   ├── _settings.py               # settings.toml + background-file loaders
│   └── llm.py / execution.py / portfolio.py   # per-domain loaders
├── settings.toml                  # all model and workflow configuration
├── prompts/                       # personas (bull/bear/risk/common) + agent prompt templates
├── doc/
│   └── evidence-surfacing.md      # evidence pipeline and analyst-facing surface
├── committee/
│   ├── prompts.py                 # prompt loader (load / render / load_rendered)
│   ├── evidence/                  # EvidenceItem / EvidenceBundle (models, freshness, fundamental, audit)
│   ├── portfolio_policy.py        # policy gate engine
│   ├── portfolio_policy_render.py # policy → Markdown summary
│   ├── execution.py / asset_routing.py / market_metadata.py   # supporting domain logic
│   ├── agents/
│   │   ├── llm.py                 # OpenAI Agents SDK adapter (LLMRunner, build_agent, run_text)
│   │   ├── _base.py               # AnalystAgent base class, shared types
│   │   ├── bull.py / bear.py      # Bull / Bear analysts
│   │   ├── risk.py                # RiskAnalyst (Phase 4)
│   │   ├── quant.py / qual.py     # Quant / Qual analysts (Phase 1)
│   │   ├── fact_checker.py        # claim extraction + verification (Phase 5)
│   │   └── chair.py               # Committee Chair — scoring + Personal Action Memo (Phase 6)
│   └── tools/
│       ├── market_data.py         # DataFetcher + get_ticker — yfinance boundary
│       ├── http.py                # http_get — single requests boundary
│       ├── fundamentals/          # QualDataFetcher — yfinance + SEC EDGAR 10-K / 10-Q / 8-K
│       ├── sec_companyfacts.py    # SEC Company Facts evidence
│       ├── alpha_vantage_news.py  # news sentiment
│       ├── calculations.py        # pure indicator functions (RSI, MACD, VaR, CAPM …)
│       ├── unit_normalizer.py     # currency / unit normalisation
│       ├── quant_reporter/        # QuantReporter — compute (compute.py) + render mixins
│       └── qual_reporter.py       # QualReporter + QualReportRenderer
├── results/                       # saved run reports (YYYYMMDD_HHMMSS.md)
└── pyproject.toml
```

The three big reporters/policy modules separate **compute/model** from **Markdown render**: `QuantReporter`/`QualReporter` hold computed state and delegate `build()` to a `*Renderer`, and `portfolio_policy.py` (gate engine) is split from `portfolio_policy_render.py`.

---

> This is a research workflow assistant, not formal investment advice.
