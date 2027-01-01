# 07: Forecast of playing

A forecast for each in-scope player: the chance he takes at least one snap, from his listing and what
he did in earlier games. It sits beside the call and the past play rate. It is a new, frozen version,
`f1`, so v1, v2 and `r1` don't change.

**Timing: two phases.** Build on `claude/forecast`, in its own worktree.

- **Phase 1, merged by Sat Jan 2, 12:00 pm ET:** freeze `f1` and save forecasts beside each lock
  (sections 1, 2 and 9). Saturday's WAS–JAX (4:30 pm ET) and KC–LAC (8:00 pm ET) become its first
  locked games. `FIRST_LOCKED_WEEK` is 17. If Phase 1 isn't approved by 12:00 pm ET Saturday, stop
  and ask Chris; the next chance is Sunday's games.
- **Phase 2, no deadline:** the export field, page, MCP server, backtest lines and README (sections
  3–8). It reads the forecasts Phase 1 saved, so nothing locked depends on it.

**Why.** A quick exploration on December 31 (not in the repo) trained on 2022–2025 and tested on 2026
weeks 2–14: 889 players, where the scorecard has 891. Brier score, lower is better:

| Forecast | All players | Questionable only |
| --- | --- | --- |
| One overall rate | 0.227 | 0.217 |
| Status alone | 0.198 | 0.211 |
| Past play rate `r1` | 0.189 | 0.201 |
| Logistic, listing and earlier snaps only | 0.183 | 0.194 |
| **Logistic, the `f1` features below** | **0.180** | **0.191** |
| Logistic, `f1` plus depth charts and rosters | 0.179 | 0.190 |
| Boosted trees, all features | 0.180 | 0.192 |

With the `f1` features, the gain over `r1` is about 5%, and it stayed well calibrated: players given
about 70% played 68% of the time. Depth charts and rosters took only 0.001 off the Brier score and need new data
loading, so they wait for an `f2`. The player's own Questionable history and his team's
reporting habits helped most; the depth chart added almost nothing once recent snap share was in.
With the `f1` features, 46 Questionable players got 90% or more, and 96% of them played. Those 2026 weeks have now been looked at, so they can't prove `f1`. Only locked weeks can.

## Goal

Every backtest row, and every locked row from `FIRST_LOCKED_WEEK` on, carries a forecast from a frozen
logistic regression whose coefficients are committed, and a test refits it from the data and gets the
same numbers.

**1. The model:** new `src/snap_judgment/forecast.py` and `src/snap_judgment/forecast_f1.json`
- Logistic regression, chosen over boosted trees: as good or better here, and every coefficient can be
  read and checked. Fit on the 2022–2025 regular seasons, same scope as the calls: Questionable or Doubtful
  players who took a snap in any earlier game that season.
- Features, all known before kickoff. Each is a column the Builder can point to in the snapshot:

  | Feature | From |
  | --- | --- |
  | Status × last practice (the `r1` groups) | The injury report |
  | Position group: QB, RB, WR, TE, OL, DL, LB, DB, ST | The injury report |
  | Injury group: the 14 most common in 2022–2025, else Other | The injury report |
  | Illness or rest listing | The injury report |
  | Snap share in his previous game, and the mean of his last three | Earlier weeks' snap counts |
  | Games played this season | Earlier weeks' snap counts |
  | Weeks in a row on the report before this one | Earlier weeks' injury reports |
  | Week of the season | The schedule |
  | His Questionable listings in earlier weeks and seasons, and how often he played | Earlier injury reports and snap counts |
  | His team's rate of playing Questionable players, from earlier weeks and seasons, shrunk toward the league rate | Earlier injury reports and snap counts |
  | Days since his team's last game: short week, coming off a bye | The schedule |
  | Home or away | The schedule |

- **Data sources: nflverse only.** Day-by-day practice reports from NFL.com and team sites are out:
  NFL.com's terms limit use to personal, non-commercial purposes and bar building a database from its
  content without written consent (section 1.3), and team sites have similar terms. If the NFL grants
  written permission, that would be a new task.
- `f1` uses only tables already in the snapshot: injuries, snap counts and schedules. No change to
  `load.py`.
- Snap share is the higher of offense and defense percent. The injury groups and position map are
  saved in the JSON, so a new injury name in 2027 falls into Other instead of breaking the lookup.
- Pick the regularization strength on 2025 only, fitting on 2022–2024. Then refit on 2022–2025 and
  freeze. Report both in the Builder's report.
- Runtime uses the JSON and Polars only. scikit-learn goes in a new `fit` dependency group, used by the
  fit command and its test, never by `export`, `lock` or the MCP server.
