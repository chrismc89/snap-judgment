"""The page's data: right rows, right labels, right totals, and only from committed data."""

import json
import shutil
import subprocess
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest
from conftest import ROOT, SNAPSHOT
from test_cli import OTHER, add_null_id, drop_mapping, renumber
from test_forecast import add_lock, edit_rows
from test_lock import SUNDAY_2AM, SUNDAY_10AM, WEEK, commit, plan
from test_play_rate import SHOWN

from snap_judgment import cli, forecast, load, lock
from snap_judgment.export import forecast_problems, scorecard
from snap_judgment.join import UnmatchedPlayers, build_calls
from snap_judgment.score import summarize

GAME = "2026_15_NO_TB"
FIELDS = set(
    "record week game_id kickoff gsis_id name position team opponent home status practice injury "
    "last_week last_snaps v1 v2 played snaps offense_snaps offense_pct defense_snaps defense_pct "
    "st_snaps play_rate forecast".split()
)
TOP_LEVEL = set(
    "schema season data_date rule_version tuned_weeks past locked_games left_out calls".split()
)
COUNTS = ("snaps", "offense_snaps", "offense_pct", "defense_snaps", "defense_pct", "st_snaps")
THIS_WEEK = (pl.col("season") == 2026) & (pl.col("week") == WEEK)


def export(tables, root, forecast_root=None):
    return scorecard(tables, "2026-12-23", root, forecast_root or root / "no-forecasts")


def lock_week(tables, repo, when=SUNDAY_10AM, **changes):
    p = replace(plan(tables, repo), **changes)
    lock.write_lock(p, repo)
    commit(repo, when)
    return {g.game_id for g in p.ready}


def pick(data, **wanted):
    return [c for c in data["calls"] if all(c[k] == v for k, v in wanted.items())]


def add_up(rows, version):
    """Totals from the exported grades alone, as the page will add them up."""
    grades = [r[version]["grade"] for r in rows]
    called = [r for r in rows if r[version]["grade"] in ("correct", "miss")]
    return {
        "players": sum(r["played"] is not None for r in rows),
        "calls": len(called),
        "correct": grades.count("correct"),
        "baseline_correct": sum(r["played"] for r in called),
        "pending": sum(r["played"] is None for r in rows),
    }


def before_games(tables):
    """The snapshot as it was before week 15 was played."""
    return replace(tables, snaps=tables.snaps.filter(~THIS_WEEK))


@pytest.fixture(scope="module")
def unlocked(tables, tmp_path_factory):
    return export(tables, tmp_path_factory.mktemp("no-locks"))


# Contract and totals


def test_contract(unlocked):
    assert set(unlocked) == TOP_LEVEL
    header = {k: unlocked[k] for k in ("schema", "season", "data_date", "rule_version")}
    assert header == {
        "schema": 1, "season": 2026, "data_date": "2026-12-23", "rule_version": "v2",
    }  # fmt: skip
    assert unlocked["tuned_weeks"] == [2, 14]
    assert unlocked["locked_games"] == unlocked["left_out"] == []
    for c in unlocked["calls"]:
        assert set(c) == FIELDS
        assert set(c["v1"]) == set(c["v2"]) == {"call", "grade"}
        assert c["practice"] in ("Full", "Limited", "DNP", None)
        assert type(c["home"]) is type(c["played"]) is bool
        assert all(type(c[k]) is int for k in (*COUNTS, "week", "last_week", "last_snaps"))
        assert c["played"] or not any(c[k] for k in COUNTS)
    order = [
        tuple(c[k] for k in ("week", "kickoff", "game_id", "team", "name", "gsis_id"))
        for c in unlocked["calls"]
    ]
    assert order == sorted(order)
    assert "2026-12-20T18:00:00Z" in {c["kickoff"] for c in pick(unlocked, game_id=GAME)}


def test_published_totals(unlocked, scored):
    calls = unlocked["calls"]
    assert {c["record"] for c in calls} == {"backtest"}
    assert {c["week"] for c in calls} == set(range(2, 16))
    assert add_up(calls, "v2") == {
        "players": 966, "calls": 285, "correct": 249, "baseline_correct": 191, "pending": 0,
    }  # fmt: skip
    past = unlocked["past"]
    assert past["seasons"] == [2022, 2025]
    assert past["v2"] == {
        "players": 5603, "calls": 1501, "correct": 1286, "baseline_correct": 773,
    }  # fmt: skip
    expected = summarize(scored.filter(pl.col("season") < 2026), "v1")
    assert expected.pop("pending") == 0
    assert past["v1"] == expected
    assert (expected["correct"], expected["calls"]) == (1699, 2365)


