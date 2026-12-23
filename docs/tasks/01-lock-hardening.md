# 01: Lock hardening

Fixes five problems the Reviewer found in commit `6c3b6f4`. Needed before the first week 16 lock.

## Goal

Bad source rows can't block a lock, `--write` saves only games chosen on purpose, and scoring
never misgrades a player, hides a left-out player or trusts a shallow clone.

**1. Bad source rows** (`lock.py`, `join.py`, `cli.py`)
- A Questionable or Doubtful row with a null `gsis_id` is left out with a warning, like an unknown
  ID. If his name is also missing, use a label such as "unnamed player (NO)".
- `games()` gives a null kickoff when the date or time is null or blank. In the week being locked,
  that game is listed last as not ready: "no kickoff time yet".
- Null kickoffs elsewhere don't affect locking, backtesting or scoring other games. A locked game
  whose kickoff becomes unknown doesn't verify, and the problem message says why.

**2. Choosing games** (`lock.py`, `cli.py`)
- `--game ID [ID ...]` limits the listing, calls and lock to those games. It can't be combined
  with `--all-ready`.
- `--write` without either option exits with an error before downloading anything.
- An ID not in that week, or a requested game that isn't ready, exits non-zero with the reason and
  writes nothing, in previews too. A preview with neither option still lists every game.

**3. Locked player with no ID mapping at score time** (`score.py`, `cli.py`)
- `played` and `snaps` stay null, so he counts as pending, never "did not play". `snap score`
  names him and gives the reason. He is graded normally if the mapping returns.

**4. Players left out of a lock** (`lock.py`, `cli.py`)
- `meta.json` gets a `left_out` list, only for games in that lock: `game_id`, `gsis_id` (may be
  null), `name`, `team`, `status`, `reason`. The warning text stays.
- **Treatment:** `snap score` names him as "left out of the lock, not graded" and adds him to
  neither record, even if his ID appears later. No call was saved for him, so there is nothing to
  grade. Read him from the same lock folder whose calls count for that game.
- `snap score` builds the backtest part from the requested week only. Players without an ID in
  games with no verified lock are also named and left ungraded, so they can't crash scoring.
- `build_calls` and `snap backtest` still stop on an unmatched ID.

**5. Shallow clones** (`lock.py`, `cli.py`)
- If a week has lock folders and `git rev-parse --is-shallow-repository` says `true`,
  `read_verified` raises. `score` and `backtest` exit non-zero, print no results, and suggest
  `git fetch --unshallow`. With no lock folders, both work as before.

## Files

- `src/snap_judgment/`: `join.py`, `lock.py`, `score.py`, `cli.py`
- `tests/test_lock.py`, `tests/test_backtest.py`; new `tests/test_cli.py` for command behavior
- Command lists in `README.md`, `CLAUDE.md` and `docs/PROJECT_PLAN.md`: add `--game` and
  `--all-ready`. In the plan's design decision 1, say that an unmatched ID stops a backtest, while
  a lock or score leaves the player out and names him.

**Constraints:** v1, v2 and all published numbers stay the same. Don't touch `data/snapshots/` or
`data/locked/`. Don't remove or loosen existing tests; `read_verified` keeps its three return
values because they use them. Never run `lock --write` in this repo, even to test the error: use
temporary repos. No commit or push.

## Success check

Before editing, save the output of `uv run snap backtest` outside the repo.

| Command | Expected |
| --- | --- |
| `uv run pytest -q` | All pass: the 51 existing tests plus the new ones |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv run snap backtest` | Identical to the saved output, including v2 at 233/263 (2026 weeks 2–14), 16/22 (weeks 15+) and 1286/1501 (past seasons) |
| `uv run snap lock --week 16` | Lists 16 games and ends with "Preview only" or "Nothing to lock" |
| `uv run snap lock --week 16 --game NOT_A_GAME` | Names the unknown ID; non-zero exit |
| `git status --porcelain data/` | Empty |

New tests, each shown to fail without its fix:

1. A null-ID player, with and without a name, is left out and reported while the slate stays ready.
   A null `gametime` in the locked week is listed as not ready; in another week it changes nothing.
   Backtest and score still run. A locked game that loses its kickoff time doesn't verify.
2. `--game` saves only the chosen game. `--write` alone, an unknown ID, a game that isn't ready,
   and a mix of ready and not-ready games each fail and leave no folder. `--all-ready` saves all
   ready games.
3. Lock, commit, then remove one player's mapping: he is ungraded and named, and every other grade
   is unchanged.
4. A left-out player is in `left_out` only for a lock covering his game. `snap score` runs with his
   ID still missing and after it appears; both times he is named and the locked totals exclude him.
5. In a `git clone --depth 1 file://...` of a repo with at least two commits (one commit may not
   make a shallow clone), `score` and `backtest` refuse if a lock exists, and backtest works if
   none does.

## Out of scope

- Changing rules, player scope or published results; saving a real lock; fetching a snapshot.
- Follow-ups from the same review: warnings for partial injury reports, checking the stored
  `sha256` values, and scorecard page work.
- Follow-up: if a left-out player still has no ID in a later snapshot, `snap backtest` will stop on
  him. That is the current strict rule; decide separately whether to relax it.
