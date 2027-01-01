# Snap Judgment

Pregame plays/sits calls for Questionable and Doubtful NFL players, graded against real snap
counts. The plan is `docs/PROJECT_PLAN.md`; the page design is `docs/design/showcase.html`.

## Commands

- `uv sync`: install; `uv sync --group mcp` adds the optional MCP server
- `uv run snap backtest`: grade past weeks from the newest snapshot
- `uv run snap lock --week N`: preview calls; `--game ID [ID ...]` limits it to those games. To save,
  add `--write` with either `--game` or `--all-ready`
- `uv run snap forecast --week N --game ID [ID ...]`: preview forecasts for games already locked;
  `--write` saves them
- `uv run snap forecast-fit`: refit `f1` and compare it with the saved model; needs
  `uv sync --group fit`
- `uv run snap score --week N`: grade a week
- `uv run snap export`: write `web/data/scorecard.json` from the newest committed snapshot
- `uv run snap fetch`: save a new dated snapshot
- `uv run --locked --group mcp snap-mcp`: the read-only MCP server for asking Claude, over stdio
- `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`

## Rules that must hold

- `rules.py` never sees snap counts. Only `score.py` attaches outcomes.
- v1 and v2 are frozen. A rule change is a new version and applies only to later weeks.
- Never edit, move, delete or re-commit anything in `data/locked/` or `data/snapshots/`.
  A lock folder with more than one commit stops counting, and squashing or rebasing
  resets its commit time. Merge branches that hold locks with a normal merge commit.
- Never edit, move, delete or re-commit anything in `data/forecasts/`.
- Locked and backtest records are reported separately and never added together.
- Every published number comes from the pipeline. Nothing is typed into the page.
- No betting data, odds or wagering advice. No team logos or player headshots.
- The app has no agents and needs no keys.

## How work happens

Planner, Builder and Reviewer are in `.claude/agents/`. Chris approves each task before it is
built, and approves every `lock --write`, `forecast --write`, merge to `main` and
deploy.

The main session may push the working branch without asking. It never pushes to `main`, and never
commits a lock Chris hasn't approved. The agents don't push.

A task is done when its success check passes, tests and Ruff pass, and the Reviewer has reported.