def test_rows_add_up_to_python_for_each_week_and_record(season, tables, scored, repo):
    verified = lock_week(season, repo)
    data = export(tables, repo)
    this = scored.filter(pl.col("season") == 2026)
    in_lock = pl.col("game_id").is_in(list(verified))
    for version in ("v1", "v2"):
        for record, frame in (
            ("locked", this.filter(in_lock)),
            ("backtest", this.filter(~in_lock)),
        ):
            assert add_up(pick(data, record=record), version) == summarize(frame, version)
            for week in range(2, 16):
                rows = pick(data, record=record, week=week)
                expected = summarize(frame.filter(pl.col("week") == week), version)
                assert add_up(rows, version) == expected


def test_snap_counts_and_percentages(unlocked):
    [lindstrom] = pick(unlocked, week=2, name="Chris Lindstrom")
    assert (lindstrom["offense_snaps"], lindstrom["offense_pct"]) == (59, 86)
    assert lindstrom["snaps"] == 59
    [killebrew] = pick(unlocked, week=2, name="Miles Killebrew")
    assert killebrew["snaps"] == killebrew["st_snaps"] == 20
    assert killebrew["offense_pct"] == killebrew["defense_pct"] == 0
    # 0.58 * 100 is just under 58 in floating point, so truncating would show 57.
    [paye] = pick(unlocked, week=3, name="Kwity Paye")
    assert paye["defense_pct"] == 58


# Locked or backtest


def test_locked_games_leave_the_backtest(season, tables, unlocked, repo):
    ready = lock_week(season, repo)
    data = export(tables, repo)
    locked, rest = pick(data, record="locked"), pick(data, record="backtest", week=WEEK)
    assert {g["game_id"] for g in data["locked_games"]} == ready
    assert {c["game_id"] for c in locked} <= ready
    assert not ready & {c["game_id"] for c in rest}
    assert locked and rest and len(locked) + len(rest) == 75
    # Locked before the rates and the forecast were published.
    assert all(c["play_rate"] is None and c["forecast"] is None for c in locked)
    # Apart from that and the label, a lock and a backtest on the same data describe a player
    # identically.
    same = {"record": "backtest", "play_rate": None, "forecast": None}
    assert [c | same for c in data["calls"]] == [c | same for c in unlocked["calls"]]


def test_locked_rows_are_pending_on_a_snapshot_older_than_the_week(season, tables, repo):
    ready = lock_week(season, repo)
    older = replace(before_games(tables), injuries=tables.injuries.filter(~THIS_WEEK))
    data = export(older, repo)
    locked = pick(data, record="locked")
    assert len(locked) == plan(season, repo / "none").calls.height
    assert {c["game_id"] for c in locked} <= ready
    for c in locked:
        assert c["played"] is None and all(c[k] is None for k in COUNTS)
        for v in ("v1", "v2"):
            assert c[v]["grade"] == ("no_call" if c[v]["call"] == "no_call" else "pending")
    assert not pick(data, record="backtest", week=WEEK)


def test_half_loaded_game_shows_no_snaps(season, tables, repo):
    lock_week(season, repo)
    half = tables.snaps.filter((pl.col("game_id") != GAME) | (pl.col("team") == "NO"))
    rows = pick(export(replace(tables, snaps=half), repo), game_id=GAME)
    assert rows
    assert all(c["played"] is None and all(c[k] is None for k in COUNTS) for c in rows)


def test_unlocked_unplayed_game_is_not_published(tables, tmp_path):
    data = export(add_null_id(before_games(tables)), tmp_path)
    assert {c["week"] for c in data["calls"]} == set(range(2, 15))
    assert data["left_out"] == []


def test_late_lock_is_backtest(season, tables, repo):
    ready = lock_week(season, repo, when=SUNDAY_10AM + timedelta(hours=4))
    data = export(tables, repo)
    assert GAME in ready and GAME not in {g["game_id"] for g in data["locked_games"]}
    assert {c["record"] for c in pick(data, game_id=GAME)} == {"backtest"}
    assert pick(data, record="locked")
    assert len(pick(data, week=WEEK)) == 75


