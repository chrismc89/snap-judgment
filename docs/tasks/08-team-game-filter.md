# 08: Team and game dropdowns

Two dropdowns above the player cards, **Team** and **Game**, so a visitor can go straight to one
team's or one game's calls.

**Timing.** Waits for Chris's approval to build, then again to merge and to deploy. Build on
`claude/team-game-filter`, in its own worktree. It should merge before Phase 2 of the forecast task
(07), which also changes the player cards.

## Goal

Pick a team or a game and the call sheet shows only its players. The page's scores don't move.

**1. The dropdowns,** in the call sheet, above the result buttons (All, Correct, Missed and so on)

| | Team | Game |
| --- | --- | --- |
| Choices | "All teams", then each team in the view's games, A to Z | "All games", then each game in the view, A to Z, as `GB @ CHI` |
| In a one-week view | On | On |
| In a "Season to date" view | On | Off, showing "Pick a week first" |

- Both use the view chosen at the top of the page, so locked and backtest rows are never mixed.
- The lists come from the game IDs in the view's `calls`, `left_out` and `locked_games`. A game ID
  ends with the away team, then the home team. No team list is typed into the page.
- A team in one of those games may have no listed players. It stays in the list and shows the empty
  message below.
- Choosing a game sets Team back to "All teams", and choosing a team sets Game back to "All games", so
  the two can't contradict each other.
- Changing the view sets Game back to "All games". It keeps the team if that team is in the new view,
  otherwise it goes back to "All teams".
- Changing the rule version or the result button keeps the choice.

**2. What follows the choice**
- The player cards, "N of M players shown" and "Show more", starting again from the first 24.
- The counts on the result buttons, and the result button in use still applies.
- The line of players left out of grading.
- The label above the cards, for example `Week 15 · Backtest · v2 · GB @ CHI`.
- The screen reader message when either dropdown changes: the choice and how many players are shown.

**3. What doesn't change**
- The headline scores, the signal table and the past-season numbers always cover the whole view. One
  game has a dozen listed players at most, too few for a percentage.
- One line under the dropdowns says so:

  > Team and game change only the cards below, not the scores above.

- If the choice has no players: "No Questionable or Doubtful player here took a snap earlier this
  season, so there are no calls to show." If it has players but none for the result button, the
  existing message for that button.

**4. Look and access**
- Same style and labels as the View dropdown. Side by side on a wide screen, wrapping on a phone.
- Works by keyboard alone, and the dropdown keeps focus after a choice.

## Files

- `web/index.html`, `web/app.js`, `web/styles.css`
- `tests/test_page.py`: new cases only. Changing an existing test needs a reason in the Builder's
  report.

No change to `src/`, `data/` or `web/data/`. The data file already has everything this needs.

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp`, then `uv run pytest -q` | All pass, 0 skipped |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `git diff --stat main...HEAD -- src data web/data` | Empty |
| `uv run python -m http.server -d web 8000`, with the committed data | Both dropdowns work in a season view, a backtest week and locked week 16, at 1280, 390 and 360 px, light and dark, with no sideways scroll |

New tests:

1. For every one-week view, each game's cards match the rows Python picks from the JSON. For every
   season view, the same for each team.
2. Button counts, "players shown" and "Show more" match the chosen team, including one with more than
   24 rows.
3. The headline scores and signal table are identical before and after a choice.
4. Choosing a game resets the team, and the other way round. Changing the view resets the game, and
   keeps the team only if it is in the new view.
5. Game is off in season views.
6. A team with no listed players, and a result button with no matches, show the right message.
7. A changed game ID in the served data changes the lists, so nothing is typed in.
8. Keyboard alone, screen reader message, contrast, and nothing off the screen at every width already
   tested.

## Out of scope

- One player's season history. Chris may want it later as its own task.
- Scores for one team or game, opponents' records, or links that remember a choice.
- Weeks not in the committed data. A new week appears after the usual export and upload.
- Merging, exporting or deploying.
