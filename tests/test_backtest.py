"""Pin the published numbers and prove calls can't see the future."""

from dataclasses import replace

import polars as pl
import pytest

from snap_judgment.join import UnmatchedPlayers, build_calls
from snap_judgment.score import attach_outcomes, signal, summarize


def weeks(df, season, first, last):
    return df.filter((pl.col("season") == season) & pl.col("week").is_between(first, last))


@pytest.mark.parametrize(
    ("season", "first", "last", "version", "correct", "n_calls", "baseline", "players"),
    [
        (2026, 2, 14, "v1", 289, 380, 239, 891),
        (2026, 2, 14, "v2", 233, 263, 178, 891),
        (2026, 15, 15, "v2", 16, 22, 13, 75),
        (2025, 2, 18, "v2", 278, 334, 177, 1172),
        (2024, 2, 18, "v2", 379, 444, 216, 1443),
        (2023, 2, 18, "v2", 331, 390, 214, 1508),
        (2022, 2, 18, "v2", 298, 333, 166, 1480),
    ],
)
def test_published_results(
    scored, season, first, last, version, correct, n_calls, baseline, players
):
    s = summarize(weeks(scored, season, first, last), version)
    assert (s["correct"], s["calls"], s["baseline_correct"], s["players"], s["pending"]) == (
        correct, n_calls, baseline, players, 0,
    )  # fmt: skip


def test_signal_table(scored):
    rows = signal(weeks(scored, 2026, 2, 14)).rows()
    questionable = {practice: (n, p) for status, practice, n, p in rows if status[0] == "Q"}
    assert questionable == {
        "Full": (206, 177), "Limited": (508, 342), "DNP": (117, 61), None: (3, 3),
    }  # fmt: skip
    assert sum(n for status, _, n, _ in rows if status[0] == "D") == 57


@pytest.mark.parametrize("week", [2, 8, 15])
def test_calls_ignore_snaps_from_their_own_week_onward(tables, calls, week):
    earlier = tables.snaps.filter((pl.col("season") == 2026) & (pl.col("week") < week))
    blind = build_calls(replace(tables, snaps=earlier))
    assert weeks(blind, 2026, week, week).equals(weeks(calls, 2026, week, week))


def test_scope_uses_only_earlier_weeks(calls):
    assert (calls["last_week"] < calls["week"]).all()


def test_calls_carry_no_outcome(calls):
    assert not {"snaps", "played", "offense_snaps", "st_snaps"} & set(calls.columns)


def test_one_row_per_player_week(calls):
    assert not calls.select("season", "week", "gsis_id").is_duplicated().any()


@pytest.mark.parametrize("teams_loaded", [0, 1])
def test_unfinished_game_is_pending_not_a_miss(tables, calls, teams_loaded):
    game = calls.filter((pl.col("season") == 2026) & (pl.col("v2") != "no_call"))["game_id"][0]
    keep = game.split("_")[2:][:teams_loaded]
    snaps = tables.snaps.filter((pl.col("game_id") != game) | pl.col("team").is_in(keep))
    s = summarize(
        attach_outcomes(calls.filter(pl.col("game_id") == game), replace(tables, snaps=snaps)),
        "v2",
    )
    assert s["pending"] > 0
    assert s["calls"] == 0


def test_unmatched_player_stops_the_run(tables, calls):
    players = tables.players.filter(pl.col("gsis_id") != calls["gsis_id"][0])
    with pytest.raises(UnmatchedPlayers, match=calls["name"][0]):
        build_calls(replace(tables, players=players))


@pytest.mark.parametrize("name", ["No Id", None])
def test_player_with_a_null_id_stops_the_run(tables, name):
    bad = tables.injuries.filter(pl.col("report_status") == "Questionable").head(1)
    bad = bad.with_columns(gsis_id=pl.lit(None, pl.String), full_name=pl.lit(name, pl.String))
    with pytest.raises(UnmatchedPlayers, match=name or "unnamed player"):
        build_calls(replace(tables, injuries=pl.concat([tables.injuries, bad])))


def test_missing_kickoffs_do_not_change_results(tables, scored):
    blank = pl.when(pl.col("week") >= 14).then(None).otherwise(pl.col("gametime"))
    changed = replace(tables, schedules=tables.schedules.with_columns(gametime=blank))
    again = attach_outcomes(build_calls(changed), changed)
    for version in ("v1", "v2"):
        assert summarize(again, version) == summarize(scored, version)


def test_player_without_an_id_mapping_is_pending_until_it_returns(tables, calls, scored):
    row = scored.filter((pl.col("v2") == "plays") & pl.col("played")).row(0, named=True)
    him = pl.col("gsis_id") == row["gsis_id"]
    for players in (
        tables.players.filter(~him),
        tables.players.with_columns(pfr_id=pl.when(~him).then(pl.col("pfr_id"))),
    ):
        again = attach_outcomes(calls, replace(tables, players=players))
        assert again.filter(him)["played"].is_null().all()
        assert again.filter(him)["snaps"].is_null().all()
        assert again.filter(~him).equals(scored.filter(~him))
    assert attach_outcomes(calls, tables).equals(scored)


def test_snapshot_has_no_betting_data(tables):
    for column in tables.schedules.columns:
        assert not any(word in column for word in ("line", "odds", "spread", "total"))