def test_verified_game_with_no_players_is_listed(season, tables, repo):
    ready = lock_week(season, repo, calls=plan(season, repo).calls.clear())
    data = export(tables, repo)
    assert {g["game_id"] for g in data["locked_games"]} == ready
    assert {g["week"] for g in data["locked_games"]} == {WEEK}
    assert not pick(data, record="locked")
    assert not ready & {c["game_id"] for c in data["calls"]}


# Past play rates


def rate_for(row):
    return SHOWN[row["status"], row["practice"]]


def lock_as(season, week, repo, when=SUNDAY_10AM):
    """Lock week 15's games under another week number."""
    p = lock.plan_lock(renumber(season, week), 2026, week, SUNDAY_10AM, SUNDAY_2AM, root=repo)
    lock.write_lock(p, repo)
    commit(repo, when)


def test_every_backtest_row_has_a_rate(unlocked):
    assert all(type(c["play_rate"]) is int for c in unlocked["calls"])
    assert all(c["play_rate"] == rate_for(c) for c in unlocked["calls"])
    tuned = Counter(c["play_rate"] for c in unlocked["calls"] if c["week"] <= 14)
    assert tuned == {78: 206, 70: 508, 52: 117, 68: 3, 1: 57}


@pytest.mark.parametrize("week", [15, 16, 17])
def test_locked_rows_have_a_rate_from_week_17(season, tables, repo, week):
    lock_as(season, week, repo)
    data = export(renumber(tables, week), repo)
    locked, rest = (pick(data, record=r, week=week) for r in ("locked", "backtest"))
    assert locked and rest and len(locked) + len(rest) == 75
    assert [c["play_rate"] for c in locked] == [rate_for(c) if week == 17 else None for c in locked]
    assert [c["play_rate"] for c in rest] == [rate_for(c) for c in rest]


@pytest.mark.parametrize("week", [16, 17])
def test_late_lock_has_a_rate_as_backtest(season, tables, repo, week):
    lock_as(season, week, repo, when=SUNDAY_10AM + timedelta(hours=4))
    rows = pick(export(renumber(tables, week), repo), game_id=GAME)
    assert {c["record"] for c in rows} == {"backtest"}
    assert [c["play_rate"] for c in rows] == [rate_for(c) for c in rows]


def test_practice_not_listed_survives_the_lock_file(season, tables, repo):
    """The source has both nulls and blanks, and the lock is a CSV file."""
    game = THIS_WEEK & pl.col("team").is_in(["NO", "TB"])
    blank = pl.when(game & (pl.col("team") == "NO")).then(pl.lit(" "))
    blank = blank.when(game).then(None).otherwise(pl.col("practice_status"))
    changed = replace(season, injuries=season.injuries.with_columns(practice_status=blank))
    lock_as(changed, 17, repo)
    rows = pick(export(renumber(tables, 17), repo), game_id=GAME, status="Questionable")
    assert {c["team"] for c in rows} == {"NO", "TB"}
    for c in rows:
        assert (c["record"], c["practice"], c["play_rate"]) == ("locked", None, 68)


# Forecasts


def percents(rows):
    return {(c["game_id"], c["gsis_id"]): c["forecast"] for c in rows}


def calculated(tables, calls, week):
    """Straight from `forecasts`, for every call in a week."""
    this_week = calls.filter(pl.col("season") == 2026, pl.col("week") == week)
    return percents(forecast.forecasts(tables, 2026, week, this_week).to_dicts())


def test_every_backtest_row_has_its_week_s_forecast(tables, calls, unlocked):
    assert all(type(c["forecast"]) is int for c in unlocked["calls"])
    for week in range(2, 16):
        rows = pick(unlocked, week=week)
        assert rows and percents(rows) == calculated(tables, calls, week)
    assert len({c["forecast"] for c in unlocked["calls"]}) > 50


def test_a_week_s_own_snaps_do_not_change_its_forecasts(tables, unlocked, tmp_path):
    columns = ("offense_snaps", "offense_pct", "defense_snaps", "defense_pct", "st_snaps")
    wrong = tables.snaps.with_columns(
        pl.when(THIS_WEEK).then(99 - pl.col(c)).otherwise(pl.col(c)).alias(c) for c in columns
    )
    data = export(replace(tables, snaps=wrong), tmp_path)
    assert percents(data["calls"]) == percents(unlocked["calls"])
    assert [c["snaps"] for c in data["calls"]] != [c["snaps"] for c in unlocked["calls"]]


