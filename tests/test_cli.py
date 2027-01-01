"""Run the commands in a temporary Git repo, with downloads and the clock stubbed."""

import inspect
import json
import re
import shutil
import subprocess
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest
from test_lock import SUNDAY_2AM, SUNDAY_10AM, WEEK, commit, without_kickoff

from snap_judgment import cli, forecast, load
from snap_judgment.export import scorecard
from snap_judgment.lock import CALL_SHEET

GAME, OTHER = "2026_15_NO_TB", "2026_15_NE_KC"
STARTED = "2026_15_SF_LAC"


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return SUNDAY_10AM.astimezone(tz)


@pytest.fixture
def snap(repo, monkeypatch, capsys):
    """Run one command on the given tables; return its exit code (0 if fine) and all its text."""
    monkeypatch.chdir(repo)
    monkeypatch.setattr(cli, "datetime", Clock)
    monkeypatch.setattr(load, "injuries_updated_at", lambda season: SUNDAY_2AM)

    def run(tables, command):
        monkeypatch.setattr(load, "fetch", lambda seasons: tables)
        monkeypatch.setattr(load, "read_snapshot", lambda: tables)
        monkeypatch.setattr("sys.argv", ["snap", *command.split()])
        code, message = 0, ""
        try:
            cli.main()
        except SystemExit as stop:
            code, message = (1, stop.code) if isinstance(stop.code, str) else (stop.code, "")
        out = capsys.readouterr()
        return code, out.out + out.err + message

    return run


def saved_games(repo):
    metas = [json.loads(p.read_text()) for p in repo.glob("data/locked/*/*/meta.json")]
    return [{g["game_id"] for g in m["games"]} for m in metas]


def line(text, start):
    return next(row for row in text.splitlines() if row.startswith(start))


def drop_mapping(tables, gsis_id):
    return replace(tables, players=tables.players.filter(pl.col("gsis_id") != gsis_id))


def add_null_id(tables, team="NO", week=WEEK):
    row = tables.injuries.filter(
        (pl.col("season") == 2026) & (pl.col("week") == week) & (pl.col("team") == team)
    ).head(1)
    row = row.with_columns(
        gsis_id=pl.lit(None, pl.String),
        full_name=pl.lit(None, pl.String),
        report_status=pl.lit("Questionable"),
    )
    return replace(tables, injuries=pl.concat([tables.injuries, row]))


def renumber(tables, week):
    """The same data with week 15 of 2026 as a later week, in place of that week's own games."""
    if week == WEEK:
        return tables
    ours = pl.col("season") == 2026

    def moved(table):
        now = pl.when(ours & (pl.col("week") == WEEK)).then(week).otherwise(pl.col("week"))
        kept = table.filter(~(ours & (pl.col("week") == week)))
        return kept.with_columns(week=now.cast(table.schema["week"]))

    return replace(
        tables,
        injuries=moved(tables.injuries),
        schedules=moved(tables.schedules),
        snaps=moved(tables.snaps),
    )


def player_lines(text):
    """The preview's player lines, which are the only ones indented by four spaces."""
    return [row for row in text.splitlines() if re.match(r" {4}\S", row)]


# Choosing games


def test_game_limits_the_preview_and_the_lock(season, repo, snap):
    code, text = snap(season, f"lock --week 15 --game {GAME}")
    assert code == 0
    assert GAME in text and OTHER not in text
    assert "Preview only" in text
    assert saved_games(repo) == []
    assert snap(season, f"lock --week 15 --write --game {GAME}")[0] == 0
    assert saved_games(repo) == [{GAME}]
    sheet = pl.read_csv(next(repo.glob("data/locked/*/*/calls.csv")))
    assert set(sheet["game_id"]) == {GAME}


def test_repeating_game_adds_to_the_choice(season, repo, snap):
    snap(season, f"lock --week 15 --write --game {GAME} --game {OTHER}")
    assert saved_games(repo) == [{GAME, OTHER}]


def test_all_ready_saves_every_ready_game(season, repo, snap):
    text = snap(season, "lock --week 15")[1]
    assert STARTED in text
    ready = {row.split()[5] for row in text.splitlines() if "ready: " in row}
    assert len(ready) > 1
    assert snap(season, "lock --week 15 --write --all-ready")[0] == 0
    assert saved_games(repo) == [ready]


