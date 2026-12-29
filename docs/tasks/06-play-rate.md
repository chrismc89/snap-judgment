# 06: Past play rate

How often players with the same listing actually played, shown beside each call. It is history, not a
new call, so v1 and v2 don't change. The JSON contract is in `02-export.md`; this adds one field.

**Timing.** Week 16 locks and the contest recording come first. Build on `claude/play-rate`, in its
own worktree. Merge nothing until the NYG–DET lock (Mon Dec 28, 8:15 pm ET) is committed and pushed.
To count for week 17, this must be merged and pushed to `main` before **Thu Dec 31, 8:15 pm ET
(7:15 pm CT)**. If that is missed, stop and ask Chris.

## Goal

Every backtest row, and every locked row from week 17 on, shows how often players with the same
listing played in 2022–2025, taken from a frozen table that a test rebuilds from the data.

**1. The table:** new `src/snap_judgment/play_rate.py`
- Version `r1`, seasons 2022–2025, first locked week 17, and these counts. No percentages are typed.

  | Group | Played / players | Shown as |
  | --- | --- | --- |
  | Questionable, full | 770 / 982 | 78% |
  | Questionable, limited | 2196 / 3143 | 70% |
  | Questionable, none listed | 65 / 95 | 68% |
  | Questionable, did not practice | 451 / 864 | 52% |
  | Doubtful, any practice | 3 / 519 | 1% |

- The lookup takes a status and practice, never snap counts, and rounds to the nearest whole percent.
  Any other status or practice is an error. Doubtful is 0.58%, so it shows as 1%, not 0%; the README
  gives the counts.
- `r1` is frozen. New counts would be a new version for later weeks only. With one version, don't
  build a version picker.
- **If the rebuilt counts differ from the table above, stop and tell Chris. Don't adjust them.**

**2. Export:** a new field in each `calls` row, `play_rate`: a whole number from 0 to 100, or `null`

| Row | `play_rate` |
| --- | --- |
| Backtest, any week | The rate |
| Locked, week 16 or earlier | `null`: locked before the rates were published |
| Locked, week 17 on | The rate for the status and practice saved in the lock |

- A week 16 game without a valid lock is a backtest row, so it gets a rate. That is honest: the row
  is labelled as not locked, and the rate uses no 2026 results.
- **What Git shows for week 17:** the table was on `main`, and the lock's status and practice were
  committed, before kickoff. The rate follows from those two. The lock file doesn't hold the rate, and
  the export doesn't check when the table was merged. So don't say the rate was "locked"; say the
  table was published before week 17.
- `schema` stays `1`. The field is optional, so older readers still work. The page and MCP server
  must treat a missing field like `null`, because the committed JSON lacks it until the next export.

**3. Scorecard page**
- On each player card, between the call and "Evidence": `Past play rate: 78%`. Show nothing if it is
  `null` or missing. The page prints the field and calculates nothing.
- One line under "How it works", with no years or percentages, which existing tests forbid there:

  > **Past play rate:** how often Questionable players with the same last practice status, or all
  > Doubtful players, played in past seasons. It is history for similar listings, not a forecast about
  > this injury.

**4. Commands**
- `snap lock`, week 17 on: list every in-scope player, calls first and then "no call" players, each
  line ending `past play rate 70%`. Use the export's lookup, so the two can't differ. For week 16 and
  earlier the output stays exactly as it is now.
- `snap backtest`: after the existing output, add the Brier scores for 2026 backtest rows. Nothing
  for 2022–2025, which the rates come from. Nothing if 2026 isn't one of the chosen seasons.

  ```text
  Past play rates r1, from 2022-2025. BACKTEST. Brier score, lower is better:
  2026 weeks 2-14   891 players   by group 0.189   status alone 0.198   one overall rate 0.227
  2026 weeks 15+     75 players   by group 0.220   status alone 0.219   one overall rate 0.234
  ```

- `snap export`: after its totals, one line for locked players with a rate and a result, in the same
  form: `Past play rates r1, 2026 LOCKED from week 17: no graded players yet`. Print any pending
  count. Never add the two records.
- Calculate from exact counts, not whole percents. The overall rate (3485 / 5603) and the
  status-alone rates (3482 / 5084 and 3 / 519) are sums of the table. `snap score` doesn't change.

**5. MCP server**
- `find_player` and `week_calls` return `"past_play_rate": "78%"` on each call, as text so that 1%
  can't be read as 1. Leave the key out when there is no rate. `track_record` doesn't change.
- Mention the field in both tool descriptions, and add one instruction: it is how often similar
  listings played in 2022–2025, not a forecast about this player or his injury; if it is missing,
  none was published, so don't work one out. Existing instruction lines stay as they are.

**6. README:** a short "Past play rate" section with the counts table, this table and the limits.

| 2026 backtest | Players | By group | Status alone | One overall rate |
| --- | --- | --- | --- | --- |
| Weeks 2–14 | 891 | 0.189 | 0.198 | 0.227 |
| Week 15 | 75 | 0.220 | 0.219 | 0.234 |

- Status alone does about as well: slightly worse in weeks 2–14, slightly better in week 15. So this
  doesn't show that practice status reliably helps.
