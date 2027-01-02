"""Turn saved data and locks into the one JSON file the page reads."""

import json
from dataclasses import replace
from pathlib import Path

import polars as pl

from . import forecast, lock
from .join import build_calls, games, leave_out_unmatched
from .load import Tables
from .play_rate import FIRST_LOCKED_WEEK, play_rate
from .rules import CURRENT, VERSIONS
from .score import attach_outcomes, finished_games, grade, summarize

SCHEMA = 1
SEASON = 2026
PAST_SEASONS = (2022, 2025)
TUNED_WEEKS = (2, 14)
SCORECARD = Path("web/data/scorecard.json")
LEFT_OUT = ("week", "game_id", "name", "team", "status", "reason", "record")


def seasons_missing(tables: Tables) -> list[int]:
    """Seasons the export needs that any of the season tables lacks."""
    needed = set(range(PAST_SEASONS[0], SEASON + 1))
    held = [set(t["season"].unique()) for t in (tables.injuries, tables.snaps, tables.schedules)]
    return sorted(needed - set.intersection(*held))


def locked_weeks(root: Path) -> list[int]:
    """Weeks with a lock folder, whether or not the snapshot has reached them."""
    folders = root.glob(f"{SEASON}-week-*/*/meta.json")
    return sorted({int(p.parent.parent.name.rpartition("-")[2]) for p in folders})


def lock_problems(tables: Tables, root: Path = lock.LOCK_ROOT) -> list[str]:
    weeks = locked_weeks(root)
    return [p for w in weeks for p in lock.read_verified(tables.schedules, SEASON, w, root)[2]]


def forecast_problems(
    tables: Tables, root: Path = lock.LOCK_ROOT, forecast_root: Path = forecast.FORECAST_ROOT
) -> list[str]:
    """Why any saved forecast isn't published, or why a locked game has none."""
    weeks = sorted({*locked_weeks(root), *locked_weeks(forecast_root)})
    return [
        p
        for w in weeks
        for p in forecast.read_verified(tables.schedules, SEASON, w, forecast_root, root)[1]
    ]


def past_totals(tables: Tables) -> dict:
    past = tables.injuries.filter(pl.col("season").is_between(*PAST_SEASONS))
    scored = attach_outcomes(build_calls(replace(tables, injuries=past)), tables)
    totals = {}
    for version in VERSIONS:
        s = summarize(scored, version)
        totals[version] = {k: s[k] for k in ("players", "calls", "correct", "baseline_correct")}
    return {"seasons": list(PAST_SEASONS), **totals}


def published_rate(row: dict) -> int | None:
    """Null for a call locked before the rates were published."""
    if row["record"] == "locked" and row["week"] < FIRST_LOCKED_WEEK:
        return None
    return play_rate(row["status"], row["practice"])


def call_rows(scored: pl.DataFrame) -> list[dict]:
    def whole(value: pl.Expr) -> pl.Expr:
        """Null while pending, even if the game is half loaded; 0 if he didn't play."""
        known = pl.when(pl.col("played").is_not_null()).then(value.fill_null(0))
        return known.round().cast(pl.Int64)

    counts = ("snaps", "offense_snaps", "defense_snaps", "st_snaps")
    # The source gives shares from 0 to 1.
    shares = ("offense_pct", "defense_pct")
    rows = (
        scored.sort("week", "kickoff", "game_id", "team", "name", "gsis_id", nulls_last=True)
        .with_columns(
            pl.col("last_snaps").cast(pl.Int64),
            *(whole(pl.col(c)).alias(c) for c in counts),
            *(whole(pl.col(c) * 100).alias(c) for c in shares),
            *(pl.struct(call=v, grade=grade(v)).alias(v) for v in VERSIONS),
        )
        .select(
            "record", "week", "game_id", "kickoff", "gsis_id", "name", "position", "team",
            "opponent", "home", "status", "practice", "injury", "last_week", "last_snaps",
            *VERSIONS, "played", "snaps", "offense_snaps", "offense_pct", "defense_snaps",
            "defense_pct", "st_snaps", "forecast",
        )
        .to_dicts()
    )  # fmt: skip
    return [row | {"play_rate": published_rate(row)} for row in rows]


def with_forecasts(rows: pl.DataFrame, found: list[pl.DataFrame]) -> pl.DataFrame:
    """Add `forecast`, matched on game and player. Null where there is none."""
    keys = ["game_id", "gsis_id"]
    none = pl.DataFrame(schema=forecast.SAVED)
    known = pl.concat([none, *found]).select(*keys, "forecast")
    return rows.join(known, on=keys, how="left", validate="m:1")


def scorecard(
    tables: Tables,
    data_date: str,
    root: Path = lock.LOCK_ROOT,
    forecast_root: Path = forecast.FORECAST_ROOT,
) -> dict:
    """Everything the page shows, in a fixed order."""
    schedule = games(tables.schedules)
    records, locked_games, left_out = [], [], []
    for week in locked_weeks(root):
        sheet, verified, _ = lock.read_verified(tables.schedules, SEASON, week, root)
        if sheet is not None:
            # Only what was saved with the lock. It is never worked out again here.
            saved, _ = forecast.read_verified(tables.schedules, SEASON, week, forecast_root, root)
            sheet = with_forecasts(sheet, [saved])
            records.append(attach_outcomes(sheet, tables).with_columns(record=pl.lit("locked")))
        locked_games += [{"week": week, "game_id": g} for g in verified]
        lost = lock.read_left_out(tables.schedules, SEASON, week, root)
        left_out += [p | {"week": week, "record": "locked"} for p in lost]

    # Other games count as backtest once played. Before that they could still be locked.
    locked_ids = [g["game_id"] for g in locked_games]
    played_ids = finished_games(tables.snaps)
    others = pl.col("game_id").is_in(played_ids) & ~pl.col("game_id").is_in(locked_ids)
    this_season = tables.injuries.filter(pl.col("season") == SEASON)
    usable, lost = leave_out_unmatched(replace(tables, injuries=this_season))
    rest = build_calls(usable).filter(others)
    # Before any result is attached. `forecasts` itself drops that week's data and later.
    found = [
        forecast.forecasts(tables, SEASON, week, rows).select(list(forecast.SAVED))
        for (week,), rows in rest.partition_by("week", as_dict=True).items()
    ]
    rest = with_forecasts(rest, found)
    rest = rest.with_columns(
        pl.col("kickoff").dt.convert_time_zone("UTC").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    records.append(attach_outcomes(rest, tables).with_columns(record=pl.lit("backtest")))
    lost = lost.filter(others).join(schedule.select("game_id", "week"), on="game_id")
    left_out += [p | {"record": "backtest"} for p in lost.to_dicts()]

    order = schedule.sort("week", "kickoff", "game_id", nulls_last=True)["game_id"].to_list()
    place = {game: i for i, game in enumerate(order)}
    locked_games.sort(key=lambda g: (g["week"], place[g["game_id"]]))
    left_out.sort(
        key=lambda p: (
            p["week"], place[p["game_id"]], p["team"], p["name"], p["gsis_id"] or "", p["status"],
        )
    )  # fmt: skip
    return {
        "schema": SCHEMA,
        "season": SEASON,
        "data_date": data_date,
        "rule_version": CURRENT,
        "tuned_weeks": list(TUNED_WEEKS),
        "past": past_totals(tables),
        "locked_games": locked_games,
        "left_out": [{field: p[field] for field in LEFT_OUT} for p in left_out],
        "calls": call_rows(pl.concat(records)),
    }


def write(data: dict, path: Path = SCORECARD) -> Path:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path
