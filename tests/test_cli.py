"""Run the commands in a temporary Git repo, with downloads and the clock stubbed."""

import json
import subprocess
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest
from test_lock import SUNDAY_2AM, SUNDAY_10AM, WEEK, commit, without_kickoff

from snap_judgment import cli, load, odds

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


# Odds


def test_preview_lists_every_player_with_call_and_odds(season, calls, snap):
    text = snap(season, f"lock --week 15 --game {GAME}")[1]
    listed = [row for row in text.splitlines() if ", practice: " in row]
    players = calls.filter(pl.col("game_id") == GAME)
    assert len(listed) == players.height
    assert "no_call" in players["v2"]
    for r in players.iter_rows(named=True):
        [row] = [row for row in listed if f"{r['name']} (" in row]
        assert row.split()[0] == r["v2"]
        assert row.endswith(f"odds {odds.percent(r['status'], r['practice'])}%")


def test_backtest_prints_the_brier_scores(tables, snap):
    text = snap(tables, "backtest")[1]
    early, late = [row for row in text.splitlines() if "Brier" in row]
    assert early.startswith("2026 weeks 2-14")
    assert "Brier 0.189   one rate for all 0.227   players 891" in early
    assert late.startswith("2026 weeks 15+")
    assert "Brier 0.220   one rate for all 0.234   players 75" in late


@pytest.mark.parametrize("first", [None, WEEK])
def test_score_keeps_locked_and_backtest_odds_apart(season, tables, repo, snap, monkeypatch, first):
    if first:
        monkeypatch.setattr(odds, "FIRST_LOCKED_WEEK", first)
    snap(season, f"lock --week 15 --write --game {GAME}")
    commit(repo, SUNDAY_10AM)
    text = snap(tables, "score --week 15")[1]
    found = [row for row in text.splitlines() if "Brier" in row]
    labels = ["Week 15 LOCKED", "Week 15 backtest"] if first else ["Week 15 backtest"]
    assert [row.split("  ")[0] for row in found] == labels
    counts = [int(row.split()[-1]) for row in found]
    assert sum(counts) == (75 if first else 75 - saved_players(repo))


def saved_players(repo):
    return pl.read_csv(next(repo.glob("data/locked/*/*/calls.csv"))).height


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
