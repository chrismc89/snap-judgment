import json
import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from snap_judgment import lock
from snap_judgment.join import EASTERN
from snap_judgment.score import attach_outcomes, summarize

# Replays week 15 of 2026: Thursday, Saturday, Sunday and Monday games.
WEEK = 15


def et(text):
    return datetime.fromisoformat(text).replace(tzinfo=EASTERN)


SUNDAY_10AM = et("2026-12-20T10:00")
SUNDAY_2AM = et("2026-12-20T02:00")


def plan(season, tmp_path, now=SUNDAY_10AM, updated=SUNDAY_2AM, **kw):
    return lock.plan_lock(season, 2026, WEEK, now, updated, root=tmp_path, **kw)


def reasons(p):
    return {g.game_id: g.reason for g in p.games}


def commit(repo, when):
    stamp = when.astimezone(UTC).isoformat()
    env = os.environ | {"GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_DATE": stamp}
    config = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", *config, "commit", "-qm", "x"], cwd=repo, env=env, check=True)


@pytest.mark.parametrize(
    ("kickoff", "due"),
    [
        ("2026-12-24T20:15", "2026-12-23T18:00"),  # Thursday
        ("2026-12-25T13:00", "2026-12-24T18:00"),  # Friday
        ("2026-12-26T16:30", "2026-12-25T18:00"),  # Saturday
        ("2026-12-27T13:00", "2026-12-25T18:00"),  # Sunday
        ("2026-12-28T20:15", "2026-12-26T18:00"),  # Monday
    ],
)
def test_report_due(kickoff, due):
    assert lock.report_due(et(kickoff)) == et(due)


def test_started_games_are_refused(season, tmp_path):
    p = plan(season, tmp_path)
    assert reasons(p)["2026_15_SF_LAC"] == "already kicked off"
    assert reasons(p)["2026_15_CHI_BUF"] == "already kicked off"
    assert all(g.kickoff > p.now for g in p.ready)
    assert set(p.calls["game_id"]) <= {g.game_id for g in p.ready}


def test_kickoff_itself_is_too_late(season, tmp_path):
    p = plan(season, tmp_path, now=et("2026-12-20T13:00"))
    assert reasons(p)["2026_15_NO_TB"] == "already kicked off"


def test_data_older_than_the_final_report_is_refused(season, tmp_path):
    p = plan(season, tmp_path, now=et("2026-12-19T09:00"), updated=et("2026-12-19T02:00"))
    assert reasons(p)["2026_15_NE_KC"].startswith("waiting for data newer than Sat Dec 19")
    assert reasons(p)["2026_15_NO_TB"] == "ready"


def test_team_with_no_designations_needs_confirmation(season, tmp_path):
    blank = pl.when((pl.col("team") == "NO") & (pl.col("week") == WEEK)).then(None)
    changed = replace(
        season,
        injuries=season.injuries.with_columns(
            report_status=blank.otherwise(pl.col("report_status"))
        ),
    )
    game = "2026_15_NO_TB"
    assert reasons(plan(changed, tmp_path))[game] == "no designations listed for NO"
    allowed = plan(changed, tmp_path, allow_empty=frozenset({"NO"}))
    assert reasons(allowed)[game] == "ready"


def test_unknown_player_is_reported_without_blocking_the_slate(season, calls, tmp_path):
    row = calls.filter(pl.col("game_id") == "2026_15_NO_TB").row(0, named=True)
    players = season.players.filter(pl.col("gsis_id") != row["gsis_id"])
    p = plan(replace(season, players=players), tmp_path)
    assert row["gsis_id"] not in p.calls["gsis_id"]
    assert any(row["name"] in w for w in p.warnings)
    assert p.ready


def test_missing_earlier_snap_counts_are_reported(season, tmp_path):
    snaps = season.snaps.filter(pl.col("game_id") != "2026_14_PIT_JAX")
    assert "2026_14_PIT_JAX" in plan(replace(season, snaps=snaps), tmp_path).warnings[0]


def test_locked_games_are_never_locked_again(season, tmp_path):
    folder = lock.write_lock(plan(season, tmp_path), tmp_path)
    before = {f.name: f.read_bytes() for f in folder.iterdir()}
    later = plan(season, tmp_path, now=SUNDAY_10AM + timedelta(minutes=5))
    assert reasons(later)["2026_15_NO_TB"] == "already locked"
    assert not later.ready
    with pytest.raises(ValueError, match="no games are ready"):
        lock.write_lock(later, tmp_path)
    assert before == {f.name: f.read_bytes() for f in folder.iterdir()}