def test_weeks_with_no_backtest_rows(tables, unlocked, tmp_path):
    def without(rows):
        return export(replace(tables, injuries=tables.injuries.filter(~rows)), tmp_path)["calls"]

    ours = pl.col("season") == 2026
    assert not without(ours)
    rows = without(ours & (pl.col("week") == 15))
    assert percents(rows) == percents(c for c in unlocked["calls"] if c["week"] < 15)


@pytest.fixture(scope="module")
def moved():
    """Week 15's games as week 17's, in a snapshot that has week 16 snap counts."""
    return renumber(load.read_snapshot(ROOT / "data/snapshots/2026-12-29"), 17)


@pytest.fixture
def week_17(repo, moved):
    """Lock two games and save their forecasts. Returns both folders and an export."""
    locks, saved = repo / "data/locked", repo / "data/forecasts"

    def save(forecast_at=SUNDAY_10AM, change=None, write=True):
        add_lock(repo, moved)
        commit(repo, SUNDAY_10AM)
        if write:
            made = forecast.plan_forecast(
                moved, 2026, 17, SUNDAY_10AM, [GAME, OTHER], "2026-12-29", locks, saved
            )
            folder = forecast.write_forecast(made, SUNDAY_10AM, saved)
            if change:
                edit_rows(folder, change)
            commit(repo, forecast_at)
        return export(moved, locks, saved), forecast_problems(moved, locks, saved)

    return save


def test_saved_forecast_is_shown_even_if_a_new_one_would_differ(moved, week_17):
    def other_number(rows):
        return rows.with_columns((pl.col("forecast") + 7) % 101)

    data, problems = week_17(change=other_number)
    fresh = calculated(moved, build_calls(moved), 17)
    locked, rest = (pick(data, record=r, week=17) for r in ("locked", "backtest"))
    assert {c["game_id"] for c in locked} == {GAME, OTHER} and rest and problems == []
    assert percents(locked) == {k: (fresh[k] + 7) % 101 for k in percents(locked)}
    assert percents(rest).items() <= fresh.items()


@pytest.mark.parametrize("how", ["none", "late", "other players"])
def test_locked_row_without_a_good_forecast_is_null_and_warned(week_17, how):
    data, problems = week_17(
        write=how != "none",
        forecast_at=SUNDAY_10AM + timedelta(hours=4) if how == "late" else SUNDAY_10AM,
        change=(lambda rows: rows.head(0)) if how == "other players" else None,
    )
    locked, rest = (pick(data, record=r, week=17) for r in ("locked", "backtest"))
    lost = [c for c in locked if c["forecast"] is None]
    reason = {
        "none": "has no saved forecast", "late": "was committed after kickoff",
        "other players": "its players don't match the lock's",
    }[how]  # fmt: skip
    # The late one is after one game's kickoff only, so the other still counts.
    games = {GAME} if how == "late" else {GAME, OTHER}
    assert {c["game_id"] for c in lost} == games
    assert len(problems) == len(games) and all(reason in p for p in problems)
    assert all(any(g in p for p in problems) for g in games)
    assert rest and all(type(c["forecast"]) is int for c in rest)


@pytest.mark.parametrize("week", [15, 16])
def test_locked_rows_before_week_17_have_no_forecast(season, tables, repo, week):
    lock_as(season, week, repo)
    now = renumber(tables, week)
    data = export(now, repo)
    locked, rest = (pick(data, record=r, week=week) for r in ("locked", "backtest"))
    assert locked and all(c["forecast"] is None for c in locked)
    assert rest and all(type(c["forecast"]) is int for c in rest)
    assert forecast_problems(now, repo, repo / "no-forecasts") == []


def test_late_lock_has_a_calculated_forecast(season, tables, repo):
    lock_as(season, 17, repo, when=SUNDAY_10AM + timedelta(hours=4))
    now = renumber(tables, 17)
    rows = pick(export(now, repo), game_id=GAME)
    assert {c["record"] for c in rows} == {"backtest"}
    assert percents(rows).items() <= calculated(now, build_calls(now), 17).items()


# Left out


