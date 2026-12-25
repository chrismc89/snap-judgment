# Plan 001: Show each player's odds of playing

> **Executor instructions**: Follow the steps in order and run each check before moving on.
> If a STOP condition occurs, stop and report. Read `CLAUDE.md` first. Do not push, merge,
> deploy, or run `lock --write`; Chris approves those.
>
> **Drift check (run first)**:
> `git diff --stat 2ea51e0..HEAD -- src tests web README.md CLAUDE.md`
> New files under `data/locked/` are expected. If code in scope changed (for example the
> `claude/recent-page` branch was merged, which edits `web/app.js`), compare it with
> "Current state" and STOP if it no longer matches.

## Status
- Priority: P2. Effort: M. Risk: LOW to MED (published numbers). Depends on: none
- Category: direction. Planned at: commit `2ea51e0`, 2026-12-25
- Repo convention: copy to `docs/tasks/06-play-odds.md` for the Planner/Builder/Reviewer flow

## Timing
- Build on a branch in a separate clone. Do not merge until the last week 16 lock
  (NYG-DET, Mon Dec 28, 8:15 pm ET) is committed and pushed.
- To count for week 17, merge to `main` before Thu Dec 31, 8:15 pm ET (7:15 pm CT).
- If that is missed, set `FIRST_LOCKED_WEEK = 18` (week 18 kicks off Sun Jan 10, 2027).
  After week 18 starts there are no 2026 regular-season games left to lock: STOP and ask.

## Why this matters
v2 makes no call on 73% of in-scope players (2022-2025). A historical play rate gives every
one of them a number, without changing the frozen v1 and v2 calls.

## The numbers (computed from snapshot 2026-12-23)
Regular season 2022-2025, in-scope players with results:

| Group | Played / players | Shown |
| --- | --- | --- |
| Questionable, full practice | 770 / 982 | 78% |
| Questionable, limited | 2196 / 3143 | 70% |
| Questionable, none listed | 65 / 95 | 68% |
| Questionable, did not practice | 451 / 864 | 52% |
| Doubtful, any practice | 3 / 519 | 1% |

Brier score (mean squared gap between odds and what happened; lower is better):

| 2026 games | Players | These odds | Status only | One rate for all (3485/5603) |
| --- | --- | --- | --- | --- |
| Weeks 2-14 | 891 | 0.189 | 0.198 | 0.227 |
| Week 15 | 75 | 0.220 | 0.219 | 0.234 |

Claim only what this shows: most of the gain comes from the game status. Practice status
helped in weeks 2-14 and not in week 15. These are backtests.

## Design decisions
1. Odds are a separate, versioned table (`o1`), not a v3 call rule. v1 and v2 stay as they are.
2. The table is frozen integer counts from 2022-2025. A change means `o2` for later weeks.
3. `data/locked/` format does not change. Odds follow from `status` and `practice`, which
   every lock already saves. Do not add a column to `calls.csv`: `lock.CALL_SHEET` is a fixed
   schema and old locks would stop reading correctly.
4. Locked rows get odds only from `FIRST_LOCKED_WEEK = 17`. Week 16 was locked before the odds
   were published, so its locked rows show none.
5. The JSON field is additive (`odds`: whole percent or null). `schema` stays 1.

## Current state
- `src/snap_judgment/rules.py`: `make_call(version, status, practice)`; status is
  "Questionable" or "Doubtful", practice is "Full", "Limited", "DNP" or None.
- `src/snap_judgment/score.py`: the only module that attaches results (`played`).
- `src/snap_judgment/export.py`: `call_rows(scored)` selects
  `"record", "week", ... "last_snaps", *VERSIONS, "played", ...`; `scored` has `status`,
  `practice`, `week`, `record`.
- `src/snap_judgment/cli.py`: `cmd_lock` prints only rows where `v2 != "no_call"`;
  `show(label, scored)` prints totals.
- `web/app.js`: `cardHtml(row)` renders a `<dl class="pd num">` with "Called" and "Actual".
  `test_card_text` relies on `dl div` number 2 being "Actual", so add odds outside the `dl`.
- `src/snap_judgment/mcp_server.py`: `show()` passes every row field through;
  `show_short()` keeps only a listed set.
- `tests/test_export.py`: `FIELDS` lists every exported row key.
- `tests/conftest.py`: fixtures `tables`, `scored` read the pinned 2026-12-23 snapshot.
- Rules: `rules.py` never sees snap counts; every published number comes from the pipeline;
  nothing is typed into the page; no betting wording.

## Commands
| Purpose | Command | Expected |
| --- | --- | --- |
| Install | `uv sync --group mcp && uv run playwright install chromium` | exit 0 |
| Tests | `uv run pytest -q` | all pass (199 before this change) |
| Lint | `uv run ruff check . && uv run ruff format --check .` | exit 0 |
| Export | `uv run snap export` | saves `web/data/scorecard.json` |

