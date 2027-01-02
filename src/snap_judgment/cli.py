"""Command line: fetch, backtest, lock, forecast, score, export."""

import argparse
import sys
from dataclasses import replace
from datetime import UTC, datetime

import polars as pl

from . import export, forecast, load, lock, play_rate
from .export import SEASON
from .join import EASTERN, build_calls, leave_out_unmatched, unmatched
from .rules import CURRENT, VERSIONS
from .score import attach_outcomes, summarize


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
    if SEASON in seasons:
        this = scored.filter(pl.col("season") == SEASON)
        first, last = play_rate.SEASONS
        print(
            f"\nPast play rates {play_rate.VERSION}, from {first}-{last}. BACKTEST. "
            "Brier score, lower is better:"
        )
        for label, weeks in (
            ("2026 weeks 2-14", pl.col("week") <= 14),
            ("2026 weeks 15+", pl.col("week") >= 15),
        ):
            print(f"{label:<15}   {play_rate.brier_text(this.filter(weeks))}")
        lacking = export.seasons_missing(tables)
        if lacking:
            print(f"\nForecast lines left out: the snapshot lacks seasons {lacking}.")
        else:
            print("", *forecast.backtest_lines(tables, this), sep="\n")


def cmd_lock(args: argparse.Namespace) -> None:
    if args.write and not (args.game or args.all_ready):
        sys.exit(
            "--write needs --game ID [ID ...] or --all-ready, so nothing is saved by accident."
        )
    # Read the timestamp before the data, so it can only understate how fresh the data is.
    updated = load.injuries_updated_at(SEASON)
    tables = load.fetch([SEASON])
    plan = lock.plan_lock(
        tables, SEASON, args.week, datetime.now(UTC), updated,
        allow_empty=frozenset(args.allow_empty), only=frozenset(args.game),
    )  # fmt: skip
    unknown = set(args.game) - {g.game_id for g in plan.games}
    if unknown:
        sys.exit(f"Not a week {args.week} game: {', '.join(sorted(unknown))}. Nothing saved.")
    print(f"Injury data updated {updated.astimezone(EASTERN):%a %b %d %H:%M} ET\n")
    for g in plan.games:
        calls = plan.calls.filter(pl.col("game_id") == g.game_id)
        made = calls.filter(pl.col(CURRENT) != "no_call").height
        detail = f"ready: {calls.height} players, {made} calls" if g.ready else g.reason
        when = f"{g.kickoff:%a %b %d %H:%M} ET" if g.kickoff else "time not set"
        print(f"  {when:<19}  {g.game_id:<17} {detail}")
    called = pl.col(CURRENT) != "no_call"
    rated = args.week >= play_rate.FIRST_LOCKED_WEEK
    if rated:
        listed, width = plan.calls.sort(called, descending=True, maintain_order=True), 7
    else:
        listed, width = plan.calls.filter(called), 6
    for r in listed.iter_rows(named=True):
        why = f"{r['status']}, practice: {r['practice'] or 'none listed'}"
        if rated:
            why += f", past play rate {play_rate.play_rate(r['status'], r['practice'])}%"
        call = r[CURRENT].replace("_", " ")
        print(f"    {call:<{width}} {r['name']} ({r['position']}, {r['team']}): {why}")
    for w in plan.warnings:
        print(f"  WARNING: {w}")
    blocked = [f"{g.game_id} ({g.reason})" for g in plan.games if not g.ready]
    if args.game and blocked:
        sys.exit(f"\nNot ready: {', '.join(blocked)}. Nothing saved.")
    if not plan.ready:
        print("\nNothing to lock.")
    elif not args.write:
        print("\nPreview only. To save, add --write with --game ID [ID ...] or --all-ready.")
    else:
        # Take the time again: the download may have run past a kickoff.
        plan = replace(plan, now=datetime.now(UTC))
        folder = lock.write_lock(plan)
        first = min(g.kickoff for g in plan.ready)
        print(f"\nSaved {folder}")
        print(f"It counts only once committed and pushed before {first:%a %b %d %H:%M} ET:")
        print(f'  git add {folder} && git commit -m "Lock week {args.week} calls" && git push')


