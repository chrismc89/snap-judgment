# Snap Judgment — Project Plan

Dec 14, 2026 · updated Dec 23, 2026 · @Chris

Snap Judgment (who's really playing Sunday) combines each NFL player’s game status with his last practice status to make a pregame call, then grades every call against real snap counts. It is built in Claude Code by a three-agent team (Planner, Builder, Reviewer) during the Agent Builder Challenge, December 21, 2026 to about January 1, 2027.

## What changed on Dec 23

The plan was checked against the challenge rules and the live nflverse files.

- **Added:** [Tech stack](#tech-stack) and [Technical approach](#technical-approach).
- **Week 16 locks move up to Dec 24–28.** The old plan locked on Dec 27–28, after six week 16 games had been played.
- **Player scope reworded.** The published numbers come from "took a snap in any earlier game this season", not "in their previous game". The literal previous-game rule gives 580 player-weeks, not about 890.
- **Four past seasons scored.** v2 gets 86% on 2022–2025 against a 51% baseline. This is the strongest evidence the project has.
- **Week 15 is no longer described as "called before kickoff".** The repo was created on Dec 23, so nothing in it can prove that. Week 16 is the first provable locked week.
- **The showcase design is now the page spec.** It is saved as `docs/design/showcase.html`; see [Scorecard page](#scorecard-page) for what stays and what changes.
- **The leakage test is redesigned.** Injury files from 2025 on have no date column, so a test on row dates cannot work.

## Challenge fit

The challenge’s agents build the app; they don’t need to run inside it. That keeps the app small and the agent story easy to show on camera.

| Challenge rule | How Snap Judgment meets it |
| --- | --- |
| One idea, locked once submitted | Submit the idea text below and keep it to the end |
| Small working MVP first | Data join + rules + locked calls + scorecard page before any extras |
| Agents with clear roles | Planner, Builder, Reviewer in Claude Code, coordinated by you |
| No novelty agents, no unproven claims | No agents inside the app; every number comes from the data |
| Sample or authorized data | Public nflverse data, credited; no logos or team marks |
| Keys out of Git, permissions limited | The app needs no keys; `.env` in `.gitignore` anyway; each agent gets only the tools it needs |
| Required: GitHub repo + 30–60 sec recording | Repo with README; 50-second demo below |
| Bonus: live link | Static scorecard page on AWS Amplify |
| Original work, no copyright infringement | Own design and rules; no logos, headshots or team marks |

**Idea submission text** (for the Google Form):

> **Snap Judgment: who’s really playing Sunday.** NFL injury reports tag many players “Questionable,” which tells fans and fantasy players little. Snap Judgment combines each player’s game status with his last practice status to make a pregame call (plays, sits, or no call), then grades every call against real snap counts from public nflverse data. It shows a season-to-date and weekly scorecard against an “always plays” baseline. Built with a Claude Code agent team: Planner, Builder and Reviewer.

## Agent team (build-time)

Three Claude Code subagents build the app in small steps; you approve each task and decide when it ships. Each is a file in `.claude/agents/`, so the roles are visible in the repo.

| Agent | Job on Snap Judgment | Tools |
| --- | --- | --- |
| Planner | Breaks each day into tasks with a success check, such as “weeks 2–14 join with 0 unmatched player IDs” | Read and search; writes only to `docs/tasks/` |
| Builder | Writes the data pipeline, rules and scorecard page, one small change at a time | Read, edit, shell |
| Reviewer | Reviews each change, runs tests, and checks the page in a browser | Read, search, shell (runs Playwright scripts); no edit tools |
| You | Approve tasks, inspect diffs, decide when it ships | GitHub |

**One task, start to finish:**

1. Planner writes `docs/tasks/NN-name.md`: goal, files touched, success check. You approve it.
2. Builder works on a branch and opens a small pull request.
3. Reviewer runs the success check and posts pass or fail with the evidence. It reports problems and never fixes them.
4. You read the diff and merge.

The task files and pull requests are the agent evidence for the README and the recording.

`pr-review-toolkit` is optional for the Reviewer. No MCP servers are used to build it.

The app itself has no agents: it is a scripted data pipeline plus versioned rules, which keeps every claim easy to demonstrate.

## Tech stack

Python prepares the data, a static page displays it, and a JSON file is the only thing between them. The page needs no server, database, login or API key. An optional MCP server runs on the user's own computer and lets Claude read the same JSON file.

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.13 | Supported by nflreadpy (3.10+) |
| Packages | uv with a committed `uv.lock` | One-command setup, same versions everywhere |
| Data loading | nflreadpy 0.2.0 | Maintained nflverse client; loaded the 2026 files on Dec 23 |
| Data processing | Polars | nflreadpy returns Polars tables, so pandas adds nothing |
| Storage | Files in Git: Parquet snapshots, CSV call sheets, JSON for the page | Git history is the audit trail |
| Page | HTML, CSS and plain JavaScript | One page with two filters needs no framework or build step |
| Tests | pytest, plus pytest-playwright for the page | One test command for data and browser |
| Code checks | Ruff | Formatting and linting in one tool |
| CI | GitHub Actions | Runs Ruff and tests on each pull request |
| Hosting | AWS Amplify, serving `web/` as static files | Free live link; any static host is a fallback |

**Left out on purpose:** React/Next.js, a backend API, a database and any LLM call at runtime. None is needed for the submitted idea. The calls use no model: they come from the rules alone. The forecast shown beside them is a small frozen one, `f1`, a logistic regression.

## Technical approach

```text
nflverse files ─> snapshot ─> join ─> rules (v1, v2) ─> lock ─> score ─> web/data/scorecard.json ─> page
                                                         │        ▲
                                                 committed before └─ snap counts, after the game
                                                 kickoff
```

**Repo layout**

```text
.claude/agents/        planner.md, builder.md, reviewer.md
CLAUDE.md              project rules, commands, definition of done
docs/                  this plan, design/showcase.html, tasks/
src/snap_judgment/
  load.py              download files, save snapshots
  join.py              IDs, games, player scope
  rules.py             v1 and v2 as pure functions
  play_rate.py         how often similar listings played in 2022–2025
  forecast.py          f1, the chance a player plays; saves and checks forecasts
  lock.py              write call sheets before kickoff
  score.py             grade calls, compute the baseline
  export.py            write the page's JSON
  cli.py               the commands below
  mcp_server.py        optional: lets Claude read the page's JSON
data/locked/           one folder per lock: calls, injury report, metadata
data/forecasts/        one folder per saved forecast, made from a lock: forecasts, metadata
data/snapshots/        dated copies of the data that backtests and tests use
tests/                 unit, leakage and browser tests
web/                   index.html, app.js, styles.css, data/scorecard.json
```

**Commands**

| Command | What it does |
| --- | --- |
| `uv sync` | Installs everything |
| `uv run snap backtest --seasons 2022-2026` | Scores past weeks |
| `uv run snap fetch` | Saves a dated snapshot of the data |
| `uv run snap lock --week 16` | Previews calls for games that are ready; `--write` saves them, with `--game ID [ID ...]` for chosen games or `--all-ready` for every ready game |
| `uv run snap forecast --week 17 --game ID [ID ...]` | Previews forecasts for games already locked; `--write` saves them, before kickoff only |
| `uv run snap forecast-fit` | Refits the forecast and checks it against the saved one; needs `uv sync --group fit` |
| `uv run snap score --week 16` | Grades locked calls once snap counts arrive |
| `uv run snap export` | Rebuilds the page's data |
| `uv run --locked --group mcp snap-mcp` | Runs the optional read-only MCP server |
| `uv run pytest` | Runs all tests |

**Key design decisions**

1. **Join path.** Injuries use `gsis_id` and snap counts use `pfr_player_id`; `players` maps one to the other. On Dec 23 every 2026 ID matched. An unmatched ID stops a backtest, while a lock or score leaves the player out and names him.
2. **Played.** At least one offense, defense or special-teams snap. No snap row means the player did not play, but only once that game's snap counts exist. Until then the call shows "pending".
3. **Rules are pure functions.** Status and practice in, call out. They never receive snap counts, so they can't use the answer. A missing practice status on a Questionable player gives "no call".
4. **Locks are per game.** Each call sheet row stores the game, kickoff time, lock time, rule version and evidence. The lock command refuses games that have started and never overwrites an earlier call. It also refuses a game until nflverse has refreshed after the final report was due: 6 pm ET the day before, or two days before for Sunday and Monday games. A team listing nobody must be confirmed by hand.
5. **Two separate records.** *Locked* means committed and pushed before kickoff. The score command checks the commit time in Git and rejects any lock changed afterwards. Merge lock commits with a normal merge, never squash or rebase, because those reset the commit time. *Backtest* means everything else, including week 15. The page never adds them together.
6. **The page makes no calls and grades none.** It reads `scorecard.json`, which holds each call, result, evidence, rule version, data date and record type. A test checks that the page's totals match Python's.
7. **Past play rates are a frozen table.** `r1` holds the 2022–2025 counts for each listing, and a test rebuilds them from the data. It is history shown beside a call, never an input to one.

## Scorecard page

The page starts from `docs/design/showcase.html`. It already works: one self-contained file in plain HTML, CSS and JavaScript, with light and dark modes and no console errors. All 889 of its player rows match the nflverse data on Dec 23.

**Keep:** the look, the headline scorecard, the view and v1/v2 controls, the signal table, the player cards with filters, and the method section.

**Change to make it live**

| Now | Change |
| --- | --- |
| Player rows pasted into the HTML | Load `data/scorecard.json`; show a clear message if it fails |
| Rules and grading also run in the page's JavaScript | Python makes and grades every call; the page only filters and adds up its results |
| Weeks 2–14 only | Add week 15 (backtest), week 16 (locked) and the 2022–2025 result |
| One record | Label each view "Locked before kickoff" or "Backtest"; never add them together |
| Every player has a result | Add a "Pending" state for games without snap counts |
| v1 and v2 calls fall off the right edge on phones | Fit the signal table to a phone screen |

**Correct the wording**

| On the page | Problem | Fix |
| --- | --- | --- |
| Planner "freezes the evidence", Builder "makes the call", Tester "scores" | These are the build agents, and the app has none. The third is also called Reviewer everywhere else | Method section shows the app's steps: Snapshot, Call and lock, Score. A separate line credits Planner, Builder and Reviewer for building it |
| "Agent correct on its calls" | Same problem | "Calls correct" |
| "played the week before" and "took a snap in their previous game" | The data uses any earlier game: 204 of the 891 last played three or more weeks earlier | "took a snap earlier this season" |
| The v1 rule "dragged the score below the baseline" | v1 scored 76% against 63% overall. Only that one group fell below, at 48% against 52% | "did worse than the baseline on that group" |
| "Likely a late scratch", "practice rest for veterans" | Guesses the data can't support | State the evidence and result only |
| "23 snaps · 1%" | Snaps include special teams, but the percentage doesn't | Show offense or defense share and special-teams snaps separately |
| "Not on the report": 93% (419 of 452) | Not recomputed yet | Reproduce it in the pipeline or cut the card |

## Data sources and challenges

Getting the data is easy; joining it correctly is the real work. The free nflverse project publishes every table this needs as downloadable files, refreshed through the season.

| Table | What it gives the app | Refresh |
| --- | --- | --- |
| injuries | Game status and practice participation per player per week | 2:00 am and 12:00 pm ET daily, in season |
| snap\_counts | Snaps and snap share per player per game: the "did he play" answer | Several times a day, in season |
| players | Maps the two player ID systems; positions | Not checked |
| schedules | Kickoff times, so the report lines up with the right game | Every few minutes on game days |

Load it with `nflreadpy`; the older `nfl_data_py` package is deprecated. Depth charts and rosters are dropped: no rule uses them.

**Data challenges to plan for:**

- **Player ID matching:** injury and snap tables come from different upstream sources. Join through the `players` table, never on names.
- **Timing:** the report is built Wednesday to Friday for a Sunday game. Thursday, Monday, holiday and international games shift that window.
- **Defining "played":** decided: one snap of any kind counts, including special teams. It overstates usefulness for fantasy, so the README says so.
- **No report dates:** 2025 and 2026 injury files don't say when a status was reported. Only our own snapshots can prove what was known before kickoff.
- **Off-season gaps:** fresh data stops after the season. Backtests on past seasons work year-round.
- **Status vocabulary:** today's statuses are Out, Doubtful and Questionable. "Probable" was retired years ago, so ignore it in older seasons.
- **Licensing:** the nflverse-data repo is licensed CC BY 4.0, which requires credit; the underlying data comes from the NFL and other sites. Keep the project non-commercial and credit sources in the README.

## Detection rules

v2 is the current rule set. It beat the baseline on weeks 2–14 of 2026 by dropping the one v1 rule that was a coin flip. The nflverse injury table holds one practice status per player per week, the last one reported, so the rules use that.

Weeks 2–14 of 2026, recomputed Dec 23:

| Designation | Last practice | Players | Played | v1 call | v2 call |
| --- | --- | --- | --- | --- | --- |
| Questionable | Full | 206 | 86% | Plays | Plays |
| Questionable | Limited | 508 | 67% | No call | No call |
| Questionable | Did not practice | 117 | 52% | Sits | No call |
| Questionable | None listed | 3 | 100% | No call | No call |
| Doubtful | Any | 57 | 2% | Sits | Sits |

| Rule set | Calls correct | “Always plays” baseline | Players given a call |
| --- | --- | --- | --- |
| v1 | 76% (289 / 380) | 63% | 43% |
| v2 | 89% (233 / 263) | 68% | 30% |

**In scope:** Questionable or Doubtful players who took a snap in any earlier game that season (891 player-weeks). The Dec 14 version had 889. The two extra rows are players from JAX–PIT, the Monday night game on Dec 14, which had not been scored yet. Tests run on a saved snapshot so later updates can't break them. The baseline covers the same players the rule set made calls on.

Nearly all of v2’s lift comes from Doubtful tags. On Questionable players v2 only ever says "plays", so it always ties the baseline there. Say this openly on the page.

**v2 is frozen.** Any rule change becomes v3 and applies only to later weeks.

## The backtest

The backtest is what separates this from a demo: the calls are scored against what really happened. v2 was chosen on 2026 weeks 2–14, so other weeks are the fair test.

| Weeks scored | v2 correct | “Always plays” baseline |
| --- | --- | --- |
| 2026, weeks 2–14 (v2 was tuned here) | 89% (233 / 263) | 68% |
| 2026, week 15 | 73% (16 / 22) | 59% |
| 2025, weeks 2–18 | 83% (278 / 334) | 53% |
| 2024, weeks 2–18 | 85% (379 / 444) | 49% |
| 2023, weeks 2–18 | 85% (331 / 390) | 55% |
| 2022, weeks 2–18 | 89% (298 / 333) | 50% |
| **2022–2025 combined** | **86% (1,286 / 1,501)** | **51%** |

These come from a one-off check on Dec 23. The Builder's pipeline must reproduce them before they are published.

- **Lead with the 2022–2025 result**, not the 89%.
- Questionable players with a full practice played 78% of the time in 2022–2025, below the 86% seen in 2026.
- Week 15 has only 22 calls, so report it but draw no conclusion.
- Past files hold each week's final status. They can't prove what was known on Friday; only locked weeks can.

If a rule doesn't beat the baseline, drop it and say so in the README; judges will trust that more than a perfect score.

## Guardrails

- **Lock before scoring:** calls for a game are saved, committed and pushed before its kickoff; snap counts are joined only afterward. A missed game goes in the backtest record, never the locked one.
- **No future data:** tests check that the rules never receive snap data, that player scope uses only earlier weeks, and that no locked call has a lock time after kickoff.
- **Every number from the data:** the Reviewer rejects hard-coded results in the page.
- **Keys out of Git:** the app uses none; `.env` stays in `.gitignore`. No MCP servers are used to build it.
- **You approve:** no merge, deploy or published call sheet without your review.
- **No betting features:** no odds, no wagering advice.

## Build plan

The week 16 lock is the one deadline that can't move, so the pipeline and lock command come before the page.

| Dates | Build | Reviewer’s success check |
| --- | --- | --- |
| Dec 23 | Submit the idea if not done; CLAUDE.md, agent files, `.gitignore`, uv project, CI | Idea form sent; no secrets tracked; CI passes |
| Dec 23–24 | Load, join, rules v1 and v2, lock command | 0 unmatched IDs; 891 player-weeks in weeks 2–14; lock refuses a game that has started |
| Dec 24–28 | **Lock week 16** (schedule below) | Each call sheet is pushed before kickoff |
| Dec 25–26 | Scoring and backtest, with unit tests; score week 15 | Tests reproduce both results tables |
| Dec 27–28 | Connect the showcase page to `scorecard.json`; make the wording fixes | Playwright: totals match Python, filters work, load failure handled, no console errors, readable on a phone |
| Dec 29–30 | Score week 16; deploy to AWS Amplify | All week 16 games have snap counts; live link works without sign-in |
| Dec 31–Jan 1 | README, 50-second recording, make the repo public, submit | Setup works from a fresh clone; links open when signed out |

**Week 16 lock schedule** (Eastern time)

| Lock by | Games |
| --- | --- |
| Thu Dec 24, 8:15 pm | HOU–PHI |
| Fri Dec 25, 1:00 pm | GB–CHI, then BUF–DEN (4:30 pm) and LA–SEA (8:15 pm) |
| Sat Dec 26, 4:30 pm | CIN–IND, then WAS–MIN (8:00 pm) |
| Sun Dec 27, 1:00 pm | All Sunday games |
| Mon Dec 28, 8:15 pm | NYG–DET |

**Main risk:** on Dec 23 the injury file had no week 16 rows, so week 16 calls can't be made yet. nflverse refreshes injuries at 2:00 am and 12:00 pm ET each day; the noon run catches late reports. Run each lock after the noon refresh. For GB–CHI, lock after the 2:00 am run on Christmas morning if its statuses are there; otherwise there is about an hour after noon. If a game's statuses aren't published in time, skip that lock and say so.

**If time runs short, cut in this order:** 2022–2025 detail beyond the one headline result, the "Not on the report" card. Never cut the locks, tests or README.

**Still open:** the challenge PDF gives no exact submission deadline. Confirm it.

## Demo script

About 50 seconds, within the challenge’s 30–60 second limit.

| Time | On screen | Voiceover |
| --- | --- | --- |
| 0:00–0:08 | Scorecard page, season to date | "Questionable tells you little. Snap Judgment makes a call, then grades it against real snap counts." |
| 0:08–0:26 | Switch to week 16, open a correct call (Dillon Thieneman) and a miss (Zavier Scott) | "In week 16, we locked ten of sixteen games before kickoff. The current rules got four of eight, no better than always guessing 'plays'. The misses stay on the board." |
| 0:26–0:40 | Claude Code: Planner task, Builder changes, Reviewer report | "Claude Code built the first pipeline. Then a Planner, a Builder and a Reviewer built the rest, and I approved each task." |
| 0:40–0:50 | v1/v2 switch on the scorecard | "One early rule was a coin flip, so we dropped it. The repo link is below." |

## README outline

The README covers what the challenge asks for (setup, agent roles, tools, dependencies, limitations) in this order:

1. **What it does:** one paragraph and a screenshot of the scorecard.
2. **Results:** 2022–2025 first, then the locked week 16 record, then the 2026 v1/v2 table with the in-sample caveat.
3. **Setup:** clone, `uv sync`, run the commands under Technical approach, open or deploy the page.
4. **How it was built:** the Planner, Builder and Reviewer roles, the CLAUDE.md, and one example task from plan to approved change.
5. **Tools and dependencies:** Claude Code, uv, nflreadpy, Polars, pytest, Playwright, AWS Amplify.
6. **Data and credits:** nflverse sources (CC BY 4.0), “played” defined as at least one snap, non-commercial use.
7. **Known limitations:**
   - only the last practice status of the week is available
   - v2 was tuned on 2026 weeks 2–14, so that score is flattering
   - single-week results swing on about 20 calls
   - most of the lift comes from Doubtful tags
   - about 70% of in-scope players get no call
   - past seasons use final injury files, not pregame snapshots
8. **Links:** live page and demo recording.

## Sources

- [nflverse-data](https://github.com/nflverse/nflverse-data): injuries, snap counts, players, schedules; CC BY 4.0
- [nflverse update schedule](https://nflreadr.nflverse.com/articles/nflverse_data_schedule.html)
- [nflverse status page](https://status.nflverse.com/#schedule): refresh times
- [nflreadpy on PyPI](https://pypi.org/project/nflreadpy/)
- The Agent Builder Challenge: Project Rules & Guidance (PDF)
