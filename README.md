# Snap Judgment

**Who's really playing Sunday.** Snap Judgment combines each NFL player's game status with his
last practice status to make a pregame call (plays, sits or no call), then grades every call
against real snap counts.

**[See the live scorecard](https://snap-judgment-site.amplify.app)** · [Watch the demo (58 seconds)](https://youtu.be/MK3rLU0qQ1Q) · [Project plan](docs/PROJECT_PLAN.md)

![The Snap Judgment scorecard, showing backtest results for past seasons and 2026](docs/scorecard.png)

## The rules

A call uses two facts: the player's game status and his last practice status of the week.

| Game status | Last practice | v1 | v2 (current) |
| --- | --- | --- | --- |
| Doubtful | Any | Sits | Sits |
| Questionable | Full | Plays | Plays |
| Questionable | Did not practice | Sits | No call |
| Questionable | Limited or not listed | No call | No call |

v2 drops v1's weakest rule. On 2022–2025 games, calling "sits" for Questionable players who did
not practice was right 413 times out of 864 (48%), about a coin flip.

## Results

There are two records, never added together. Locked calls were saved and committed to Git before
kickoff. Backtests apply the same rules to past games. The baseline says "plays" for every player
who got a call.

### Locked before kickoff

| Weeks | Version | Calls correct | "Always plays" | Players given a call |
| --- | --- | --- | --- | --- |
| 2026, week 16 | v2 | 50% (4 / 8) | 50% | 26% |
| 2026, week 16 | v1 | 38% (5 / 13) | 62% | 42% |

Week 16 is the first locked week, with 10 of its 16 games. v2 only matched the baseline: none of the
players it covered there was Doubtful, so all eight of its calls were "plays". Eight calls is too few
to judge it. The other six games weren't locked in time, so they count as backtest. Run
`uv run snap score --week 16` to reproduce the table.

### Backtest

| Weeks | Version | Calls correct | "Always plays" | Players given a call |
| --- | --- | --- | --- | --- |
| 2022–2025 | v2 | 86% (1,286 / 1,501) | 51% | 27% |
| 2022–2025 | v1 | 72% (1,699 / 2,365) | 52% | 42% |
| 2026, weeks 2–14 | v2 | 89% (233 / 263) | 68% | 30% |
| 2026, weeks 2–14 | v1 | 76% (289 / 380) | 63% | 43% |
| 2026, week 15 | v2 | 73% (16 / 22) | 59% | 29% |
| 2026, week 15 | v1 | 65% (20 / 31) | 58% | 41% |
| 2026, week 16, games not locked | v2 | 88% (7 / 8) | 50% | 31% |
| 2026, week 16, games not locked | v1 | 80% (8 / 10) | 50% | 38% |

v2 was chosen using 2026 weeks 2–14, so its score on those weeks is flattering. Run
`uv run snap backtest` to reproduce the table; it shows weeks 15 and 16 as one line.

## Past play rate

Beside each call is how often players with the same listing played in the 2022–2025 regular seasons.
The rates cover only Questionable or Doubtful players who had taken a snap earlier that season, the
same scope as the calls. They are history, not new calls, so v1 and v2 don't change.

| Listing | Played / players | Shown as |
| --- | --- | --- |
| Questionable, full practice | 770 / 982 | 78% |
| Questionable, limited practice | 2,196 / 3,143 | 70% |
| Questionable, no practice status listed | 65 / 95 | 68% |
| Questionable, did not practice | 451 / 864 | 52% |
| Doubtful, any practice | 3 / 519 | 1% |

These counts are frozen as `r1`, and a test rebuilds them from the data. Every backtest call has a
rate. Locked calls have one from week 17 on: the table was published before week 17.

A Brier score measures how far the rates were from what happened; lower is better. "Status alone"
uses one rate for all Questionable players and one for all Doubtful players.

| 2026 backtest | Players | By group | Status alone | One overall rate |
| --- | --- | --- | --- | --- |
| Weeks 2–14 | 891 | 0.189 | 0.198 | 0.227 |
| Week 15 | 75 | 0.220 | 0.219 | 0.234 |

- Status alone does about as well: slightly worse in weeks 2–14, slightly better in week 15. So this
  doesn't show that practice status reliably helps.
- Week 15 is only 75 players, and "no practice status listed" rests on only 95.
- It is history for similar listings. It knows nothing about the injury itself.
- These are backtests on final injury files. Week 16 locked calls have no rate, and are in neither
  Brier result.

## Forecast

Beside the call and the past play rate is a forecast: the chance that this player takes at least one
snap. It comes from a small logistic regression fitted on the 2022–2025 regular seasons, for the same
players the calls cover. It is not a call, so v1 and v2 don't change. The model is frozen as `f1`, and a
test refits it from the data and gets the same numbers.

It uses only what the saved nflverse data shows from that week's injury report, the schedule and
earlier games:

- **His listing:** game status with last practice status, position, main injury, and whether that is
  illness or rest
- **His season so far:** snap share in his last game and his last three, games played, and weeks in a
  row on the injury report
- **His history:** how often he was listed Questionable before, and how often he then played
- **His team:** how often it plays its Questionable players
- **The game:** week of the season, short week, coming off a bye, home or away

A Brier score measures how far a forecast was from what happened; lower is better. This is a backtest
on the December 29, 2026 snapshot, with every column covering the same players:

| 2026 backtest | Players | Forecast `f1` | Past play rate | Status alone | One overall rate |
| --- | --- | --- | --- | --- | --- |
| Weeks 2–14 | 891 | 0.181 | 0.189 | 0.198 | 0.227 |
| Week 15 | 75 | 0.221 | 0.220 | 0.219 | 0.234 |
| Weeks 15 and later | 101 | 0.203 | 0.206 | 0.207 | 0.232 |

`f1` was slightly worse than the past play rate in week 15 (0.221 against 0.220) and slightly better
over weeks 15 and later (0.203 against 0.206), which include week 15. Both are backtests. Games with a
valid lock are left out.

When `f1` gives a group of players about 70%, about 70% of them should play. For 2026 weeks 2–14:

| Forecast | Players | Average forecast | Share who played |
| --- | --- | --- | --- |
| 0–20% | 58 | 3% | 2% |
| 20–40% | 33 | 34% | 42% |
| 40–60% | 160 | 52% | 52% |
| 60–80% | 371 | 71% | 69% |
| 80–90% | 202 | 85% | 85% |
| 90–100% | 67 | 92% | 88% |

Each band includes its lower end, and the last includes 100%. Run `uv run snap backtest` to reproduce
both tables.

- It can't see late news, warmups or the inactive list, which comes out about 90 minutes before kickoff.
- It knows only the last practice status of the week.
- The 2026 backtest weeks were seen while choosing the model, and they use final injury files. So only
  locked weeks test it.
- Its gains over the past play rate are small, and most Questionable players land between 50% and 80%.

From week 17, forecasts are saved beside each lock and count only if they were committed before
kickoff and not changed since. Their results will be reported separately, never added to the backtest.
A locked call without a saved forecast shows none.

## Setup

Needs [uv](https://docs.astral.sh/uv/) and Git. No keys or accounts.

```bash
git clone https://github.com/chrismc89/snap-judgment.git
```

```bash
cd snap-judgment
```

```bash
uv sync
```

```bash
uv run snap backtest
```

To open the page on your own computer, start a local server, then go to <http://localhost:8000>.
The page is plain files in `web/`, with no build step.

```bash
uv run python -m http.server -d web 8000
```

## Commands

| Command | What it does |
| --- | --- |
| `uv run snap backtest` | Grades past weeks from the saved snapshot; works offline |
| `uv run snap lock --week 16` | Previews calls for games that haven't started; `--game ID [ID ...]` limits it to those games |
| `uv run snap lock --week 16 --write --all-ready` | Saves calls for every ready game; use `--game ID [ID ...]` instead to save only those |
| `uv run snap forecast --week 17 --game ID [ID ...]` | Previews forecasts for games already locked; `--write` saves them, before kickoff only |
| `uv run snap forecast-fit` | Refits the forecast and checks it against the saved one; needs `uv sync --group fit` once |
| `uv run snap score --week 16` | Grades a week against current snap counts |
| `uv run snap export` | Writes the page's data, `web/data/scorecard.json`, from the newest committed snapshot |
| `uv run snap fetch` | Saves a new dated snapshot of the data |
| `uv run --locked --group mcp snap-mcp` | Runs the MCP server; Claude starts it for you, as below |
| `uv run pytest` | Runs the tests; the page tests need `uv run playwright install chromium` once and the MCP tests need `uv sync --group mcp`, and each is skipped without it |

## Ask Claude

You can also ask Claude about a player, a week or the track record. A small read-only MCP server
on your computer gives it the same data the page shows. From the clone, install it:

```bash
uv sync --group mcp
```

Then add it to Claude Code:

```bash
claude mcp add snap-judgment -- uv run --locked --group mcp snap-mcp
```

For Claude Desktop, add this to its config file. If Desktop can't find `uv`, use its full path.

```json
{
  "mcpServers": {
    "snap-judgment": {
      "command": "uv",
      "args": [
        "--directory", "/absolute/path/to/snap-judgment",
        "run", "--locked", "--group", "mcp", "snap-mcp"
      ]
    }
  }
}
```

Then ask, for example: "What did Snap Judgment say about TreVeyon Henderson in week 15, and was it
right?"

- It covers 2026 players only, with totals for 2022–2025.
- It has no live injury news. Upcoming games appear only once they are locked and exported.
- You need a Claude app, but the server itself needs no key.
- Claude writes the final wording, so check the page if an answer looks off.

## How it was built

Snap Judgment was built in [Claude Code](https://claude.com/claude-code) with a team of three
agents. Chris approves each task before it is built, and every lock, merge and deploy.

[How it was built](docs/how-it-was-built.html) has the agent workflow and architecture as interactive
diagrams. GitHub shows it as code, so download it and open it in a browser.

| Agent | Job |
| --- | --- |
| [Planner](.claude/agents/planner.md) | Turns the next piece of the plan into one small task with a success check |
| [Builder](.claude/agents/builder.md) | Builds one approved task, with tests |
| [Reviewer](.claude/agents/reviewer.md) | Checks the result against the task and the project rules; never edits files |

The first version of the pipeline was built in the main Claude Code session, then checked by the
Reviewer. The agent team handled the tasks after that, in [`docs/tasks/`](docs/tasks/). The latest
is the forecast, in two parts: [the model](docs/tasks/07-forecast.md), then
[showing it](docs/tasks/10-forecast-display.md).

**One example:** the [scorecard page task](docs/tasks/03-scorecard-page.md). The Reviewer failed the
Builder's first version because it scrolled sideways on narrow phones and made a claim that wasn't
true in every view. The Builder fixed both, and it passed the second review.

[`CLAUDE.md`](CLAUDE.md) holds the rules every session follows. For example, the rules never
see snap counts, and only the scoring code attaches results. The app itself has no agents.

## Tools and dependencies

- **Pipeline:** Python 3.13, uv, nflreadpy, Polars and Requests
- **Page:** plain HTML, CSS and JavaScript, hosted on AWS Amplify
- **Ask Claude (optional):** MCP Python SDK
- **Checks:** pytest, Playwright, Ruff and GitHub Actions

## Known limitations

- Only the last practice status of the week is available, not the day-by-day trend.
- v2 makes no call on most players: 73% of those in scope in 2022–2025.
- All of v2's advantage over the baseline comes from Doubtful players. On Questionable players its
  only call is "plays", so it always ties the baseline.
- One week has only about 20 v2 calls, so weekly results swing a lot.
- Past seasons use final injury files, which may differ from what was known before kickoff.
- Only Questionable and Doubtful players who took a snap earlier in the season are covered.
- "Played" means at least one snap of any kind, including special teams, so a correct "plays" call
  doesn't mean the player was useful in fantasy.
- The Reviewer agent has no edit tools, but it can run shell commands, so only its instructions stop
  it from changing files.

## Data and credits

Injury reports, snap counts, schedules and player IDs come from
[nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0), trimmed to the columns used
here. Non-commercial; no betting features.