def committed_snapshot() -> tuple[str, load.Tables]:
    snapshot = load.newest_snapshot()
    lock.refuse_shallow(snapshot)
    if lock.committed_at(snapshot) is None:
        sys.exit(f"{snapshot} is not committed, or changed after its first commit. Nothing saved.")
    tables = load.read_snapshot(snapshot)
    missing = export.seasons_missing(tables)
    if missing:
        sys.exit(f"{snapshot} lacks seasons {missing}. Nothing saved.")
    return snapshot.name, tables


def cmd_forecast(args: argparse.Namespace) -> None:
    if args.write and args.week < forecast.FIRST_LOCKED_WEEK:
        first = forecast.FIRST_LOCKED_WEEK
        sys.exit(f"{forecast.VERSION} forecasts are saved only from week {first}. Nothing saved.")
    snapshot, tables = committed_snapshot()
    try:
        plan = forecast.plan_forecast(
            tables, SEASON, args.week, datetime.now(UTC), args.game, snapshot
        )
        print(f"Forecast {forecast.VERSION}: the chance he plays, from snapshot {snapshot}\n")
        for g in plan.games:
            print(f"  {g['game_id']}, lock {g['lock']}")
            both = zip(plan.listed.to_dicts(), plan.rows["forecast"], strict=True)
            for r, percent in both:
                if r["game_id"] == g["game_id"]:
                    why = f"{r['status']}, practice: {r['practice'] or 'none listed'}"
                    print(f"    {percent:>3}%  {r['name']} ({r['position']}, {r['team']}): {why}")
        if not args.write:
            print("\nPreview only. To save, add --write.")
            return
        # Take the time again, so a kickoff during the run still stops it.
        folder = forecast.write_forecast(plan, datetime.now(UTC)).as_posix()
    except (forecast.NotReady, ValueError) as error:
        sys.exit(f"{error} Nothing saved.")
    print(f"\nSaved {folder}")
    print("It counts only once its commit is on main before kickoff:")
    # One command per line, because Windows PowerShell 5 has no `&&`.
    print(f"  git add {folder}")
    print(f'  git commit -m "Save week {args.week} forecasts"')
    print("  git push")


def cmd_forecast_fit(args: argparse.Namespace) -> None:
    if args.write and forecast.MODEL.exists():
        sys.exit(f"{forecast.MODEL.name} exists, and it is frozen. Nothing saved.")
    try:
        import sklearn  # noqa: F401
    except ModuleNotFoundError:
        sys.exit("No scikit-learn. Run `uv sync --group fit` to refit the forecast.")
    model, check = forecast.fit(load.read_snapshot())
    first, last = forecast.SEASONS
    print(f"Fitted on {first}-{last - 1}, checked on {last}. Lower is better:")
    for strength, (brier, log_loss) in check.items():
        mark = "   chosen" if strength == model["strength"] else ""
        print(f"  strength {strength:<6} Brier {brier:.5f}   log loss {log_loss:.5f}{mark}")
    print(f"\nRefitted on {first}-{last}, {model['players']} players:")
    found = forecast.values(model)
    for name, value in found.items():
        print(f"  {name:<34}{value:>11.6f}")
    if args.write:
        print(f"\nSaved {forecast.write_model(model)}")
    elif not forecast.MODEL.exists():
        print("\nNothing saved. To freeze it, add --write.")
    else:
        saved = forecast.values(forecast.read_model())
        if found.keys() != saved.keys() or any(abs(found[k] - saved[k]) > 5e-7 for k in found):
            sys.exit(f"\nDoes NOT match {forecast.MODEL.name}. Stop and tell Chris.")
        print(f"\nMatches {forecast.MODEL.name} to 6 decimals.")


def show_ungraded(rows: list[dict], why: str) -> None:
    for r in rows:
        print(f"  {r['name']} ({r['team']}, {r['game_id']}): {why}")


