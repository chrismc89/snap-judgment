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


@pytest.fixture(scope="session")
def season(tables):
    """2026 only, with week 15 snap counts removed as they would be before the games."""
    this = pl.col("season") == 2026
    return replace(
        tables,
        injuries=tables.injuries.filter(this),
        schedules=tables.schedules.filter(this),
        snaps=tables.snaps.filter(this & (pl.col("week") < WEEK)),
    )


def plan(season, tmp_path, now=SUNDAY_10AM, updated=SUNDAY_2AM, **kw):
    return lock.plan_lock(season, 2026, WEEK, now, updated, root=tmp_path, **kw)


def reasons(p):
    return {g.game_id: g.reason for g in p.games}


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    return tmp_path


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
