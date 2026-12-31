# 09: View beside Team and Game, and team names

Two fixes to the call sheet from task 08. Picking a game means scrolling up about two screens to choose
the week first, and teams show only as abbreviations. Approved by Chris on December 31. Build on
`claude/team-names`, in its own worktree.

## Goal

A visitor can choose the week, team and game in one place, and reads team names instead of
abbreviations.

**1. View beside Team and Game**
- A second **View** dropdown, first in the call sheet's row: View, Team, Game. It has the same choices,
  labels and disabled choices as the one at the top.
- The two are one setting. Changing either changes both, and everything else a view change does now
  stays the same: the scores, the signal table, the Team and Game lists, the cards and the screen reader
  message.
- After a change in the call sheet, the dropdown stays at the same place on the screen and keeps focus,
  though the sections above it get taller or shorter. A change at the top doesn't scroll the page.
- The line under the dropdowns becomes:

  > View also changes the scores above. Team and Game change only the cards below.

**2. Team names**

| Where | Shows | Example |
| --- | --- | --- |
| Team dropdown, and its screen reader message | City and nickname | Los Angeles Chargers |
| Game dropdown, and its screen reader message | Nicknames | 49ers @ Chargers |
| Label above the cards | Nicknames | Week 15 · Backtest · v2 · 49ers @ Chargers |
| Player cards | Nicknames | T · Chargers vs 49ers · Week 15 |
| Line of players left out of grading | Nickname | |

- One list in `web/app.js` gives the city and nickname for the 32 abbreviations in the data. `LA` is
  the Rams and `LAC` the Chargers. It holds names only: which teams and games appear still comes from
  the data.
- An abbreviation missing from the list shows as it is.
- The Team and Game dropdowns sort by the text shown. The order of the cards doesn't change.
- Dropdown values, card keys and filtering keep using the abbreviations and game IDs.
- Names are plain text: no logos, colors or images.

## Files

- `web/index.html`, `web/app.js`, `web/styles.css` if needed, `tests/test_page.py`
- Existing tests change only where they expect an abbreviation or the old line. The Builder lists each
  one and why.

No change to `src/`, `data/` or `web/data/`.

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp`, then `uv run pytest -q` | All pass, 0 skipped |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `git diff --stat main...HEAD -- src data web/data` | Empty |
| The page with the committed data | Works at 1280, 390, 360 and 320 px, light and dark, with no sideways scroll and no name cut off |

New tests:

1. Each View dropdown changes the other, and the scores, table, lists and cards match the new view.
2. Changing View in the call sheet moves it by no more than 2 px on the screen, on a wide screen and a
   phone, and it keeps focus. Changing it at the top doesn't scroll.
3. Every abbreviation in the committed data has a name, there are 32 different ones, and `LA` and `LAC`
   are right.
4. The Team and Game dropdowns, the label, the cards, the left-out line and the messages show names, in
   the order above. An unknown abbreviation shows as it is.
5. Keyboard alone reaches View, Team and Game in the call sheet, in that order.

## Out of scope

- One player's season history, scores for one team or game, and team logos or colors.
- Merging, exporting or deploying.