def cmd_score(args: argparse.Namespace) -> None:
    tables = load.fetch([SEASON])
    locked, verified, problems = lock.read_verified(tables.schedules, SEASON, args.week)
    for p in problems:
        print(f"WARNING: {p}")
    if verified:
        show(f"Week {args.week} LOCKED", attach_outcomes(locked, tables))
        left_out = lock.read_left_out(tables.schedules, SEASON, args.week)
        show_ungraded(left_out, "left out of the lock, not graded")
        no_id = unmatched(locked, tables.players).to_dicts()
        show_ungraded(no_id, "no snap-count ID in the current data, pending")

    # This week only, so a bad row in another week can't stop the score.
    this_week = (pl.col("season") == SEASON) & (pl.col("week") == args.week)
    unlocked = ~pl.col("game_id").is_in(list(verified))
    usable, lost = leave_out_unmatched(replace(tables, injuries=tables.injuries.filter(this_week)))
    rest = build_calls(usable).filter(unlocked)
    if rest.height:
        show(f"Week {args.week} backtest", attach_outcomes(rest, tables))
    show_ungraded(lost.filter(unlocked).to_dicts(), "no snap-count ID, not graded")
    if not verified and not rest.height:
        print(f"No calls for week {args.week} yet.")


def cmd_export(args: argparse.Namespace) -> None:
    snapshot = load.newest_snapshot()
    lock.refuse_shallow(snapshot)
    if lock.committed_at(snapshot) is None:
        sys.exit(f"{snapshot} is not committed, or changed after its first commit. Not exported.")
    tables = load.read_snapshot(snapshot)
    missing = export.seasons_missing(tables)
    if missing:
        sys.exit(f"{snapshot} lacks seasons {missing}. Not exported.")
    for p in export.lock_problems(tables) + export.forecast_problems(tables):
        print(f"WARNING: {p}")
    data = export.scorecard(tables, snapshot.name)
    path = export.write(data)

    # Totals of the rows just written, not a second calculation from the tables.
    fields = {
        "record": pl.String, "status": pl.String, "practice": pl.String,
        "played": pl.Boolean, "play_rate": pl.Int64, "forecast": pl.Int64,
    }  # fmt: skip
    schema = fields | dict.fromkeys(VERSIONS, pl.String)
    rows = [{f: c[f] for f in fields} | {v: c[v]["call"] for v in VERSIONS} for c in data["calls"]]
    calls = pl.DataFrame(rows, schema=schema)
    for record in ("locked", "backtest"):
        show(f"{SEASON} {record}", calls.filter(pl.col("record") == record))
    rated = calls.filter(pl.col("record") == "locked", pl.col("play_rate").is_not_null())
    print(
        f"Past play rates {play_rate.VERSION}, {SEASON} LOCKED from week "
        f"{play_rate.FIRST_LOCKED_WEEK}: {play_rate.brier_text(rated).lstrip()}"
    )
    print(
        f"Forecast {forecast.VERSION}, {SEASON} LOCKED from week "
        f"{forecast.FIRST_LOCKED_WEEK}: {forecast.locked_text(calls).lstrip()}"
    )
    show_ungraded(data["left_out"], "left out, not graded")
    print(f"Saved {path}")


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
    which = p.add_mutually_exclusive_group()
    which.add_argument(
        "--game", nargs="+", action="extend", default=[], metavar="ID", help="only these games"
    )
    which.add_argument("--all-ready", action="store_true", help="every game that is ready")
    p.add_argument(
        "--allow-empty", nargs="*", default=[], metavar="TEAM",
        help="teams confirmed to have no Out, Doubtful or Questionable players",
    )  # fmt: skip
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("forecast", help="preview or save forecasts for games already locked")
    p.add_argument("--week", type=int, required=True)
    p.add_argument("--game", nargs="+", action="extend", required=True, metavar="ID")
    p.add_argument("--write", action="store_true", help="save the forecasts (default: preview)")
    p.set_defaults(func=cmd_forecast)

    p = sub.add_parser("forecast-fit", help="refit the forecast and compare it with the saved one")
    p.add_argument("--write", action="store_true", help="save it, only if none is saved yet")
    p.set_defaults(func=cmd_forecast_fit)

    p = sub.add_parser("score", help="grade a week's locked calls against current snap counts")
    p.add_argument("--week", type=int, required=True)
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("export", help="write the page's data from the newest committed snapshot")
    p.set_defaults(func=cmd_export)

    args = parser.parse_args()
    try:
        args.func(args)
    except lock.ShallowClone as error:
        sys.exit(str(error))
