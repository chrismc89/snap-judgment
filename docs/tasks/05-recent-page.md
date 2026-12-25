# 05: Recent weeks page

A second page on the live site: the newest locked calls, game by game, and the last two weeks of
results. It follows the private prototype Chris saw on Dec 25. The JSON contract is in
`02-export.md`.

**Timing.** Week 16 locks and the contest recording come first. Build on a separate branch in its own
worktree. Merge nothing to `main` until the last lock (NYG–DET, Mon Dec 28, 8:15 pm ET) is pushed.
The target is the Dec 29–30 site update. If it hasn't passed review by the end of Dec 29, leave it
out of the contest entry.

## Goal

`web/recent.html` shows the newest locked week's calls and the last two weeks' results from the
existing `data/scorecard.json`, and picks the right weeks after each export without an edit.

**Different from the prototype:** it also showed previews of games not locked yet. The published file
never contains those, so this page can't show them. A locked game appears only after the next export
and site update.

**1. Which weeks**
- **Newest locked week:** the highest `week` in `locked_games`.
- **Last two weeks:** the two highest weeks with at least one result (`played` not null) in either
  record. A partly graded week counts, with its pending players shown.
- The same week can be in both sections. Headings name the weeks, read from the data.

| Published data | Locked calls | Last two weeks |
| --- | --- | --- |
| Today's file (data date Dec 23) | "No locked games yet" | 15 and 14, both backtest |
| Week 16 locked, no snap counts yet | Week 16, all pending | 15 and 14 |
| Week 16 graded, fully or partly | Week 16 | 16 and 15 |

**2. Locked calls**
- One card for each game of that week in `locked_games`, in the file's order: "GB at CHI" (from
  `game_id`, away team first), kickoff in ET, and "Locked before kickoff".
- Each player: name, position, team, status, last practice, injury, call, result and actual snaps.
  Players with a call come first.
- A game with no players in `calls` still gets a card saying it has no calls to show, without a
  kickoff time, which the file doesn't have. `left_out` players are named as "not graded", with the
  reason.
- If that week also has backtest games, say how many and that they are in the results below. They
  get no card here.

**3. Results**
- One block for each week and record, with the two weeks side by side on wide screens. A week with
  both records gets two labelled blocks and no combined total.
- Each block has the percent and count correct, the "always plays" baseline, players with no call,
  and players pending. Only players with results count. With no graded calls, show "–", not 0%.
- Beside any backtest block from `tuned_weeks`, say v2 was chosen on those weeks, so its score is
  flattering. Say that one week is a small sample.

**4. Player list**
- Covers the same blocks. A menu picks one week and record, newest first and locked before backtest.
- Filter by All, Correct, Missed, No call or Pending, as on the scorecard, and search by part of a
  name or exact team code, ignoring case. Show how many players match, and a message if none do.
- Name any `left_out` players for the chosen week and record, as "not graded".

**5. Whole page**
- A v1/v2 switch changes all three sections and starts on `rule_version`.
- Show the data date, nflverse credit (CC BY 4.0), who is included, what "played" means, and
  "Non-commercial; no betting features". State evidence and results only, with no guessed reasons.
- Same access rules as task 03: no sideways scroll at 390 or 360 px, keyboard use with focus kept,
  announced updates, dark mode, 4.5:1 contrast, and loading and error messages.

**6. Shared code.** Move the labels and helpers both pages need (such as `esc`, `pct`, `totals` and
`actualLines`) from `app.js` to a small `web/shared.js`, loaded first by both pages. Move them
unchanged: totals then have one definition, and the existing page tests cover the move. Code that
depends on the scorecard page's chosen view or version stays in `app.js`.

## Files

- New `web/recent.html`, `web/recent.js`, `web/shared.js` and `tests/test_recent_page.py`
- `web/app.js`: only the move above
- `web/index.html`: load `shared.js`, and add a "Recent weeks" link. The new page links back
- `web/styles.css`: styles for the new page; let the header links wrap on phones
- `README.md`: link the page and this task. `docs/PROJECT_PLAN.md`: add the new files to the layout

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp`, then `uv run pytest -q` | All pass, **0 skipped**: the 199 existing tests, unedited, plus the new ones |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `git diff --stat main...HEAD -- data src web/data pyproject.toml uv.lock` | Empty |
| `git diff --stat main...HEAD -- tests` | Only `test_recent_page.py` |
| `uv run python -m http.server -d web 8000`, open `/` and `/recent.html` | Scorecard unchanged apart from the link; both pages work, light and dark, at 1280, 390 and 360 px |

Expected from the pinned 2026-12-23 snapshot with no locks, all backtest:

| Week | Version | Correct | Always plays | No call |
| --- | --- | --- | --- | --- |
| 15 | v2 | 73% (16 / 22) | 59% (13 / 22) | 53 of 75 |
| 15 | v1 | 65% (20 / 31) | 58% (18 / 31) | 44 of 75 |
| 14 | v2 | 79% (15 / 19) | 53% (10 / 19) | 40 of 59 |
| 14 | v1 | 63% (20 / 32) | 56% (18 / 32) | 27 of 59 |

New tests build their data from the pinned snapshot and temporary locks, as `test_page.py` does, so
the week 16 export can't break them:

1. With no locks: the table above, "No locked games yet", and the tuned-weeks note on week 14 only.
2. Week 15 in both records: two blocks that each match Python's `summarize`. Every locked game has
   one card, no backtest game has one, and the left-out player is named.
3. Week 15 locked with no results: its cards are pending, and the results are weeks 14 and 13.
   Locked games with no players still get cards.
4. Renumbering the weeks and changing the dates, a grade and `tuned_weeks` in the served JSON changes
   the page to match, so nothing is typed in or graded by the page.
5. Menu, filters, search and version show the right players. Kickoffs are right in ET, including one
   that falls on the next day in UTC. Text from the data is escaped.
6. A missing file, broken JSON and wrong `schema` show the message and no results. Loading shows too.
7. Task 03's phone, keyboard, contrast, console-error and outside-request checks, on the new page.
8. The committed `web/data/scorecard.json` loads on the new page, whatever weeks it holds.

**Before Chris approves the deploy:** after the week 16 export, check the page's locked and backtest
totals for week 16 against `uv run snap export`'s rows. After the upload, open `/recent.html` directly
and follow the links both ways, signed out.

## Out of scope

- Any change to the export, schema, rules, grading, locks, MCP server or scorecard page's content.
- Previews of unlocked games, live updates, a choice of older weeks (the scorecard has them), and
  2022–2025 results.
- Running `snap fetch`, `snap export` or `lock --write`; merging; deploying. Chris approves those.
- Logos, headshots, betting content, analytics, web fonts, a theme switch, the demo script.
