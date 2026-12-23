# 02: Export the scorecard data

First half of the scorecard page. Task 03 reads the file this one writes.

## Goal

`uv run snap export` writes `web/data/scorecard.json` from committed data only, with every 2026
call already made and graded, and locked and backtest rows labelled separately.

**1. Source**
- Read the newest folder in `data/snapshots/`; never download. Exit with an error, writing
  nothing, if that folder isn't committed and unchanged (`lock.committed_at` returns `None`) or
  lacks any season from 2022 to 2026. Export writes only the JSON file.
- Same snapshot, locks and code give the same bytes: fixed order, no export time or commit hash.

**2. Which rows**
- **Locked:** verified locks for *every* 2026 week, found from the lock folders, not from weeks
  in the snapshot (the Dec 23 snapshot has no week 16 injury rows). Use the call sheet as saved and
  attach outcomes from the snapshot. Without snap counts, the row is pending.
- **Backtest:** other 2026 calls, only where the game has snap counts. An unlocked, unplayed game
  is not published, because it could still be locked. A game with a verified lock is never here.
- **Left out:** use `read_left_out` for locked games. For other 2026 games with snap counts, leave
  out players without an ID and list them, so one bad row can't block the Dec 30 export. Past
  seasons keep the strict rule: an unmatched ID stops the export, since it would change a total.
- Print lock problems as `score` does, then the totals for each record. Shallow clones still fail.
- A snapshot older than a lock is fine: those games stay pending until a newer one is committed,
  and are then checked against its kickoff times.

**3. JSON contract** (UTF-8, compact, final newline; `null` for unknown, never `NaN`)

| Top-level field | Value |
| --- | --- |
| `schema` | `1` |
| `season`, `data_date`, `rule_version` | `2026`, snapshot folder name, `rules.CURRENT` |
| `tuned_weeks` | `[2, 14]` |
| `past` | `{"seasons": [2022, 2025], "v1": T, "v2": T}`, where T has `players`, `calls`, `correct`, `baseline_correct`; no player rows |
| `locked_games` | `[{"week", "game_id"}]` for each verified game, even one with no players |
| `left_out` | `[{"week", "game_id", "name", "team", "status", "reason", "record"}]` |
| `calls` | One object per 2026 player-week, as below |

| Field in `calls` | Value |
| --- | --- |
| `record` | `"locked"` or `"backtest"` |
| `week`, `game_id`, `kickoff` | Kickoff in UTC, `2026-12-20T18:00:00Z`, or `null` |
| `gsis_id`, `name`, `position`, `team`, `opponent`, `home` | `home` is true or false |
| `status`, `practice`, `injury` | `practice` is `Full`, `Limited`, `DNP` or `null` |
| `last_week`, `last_snaps` | Last game he played before this one |
| `v1`, `v2` | Each `{"call", "grade"}`: call `plays`, `sits`, `no_call`; grade `correct`, `miss`, `no_call`, `pending`, from `score.grade` |
| `played` | true, false, or `null` while pending |
| `snaps`, `offense_snaps`, `offense_pct`, `defense_snaps`, `defense_pct`, `st_snaps` | Integers; all `null` while pending, all `0` if he didn't play. Percentages are 0–100: check the source scale first |

Sort calls by week, kickoff, game, team, name, ID; sort the other lists in the same spirit. A
`no_call` stays `no_call` while pending, so `played` is what marks a pending player.

## Files

- New `src/snap_judgment/export.py`, with a function that returns the contract as a dict from
  given tables, data date and lock root (task 03's tests reuse it); new `tests/test_export.py`
- `src/snap_judgment/cli.py`: the `export` command; `load.py`: expose the newest snapshot's path
- New `web/data/scorecard.json`, written by the command
- `README.md` and `CLAUDE.md`: add `snap export` to the command lists

## Success check

| Command | Expected |
| --- | --- |
| `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` | All pass, no existing test loosened |
| `uv run snap export` | Exit 0. Before any lock exists: 966 backtest players (891 + 75), weeks 2–15, 0 locked, 0 pending; v2 249/285, always plays 191/285 |
| `sha256sum web/data/scorecard.json`, export again, repeat | Same hash |
| `uv run snap backtest` | Same output as before the change |
| `git status --porcelain data/` | Empty |

If a lock or newer snapshot has been committed by then, check the numbers above in the pinned tests.

New tests, using the pinned 2026-12-23 snapshot and temporary repos, with no network:

1. Every row has exactly the contract's fields. Summing rows gives `summarize` for v1 and v2, each
   week and record. Past v2 is 1286/1501 with baseline 773 and 5,603 players; past v1 equals
   `summarize`.
2. Week 2 spot checks: Chris Lindstrom has 59 snaps and 86% on offense; Miles Killebrew has 20
   snaps and 0% on both offense and defense.
3. Lock week 15 at Sunday 10 am as `test_lock.py` does. With full snaps, no game is in both records
   and the two together cover 75 players. With week 15 snaps and injury rows removed, as in an older
   snapshot, the locked rows remain, all pending, and week 15 has no backtest rows.
4. A lock committed late gives backtest rows, not locked ones. A verified game with no in-scope
   players is still in `locked_games`.
5. A left-out player is in `left_out`, not `calls`, both while his ID is missing and after it
   returns. A 2026 player without an ID in an unlocked game doesn't stop the export; one in 2024 does.
6. Uncommitted and edited snapshots are refused and an existing JSON file is left untouched.
   `load.fetch` is never called.

## Out of scope

- The page (task 03), changes to rules, grading or `snap score`, and per-season past results.
- "Not on the report": **cut**, not exported. The showcase stores only `[419, 452]` and never
  defines "regular contributors", so the number can't be reproduced.
- Running `snap fetch` or `lock --write`. After the week 16 games, Chris approves this sequence:
  `snap fetch`, commit the new snapshot, `snap export`, review the totals, commit the JSON. Fetch
  only once all counts are in, because a second fetch on the same UTC date is refused.
- A CI check that the JSON is current: it would turn every lock commit red until someone
  re-exports. Instead, the Reviewer re-runs `snap export` before publishing and expects no diff.