def test_write_alone_fails_before_downloading(repo, snap, monkeypatch):
    def no_download(season):
        raise AssertionError("downloaded")

    monkeypatch.setattr(load, "injuries_updated_at", no_download)
    code, text = snap(None, "lock --week 15 --write")
    assert code != 0
    assert "--game" in text and "--all-ready" in text
    assert saved_games(repo) == []


def test_game_and_all_ready_cannot_be_combined(season, repo, snap):
    code, text = snap(season, f"lock --week 15 --write --all-ready --game {GAME}")
    assert code != 0
    assert "not allowed with" in text
    assert saved_games(repo) == []


@pytest.mark.parametrize("write", ["", "--write "])
@pytest.mark.parametrize(
    ("ids", "reason"),
    [
        ("NOT_A_GAME", "Not a week 15 game: NOT_A_GAME"),
        ("2026_14_PIT_JAX", "Not a week 15 game: 2026_14_PIT_JAX"),
        (f"{GAME} NOT_A_GAME", "Not a week 15 game: NOT_A_GAME"),
        (STARTED, f"{STARTED} (already kicked off)"),
        (f"{GAME} {STARTED}", f"{STARTED} (already kicked off)"),
    ],
)
def test_bad_choices_fail_and_save_nothing(season, repo, snap, write, ids, reason):
    code, text = snap(season, f"lock --week 15 {write}--game {ids}")
    assert code != 0
    assert reason in text
    assert not (repo / "data").exists()


def test_missing_kickoff_is_listed_last(season, snap):
    code, text = snap(without_kickoff(season, GAME), "lock --week 15")
    assert code == 0
    games = [row for row in text.splitlines() if " 2026_15_" in row]
    assert GAME in games[-1] and "no kickoff time yet" in games[-1]


# Past play rates


def test_early_preview_has_no_rates(season, calls, snap):
    code, text = snap(season, "lock --week 15")
    assert code == 0 and "past play rate" not in text.lower()
    ready = [row.split()[5] for row in text.splitlines() if "ready: " in row]
    made = calls.filter(
        pl.col("season") == 2026, pl.col("game_id").is_in(ready), pl.col("v2") != "no_call"
    )
    assert made.height and player_lines(text) == [
        f"    {r['v2']:<6} {r['name']} ({r['position']}, {r['team']}): "
        f"{r['status']}, practice: {r['practice'] or 'none listed'}"
        for r in made.to_dicts()
    ]


def test_preview_from_week_17_lists_everyone_with_the_exported_rate(season, tables, repo, snap):
    code, text = snap(renumber(season, 17), "lock --week 17")
    assert code == 0
    pattern = r" {4}(plays|sits|no call) +(.+) \((\w+), (\w+)\): .+, past play rate (\d+)%"
    listed = [re.fullmatch(pattern, row).groups() for row in player_lines(text)]
    no_call = [call == "no call" for call, *_ in listed]
    assert no_call == sorted(no_call) and set(no_call) == {True, False}

    assert player_lines(snap(renumber(season, 17), "lock --week 17 --write --all-ready")[1]) == (
        player_lines(text)
    )
    commit(repo, SUNDAY_10AM)
    data = scorecard(renumber(tables, 17), "2026-12-23", repo / "data/locked")
    locked = [c for c in data["calls"] if c["record"] == "locked"]
    assert sorted(listed) == sorted(
        (c["v2"]["call"].replace("_", " "), c["name"], c["position"], c["team"],
         str(c["play_rate"]))
        for c in locked
    )  # fmt: skip

    # The lock holds what it always held: the rate is not in it.
    [folder] = repo.glob("data/locked/*/*")
    assert {f.name for f in folder.iterdir()} == {"calls.csv", "injuries.csv", "meta.json"}
    assert pl.read_csv(folder / "calls.csv").columns == list(CALL_SHEET)
    assert pl.read_csv(folder / "injuries.csv").columns == season.injuries.columns
    assert "rate" not in (folder / "meta.json").read_text()


FORECAST_HEADER = "Forecast f1, from 2022-2025. BACKTEST. Brier score, lower is better:"


