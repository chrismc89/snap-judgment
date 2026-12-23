# 04: Ask Claude about the calls (MCP server)

A second way to read the same scorecard. The JSON contract is in `02-export.md`.

**Timing.** Week 16 locks and the demo recording come first. Build on a separate branch in its own
worktree or clone, so the lock setup's `uv.lock` and installed packages don't change. Don't merge
until the last week 16 lock (NYG–DET, Mon Dec 28, 8:15 pm ET) is committed and pushed. If the
Reviewer hasn't passed it by the end of Dec 29, leave it out of the contest entry.

## Goal

From a clone, a user can ask Claude about a player, a week or the track record and get the published
rows from `web/data/scorecard.json`, through a small read-only MCP server.

**1. Server**
- Runs locally over stdio. No hosting, keys, LLM or network requests.
- Reads only `web/data/scorecard.json`, found from the module's location, not the working directory.
  Read it on every question, so a new export shows without a restart.
- Imports only the standard library and `mcp`, nothing else from `snap_judgment`. It can't make or
  grade a call, save a lock, fetch or export, and has no code that writes a file.
- Prints nothing to stdout, which carries the protocol.

**2. Three tools**, all marked read-only

| Tool | Returns |
| --- | --- |
| `find_player(name, team=None, week=None)` | His published rows. Matches part of a name, ignoring case, accents and punctuation. If several players match anywhere in the season, returns the matches (name, team, position, weeks) and no calls, even if `week` is given |
| `week_calls(week, team=None, include_no_call=False)` | Players with a v2 call, in separate `locked` and `backtest` lists, plus the number of "no call" players. Left out by default to keep answers short |
| `track_record(week=None)` | v1 and v2 totals: calls, correct, always-plays baseline, players, pending. Separate entries for 2022–2025, 2026 backtest in tuned weeks, 2026 backtest in later weeks, and locked. With `week`, only that week's records. Never a combined total |

**3. Every answer**
- Includes the data date and current rule version. Each call and total is labelled `locked` or
  `backtest`, and each total comes with its baseline.
- Any answer with backtest rows or totals from the tuned weeks says v2 was chosen on them. Read the
  weeks from `tuned_weeks`.
- Shows the result as "played", "did not play" or "pending". Pending means `played` is `null`, even
  for a "no call" player. Totals count only players with results, as the page does.
- Never guesses. A player or week with no rows gets "not in the published data", adding that an
  upcoming game appears only after its call is locked and the data is exported again. Players in
  `left_out` are named with the reason, as "not graded". A locked game with no in-scope players
  says so.
- A missing file, broken JSON or another `schema` gives a clear error, not an empty result.
- The server's instructions tell Claude to keep the two records apart, not to fill gaps with its
  own prediction, and to give no betting advice.

**4. Install**
- Put `mcp>=2.4,<3` in its own `mcp` dependency group, so plain `uv sync` stays light. `uv.lock`
  pins the version; 2.4.1 ran on Python 3.13 on Dec 23.
- CI changes to `uv sync --locked --group mcp`. If `mcp` isn't installed, its tests are skipped with
  the install command as the reason, but fail when `CI` is set, like the browser tests.
- No `.mcp.json`: it would prompt everyone who opens the repo in Claude Code. The README gives one
  command instead.

## Files

- New `src/snap_judgment/mcp_server.py` and `tests/test_mcp_server.py`
- `pyproject.toml`, `uv.lock`: the `mcp` group and a `snap-mcp` command; `.github/workflows/ci.yml`
- `CLAUDE.md`: add `uv sync --group mcp` and `uv run --locked --group mcp snap-mcp` to the commands.
  "The app has no agents and needs no keys" stays true
- `README.md`, a short "Ask Claude" section:
  - `uv sync --group mcp`, then, from the clone,
    `claude mcp add snap-judgment -- uv run --locked --group mcp snap-mcp`
  - Claude Desktop config: command `uv` (its full path if Desktop can't find it), args
    `--directory /absolute/path/to/snap-judgment run --locked --group mcp snap-mcp`
  - Example: "What did Snap Judgment say about TreVeyon Henderson in week 15, and was it right?"
  - Limits: 2026 players only, with totals for 2022–2025; no live injury news; upcoming games only
    once locked and exported; needs a Claude app, though the server needs no key; Claude writes the
    final wording, so check the page if an answer looks off
  - Add the MCP SDK to the dependencies, and this task to "How it was built"
- `docs/PROJECT_PLAN.md`: both "No MCP servers are used" lines become "No MCP servers are used to
  build it". "There is no server" becomes "The page needs no server", with a line on the optional
  local one. Add it to the layout and commands

## Success check

| Command | Expected |
| --- | --- |
| `uv sync --locked --group mcp`, then `uv run pytest -q` | All pass, **0 skipped**: the 156 existing tests, unedited, plus the new ones |
| `uv run ruff check .` and `uv run ruff format --check .` | Both clean |
| `uv sync --locked`, then `uv run snap backtest` | Works without `mcp`; same output as before the change |
| `git diff main -- uv.lock` | Only additions for `mcp`; no existing package changes version |
| `git diff --stat main -- web data src/snap_judgment` | Only `mcp_server.py` |
| README's `claude mcp add` command, then the example question | "Plays", did not play, a miss, labelled backtest, with the data date |

New tests use the SDK's in-memory client and files built by the exporter from the pinned 2026-12-23
snapshot and temporary locks, so a week 16 export can't break them:

1. With no locks, `track_record` gives these v2 totals, no locked calls, and no 249/285 anywhere:

   | Period | Correct | Always plays |
   | --- | --- | --- |
   | 2022–2025 | 1,286 / 1,501 | 773 / 1,501 |
   | 2026, weeks 2–14 | 233 / 263 | 178 / 263 |
   | 2026, week 15 | 16 / 22 | 13 / 22 |

2. Week 15 lists 22 calls and counts 53 "no call" players. With week 15 partly locked, every call is
   in one list only, and both records match Python's `summarize`.
3. "TreVeyon Henderson", week 15: Questionable, full practice, v2 "plays", did not play, miss.
   "Henderson" returns him and C.J. Henderson, with no calls.
4. An unknown player and week 16 both give "not in the published data". Pending, "did not play",
   left-out and empty locked-game examples each read differently.
5. The tuned-weeks note appears for week 14 and not for week 15 or a locked-only answer.
6. Changing a grade in the file changes the next answer, so the server isn't grading. Missing file,
   broken JSON and wrong `schema` each give the error.
7. The server has exactly three tools, all read-only, and its imports are limited as in section 1.
   A real process started from another folder answers over stdio with the committed file's data
   date and leaves that file unchanged.

## Out of scope

- Changes to the page, export, rules, grading, locks or existing commands and tests.
- Hosting, HTTP, logins, publishing a package, or prompts and resources beyond the three tools.
- Calls for unlocked games, live injury lookups, 2022–2025 player rows, betting content.
- Changing the submitted idea text or the demo script.
- Running `snap fetch`, `snap export` or `lock --write` in this repo.