- The lookup returns a whole percent from 0 to 100. Calculate from exact values; round only for
  display.
- **If the refit gives different coefficients from the committed JSON, stop and tell Chris. Don't edit
  the JSON by hand.**

**2. No peeking.** This is the main risk.
- Every feature for week N uses only rows dated before week N's kickoff: earlier snap counts, earlier
  reports, and that week's own report as locked. Player history and team habits count only earlier
  weeks, never the week being forecast or later ones.
- The function that builds features takes the snapshot and a week, and never receives that week's snap
  counts. A test passes it a table where week N's snaps are deliberately wrong and checks that nothing
  changes.
- Backtest rows use final injury files, so they still can't prove what was known before kickoff. Say
  so wherever a backtest forecast is reported.

**3. Export:** a new field in each `calls` row, `forecast`: a whole number from 0 to 100, or `null`

| Row | `forecast` |
| --- | --- |
| Backtest, any week | The forecast |
| Locked, before `FIRST_LOCKED_WEEK` | `null`: locked before `f1` was published |
| Locked, from `FIRST_LOCKED_WEEK` | The forecast from the lock's saved report and earlier snaps |

- `schema` stays `1`. The field is optional, so older readers still work.
- The lock file format doesn't change. The forecast follows from the lock's saved report and the
  committed snapshot, the same way `play_rate` does.

**4. Scorecard page**
- On each player card, under the past play rate: `Forecast: 71% chance he plays`. Show nothing if it
  is `null` or missing. The page prints the field and calculates nothing.
- One line under "How it works", with no percentages:

  > **Forecast:** the chance he takes a snap, from his listing, his position and injury, and his snaps
  > in earlier games. It can't see late news or the inactive list, so treat it as a guide.

**5. Commands**
- New `snap forecast-fit`: refits `f1` from the snapshot and prints the coefficients and the 2025
  check. It writes nothing unless given `--write`, and `--write` refuses if `forecast_f1.json` exists.
- `snap lock`, from `FIRST_LOCKED_WEEK`: each player's line also ends `forecast 71%`.
- `snap backtest`: after the past play rate lines, Brier and log loss for 2026 backtest rows, with
  `r1`, status alone and one overall rate beside it, then a calibration table:

  ```text
  Forecast f1, from 2022-2025. BACKTEST. Brier score, lower is better:
  2026 weeks 2-14   891 players   f1 0.18x   past play rate 0.189   status alone 0.198
  Calibration: 0-20% ... 20-40% ... 40-60% ... 60-80% ... 80-90% ... 90-100%
  ```

- `snap export`: one line for locked players with a forecast and a result, never added to backtest.

**6. MCP server**
- `find_player` and `week_calls` return `"forecast": "71%"` on each call, as text. Leave the key out
  when there is none.
- One instruction: it is a model's estimate from the listing and earlier games, not a certainty, and
  it can't see late news; if it is missing, none was published, so don't work one out.

**7. README:** a short "Forecast" section with the features, the 2026 backtest table, the calibration
table and these limits:
- It can't see late warmups or the inactive list, which come out about 90 minutes before kickoff.
- Practice data has only the last status of the week.
- The 2026 backtest weeks were seen while choosing the model, so only locked weeks test it.
- Gains over the past play rate are small. Most Questionable players land between 50% and 80%.

**8. Wording.** Nothing added for this feature may use the words checked in the last success-check
command. Say "forecast" or "chance he plays".

**9. Forecasts saved at lock time (Phase 1)**
- New `snap forecast --week N --game ID [ID ...]`: previews each in-scope player's forecast. With
  `--write` it saves `data/forecasts/<season>-week-<N>/<UTC time>/forecasts.csv` and `meta.json`.
- It reads the game's lock folder (its `injuries.csv` and `calls.csv`) and the newest committed
  snapshot for earlier weeks. It refuses if the game has kicked off, if the game has no valid lock, or
  if the snapshot lacks the previous week's snap counts.
- `forecasts.csv`: one row per player in the lock, with `game_id`, `gsis_id`, `name`, `team`,
  `forecast` (0–100) and every feature value, so anyone can check the arithmetic.
- `meta.json`: model version, the lock folder it read, the snapshot date, the time, and sha256 of
  `forecasts.csv` and of the lock's `injuries.csv`.
- A forecast counts as locked only if its commit is on `main` before kickoff, exactly like a lock.
  Run it right after the lock and push both together.
- `CLAUDE.md` gets one rule: never edit, move, delete or re-commit anything in `data/forecasts/`.
- Chris approves every `forecast --write`, as with `lock --write`.

