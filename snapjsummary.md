# Snap Judgment: status summary

As of December 29, 2026. Compared with the [project plan](docs/PROJECT_PLAN.md) and the Agent
Builder Challenge rules (PDF, not in this repo).

## At a glance

| | Status |
| --- | --- |
| **Built** | Data pipeline, rules, lock command, scoring, past play rate, page, MCP server, tests and README |
| **Deployed** | [Live scorecard](https://snap-judgment-site.amplify.app) on AWS Amplify; code is public on `main` |
| **Left for the contest** | The 30–60 second screen recording, then submit |
| **Left for the plan** | Nothing else: week 16 is locked, graded and on the live page |

The app is a working MVP. Week 16 is its first week with calls **locked before kickoff**: 10 of its
16 games. On those, v2 got 4 of 8 calls right, the same as always saying "plays".

## What is built

| Part | What it does | Where |
| --- | --- | --- |
| Data loading | Downloads nflverse data into dated snapshots | `load.py`, `data/snapshots/` |
| Joining | Matches injury reports to games and snap counts by player ID | `join.py` |
| Rules | v1 and v2, both frozen; they never see snap counts | `rules.py` |
| Locking | Previews and saves calls before kickoff; Git commit times are the proof | `lock.py` |
| Scoring | Grades calls against an "always plays" baseline | `score.py` |
| Past play rate | Shows how often players with the same listing played in 2022–2025; history, not a forecast | `play_rate.py` |
| Export | Writes the page's data file | `export.py`, `web/data/scorecard.json` |
| Scorecard page | Views by week, v1/v2 switch, filters, player evidence, pending state, light and dark modes | `web/` |
| Agent team | Planner, Builder and Reviewer, plus the task files | `.claude/agents/`, `docs/tasks/` |
| MCP server (optional) | Read-only tools for asking Claude about the calls | `mcp_server.py` |
| Checks | 232 tests, including browser tests, plus Ruff; run by GitHub Actions on pull requests and `main` | `tests/`, `.github/workflows/ci.yml` |

**Locked before kickoff (v2)**

| Weeks | Calls correct | "Always plays" |
| --- | --- | --- |
| 2026, week 16 (10 games) | 50% (4 / 8) | 50% |

None of the players covered in those games was Doubtful, so all eight calls were "plays" and v2
could only tie. Eight calls is too few to judge it.

**Backtest (v2)**, never added to the locked record

| Weeks | Calls correct | "Always plays" |
| --- | --- | --- |
| 2022–2025 | 86% (1,286 / 1,501) | 51% |
| 2026, weeks 2–14 (v2 was chosen on these) | 89% (233 / 263) | 68% |
| 2026, week 15 | 73% (16 / 22) | 59% |
| 2026, week 16 (the 6 games not locked) | 88% (7 / 8) | 50% |

The [README](README.md) also has the v1 results.

## What is deployed

| Item | State |
| --- | --- |
| Live page | Opens without a sign-in; its files matched `main` on December 29 |
| GitHub repo | Public; every merged pull request passed its checks |
| Page data | 2022–2025 and 2026 through week 16 |
| Updates | Manual: the live page changes only when a new zip is uploaded to Amplify |

## What is left

### Needed to submit

| Task | Owner | When |
| --- | --- | --- |
| Confirm the exact submission deadline and how to submit; the rules PDF gives neither | Chris | Now |
| Record 30–60 seconds showing **both** the app and the agent workflow | Chris | Dec 30–31; the script is in the [project plan](docs/PROJECT_PLAN.md) |
| Submit the repo link and recording, with the live link as a bonus | Chris | By Jan 1, unless the deadline is earlier |

### Week 16, finished

Chris approves every lock, merge and deploy.

| Games | Result |
| --- | --- |
| HOU–PHI, GB–CHI, BUF–DEN, LA–SEA, CIN–IND, WAS–MIN, TEN–LV, SF–KC, JAX–DAL, NYG–DET | Locked before kickoff and graded |
| ARI–NO, CAR–PIT, CLE–BAL, LAC–MIA, NE–NYJ, TB–ATL | Not locked in time, so they count only as backtest |

### Optional

- Add the recording link to the README.
- Merge the "Recent weeks" page, which passed review but is still on its own branch.
- Add the Amplify packaging step to the repo. The zip needs a small `package.json` and build
  script that were made by hand, so nobody can rebuild it from the repo yet.
- Fix small gaps: a kickoff time listed as "TBD" would stop the pipeline, and a team with only a
  partial injury report still counts as ready, so each preview is checked by eye.

## Contest rules check

| Rule | Status | Evidence |
| --- | --- | --- |
| One idea, submitted and kept | Met | Chris sent the idea form on December 22; the idea hasn't changed |
| Build with Claude Code or Codex | Met | Built in Claude Code |
| Small working MVP first | Met | Pipeline and locks were built before the page; the MCP server and past play rate came after |
| Agents with clear jobs, none for novelty | Met | Three build agents; none inside the app |
| No claims that can't be shown | Met | Results come from the pipeline, with locked and backtest records kept apart |
| No profanity or NSFW content | Met | None in the app |
| Original, no copyright infringement | Met, as far as we know | Own design and rules; no logos or headshots; nflverse data credited under CC BY 4.0 |
| Test the main journey and error cases | Met | Browser tests, including missing and broken data |
| Keys out of Git, authorized data | Met | The app needs no keys; public data only |
| Restrict tool permissions | Known limit | The Reviewer has no edit tools but can run shell commands; the README says so |
| Explain setup, agents, tools and limits | Met | [README](README.md) |
| **Required:** GitHub repository | Met | Public, with setup instructions |
| **Required:** 30–60 second recording | **Not done** | Must show the app and the agent workflow |
| **Bonus:** live link | Met | Linked above |

## Changes from the plan

- **Hosting:** AWS Amplify instead of Vercel.
- **Agents:** the main Claude Code session built the first pipeline and the Reviewer checked it
  afterwards. The agent team then built the numbered tasks.
- **Pull requests:** the first pipeline and tasks 01–03 went into one pull request, not one each.
- **Browser checks:** the Reviewer used Playwright scripts, not the Playwright MCP server.
- **"Not on the report" card:** cut, because the original never defined how its number was counted.
- **Ahead of schedule:** the page, README, public repo and deploy were all done by December 23.
- **Added:** the MCP server and the past play rate, which weren't in the original plan.
