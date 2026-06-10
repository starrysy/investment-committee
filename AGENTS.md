# Repository Guidelines

## Project Structure & Module Organization
- `main.py` is the primary entrypoint for the full workflow.
- `workflow/` coordinates the six-phase pipeline, with `workflow/orchestrator.py` as the main entrypoint and phase-specific modules under the same package.
- `committee/` holds the core implementation:
  - `committee/agents/` for analyst and fact-checker agents
  - `committee/tools/` for quant/qual helpers and report builders
  - `committee/evidence.py`, `committee/asset_routing.py`, and related modules for evidence assembly and routing
- `tests/` contains unit and integration-style tests.
- `prompts/` stores analyst background prompts; `results/` is for generated run output and should stay untracked.

## Build, Test, and Development Commands
- `uv sync` installs project dependencies.
- `uv run python main.py NVDA` runs the full pipeline for a ticker.
- `uv run python main.py "Should we buy semis?"` runs topic-only mode.
- `uv run pytest` executes the test suite.
- `pre-commit install` enables local git hooks.
- `pre-commit run --all-files` runs formatting and lint checks across the repo.

## Coding Style & Naming Conventions
- Target Python 3.12.
- Use 4-space indentation and keep code readable over clever.
- Follow existing naming patterns: `snake_case` for functions/modules, `PascalCase` for classes.
- Imports are sorted with `isort`; linting runs through `flake8` via pre-commit.
- The repo currently allows a 160-character line length; prefer shorter lines when practical.

## Testing Guidelines
- Tests use `pytest`, with many tests written in `unittest` style.
- Place new tests in `tests/` and name them `test_*.py`.
- Prefer focused tests for new behavior and update tests when output formats or routing logic change.

## Commit & Pull Request Guidelines
- Commit messages in this repo are short, imperative, and specific, e.g. `Add lint hooks and cleanup`.
- Keep commits focused and reviewable.
- Pull requests should describe the behavioral change, list commands run, and note any config or prompt updates.

## Security & Configuration Tips
- Do not commit secrets; copy `.env.example` to `.env` locally instead.
- Runtime settings live in `settings.toml`; analyst prompts live in `prompts/*.md`.
- Generated reports belong in `results/` and should not be added to version control.
