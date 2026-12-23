# 03: Scorecard page

Needs task 02 finished and reviewed on this branch. The JSON contract is in `02-export.md`; if it doesn't fit, stop and say so.

## Goal

`web/` is a static page with the showcase's look that displays `data/scorecard.json`, keeps locked
and backtest results apart, and works on a phone, by keyboard and in dark mode.

**1. Data.** Load `data/scorecard.json` by relative path. The page filters and adds up rows, but
never works out a call or a grade. No typed-in results, dates or week ranges, and no requests to
other sites. Keep escaping text from the data.

**2. Views.** Each View option is one record and one period, so no total can mix them:
- "Season to date · Backtest" (the default), "Season to date · Locked before kickoff", then each
  week, newest first, as "Week 15 · Backtest". A week with both records gets two options, and each
  view says how many players are in the other record, "counted separately".
- With no `locked_games`, show the locked season option disabled, as "no games yet".
- Repeat the record label at the headline, signal table and call sheet. Show the data date.

**3. Headline**
- Above the controls, always visible: the 2022–2025 result, v2 first (86%, 1,286 / 1,501, against
  51%), then v1 in smaller text, labelled as a backtest on final injury reports.
- Below: the chosen 2026 view and version, with calls correct, "always plays" and players given a
  call. Only players with results count; the number pending is shown beside them.
- Say openly that v2 always ties the baseline on Questionable players because it only ever says
  "plays" there, so its lift comes from Doubtful tags. If a backtest view includes tuned weeks, say
  that v2 was chosen on weeks 2–14, so the score is flattering.

**4. Signal table.** Rows: Questionable with Full, Limited, Did not practice, None listed; then
Doubtful, any practice. Count players with results. Read both calls from the rows. "Why v2 exists"
always uses the backtest rows from the tuned weeks: 61 of 117 played (52%), v1 was right on 48%.

**5. Call sheet**
- Filters: All, Correct, Missed, No call, Pending. Pending means `played` is null; No call excludes
  those, so the four add up to All. Name any `left_out` players for the view, as "not graded".
- Order: newest week first; within a week, players with a call in the chosen version (pending ones
  too) before "No call" players. Done in the page, not the export. Chris approved this on Dec 23.
- Card: "vs" at home, "@" away; last game as "Week 12, 34 snaps"; actual result as "Offense 86%"
  and/or "Defense 30%" plus "Special teams 4 snaps", or "Did not play", or "Pending".

**6. States.** Loading; a clear message, with no blank or zero results, if the file is missing,
isn't valid JSON or has another `schema`; a locked week with no in-scope players; an empty filter;
zero graded calls ("–" and "No graded calls yet", not 0%).

**7. Access.** At 390 px, nothing scrolls sideways and both v1 and v2 columns are visible: put
practice under the designation if needed. Focus stays on a filter after pressing it (the showcase
rebuilds the buttons and loses it). Give the version buttons a labelled group and announce new
results. Dark mode follows the system setting, as in the showcase.

**8. Wording** (every row of the plan's second table)

| Showcase | Page |
| --- | --- |
| Planner, Builder, Tester steps | Snapshot; Call and lock; Score. Separate line: built with a Planner, Builder and Reviewer in Claude Code |
| "Agent correct on its calls", and "an agent that turns" in the page metadata | "Calls correct"; remove the `claude:search` tag |
| "played the week before", "took a snap in their previous game" | "took a snap earlier this season" |
| "dragged the score below the baseline" | "did worse than the baseline on that group" |
| "Likely a late scratch", "Practice rest for veterans", "likely reason for a miss" | Evidence and result only |
| "23 snaps · 1%" | Offense or defense share and special-teams snaps separately |
| "Not on the report" card | Cut (see task 02) |

Also say that past files can't prove what was known before kickoff; only locked weeks can. Credit
nflverse (CC BY 4.0) with the data date, and keep "Non-commercial; no betting features".

## Files

- New `web/index.html`, `web/app.js`, `web/styles.css`; an inline empty icon avoids a 404 error
- New `tests/test_page.py`; shared fixtures in `tests/conftest.py`
- `pyproject.toml` and `uv.lock`: `pytest-playwright` in the dev group
- `.github/workflows/ci.yml`: `uv run playwright install --with-deps chromium` before the tests
- `README.md`: how to open the page locally; remove "the scorecard page is next"

**Browser setup:** use `/opt/pw-browsers/chromium` as the executable if it exists, otherwise
Playwright's own Chromium. If neither exists, skip only the page tests, with the install command as
the reason; when `CI` is set, fail instead. Plain `uv run pytest` then works everywhere. Never run
`playwright install` in this container.

## Success check

| Command | Expected |
| --- | --- |
| `uv run pytest -q` | All pass, **0 skipped** here |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv run snap export`, then `git status --porcelain web/data data` | Empty |
| `python3 -m http.server -d web 8000`, open in Chromium | Matches the table below, light and dark, at 1280 and 390 px |

Expected from the 2026-12-23 snapshot with no locks:

| v2 view | Calls correct | Always plays | Given a call |
| --- | --- | --- | --- |
| Season to date · Backtest | 87% (249 / 285) | 67% (191 / 285) | 30% (285 / 966) |
| Week 15 · Backtest | 73% (16 / 22) | 59% (13 / 22) | 29% (22 / 75) |

Page tests use a local server and data built by the exporter from pinned tables and temporary locks:

1. For every view and both versions, headline and filter counts match Python's `summarize`, and the
   table matches `signal`. Include a week with both records, a pending lock and no locks.
2. Change one row's grade in the served JSON: the page shows the changed grade, so it isn't
   grading. The past result also follows the JSON.
3. Every filter shows the right cards, and "Show more" reaches the last one. Test home, away,
   special-teams-only, did-not-play, pending and left-out examples.
4. Each state in section 6. Missing file, broken JSON and wrong `schema` all show the message.
5. At 390 px, the page and table don't overflow, and each v1 and v2 cell lies inside the screen
   (check positions: the showcase's `overflow-x: clip` hides overflow).
6. Keyboard alone can change view, version and filter and open a card, and focus stays put. Dark
   mode changes the colors, and body text has at least 4.5:1 contrast in both modes.
7. In normal use there are no console errors and no request leaves the local server. None of the
   replaced showcase phrases appear.
8. The committed `web/data/scorecard.json` loads without the error message.

## Out of scope

- Deploying or Vercel settings: Chris approves that separately. `web/` needs no build step.
- Changing the export, rules or grades; `docs/design/showcase.html`; the plan.
- Logos, headshots, betting content, analytics, web fonts, a theme switch, past-season player cards.
- README results and screenshot, and the recording.
