# Snap Judgment

**Who's really playing Sunday.** Snap Judgment combines each NFL player's game status with his
last practice status to make a pregame call (plays, sits or no call), then grades every call
against real snap counts.

> In progress: the data pipeline works; the scorecard page is next. See the
> [project plan](docs/PROJECT_PLAN.md).

## Setup

Needs [uv](https://docs.astral.sh/uv/). No keys or accounts.

```bash
uv sync
```

```bash
uv run snap backtest
```

## Commands

| Command | What it does |
| --- | --- |
| `uv run snap backtest` | Grades past weeks from the saved snapshot; works offline |
| `uv run snap lock --week 16` | Previews calls for games that haven't started; `--write` saves them |
| `uv run snap score --week 16` | Grades a week against current snap counts |
| `uv run snap fetch` | Saves a new dated snapshot of the data |
| `uv run pytest` | Runs the tests |

## Data

Injury reports, snap counts, schedules and player IDs come from
[nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0), trimmed to the columns used
here. Non-commercial; no betting features. "Played" means at least one snap of any kind.
