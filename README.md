# Debating Agents

Two LLMs debate opposite sides of a topic, judged by a third.

- **ChatGPT** (GPT-5.4 nano) argues **FOR**
- **DeepSeek** (deepseek-chat) argues **AGAINST**
- **Moderator** (GPT-4o) checks after each round — stops early if arguments become repetitive or a side concedes
- **Judge** (o3) scores the full debate with a structured rubric and declares a winner

## Setup

1. Install dependencies:
   ```bash
   uv sync
   ```

2. Copy `.env.example` to `.env` and fill in your API keys:
   ```bash
   cp .env.example .env
   ```

   ```
   OPENAI_API_KEY=sk-...
   DEEPSEEK_API_KEY=sk-...
   ```

   Get a DeepSeek API key at [platform.deepseek.com](https://platform.deepseek.com).

## Usage

```bash
# Pass topic as argument
uv run python main.py "AI will replace most human jobs within 20 years"

# Or enter topic interactively
uv run python main.py
```

## How it works

1. **Opening statements** — both sides state their position and two evidence-backed arguments independently (no rebuttal yet)
2. **Debate rounds** — ChatGPT responds first each round, then DeepSeek; up to 10 rounds
   - Each turn follows a strict 3-part structure: **驳斥** (rebuttal) → **立论** (new argument) → **预判** (pre-emption)
   - Every argument must cite institution + year + exact figure
   - GPT-4o moderator checks after each round and terminates early if the debate stalls
3. **Closing statements** — each side summarises their strongest evidence and identifies the opponent's key weakness
4. **Verdict** — o3 scores the full transcript on a 4-criterion rubric (10 pts each):

   | Criterion | Description |
   |-----------|-------------|
   | 论点强度 | Argument depth and logical rigour |
   | 证据运用 | Precision of citations — institution, year, exact figures |
   | 反驳质量 | How directly each side dismantled the opponent's specific claims |
   | 说服力 | Overall rhetorical impact on a neutral audience |

   For each criterion, o3 quotes evidence from the transcript before scoring, then produces a score table and final verdict.

Results are saved to `results/YYYYMMDD_HHMMSS.md` after each run.

To change the number of rounds, edit `MAX_ROUNDS` in `debate.py`.

## Project structure

```
debating-agents/
├── main.py        # entry point
├── debate.py      # debate loop, moderator, judge, results saving
├── agents.py      # DebateAgent class (open / respond / close)
└── pyproject.toml
```