def test_write_refuses_if_a_game_started_meanwhile(season, tmp_path):
    stale = replace(plan(season, tmp_path), now=et("2026-12-20T13:01"))
    with pytest.raises(ValueError, match="kicked off"):
        lock.write_lock(stale, tmp_path)


def test_lock_then_score_matches_the_backtest(season, tables, scored, repo):
    p = plan(season, repo)
    lock.write_lock(p, repo)
    commit(repo, SUNDAY_10AM)
    locked, verified, problems = lock.read_verified(tables.schedules, 2026, WEEK, repo)
    assert not problems
    assert verified == {g.game_id for g in p.ready}
    expected = scored.filter(pl.col("game_id").is_in(list(verified)))
    assert summarize(attach_outcomes(locked, tables), "v2") == summarize(expected, "v2")


def test_only_games_kicking_off_after_the_commit_count(season, tables, repo):
    lock.write_lock(plan(season, repo), repo)
    commit(repo, et("2026-12-20T14:00"))
    locked, verified, problems = lock.read_verified(tables.schedules, 2026, WEEK, repo)
    assert "2026_15_NO_TB" not in verified
    assert "2026_15_NE_KC" in verified
    assert "2026_15_NO_TB" not in locked["game_id"]
    assert any("2026_15_NO_TB was committed after kickoff" in p for p in problems)


def test_a_game_moved_earlier_is_checked_against_its_new_time(season, tables, repo):
    lock.write_lock(plan(season, repo), repo)
    commit(repo, SUNDAY_10AM)
    moved = tables.schedules.with_columns(
        gametime=pl.when(pl.col("game_id") == "2026_15_NO_TB")
        .then(pl.lit("09:30"))
        .otherwise(pl.col("gametime"))
    )
    _, verified, _ = lock.read_verified(moved, 2026, WEEK, repo)
    assert "2026_15_NO_TB" not in verified


@pytest.mark.parametrize("how", ["uncommitted", "edited", "edited_and_committed", "extra_file"])
def test_untrustworthy_locks_do_not_count(season, tables, repo, how):
    folder = lock.write_lock(plan(season, repo), repo)
    if how != "uncommitted":
        commit(repo, SUNDAY_10AM)
        sheet = folder / "calls.csv"
        if how == "extra_file":
            (folder / "more.csv").write_text("x")
        else:
            sheet.write_text(sheet.read_text().replace("plays", "sits"))
        if how == "edited_and_committed":
            commit(repo, SUNDAY_10AM + timedelta(minutes=1))
    locked, verified, problems = lock.read_verified(tables.schedules, 2026, WEEK, repo)
    assert locked is None
    assert not verified
    assert problems


def test_a_lock_with_no_players_reads_back(season, tables, repo):
    p = plan(season, repo)
    lock.write_lock(replace(p, calls=p.calls.clear()), repo)
    commit(repo, SUNDAY_10AM)
    locked, verified, _ = lock.read_verified(tables.schedules, 2026, WEEK, repo)
    assert locked.height == 0
    assert len(verified) == len(p.ready)


def test_metadata_records_the_evidence(season, tmp_path):
    folder = lock.write_lock(plan(season, tmp_path), tmp_path)
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["rule_version"] == "v2"
    assert meta["locked_at"] < min(g["kickoff"] for g in meta["games"])
    assert set(meta["sha256"]) == {"calls.csv", "injuries.csv"}


def without_kickoff(tables, game, gametime=None):
    this = pl.col("game_id") == game
    time = pl.when(this).then(pl.lit(gametime, pl.String)).otherwise(pl.col("gametime"))
    return replace(tables, schedules=tables.schedules.with_columns(gametime=time))