def test_backtest_adds_brier_scores_for_2026_only(season, tables, scored, repo, snap):
    header = "Past play rates r1, from 2022-2025. BACKTEST. Brier score, lower is better:"
    code, text = snap(tables, "backtest")
    assert code == 0
    before, after = text.split(f"\n{header}\n")
    assert before.splitlines()[-1].startswith("Past seasons combined")
    tuned = (
        "2026 weeks 2-14   891 players   by group 0.189   status alone 0.198   "
        "one overall rate 0.227"
    )
    assert after.splitlines() == [
        tuned,
        "2026 weeks 15+     75 players   by group 0.220   status alone 0.219   "
        "one overall rate 0.234",
        "",
        FORECAST_HEADER,
        "2026 weeks 2-14   891 players   f1 0.181   past play rate 0.189   status alone 0.198   "
        "one overall rate 0.227",
        "2026 week 15       75 players   f1 0.221   past play rate 0.220   status alone 0.219   "
        "one overall rate 0.234",
        "2026 weeks 15+     75 players   f1 0.221   past play rate 0.220   status alone 0.219   "
        "one overall rate 0.234",
        "Calibration, 2026 weeks 2-14: forecast, players, average forecast, share who played",
        "0-20% 58, 3%, 2%   20-40% 33, 34%, 42%   40-60% 160, 52%, 52%   60-80% 371, 71%, 69%   "
        "80-90% 202, 85%, 85%   90-100% 67, 92%, 88%",
    ]
    this_year = snap(tables, "backtest --seasons 2026")[1]
    assert header in this_year and FORECAST_HEADER in this_year
    past = snap(tables, "backtest --seasons 2022-2025")[1]
    assert "Past play rates" not in past and "Forecast" not in past

    # A verified locked game leaves these lines, as it leaves the rest of the backtest.
    snap(season, f"lock --week 15 --write --game {GAME} {OTHER}")
    commit(repo, SUNDAY_10AM)
    lines = snap(tables, "backtest")[1].split(f"\n{header}\n")[1].splitlines()
    locked = scored.filter(pl.col("game_id").is_in([GAME, OTHER])).height
    assert lines[0] == tuned
    assert locked and re.search(r"(\d+) players", lines[1])[1] == str(75 - locked)
    for label in ("2026 week 15 ", "2026 weeks 15+"):
        assert f" {75 - locked} players   f1 " in next(
            row for row in lines[4:] if row.startswith(label)
        )
    assert "891 players   f1 0.181" in lines[4]


def test_backtest_leaves_out_forecasts_without_every_season(tables, snap):
    no_2022 = replace(tables, snaps=tables.snaps.filter(pl.col("season") > 2022))
    code, text = snap(no_2022, "backtest --seasons 2026")
    assert code == 0 and "Past play rates r1" in text and FORECAST_HEADER not in text
    assert text.endswith("\nForecast lines left out: the snapshot lacks seasons [2022].\n")


def test_lock_never_uses_the_forecast(season, repo, snap, monkeypatch):
    commands = ("lock --week 17", "lock --week 17 --write --all-ready")
    week_17 = renumber(season, 17)
    normal = [snap(week_17, c) for c in commands]
    assert all(code == 0 for code, _ in normal)
    shutil.rmtree(repo / "data")

    def broken(*args, **kwargs):
        raise AssertionError("used the forecast")

    for name, value in vars(forecast).items():
        if inspect.isfunction(value) and value.__module__ == forecast.__name__:
            monkeypatch.setattr(forecast, name, broken)
    with pytest.raises(AssertionError, match="used the forecast"):
        forecast.forecasts()
    assert [snap(week_17, c) for c in commands] == normal


# Scoring


def test_backtest_and_score_survive_missing_kickoffs(season, tables, repo, snap):
    before = snap(tables, "backtest")[1]
    snap(season, f"lock --week 15 --write --game {OTHER}")
    commit(repo, SUNDAY_10AM)
    normal = snap(tables, "score --week 15")[1]
    changed = without_kickoff(tables, GAME)
    assert snap(changed, "score --week 15") == (0, normal)
    code, text = snap(changed, "backtest")
    assert code == 0
    assert line(text, "Past seasons") == line(before, "Past seasons")
    # The locked game itself loses its time: not in the locked record, and the reason is given.
    code, text = snap(without_kickoff(tables, OTHER), "score --week 15")
    assert code == 0
    assert f"{OTHER} has no kickoff time" in text
    assert "LOCKED" not in text


