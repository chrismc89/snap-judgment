# 10: Show the forecast (Phase 2 of task 07)

Put the `f1` forecast on the page, in the data file, in the backtest and in the MCP server. Phase 1 is
merged: the model is frozen, and `snap forecast --write` saves forecasts beside each lock. Task 07's
sections 2–8 still hold except where this plan says otherwise; the changes are marked **(changes 07)**.

**Timing.** Build on `claude/forecast-display`, in its own worktree. The Reviewer passes it by Monday
night, January 4. Merge after Sunday's locks and forecasts, including HOU–GB, are pushed. Export and
deploy on Tuesday, January 5.

## Goal

Every backtest row shows a forecast calculated from earlier weeks only, and a locked row shows one only
if it was saved with its lock, committed before kickoff and not changed since.

## For Chris to decide

| # | Question | Recommendation |
| --- | --- | --- |
| 1 | Locked player with no saved forecast that counts: show nothing, or recalculate? | **Show nothing.** A later snapshot could change a recalculated one |
| 2 | Add `forecast 71%` to each `snap lock` line, as 07 planned? | **No.** The lock command would then need the forecast code and a committed snapshot. `snap forecast` already previews it |
| 3 | Publish `f1`, though it was slightly worse than the past play rate in week 15? | **Yes,** with that result in the README. Locked weeks are the real test |
| 4 | Add the two forecast commands to `CLAUDE.md`, and that you approve every `forecast --write`? | **Yes** |
| 5 | If this isn't ready by Monday night? | **Deploy Tuesday without it.** Saved forecasts wait safely in Git |

Approving this plan approves the recommendations unless you say otherwise.

## What to build

**1. Check saved forecasts:** new `read_verified` in `forecast.py` **(new; nothing checks them today)**

It takes the schedule, season, week, forecast folder and lock folder. It returns the rows that count and
a list of problems. It reads only. A game's forecasts count only if all of these hold:

| Check | How |
| --- | --- |
| One commit, unchanged since, committed before the current kickoff, full Git history | `lock._verified_folders`, which already works on any folder with a `meta.json` in this shape. Don't copy it |
| `forecasts.csv` is the file that was saved | Its sha256 matches `meta.json`, using `forecast.sha256` so Windows line ends don't matter |
| It is `f1`, for this season and week | `meta.json` |
| It was made from the lock that counts for this game | The lock folder's name, and the sha256 of its actual `calls.csv` and `injuries.csv`, match `meta.json` |
| Same players | The game's IDs, names and teams match the lock's `calls.csv`, each once, with a whole number from 0 to 100 |

- **On failure,** every player in that game gets `null`, and `snap export` prints
  `WARNING: forecast <folder>: <game>: <reason>`. Other games in the folder still count, unless the
  fault is the folder's own (Git, its sha256 or its version). A missing or unreadable `forecasts.csv` is
  a problem, not a crash. A shallow clone stops the export, as it does for locks.
- From week 17, a locked game that has players but no folder gets
  `WARNING: forecast: <game> has no saved forecast`.
- Weeks before `forecast.FIRST_LOCKED_WEEK` are never read. No `data/forecasts/` folder is normal.
- **What this proves:** the bytes haven't changed since one commit, whose recorded time is before
  kickoff. **What it can't:** that the commit was pushed or on `main` by then. A commit made on a branch
  keeps its time when merged later, and the time comes from the committer's computer. GitHub's push and
  merge times are the outside evidence, so the Reviewer checks those by hand. In text, say "committed
  before kickoff", never "proved to be on `main`".

**2. Export:** `forecast` in each `calls` row, a whole number or `null`. `schema` stays `1`.

| Row | `forecast` |
| --- | --- |
| Backtest, any week | From `forecasts()`, one week at a time |
| Locked, before week 17 | `null` |
| Locked, from week 17 | The saved number if it passes step 1, otherwise `null`. Never recalculated **(changes 07)** |

- Calculate backtest rows before results are attached. Pass the full snapshot: `features()` drops that
  week and later ones itself. Match on game and player ID, not row order.