def test_player_left_out_of_a_lock_stays_out(season, tables, calls, repo):
    him = calls.filter(pl.col("game_id") == GAME).row(0, named=True)
    lock_week(drop_mapping(season, him["gsis_id"]), repo)
    for now in (drop_mapping(tables, him["gsis_id"]), tables):
        data = export(now, repo)
        assert [p for p in data["left_out"] if p["game_id"] == GAME] == [
            {
                "week": WEEK, "game_id": GAME, "name": him["name"], "team": him["team"],
                "status": him["status"], "reason": "no snap-count ID", "record": "locked",
            }
        ]  # fmt: skip
        assert not pick(data, week=WEEK, gsis_id=him["gsis_id"])


def test_missing_id_this_season_is_listed_and_does_not_stop_the_export(tables, unlocked, tmp_path):
    data = export(add_null_id(tables), tmp_path)
    [lost] = data["left_out"]
    assert (lost["week"], lost["game_id"], lost["record"]) == (WEEK, GAME, "backtest")
    assert lost["name"] == "unnamed player (NO)"
    assert data["calls"] == unlocked["calls"]


def test_missing_id_in_a_past_season_stops_the_export(tables, tmp_path):
    past = (pl.col("season") == 2024) & (pl.col("report_status") == "Questionable")
    bad = tables.injuries.filter(past).head(1).with_columns(gsis_id=pl.lit(None, pl.String))
    with pytest.raises(UnmatchedPlayers):
        export(replace(tables, injuries=pl.concat([tables.injuries, bad])), tmp_path)


# The command


@pytest.fixture
def snap_export(repo, monkeypatch, capsys):
    """A repo holding the pinned snapshot, not yet committed, and an older JSON file."""
    folder = repo / "data/snapshots/2026-12-23"
    shutil.copytree(SNAPSHOT, folder)
    page = repo / "web/data/scorecard.json"
    page.parent.mkdir(parents=True)
    page.write_text("old")
    monkeypatch.chdir(repo)
    monkeypatch.setattr("sys.argv", ["snap", "export"])

    def no_download(*args):
        raise AssertionError("downloaded")

    monkeypatch.setattr(load, "fetch", no_download)
    monkeypatch.setattr(load, "injuries_updated_at", no_download)

    def run():
        message = ""
        try:
            cli.main()
        except SystemExit as stop:
            message = str(stop.code)
        return message, capsys.readouterr().out, page.read_bytes()

    return folder, run


