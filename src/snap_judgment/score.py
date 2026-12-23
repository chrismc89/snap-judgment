"""Attach outcomes to finished calls and grade them. The only module that reads results."""

import polars as pl

from .join import appearances
from .load import Tables
from .rules import NO_CALL, PLAYS, SITS

CORRECT, MISS, PENDING = "correct", "miss", "pending"


def finished_games(snaps: pl.DataFrame) -> list[str]:
    """Games with snap counts for both teams, so a half-loaded game isn't graded as
    "didn't play"."""
    teams = snaps.group_by("game_id").agg(pl.col("team").n_unique())
    return teams.filter(pl.col("team") == 2)["game_id"].to_list()


def attach_outcomes(calls: pl.DataFrame, tables: Tables) -> pl.DataFrame:
    """Add snaps and `played`. Both stay null until the game's snap counts exist, and for a
    player with no snap-count ID, whose snaps can't be looked up."""
    outcomes = appearances(tables).select(
        "game_id", "gsis_id", "snaps", "offense_snaps", "offense_pct",
        "defense_snaps", "defense_pct", "st_snaps",
    )  # fmt: skip
    known = tables.players.drop_nulls()["gsis_id"].to_list()
    done = finished_games(tables.snaps)
    finished = pl.col("game_id").is_in(done) & pl.col("gsis_id").is_in(known)
    return calls.join(outcomes, on=["game_id", "gsis_id"], how="left").with_columns(
        snaps=pl.when(finished).then(pl.col("snaps").fill_null(0)),
        played=pl.when(finished).then(pl.col("snaps").fill_null(0) > 0),
    )


def grade(version: str) -> pl.Expr:
    call, played = pl.col(version), pl.col("played")
    return (
        pl.when(call == NO_CALL).then(pl.lit(NO_CALL))
        .when(played.is_null()).then(pl.lit(PENDING))
        .when((call == PLAYS) == played).then(pl.lit(CORRECT))
        .otherwise(pl.lit(MISS))
    )  # fmt: skip


def summarize(scored: pl.DataFrame, version: str) -> dict[str, int]:
    """Counts for one rule version. The baseline covers the same players it made calls on."""
    done = scored.filter(pl.col("played").is_not_null())
    made = done.filter(pl.col(version).is_in([PLAYS, SITS]))
    return {
        "players": done.height,
        "calls": made.height,
        "correct": made.filter(grade(version) == CORRECT).height,
        "baseline_correct": int(made["played"].sum()),
        "pending": scored.height - done.height,
    }


def signal(scored: pl.DataFrame) -> pl.DataFrame:
    """Players and share who played, by game status and last practice."""
    return (
        scored.filter(pl.col("played").is_not_null())
        .group_by("status", "practice")
        .agg(players=pl.len(), played=pl.col("played").sum())
        .sort("status", "practice", descending=[True, False])
    )