- **Early weeks are safe.** Week 1 has no rows, because nobody has an earlier snap. Every row in
  `build_calls` has one, which is what `features()` requires. A player with no Questionable history
  gets the league rate. Phase 1 already tests weeks 2–14: 891 players, no blanks.
- `scorecard()` gets a `forecast_root` argument. Tests must pass a temporary one: otherwise they would
  read the real week 17 folder, which fails in CI because its clone is shallow.
- **Speed:** the 2026 weekly passes took 1.3 seconds in all on January 1. The Builder reports
  `time uv run snap export` in a clone before and after. If it adds more than 10 seconds, stop and report
  it; don't rewrite `features()`.
- After the past play rate line, one line, never added to backtest:
  `Forecast f1, 2026 LOCKED from week 17: 120 players   f1 0.xxx   past play rate 0.xxx   status alone
  0.xxx   one overall rate 0.xxx   pending 5`. All four cover the same players. With no results it says
  `no graded players yet`. It grades the saved whole percents, because those are what was published.

**3. MCP server:** ship with the export, or `find_player` would show a bare `71`
- `"forecast": "71%"`, as text, from both tools; no key if it is `null` or missing. Mention it in both
  tool descriptions.
- One new instruction: a model's estimate from the listing and earlier games, not a certainty. It can't
  see late news. On a locked call it was committed before kickoff; on a backtest call it was calculated
  later. If it is missing, don't work one out. Existing lines stay.

**4. Page**
- On each card, under the past play rate: `Forecast: 71% chance he plays`, in the existing `small` style.
  Show `0%`; show nothing for `null` or a missing field. The page calculates nothing.
- The View, Team and Game dropdowns and team names don't change: the line belongs to the card.
- Under "How it works", after the past play rate:

  > **Forecast:** the chance he takes a snap, from a model of past seasons. It uses his listing, position
  > and injury, and his and his team's earlier games. It can't see late news or the inactive list, so
  > treat it as a guide. On locked games it appears only if it was committed before kickoff. On backtest
  > games it was calculated afterwards.

**5. `snap backtest`:** new lines after the existing ones, for 2026 only

```text
Forecast f1, from 2022-2025. BACKTEST. Brier score, lower is better:
2026 weeks 2-14   891 players   f1 0.xxx   past play rate 0.189   status alone 0.198   one overall rate 0.227
2026 week 15       75 players   f1 0.221   past play rate 0.220   status alone 0.219   one overall rate 0.234
2026 weeks 15+    ... players   f1 0.203   past play rate 0.206   ...
Calibration, 2026 weeks 2-14: forecast, players, average forecast, share who played
0-20% ...   20-40% ...   40-60% ...   60-80% ...   80-90% ...   90-100% ...
```

- These lines leave out games with a valid lock, as the existing backtest lines do. On the December 29
  snapshot that makes weeks 15+ 101 players.
- Week 15 is also in "weeks 15+". It gets its own line so the README's number has a command behind it.
- Reuse `training_rows` and `scores` in `forecast.py`, and `play_rate.brier`, on the same players and
  from exact values. Each band includes its lower end, and the last includes 100%.
- No log loss **(changes 07)**: the other three have none to compare with.
- If the snapshot lacks any season from 2022 to 2026, say the forecast lines are left out. The history
  features would be wrong without them.
- **If week 15 or weeks 15+ differs from the numbers above on the December 29 snapshot, stop and say so.**

**6. Words**
- **README:** a "Forecast" section with the features, backtest table, calibration table and 07's limits.
  Say plainly that `f1` was slightly worse than the past play rate in week 15 (0.221 against 0.220) and
  slightly better over weeks 15+ (0.203 against 0.206), and that both are backtests. Name the snapshot.
  For locked results, say only that forecasts are saved from week 17 and will be reported separately.
  Add both commands, and this task under "How it was built".
- **Not in the README:** 07's December 31 exploration numbers. No command in the repo prints them.
- **`PROJECT_PLAN.md`:** add `forecast.py`, `data/forecasts/` and the commands. "Left out on purpose"
  lists machine learning, which is no longer true: say calls use no model, and the forecast beside them is
  a small frozen one.
