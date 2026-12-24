# Snap Judgment: status summary

As of December 24, 2026. Compared with the [project plan](docs/PROJECT_PLAN.md) and the Agent
Builder Challenge rules (PDF, not in this repo).

## At a glance

| | Status |
| --- | --- |
| **Built** | Data pipeline, rules, lock command, scoring, page, tests and README |
| **Deployed** | [Live scorecard](https://snap-judgment-site.amplify.app) on AWS Amplify; code is public on `main` |
| **Left for the contest** | The 30–60 second screen recording, then submit |
| **Left for the plan** | Lock week 16 before each kickoff, grade it, and update the page |

The app is a working MVP today. The first game, HOU–PHI, is locked, but it
hasn't been graded: **every published result is still a backtest**.

## What is built

| Part | What it does | Where |
| --- | --- | --- |
| Data loading | Downloads nflverse data into dated snapshots | `load.py`, `data/snapshots/` |
| Joining | Matches injury reports to games and snap counts by player ID | `join.py` |
| Rules | v1 and v2, both frozen; they never see snap counts | `rules.py` |
| Locking | Previews and saves calls before kickoff; Git commit times are the proof | `lock.py` |
| Scoring | Grades calls against an "always plays" baseline | `score.py` |
| Export | Writes the page's data file | `export.py`, `web/data/scorecard.json` |
| Scorecard page | Views by week, v1/v2 switch, filters, player evidence, pending state, light and dark modes | `web/` |
| Agent team | Planner, Builder and Reviewer, plus four completed task files | `.claude/agents/`, `docs/tasks/` |
| MCP server (optional) | Read-only tools for asking Claude about the calls | `mcp_server.py` |
| Checks | 199 tests, including browser tests, plus Ruff; run by GitHub Actions on pull requests and `main` | `tests/`, `.github/workflows/ci.yml` |

**Backtest results (v2)**

| Weeks | Calls correct | "Always plays" |
| --- | --- | --- |
| 2022–2025 | 86% (1,286 / 1,501) | 51% |
| 2026, weeks 2–14 (v2 was chosen on these) | 89% (233 / 263) | 68% |
| 2026, week 15 | 73% (16 / 22) | 59% |

## What is deployed

| Item | State |
| --- | --- |
| Live page | Opens without a sign-in; its files matched `main` on December 23 |
| GitHub repo | Public; pull requests 1–4 merged with checks passing |
| Page data | 2022–2025 and 2026 through week 15 |
| Updates | Manual: the live page changes only when a new zip is uploaded to Amplify |

## What is left

### Needed to submit

| Task | Owner | When |
| --- | --- | --- |
| Confirm the exact submission deadline and how to submit; the rules PDF gives neither | Chris | Now |
| Record 30–60 seconds showing **both** the app and the agent workflow | Chris | After week 16 is graded, Dec 29–31 |
| Submit the repo link and recording, with the live link as a bonus | Chris | By Jan 1, unless the deadline is earlier |

### Needed to finish the plan

Chris approves every lock, merge and deploy.

| Task | When (ET) |
| --- | --- |
| Lock HOU–PHI | **Done** Thu Dec 24, 12:37 pm; 4 players, no v2 calls, one v1 call |
| Lock GB–CHI, BUF–DEN and LA–SEA | Fri Dec 25, before 1:00, 4:30 and 8:15 pm; previews scheduled for 8:40 am and 12:15 pm |
| Lock CIN–IND and WAS–MIN | Sat Dec 26, before 4:30 and 8:00 pm; preview scheduled for 12:20 pm |
| Lock the nine Sunday games | Sun Dec 27, first kickoff 1:00 pm; previews scheduled for 8:40 am and 12:15 pm |
| Lock NYG–DET | Mon Dec 28, before 8:15 pm; preview scheduled for 12:20 pm |
| Save a new snapshot, grade week 16 and export the page data | Dec 29–30, once snap counts are in |
| Merge to `main` with a normal merge commit, then upload the new zip | Dec 29–30 |
| Add the locked week 16 results and the recording link to the README | Dec 30–31 |

A game that isn't locked in time goes in the backtest record, never the locked one.

### Optional

- Add the Amplify packaging step to the repo. The zip needs a small `package.json` and build
  script that were made by hand, so nobody can rebuild it from the repo yet.
- Fix small gaps: a kickoff time listed as "TBD" would stop the pipeline, and a team with only a
  partial injury report still counts as ready, so each preview is checked by eye.

## Contest rules check

| Rule | Status | Evidence |
| --- | --- | --- |
| One idea, submitted and kept | Met | Chris sent the idea form on December 22; the idea hasn't changed |
| Build with Claude Code or Codex | Met | Built in Claude Code |
| Small working MVP first | Met | Pipeline and locks were built before the page; the MCP server came last |
| Agents with clear jobs, none for novelty | Met | Three build agents; none inside the app |
| No claims that can't be shown | Met so far | Results come from the pipeline and are labelled as backtests |
| No profanity or NSFW content | Met | None in the app |
| Original, no copyright infringement | Met, as far as we know | Own design and rules; no logos or headshots; nflverse data credited under CC BY 4.0 |
| Test the main journey and error cases | Met | Browser tests, including missing and broken data |
| Keys out of Git, authorized data | Met | The app needs no keys; public data only |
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
