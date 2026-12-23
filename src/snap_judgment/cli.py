"""Command line: fetch, backtest, lock, score."""

import argparse
import sys
from dataclasses import replace
from datetime import UTC, datetime

import polars as pl

from . import load, lock
from .join import EASTERN, build_calls
from .rules import CURRENT, VERSIONS
from .score import attach_outcomes, summarize

SEASON = 2026


def parse_seasons(text: str) -> list[int]:
    first, _, last = text.partition("-")
    return list(range(int(first), int(last or first) + 1))


def show(label: str, scored: pl.DataFrame) -> None:
    for version in VERSIONS:
        s = summarize(scored, version)
        if not s["calls"]:
            result = "no graded calls"
        else:
            n = s["calls"]
            result = (
                f"{s['correct']}/{n} = {s['correct'] / n:.1%}   "
                f"always plays {s['baseline_correct'] / n:.1%}   "
                f"called {n}/{s['players']} = {n / s['players']:.0%}"
            )
        pending = f"   pending {s['pending']}" if s["pending"] else ""
        print(f"{label:<28}{version}  {result}{pending}")


def cmd_fetch(args: argparse.Namespace) -> None:
    print(f"Saved {load.save_snapshot(load.fetch(parse_seasons(args.seasons)))}")


def cmd_backtest(args: argparse.Namespace) -> None:
    tables = load.read_snapshot()
    seasons = parse_seasons(args.seasons)
    missing = set(seasons) - set(tables.injuries["season"].unique())
    if missing:
        sys.exit(f"Not in the saved snapshot: {sorted(missing)}. Run `snap fetch` for them.")
    scored = attach_outcomes(build_calls(tables), tables).filter(pl.col("season").is_in(seasons))
    # Games with a verified lock belong to the locked record only.
    for season, week in scored.select("season", "week").unique().rows():
        _, verified, _ = lock.read_verified(tables.schedules, season, week)
        scored = scored.filter(~pl.col("game_id").is_in(list(verified)))

    print("BACKTEST: not locked before kickoff\n")
    for season in seasons:
        rows = scored.filter(pl.col("season") == season)
        if season == 2026:
            show("2026 weeks 2-14 (tuned)", rows.filter(pl.col("week") <= 14))
            show("2026 weeks 15+", rows.filter(pl.col("week") >= 15))
        else:
            show(str(season), rows)
    past = scored.filter(pl.col("season") < 2026)
    if past["season"].n_unique() > 1:
        show("Past seasons combined", past)


def cmd_lock(args: argparse.Namespace) -> None:
    # Read the timestamp before the data, so it can only understate how fresh the data is.
    updated = load.injuries_updated_at(SEASON)
    tables = load.fetch([SEASON])
    plan = lock.plan_lock(
        tables, SEASON, args.week, datetime.now(UTC), updated, frozenset(args.allow_empty)
    )
    print(f"Injury data updated {updated.astimezone(EASTERN):%a %b %d %H:%M} ET\n")
    for g in plan.games:
        calls = plan.calls.filter(pl.col("game_id") == g.game_id)
        made = calls.filter(pl.col(CURRENT) != "no_call").height
        detail = f"ready: {calls.height} players, {made} calls" if g.ready else g.reason
        print(f"  {g.kickoff:%a %b %d %H:%M} ET  {g.game_id:<17} {detail}")
    for r in plan.calls.filter(pl.col(CURRENT) != "no_call").iter_rows(named=True):
        why = f"{r['status']}, practice: {r['practice'] or 'none listed'}"
        print(f"    {r[CURRENT]:<6} {r['name']} ({r['position']}, {r['team']}): {why}")
    for w in plan.warnings:
        print(f"  WARNING: {w}")
    if not plan.ready:
        print("\nNothing to lock.")
    elif not args.write:
        print("\nPreview only. Run again with --write to save these calls.")
    else:
        # Take the time again: the download may have run past a kickoff.
        plan = replace(plan, now=datetime.now(UTC))
        folder = lock.write_lock(plan)
        first = min(g.kickoff for g in plan.ready)
        print(f"\nSaved {folder}")
        print(f"It counts only once committed and pushed before {first:%a %b %d %H:%M} ET:")
        print(f'  git add {folder} && git commit -m "Lock week {args.week} calls" && git push')


def cmd_score(args: argparse.Namespace) -> None:
    tables = load.fetch([SEASON])
    locked, verified, problems = lock.read_verified(tables.schedules, SEASON, args.week)
    for p in problems:
        print(f"WARNING: {p}")
    if verified:
        show(f"Week {args.week} LOCKED", attach_outcomes(locked, tables))
    rest = build_calls(tables).filter(
        (pl.col("week") == args.week) & ~pl.col("game_id").is_in(list(verified))
    )
    if rest.height:
        show(f"Week {args.week} backtest", attach_outcomes(rest, tables))
    if not verified and not rest.height:
        print(f"No calls for week {args.week} yet.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="snap", description=__doc__)
    sub = parser.add_subparsers(required=True)

    p = sub.add_parser("fetch", help="download nflverse data into a dated snapshot")
    p.add_argument("--seasons", default="2022-2026")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("backtest", help="grade past weeks from the newest snapshot")
    p.add_argument("--seasons", default="2022-2026")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("lock", help="preview or save calls for games that have not kicked off")
    p.add_argument("--week", type=int, required=True)
    p.add_argument("--write", action="store_true", help="save the calls (default: preview)")
    p.add_argument(
        "--allow-empty", nargs="*", default=[], metavar="TEAM",
        help="teams confirmed to have no Out, Doubtful or Questionable players",
    )  # fmt: skip
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("score", help="grade a week's locked calls against current snap counts")
    p.add_argument("--week", type=int, required=True)
    p.set_defaults(func=cmd_score)

    args = parser.parse_args()
    args.func(args)