- **`CLAUDE.md`:** decision 4 only.
- 07's wording check covers every added line.

## Files

- `src/snap_judgment/forecast.py` (additions only), `export.py`, `mcp_server.py`
- `src/snap_judgment/cli.py`: `cmd_backtest` and `cmd_export` only
- `web/app.js`, `web/index.html`
- `README.md`, `docs/PROJECT_PLAN.md`, `CLAUDE.md`
- New cases in `test_forecast.py`, `test_export.py`, `test_cli.py`, `test_mcp_server.py`, `test_page.py`

**Existing tests that must change.** Any other edit needs a reason in the Builder's report.

| Test | Why |
| --- | --- |
| `test_export.py`: `FIELDS` and the `export` helper | The new field, and a temporary forecast folder |
| `test_export.py`: `test_locked_games_leave_the_backtest` | Locked week 15 rows now have a `null` forecast too |
| `test_cli.py`: `test_backtest_adds_brier_scores_for_2026_only` | It expects nothing after the past play rate lines |

**Frozen:** `rules`, `join`, `lock`, `score`, `play_rate` and `load`, `forecast_f1.json`, everything in
`data/` and `web/data/`, `pyproject.toml`, `uv.lock`, `.github/`, task 07, and the tests for rules,
backtest, lock and past play rate. `cmd_lock` doesn't change by a character.

## Steps

Each is one commit with its tests.

1. `read_verified` in `forecast.py`.
2. Export field and warnings, and the MCP server.
3. Page.
4. Brier lines in `snap backtest` and `snap export`.
5. Calibration table.
6. README, `PROJECT_PLAN.md` and `CLAUDE.md`, with numbers copied from step 4 and 5 output.
7. Once Sunday's forecasts are pushed, merge `main` in with a normal merge commit. Run the whole success
   check again, now with real saved forecasts.

**If time runs short,** cut step 5 and its README table first; they can follow in a small pull request.
Steps 1–4 and the README's backtest table and limits ship together, or nothing ships (decision 5).

## Success check

Run `git fetch origin` first. Commands are for bash.

| # | Command | Expected |
| --- | --- | --- |
| 1 | `uv sync --locked --group mcp --group fit`, then the test script below | 9 files, every one `exit 0`, **0 skipped**; passed counts add up to the collected count |
| 2 | `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| 3 | `uv run snap forecast-fit` | "Matches forecast_f1.json to 6 decimals" |
| 4 | `uv run snap backtest` | Existing lines identical to `main`'s, then the lines in part 5 |
| 5 | The frozen check below | No output from either command |
| 6 | `git diff origin/main...HEAD -- src/snap_judgment/forecast.py \| grep '^-[^-]'` | Nothing, or only import lines |
| 7 | `git diff origin/main...HEAD \| grep '^+' \| grep -iE 'o[d]ds\|bet[t]ing\|prob[a]bility'` | No output |
| 8 | `uv run snap export` in a throwaway full clone of this branch, never in this worktree | Every backtest row has a forecast; every week 16 locked row is `null`; the locked line is printed |
| 9 | After step 7, the saved-forecast check below, in that clone | Two equal counts above 0, then `True`. If not, each missing game has a warning that explains it |
| 10 | `uv run python -m http.server -d web 8000`, here and in the clone | Here: no forecasts, no errors. Clone: forecasts on cards at 1280, 390 and 360 px, light and dark, no sideways scroll, no console errors |
| 11 | `git status --porcelain` here, after everything | Empty |

**Test script:** one process per file, all at once. The list comes from the folder, so no file is missed.

```bash
out=$(mktemp -d)
for f in tests/test_*.py; do
  n=$(basename "$f" .py)
  ( uv run --no-sync pytest -q -p no:cacheprovider --basetemp="$out/$n" "$f" > "$out/$n.log" 2>&1
    echo "exit $?" >> "$out/$n.log" ) &
