"""Line injury rows up with games and player history. No outcomes are attached here."""

from datetime import datetime
from zoneinfo import ZoneInfo

import polars as pl

from .load import Tables
from .rules import VERSIONS, make_call

EASTERN = ZoneInfo("America/New_York")
IN_SCOPE_STATUSES = ("Questionable", "Doubtful")
PRACTICE = {
    "Full Participation in Practice": "Full",
    "Limited Participation in Practice": "Limited",
    "Did Not Participate In Practice": "DNP",
}


class UnmatchedPlayers(RuntimeError):
    """A designated player has no snap-count ID, so his outcome could not be looked up."""


def kickoff(gameday: str, gametime: str) -> datetime:
    return datetime.fromisoformat(f"{gameday}T{gametime}").replace(tzinfo=EASTERN)


def games(schedules: pl.DataFrame) -> pl.DataFrame:
    """Regular-season games with a timezone-aware kickoff."""
    return schedules.filter(pl.col("game_type") == "REG").with_columns(
        kickoff=pl.struct("gameday", "gametime").map_elements(
            lambda g: kickoff(g["gameday"], g["gametime"]),
            return_dtype=pl.Datetime("us", "America/New_York"),
        )
    )


def team_games(schedules: pl.DataFrame) -> pl.DataFrame:
    """One row per team per game."""
    g = games(schedules)
    sides = [("home_team", "away_team"), ("away_team", "home_team")]
    return pl.concat(
        g.select(
            "season", "week", "game_id", "kickoff",
            team=pl.col(team), opponent=pl.col(opp), home=pl.lit(team == "home_team"),
        )
        for team, opp in sides
    )  # fmt: skip


def appearances(tables: Tables) -> pl.DataFrame:
    """Every game in which a player took at least one snap of any kind."""
    ids = tables.players.drop_nulls()
    return (
        tables.snaps.filter(pl.col("game_type") == "REG")
        .with_columns(snaps=pl.sum_horizontal("offense_snaps", "defense_snaps", "st_snaps"))
        .filter(pl.col("snaps") > 0)
        .join(ids, left_on="pfr_player_id", right_on="pfr_id", how="inner")
    )


def earlier_snaps(tables: Tables) -> pl.DataFrame:
    """Pregame history only: season, week, player and snap total."""
    return appearances(tables).select("season", "gsis_id", last_week="week", last_snaps="snaps")


def designated(tables: Tables) -> pl.DataFrame:
    """Questionable and Doubtful players, one row per player-week, joined to their game."""
    rows = (
        tables.injuries.filter(
            (pl.col("game_type") == "REG") & pl.col("report_status").is_in(IN_SCOPE_STATUSES)
        )
        .with_columns(
            practice=pl.col("practice_status").replace_strict(
                PRACTICE, default=None, return_dtype=pl.String
            )
        )
        .join(team_games(tables.schedules), on=["season", "week", "team"], how="inner")
    )
    # A player who changed teams midweek can appear twice. Use a stable order so the
    # surviving row never depends on file order.
    return rows.sort("season", "week", "gsis_id", "team").unique(
        ["season", "week", "gsis_id"], keep="first", maintain_order=True
    )


def unmatched(rows: pl.DataFrame, players: pl.DataFrame) -> pl.DataFrame:
    return rows.join(players.drop_nulls(), on="gsis_id", how="anti")


def build_calls(tables: Tables) -> pl.DataFrame:
    """Calls for every in-scope player-week.

    In scope: Questionable or Doubtful, with a snap in any earlier game that season.
    """
    rows = designated(tables)
    missing = unmatched(rows, tables.players)
    if missing.height:
        names = ", ".join(missing["full_name"].unique().sort().to_list())
        raise UnmatchedPlayers(f"{missing.height} designated rows have no snap-count ID: {names}")

    history = (
        rows.select("season", "week", "gsis_id")
        .join(earlier_snaps(tables), on=["season", "gsis_id"])
        .filter(pl.col("last_week") < pl.col("week"))
        .sort("last_week")
        .unique(["season", "week", "gsis_id"], keep="last", maintain_order=True)
    )
    rows = rows.join(history, on=["season", "week", "gsis_id"], how="inner")
    return rows.select(
        "season", "week", "game_id", "kickoff", "gsis_id",
        name="full_name", position="position", team="team", opponent="opponent", home="home",
        status="report_status", practice="practice", injury="report_primary_injury",
        last_week="last_week", last_snaps="last_snaps",
    ).with_columns(
        pl.struct("status", "practice")
        .map_elements(
            lambda r, v=version: make_call(v, r["status"], r["practice"]), return_dtype=pl.String
        )
        .alias(version)
        for version in VERSIONS
    ).sort("season", "week", "kickoff", "game_id", "team", "name")  # fmt: skip