**Phase 1 success check**

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp --group fit`, then `uv run pytest -q` | All pass, 0 skipped |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv run snap forecast-fit` | Coefficients match `forecast_f1.json` to 6 decimals |
| `uv run snap forecast --week 16 --game 2026_16_GB_CHI` against a temporary copy of that lock with kickoff moved to the future | One row per player in the lock, no errors |
| `git diff --stat main...HEAD -- src/snap_judgment/{rules,join,lock,score,play_rate,export,mcp_server,load}.py data web` | Empty |

Phase 1 tests: the refit (test 1 below), no peeking (test 2), the lookup (test 3), and the `forecast`
command: preview, write, refuse after kickoff, refuse with no lock, and the sha256 in `meta.json`.

## Files

- New `src/snap_judgment/forecast.py`, `src/snap_judgment/forecast_f1.json`, `tests/test_forecast.py`
- `src/snap_judgment/export.py`, `cli.py`, `mcp_server.py`
- `web/app.js` (the card) and `web/index.html` (the line)
- Phase 1: `forecast.py`, `forecast_f1.json`, the `forecast` and `forecast-fit` commands in `cli.py`,
  `tests/test_forecast.py`, one rule in `CLAUDE.md`, and `pyproject.toml` / `uv.lock` (the `fit` group)
- `pyproject.toml` and `uv.lock`: the `fit` group only
- `README.md` and `docs/PROJECT_PLAN.md`: the section above, the module in the layout, and this task in
  "How it was built"
- New cases in `test_export.py`, `test_cli.py`, `test_page.py` and `test_mcp_server.py`

**Existing tests that must change:** `test_contract`, through `FIELDS`, to add `forecast`. Any other
edit needs a reason in the Builder's report.

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp --group fit`, then `uv run pytest -q` | All pass, **0 skipped** |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv run snap forecast-fit` | Coefficients match `forecast_f1.json` to 6 decimals |
| `uv run snap backtest` | Existing lines identical to `main`'s, then the forecast lines |
| `uv run python -c "import snap_judgment.export, snap_judgment.mcp_server"` without the `fit` group | No import error: runtime doesn't need scikit-learn |
| `git diff --stat main...HEAD -- src/snap_judgment/{rules,join,lock,score,play_rate}.py data web/data tests/test_rules.py tests/test_backtest.py tests/test_lock.py tests/test_play_rate.py` | Empty |
| `uv run snap export` in a throwaway full clone, never in this worktree | Every backtest row has a forecast; locked rows before `FIRST_LOCKED_WEEK` are `null` |
| `uv run python -m http.server -d web 8000` | Works with the committed JSON (no forecasts, no errors). With the clone's JSON, cards show forecasts at 1280, 390 and 360 px, light and dark, with no sideways scroll |
| `git diff main...HEAD \| grep '^+' \| grep -iE 'o[d]ds\|bet[t]ing\|prob[a]bility'` | No output |

New tests use the pinned snapshot and temporary locks:

1. Refitting from 2022–2025 reproduces the JSON's coefficients.
2. No peeking: changing week N's snap counts, or any later week's data, leaves week N's forecasts
   unchanged.
3. Lookup: an unknown injury name uses Other; an unknown status raises an error; the result is always
   0–100.
4. Calibration and Brier lines match a hand-computed example on a small fixture.
5. Export: backtest rows all have a forecast; locked rows are `null` before `FIRST_LOCKED_WEEK` and
   filled from it, using the locked report.
6. Page: a changed `forecast` in the served JSON changes the card; `null` or no field shows nothing.
7. MCP: both tools return the same forecast as the JSON, and leave out the key for `null` or no field.

## Merging and publishing

Chris approves every merge, export and deploy. Use normal merge commits only.

1. Phase 1 is its own pull request, merged by Sat Jan 2, 12:00 pm ET. Then, for each Saturday game:
   `lock --write`, `forecast --write`, review both, commit and push to `main` before kickoff.
2. Phase 2 follows in a second pull request.
3. After the Phase 2 merge: `snap fetch`, commit the snapshot, `snap export`, review, commit the JSON, deploy.
   The Reviewer checks that locked rows before `FIRST_LOCKED_WEEK` have no forecast.

## Out of scope

- Any change to v1, v2, `r1`, rules, joining, grading, locks or snapshots.
- A v3 call built from the forecast. If `f1` proves itself on locked weeks, that is a later task.
- Depth charts and rosters (an `f2`, later), opponent, weather, news, day-by-day practice reports, or
  anything else not in nflverse.
- Boosted trees or other models. If tried, they go in the Builder's report as a comparison only.
- Running `snap fetch` or `lock --write`, pushing to `main`, merging or deploying.