done
wait
tail -n 2 "$out"/*.log
ls "$out"/*.log | wc -l
uv run --no-sync pytest --collect-only -q | tail -n 1
```

**Frozen check:**

```bash
git diff --stat origin/main...HEAD -- src/snap_judgment/{rules,join,lock,score,play_rate,load}.py \
  src/snap_judgment/forecast_f1.json data web/data pyproject.toml uv.lock .github \
  tests/test_{rules,backtest,lock,play_rate}.py
part() { sed -n '/^def cmd_lock/,/^def cmd_forecast(/p'; }
diff <(git show origin/main:src/snap_judgment/cli.py | part) <(part < src/snap_judgment/cli.py)
```

**Saved-forecast check:**

```bash
uv run python - <<'END'
import json
from pathlib import Path
import polars as pl
calls = json.loads(Path("web/data/scorecard.json").read_text(encoding="utf-8"))["calls"]
shown = {(c["game_id"], c["gsis_id"]): c["forecast"] for c in calls
         if c["record"] == "locked" and c["forecast"] is not None}
saved = {(r["game_id"], r["gsis_id"]): r["forecast"]
         for f in Path("data/forecasts").glob("*/*/forecasts.csv") for r in pl.read_csv(f).to_dicts()}
print(len(saved), len(shown), saved == shown)
END
```

**New tests.** All use pinned snapshots and temporary repos. For a week 17 lock, use `test_forecast.py`'s
`moved` data, which has week 16 snaps.

1. `read_verified` accepts a good folder, two folders for different games, and Windows line ends.
2. It rejects each of these with its reason: not committed; edited after the commit; committed twice;
   committed at or after kickoff; changed before the commit, so the sha256 is wrong; no `forecasts.csv`;
   another version; a lock that doesn't count; a different lock, or changed lock hashes; a player
   missing, added or repeated.
3. One bad game leaves the other game in its folder counted. A shallow clone raises the usual error.
4. Export: every backtest row has a forecast and equals `forecasts()` for its week. Changing that week's
   snaps doesn't change it. No forecast folder works, and so does a week with no backtest rows.
5. Export: a saved number that differs from a fresh calculation is the one shown. Locked rows are `null`
   in weeks 15 and 16, and in week 17 with no folder or a bad one, each with its warning. A late lock's
   rows are backtest, with a calculated forecast.
6. The locked line handles no players, pending players and graded players, and ignores backtest rows.
7. Backtest: Brier and calibration match a small example worked out by hand, including band edges, an
   empty band and 100%. Verified locked games are left out. Nothing is added for `--seasons 2022-2025`.
8. `snap lock` works, with the same output, when the forecast functions are made to raise an error.
9. Page: changed numbers change the card on locked and backtest rows; `0` shows `0%`; `null` or no field
   shows nothing. The "How it works" line is there. The forecast still shows after choosing a team or game.
10. MCP: the same as 9, for both tools, as text.

## Merging and publishing

Chris approves each step. Normal merge commits only.

1. **No merge during the Saturday or Sunday morning locks.** The earliest is Sunday, once HOU–GB's lock
   and forecast are on `main`. The latest useful time is Tuesday, before the export.
2. The Reviewer compares GitHub's push or merge time for each `data/forecasts/` commit with its first
   kickoff, and reports any that were late.
3. Tuesday: `snap fetch`, commit the snapshot, `snap export`, review, commit the JSON, deploy.
4. Then run `snap backtest` again. A new snapshot can move "weeks 15+", because unlocked week 17 games join
   it. Update that README row, or keep the December 29 label. Locked week 17 results are a separate step.

## Out of scope

- Any change to `f1`, v1, v2, `r1`, grading, or how locks and forecasts are saved.
- Writing anything to `data/`, or regenerating `web/data/scorecard.json` in this worktree.
- Locked week 17 results in the README, Brier scores on the page or in the MCP server, a v3 or an `f2`.
- `docs/how-it-was-built.html` and the README screenshot.
- Running `snap fetch`, `lock --write` or `forecast --write` outside a test, pushing to `main`, merging or
  deploying.