@pytest.mark.parametrize("name", ["No Id", None, " "])
def test_null_id_players_are_left_out_without_blocking_the_slate(season, tmp_path, name):
    normal = plan(season, tmp_path)
    row = season.injuries.filter(
        (pl.col("week") == WEEK) & (pl.col("team") == "NO") & pl.col("report_status").is_not_null()
    ).head(1)
    bad = row.with_columns(
        gsis_id=pl.lit(None, pl.String),
        full_name=pl.lit(name, pl.String),
        report_status=pl.lit("Questionable"),
    )
    p = plan(replace(season, injuries=pl.concat([season.injuries, bad, bad])), tmp_path)
    label = "No Id" if name == "No Id" else "unnamed player (NO)"
    assert p.warnings == [f"left out, no snap-count ID: {label}, {label}"]
    assert p.ready == normal.ready
    assert p.calls.equals(normal.calls)
    expected = {
        "game_id": "2026_15_NO_TB", "gsis_id": None, "name": label, "team": "NO",
        "status": "Questionable", "reason": "no snap-count ID",
    }  # fmt: skip
    folder = lock.write_lock(p, tmp_path)
    assert json.loads((folder / "meta.json").read_text())["left_out"] == [expected] * 2


@pytest.mark.parametrize("gametime", [None, "", " "])
def test_game_without_a_kickoff_time_is_listed_last_as_not_ready(season, tmp_path, gametime):
    normal = plan(season, tmp_path)
    p = plan(without_kickoff(season, "2026_15_NO_TB", gametime), tmp_path)
    assert p.games[-1] == lock.GameStatus("2026_15_NO_TB", None, False, "no kickoff time yet")
    assert {g.game_id for g in normal.ready} - {g.game_id for g in p.ready} == {"2026_15_NO_TB"}


def test_missing_kickoff_in_another_week_changes_nothing(season, tmp_path):
    normal = plan(season, tmp_path)
    for game in ("2026_14_PIT_JAX", "2026_17_KC_LAC"):
        p = plan(without_kickoff(season, game), tmp_path)
        assert (p.games, p.warnings) == (normal.games, normal.warnings)
        assert p.calls.equals(normal.calls)


def test_locked_game_that_loses_its_kickoff_time_does_not_verify(season, tables, repo):
    lock.write_lock(plan(season, repo), repo)
    commit(repo, SUNDAY_10AM)
    changed = without_kickoff(tables, "2026_15_NO_TB").schedules
    locked, verified, problems = lock.read_verified(changed, 2026, WEEK, repo)
    assert "2026_15_NO_TB" not in verified
    assert "2026_15_NE_KC" in verified
    assert "2026_15_NO_TB" not in locked["game_id"]
    assert len(problems) == 1
    assert "2026_15_NO_TB has no kickoff time" in problems[0]


def test_left_out_lists_only_players_in_the_locked_games(season, calls, tmp_path):
    ids = [
        calls.filter(pl.col("game_id") == g)["gsis_id"][0]
        for g in ("2026_15_NO_TB", "2026_15_NE_KC")
    ]
    changed = replace(season, players=season.players.filter(~pl.col("gsis_id").is_in(ids)))
    both = plan(changed, tmp_path)
    assert {r["gsis_id"] for r in both.left_out} == set(ids)
    one = plan(changed, tmp_path, only=frozenset({"2026_15_NO_TB"}))
    assert [r["gsis_id"] for r in one.left_out] == ids[:1]
    # Not ready, so not in the lock, but still worth a warning.
    late = plan(changed, tmp_path, now=et("2026-12-20T13:00"))
    assert ids[0] not in {r["gsis_id"] for r in late.left_out}
    assert late.warnings == both.warnings


@pytest.mark.parametrize("first_is_missing_him", [True, False])
def test_left_out_comes_from_the_folder_whose_calls_count(
    season, tables, calls, repo, first_is_missing_him
):
    """Two branches can each lock the same game; only the earlier folder counts."""
    him = calls.filter(pl.col("game_id") == "2026_15_NO_TB")["gsis_id"][0]
    without = replace(season, players=season.players.filter(pl.col("gsis_id") != him))
    order = [without, season] if first_is_missing_him else [season, without]
    plans = [plan(t, repo, now=SUNDAY_10AM + timedelta(minutes=i)) for i, t in enumerate(order)]
    for p in plans:
        lock.write_lock(p, repo)
    commit(repo, SUNDAY_10AM + timedelta(minutes=2))
    left_out = lock.read_left_out(tables.schedules, 2026, WEEK, repo)
    assert [r["gsis_id"] for r in left_out] == ([him] if first_is_missing_him else [])