## Scope
In: `src/snap_judgment/{odds.py (new),export.py,cli.py,mcp_server.py}`,
`tests/{test_odds.py (new),test_export.py,test_cli.py,test_page.py,test_mcp_server.py}`,
`web/{app.js,index.html,styles.css,data/scorecard.json}`, `README.md`, `CLAUDE.md`.

Out: `rules.py`, `join.py`, `lock.py`, `score.py`, `data/locked/`, `data/snapshots/`,
the signal table, per-position or per-injury odds, machine learning.

## Steps

### 1. Add the frozen table
Create `src/snap_judgment/odds.py`:

```python
"""Versioned odds of playing: past play rates by game status and last practice.

Frozen. A change is a new version that applies only to later weeks.
"""

VERSION = "o1"
FIRST_LOCKED_WEEK = 17
# (played, players), 2022-2025. Practice None means none listed.
TABLE = {
    ("Questionable", "Full"): (770, 982),
    ("Questionable", "Limited"): (2196, 3143),
    ("Questionable", None): (65, 95),
    ("Questionable", "DNP"): (451, 864),
    ("Doubtful", None): (3, 519),  # any practice
}


def rate(status: str, practice: str | None) -> float:
    if status == "Doubtful":
        practice = None
    elif status != "Questionable":
        raise ValueError(f"status out of scope: {status}")
    played, players = TABLE[status, practice]
    return played / players


def percent(status: str, practice: str | None) -> int:
    return round(100 * rate(status, practice))
```

`tests/test_odds.py`: rebuild all five counts from the `scored` fixture (seasons < 2026,
`played` not null) and assert equality with `TABLE`; assert percents 78, 70, 68, 52, 1;
assert "Out" raises `ValueError`.

**Check**: `uv run pytest -q tests/test_odds.py` passes. If any count differs, STOP.

### 2. Export the odds
In `export.call_rows`, add an `odds` column from `status` and `practice` using
`odds.percent`, null when `record == "locked"` and `week < odds.FIRST_LOCKED_WEEK`.
Add it to the `select` after `*VERSIONS`. Add `odds` to `FIELDS` in `tests/test_export.py`.
New tests: every backtest row matches `odds.percent`; a week 15 locked row is null; with
`FIRST_LOCKED_WEEK` monkeypatched to 15 it matches. Run `uv run snap export`.

**Check**: `uv run pytest -q tests/test_export.py` passes, and `git diff --stat data/` is empty.

### 3. Show odds and grade them in the CLI
- `cmd_lock`: list every player in ready games, with call and odds.
- Add `odds.brier(scored) -> (players, model, flat)` over rows with `played` not null, using
  unrounded rates; `flat` uses `sum(played) / sum(players)` over `TABLE`.
- `cmd_backtest`: print it for "2026 weeks 2-14" and "2026 weeks 15+".
- `cmd_score`: print it for locked rows only when the week is at least
  `FIRST_LOCKED_WEEK`, and separately for backtest rows. Never combine them.

**Check**: `uv run snap backtest` shows 891 players, 0.189 against 0.227 for weeks 2-14,
and 75 players, 0.220 against 0.234 for weeks 15+.

### 4. Show odds on the page
- In `cardHtml`, after the `</dl>`, add `<p class="odds">Past odds of playing: <strong>N%</strong></p>`
  only when `row.odds != null`. The page must not calculate odds.
- In `index.html` under "How it works", add: "**Odds** are how often players with the same
  game status and last practice status played in 2022–2025. They are not a forecast about
  this player's injury."
- Add the `.odds` style in `styles.css` using existing variables.
- Page tests: card shows the exported value; no line when `odds` is null or absent; changing
  the value in the JSON changes the card. Follow `test_changed_call_is_shown`.

**Check**: `uv run pytest -q tests/test_page.py` passes, including the narrow-screen test.

### 5. MCP and docs
- Add `odds` to the fields in `show_short`. Add to `INSTRUCTIONS`: "`odds` is a past play rate
  for players with the same status and practice, not a forecast about this player. Null means
  no odds were published for that row." Add one test.
- README: the five-group table, the Brier table with the caveat above, and that locked odds
  start in week 17.
- `CLAUDE.md`: add "Odds version o1 is frozen, like v1 and v2."

**Check**: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` all pass.

## Done criteria
- [ ] All tests and Ruff pass
- [ ] `git diff --stat main -- data src/snap_judgment/{rules,join,lock,score}.py` is empty
- [ ] v1 and v2 results from `uv run snap backtest` are unchanged
- [ ] Week 16 locked rows in `scorecard.json` have `"odds": null`
- [ ] Page checked by eye on a phone-width window

## STOP conditions
- The 2022-2025 counts do not match step 1.
- The change seems to need a new column in a lock file or an edit to an out-of-scope file.
- A test can only pass by changing an existing expected number.

## Maintenance
- After a `lock --write`, odds for week 17 onward are provable only if `odds.py` was on
  `main` before the lock commit. Never edit the table in place.
- Exporting before a game shows its odds only if the game is locked.
- A future `o2` needs its own start week and must keep `o1` for earlier weeks.
