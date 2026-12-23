# Snap Judgment

**Who's really playing Sunday.** Snap Judgment combines each NFL player's game status with his
last practice status to make a pregame call (plays, sits or no call), then grades every call
against real snap counts.

> In progress: see the [project plan](docs/PROJECT_PLAN.md).

## Setup

Needs [uv](https://docs.astral.sh/uv/). No keys or accounts.

```bash
uv sync
```

```bash
uv run snap backtest
```

## Open the page

The scorecard page is plain files in `web/`, with no build step. It needs a local server because
browsers won't load its data from a file opened directly.

```bash
python3 -m http.server -d web 8000
```

Then open <http://localhost:8000>.

## Commands

| Command | What it does |
| --- | --- |
| `uv run snap backtest` | Grades past weeks from the saved snapshot; works offline |
| `uv run snap lock --week 16` | Previews calls for games that haven't started; `--game ID [ID ...]` limits it to those games |
| `uv run snap lock --week 16 --write --all-ready` | Saves calls for every ready game; use `--game ID [ID ...]` instead to save only those |
| `uv run snap score --week 16` | Grades a week against current snap counts |
| `uv run snap export` | Writes the page's data, `web/data/scorecard.json`, from the newest committed snapshot |
| `uv run snap fetch` | Saves a new dated snapshot of the data |
| `uv run pytest` | Runs the tests; the page tests need `uv run playwright install chromium` once, and are skipped without it |

## Data

Injury reports, snap counts, schedules and player IDs come from
[nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0), trimmed to the columns used
here. Non-commercial; no betting features. "Played" means at least one snap of any kind.