- Week 15 is only 75 players, and "none listed" rests on only 95.
- It is history for similar listings. It knows nothing about the injury itself.
- These are backtests on final injury files. Week 16 locked calls have no rate, and are in neither
  Brier result.

**7. Wording.** Chris's requirements bar two words from anything added for this feature. The last
command in the success check finds them. Existing lines that use them stay as they are.

## Files

- New `src/snap_judgment/play_rate.py` (table, lookup, Brier) and `tests/test_play_rate.py`
- `src/snap_judgment/export.py`, `cli.py`, `mcp_server.py`
- `web/app.js` (the card) and `web/index.html` (the line). `styles.css` shouldn't need a change: use
  the existing `small` style
- `README.md`: the section above, and this task in "How it was built". `docs/PROJECT_PLAN.md`: add the
  module to the layout, and one line on the frozen table
- New cases in `test_export.py`, `test_cli.py`, `test_page.py` and `test_mcp_server.py`

**Existing tests that must change:** two, both in `test_export.py`. Any other edit needs a reason in
the Builder's report.

| Test | Why |
| --- | --- |
| `test_contract`, through `FIELDS` | It pins the exact row fields, so it needs `play_rate` |
| `test_locked_games_leave_the_backtest` | It expects locked and backtest rows to match apart from the label. A locked week 15 row now has `null`, so check that, then compare the other fields |

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp`, then `uv run pytest -q` | All pass, **0 skipped**: the 199 existing tests plus the new ones |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv run snap backtest` | Existing lines identical to `main`'s, then the Brier lines above (from the Dec 23 snapshot) |
| `git diff --stat main...HEAD -- src/snap_judgment/{rules,join,lock,score}.py data web/data tests/test_rules.py tests/test_backtest.py tests/test_lock.py pyproject.toml uv.lock` | Empty |
| `uv run snap export` in a throwaway full clone of the branch, never in this worktree | 966 backtest players, all with a rate; every week 16 locked row `null`; "no graded players yet" (from the Dec 23 snapshot) |
| `uv run python -m http.server -d web 8000` | Works with the committed JSON, showing no rates and no errors. With the clone's JSON, cards show rates at 1280, 390 and 360 px, light and dark, with no sideways scroll |
| `git diff main...HEAD \| grep '^+' \| grep -iE 'o[d]ds\|bet[t]ing'` | No output |

New tests use the pinned 2026-12-23 snapshot and temporary locks, so later exports can't break them:

1. Rebuild all five counts from the 2022–2025 regular season with `build_calls` and
   `attach_outcomes`, and compare them with the table. They add up to 3485 / 5603.
2. Lookup: 78, 70, 68, 52, and 1 for Doubtful with each practice status, including none. Other values
   raise an error.
3. The six Brier results match to three decimals, for 891 and 75 players. Pending players aren't
   counted, and no players gives no score, not zero.
4. Export with no locks: in weeks 2–14, 206 rows have 78, 508 have 70, 117 have 52, 3 have 68 and 57
   have 1. No row is `null`.
5. Locks: week 15, and that data renumbered to week 16, give `null` on every locked row and a rate on
   every backtest row in the same week. Renumbered to week 17, locked rows get the rate too. A late
   lock's rows are backtest, with a rate.
6. Lock preview: week 15's text is unchanged and has no rate. In renumbered week 17, every in-scope
   player appears once, and his rate matches the export after a lock. The saved files have the same
   names and columns as before.
7. `backtest` leaves verified locked games out of its Brier lines. The locked line in `export` counts
   only week 17 on, and handles no players, pending players and graded players.
8. Page: a changed `play_rate` in the served JSON changes the card, on locked and backtest rows. With
   `null` or no field, the words aren't on the card. The "How it works" line is there.
9. MCP: both tools return the same rate as the JSON, and leave out the key for `null` or no field.

## Merging and publishing

Chris approves every merge, export and deploy. Use normal merge commits only.

1. After the NYG–DET lock is pushed, merge `claude/recent-page` first: it is already reviewed, and it
   moves helpers out of `app.js`.
2. The Builder then merges `main` into `claude/play-rate`, fixes any conflicts (most likely in
   `README.md`; possibly `app.js` or `PROJECT_PLAN.md`) and keeps both changes. The Reviewer re-runs
   the whole success check, which then includes the recent page's tests.
3. Merge and push `claude/play-rate`, aiming for Wed Dec 30. If the recent page isn't merged by the
   end of Tue Dec 29, merge this one first. The recent page's branch then takes the conflicts.
4. Export again after the merge, in the planned sequence: `snap fetch`, commit the snapshot,
   `snap export`, review, commit the JSON, deploy. Before the deploy, the Reviewer checks that week 16
   locked rows have no rate.

## Out of scope

- Any change to rules, joining, grading, locks, snapshots, the lock file format or `CLAUDE.md`.
- Regenerating `web/data/scorecard.json`. An export now would also publish week 16 locks, and Chris
  approves exports.
- The recent weeks page: it ignores the new field and keeps working. Showing the rate there is a small
  follow-up once both branches are merged.
- Brier scores on the page or in the MCP server, new groups (position, injury, team), and rates for
  "Out" players.
- Running `snap fetch` or `lock --write`, pushing to `main`, merging or deploying.