def test_command_writes_only_the_same_json_each_time(season, unlocked, repo, snap_export):
    _, run = snap_export
    commit(repo, SUNDAY_2AM)
    message, out, first = run()
    assert message == ""
    assert "249/285" in out and "called 285/966" in out
    assert json.loads(first) == unlocked
    assert first == json.dumps(unlocked, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    assert run()[2] == first
    status = ["git", "status", "--porcelain", "-uall"]
    changed = subprocess.run(status, cwd=repo, check=True, capture_output=True, text=True).stdout
    assert changed.split() == ["M", "web/data/scorecard.json"]

    # A late lock is reported, and its good games move to the locked record.
    lock.write_lock(plan(season, repo / "data/locked"), repo / "data/locked")
    commit(repo, SUNDAY_10AM + timedelta(hours=4))
    message, out, _ = run()
    assert message == ""
    assert f"WARNING: 20261220T150000Z: {GAME} was committed after kickoff" in out
    assert "2026 locked" in out and "249/285" not in out


@pytest.mark.parametrize(
    ("week", "state"),
    [(None, "played"), (16, "played"), (17, "waiting"), (17, "half"), (17, "played")],
)
def test_command_scores_locked_rates_from_week_17(season, tables, repo, snap_export, week, state):
    folder, run = snap_export
    now = renumber(tables, week or WEEK)
    if state == "waiting":
        this_week = (pl.col("season") == 2026) & (pl.col("week") == week)
        now = replace(now, snaps=now.snaps.filter(~this_week))
    elif state == "half":
        now = replace(now, snaps=now.snaps.filter(pl.col("game_id") != GAME))
    for name in ("injuries", "schedules", "snaps", "players"):
        getattr(now, name).write_parquet(folder / f"{name}.parquet")
    commit(repo, SUNDAY_2AM)
    if week:
        (repo / "data/locked").mkdir()
        lock_as(season, week, repo / "data/locked")
    message, out, page = run()
    assert message == ""
    [line] = [row for row in out.splitlines() if row.startswith("Past play rates")]
    start, _, result = line.partition(": ")
    assert start == "Past play rates r1, 2026 LOCKED from week 17"

    rows = pick(json.loads(page), record="locked") if week == 17 else []
    done = [c for c in rows if c["played"] is not None]
    pending = f"   pending {len(rows) - len(done)}" if len(rows) > len(done) else ""
    assert bool(pending) == (state in ("waiting", "half"))
    if not done:
        assert result == "no graded players yet" + pending
        return
    exact = {"Full": 770 / 982, "Limited": 2196 / 3143, None: 65 / 95, "DNP": 451 / 864}

    def score(questionable, doubtful):
        chances = [
            doubtful if c["status"] == "Doubtful" else questionable(c["practice"]) for c in done
        ]
        pairs = zip(chances, done, strict=True)
        return f"{sum((p - c['played']) ** 2 for p, c in pairs) / len(done):.3f}"

    assert result == (
        f"{len(done)} players   by group {score(exact.get, 3 / 519)}   "
        f"status alone {score(lambda _: 3482 / 5084, 3 / 519)}   "
        f"one overall rate {score(lambda _: 3485 / 5603, 3485 / 5603)}{pending}"
    )


@pytest.mark.parametrize("state", ["played", "one waiting"])
def test_command_grades_saved_forecasts(moved, repo, snap_export, week_17, state):
    folder, run = snap_export
    now = moved
    if state == "one waiting":
        now = replace(moved, snaps=moved.snaps.filter(pl.col("game_id") != GAME))
    for name in ("injuries", "schedules", "snaps", "players"):
        getattr(now, name).write_parquet(folder / f"{name}.parquet")
    commit(repo, SUNDAY_2AM)
    _, problems = week_17()
    message, out, page = run()
    assert (message, problems) == ("", []) and "WARNING" not in out
    locked = pick(json.loads(page), record="locked")
    done = [c for c in locked if c["played"] is not None]
    assert done and (len(done) < len(locked)) == (state == "one waiting")
    f1 = sum((c["forecast"] / 100 - c["played"]) ** 2 for c in done) / len(done)
    [line] = [row for row in out.splitlines() if row.startswith("Forecast")]
    start = f"Forecast f1, 2026 LOCKED from week 17: {len(done)} players   f1 {f1:.3f}   "
    assert line.startswith(f"{start}past play rate ")
    # The other three match the past play rate line, which covers the same players here.
    rates = next(row for row in out.splitlines() if row.startswith("Past play rates"))
    assert line.partition("past play rate ")[2] == rates.partition("by group ")[2]


def test_command_warns_about_a_locked_game_with_no_forecast(season, tables, repo, snap_export):
    folder, run = snap_export
    now = renumber(tables, 17)
    for name in ("injuries", "schedules", "snaps", "players"):
        getattr(now, name).write_parquet(folder / f"{name}.parquet")
    commit(repo, SUNDAY_2AM)
    (repo / "data/locked").mkdir()
    lock_as(season, 17, repo / "data/locked")
    message, out, page = run()
    assert message == "" and f"WARNING: forecast: {GAME} has no saved forecast\n" in out
    assert all(c["forecast"] is None for c in pick(json.loads(page), record="locked"))
    assert "Forecast f1, 2026 LOCKED from week 17: no graded players yet\n" in out


@pytest.mark.parametrize("how", ["uncommitted", "edited", "recommitted", "no_2022"])
def test_untrustworthy_snapshot_is_refused(tables, repo, snap_export, how):
    folder, run = snap_export
    if how == "no_2022":
        tables.snaps.filter(pl.col("season") > 2022).write_parquet(folder / "snaps.parquet")
    if how != "uncommitted":
        commit(repo, SUNDAY_2AM)
    if how in ("edited", "recommitted"):
        tables.players.head(9).write_parquet(folder / "players.parquet")
    if how == "recommitted":
        commit(repo, SUNDAY_10AM)
    message, _, page = run()
    assert ("lacks seasons [2022]" if how == "no_2022" else "not committed, or changed") in message
    assert page == b"old"


def test_shallow_clone_is_refused(repo, snap_export, monkeypatch, tmp_path_factory):
    _, run = snap_export
    commit(repo, SUNDAY_2AM)
    (repo / "more.txt").write_text("x")
    commit(repo, SUNDAY_10AM)
    clone = Path(tmp_path_factory.mktemp("clone")) / "repo"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", clone], check=True)
    monkeypatch.chdir(clone)
    assert "git fetch --unshallow" in run()[0]
    assert (clone / "web/data/scorecard.json").read_text() == "old"