def test_locked_player_without_a_mapping_is_pending_and_named(season, tables, repo, snap):
    snap(season, "lock --week 15 --write --all-ready")
    commit(repo, SUNDAY_10AM)
    normal = snap(tables, "score --week 15")[1]
    sheet = pl.read_csv(next(repo.glob("data/locked/*/*/calls.csv")))
    him = sheet.row(0, named=True)
    code, text = snap(drop_mapping(tables, him["gsis_id"]), "score --week 15")
    assert code == 0
    assert f"{him['name']} ({him['team']}, {him['game_id']}): no snap-count ID" in text
    assert "pending 1" in line(text, "Week 15 LOCKED")
    assert him["name"] not in normal
    assert snap(tables, "score --week 15")[1] == normal


@pytest.mark.parametrize("null_id", [False, True])
def test_left_out_player_is_never_graded(season, tables, calls, repo, snap, null_id):
    him = calls.filter(pl.col("game_id") == GAME).row(0, named=True)
    if null_id:
        at_lock, still_missing = add_null_id(season), add_null_id(tables)
        name = "unnamed player (NO)"
    else:
        at_lock, still_missing = (drop_mapping(t, him["gsis_id"]) for t in (season, tables))
        name = him["name"]
    snap(at_lock, f"lock --week 15 --write --game {GAME}")
    commit(repo, SUNDAY_10AM)
    saved = pl.read_csv(next(repo.glob("data/locked/*/*/calls.csv")))
    players = calls.filter(pl.col("game_id") == GAME).height - (not null_id)
    assert saved.height == players

    results = [snap(t, "score --week 15") for t in (still_missing, tables)]
    for code, text in results:
        assert code == 0
        assert text.count(name) == 1
        assert "left out of the lock, not graded" in line(text, f"  {name}")
        assert f"/{players} = " in line(text, "Week 15 LOCKED")
        assert "pending" not in text
    # Other games' backtest record is the same whether or not his ID is there.
    assert results[0] == results[1]


def test_left_out_player_in_a_game_whose_lock_does_not_count(season, tables, calls, repo, snap):
    """He belongs to the backtest, so he isn't reported as left out of the lock."""
    early, late = (calls.filter(pl.col("game_id") == g).row(0, named=True) for g in (GAME, OTHER))
    at_lock = drop_mapping(drop_mapping(season, early["gsis_id"]), late["gsis_id"])
    snap(at_lock, f"lock --week 15 --write --game {GAME} {OTHER}")
    commit(repo, SUNDAY_10AM.replace(hour=14))
    code, text = snap(tables, "score --week 15")
    assert code == 0
    assert "left out of the lock" in line(text, f"  {late['name']}")
    assert early["name"] not in text


def test_player_without_an_id_in_an_unlocked_game_is_named(tables, snap):
    normal = snap(tables, "score --week 15")[1]
    code, text = snap(add_null_id(tables), "score --week 15")
    assert code == 0
    assert "unnamed player (NO) (NO, 2026_15_NO_TB): no snap-count ID, not graded" in text
    assert line(text, "Week 15 backtest") == line(normal, "Week 15 backtest")
    assert snap(add_null_id(tables, week=8), "score --week 15") == (0, normal)


# Shallow clones


@pytest.mark.parametrize("locked", [True, False])
def test_shallow_clone(season, tables, repo, snap, monkeypatch, tmp_path_factory, locked):
    (repo / "a.txt").write_text("a")
    commit(repo, SUNDAY_2AM)
    if locked:
        snap(season, f"lock --week 15 --write --game {GAME}")
    else:
        (repo / "b.txt").write_text("b")
    commit(repo, SUNDAY_10AM)
    clone = Path(tmp_path_factory.mktemp("clone")) / "repo"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", clone], check=True)
    assert (clone / ".git/shallow").exists()
    monkeypatch.chdir(clone)
    for command in ("score --week 15", "backtest"):
        code, text = snap(tables, command)
        if locked:
            assert code != 0
            assert "git fetch --unshallow" in text
            assert "always plays" not in text and "BACKTEST" not in text
        else:
            assert code == 0
            assert "always plays" in text
