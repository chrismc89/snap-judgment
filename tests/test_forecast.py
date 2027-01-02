"""The frozen forecast: it refits from the data, never sees the week it forecasts, and is saved
only beside a lock that counts."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta

import polars as pl
import pytest
from conftest import ROOT
from test_cli import GAME, OTHER, renumber
from test_lock import SUNDAY_2AM, SUNDAY_10AM, commit, et, without_kickoff

from snap_judgment import cli, forecast, lock
from snap_judgment.join import build_calls
from snap_judgment.load import Tables, read_snapshot, save_snapshot

FEATURES = [*forecast.GROUPS, *forecast.NUMBERS]
OURS = pl.col("season") == 2026
WEEK = 17
AFTER_KICKOFF = et("2026-12-20T13:00")


def in_week(rows, week):
    return rows.filter(OURS, pl.col("week") == week)


# The fit


def test_refit_gives_the_saved_numbers(tables):
    try:
        import sklearn  # noqa: F401
    except ModuleNotFoundError:
        message = "No scikit-learn. Run `uv sync --group fit` for the refit test."
        if os.environ.get("CI"):
            pytest.fail(message, pytrace=False)
        pytest.skip(message)
    model, check = forecast.fit(tables)
    saved = forecast.read_model()
    assert forecast.values(model) == pytest.approx(forecast.values(saved), abs=5e-7, rel=0)
    fitted = ("intercept", "groups", "numbers")
    assert {k: v for k, v in model.items() if k not in fitted} == (
        {k: v for k, v in saved.items() if k not in fitted}
    )
    assert (saved["seasons"], saved["players"]) == ([2022, 2025], 5603)
    assert min(check, key=lambda s: check[s][0]) == saved["strength"]


def test_lookup_agrees_with_the_fit(tables):
    """At the best fit the chances add up to the number who played, so the saved numbers and the
    lookup's arithmetic have to match the ones that were fitted."""
    scored = forecast.past_calls(tables)
    rows = forecast.training_rows(tables, scored, forecast.read_model())
    total = sum(forecast.chance(r) for r in rows.iter_rows(named=True))
    assert total == pytest.approx(rows["played"].sum(), abs=1e-3)


def test_runs_without_scikit_learn():
    code = f"""
import sys
from pathlib import Path
for name in ("sklearn", "scipy", "numpy"):
    sys.modules[name] = None
import snap_judgment.cli, snap_judgment.export
from snap_judgment import forecast, join, load
tables = load.read_snapshot(Path({str(ROOT / "data/snapshots/2026-12-23")!r}))
calls = join.build_calls(tables)
week = calls.filter(calls["season"] == 2026, calls["week"] == 15)
print(forecast.forecasts(tables, 2026, 15, week).height)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert (done.returncode, done.stdout.strip()) == (0, "75"), done.stderr


# No peeking


def garbled(tables, week):
    """Everything from this week on is wrong: snaps, reports, and later kickoffs."""
    now = OURS & (pl.col("week") >= week)

    def changed(column, value):
        return pl.when(now).then(pl.lit(value)).otherwise(pl.col(column)).alias(column)

    listed_again = tables.injuries.filter(now).with_columns(report_status=pl.lit("Questionable"))
    return replace(
        tables,
        snaps=tables.snaps.with_columns(
            pl.when(now).then(99 - pl.col(c)).otherwise(pl.col(c)).alias(c)
            for c in ("offense_snaps", "offense_pct", "defense_snaps", "defense_pct", "st_snaps")
        ),
        injuries=pl.concat([tables.injuries.filter(~now), listed_again]).with_columns(
            changed("practice_status", "Full Participation in Practice"),
            changed("report_primary_injury", "Illness"),
        ),
        schedules=tables.schedules.with_columns(
            pl.when(OURS & (pl.col("week") > week))
            .then(pl.lit("2026-09-01"))
            .otherwise(pl.col("gameday"))
            .alias("gameday")
        ),
    )


def removed(tables, week):
    kept = ~(OURS & (pl.col("week") >= week))
    return replace(tables, snaps=tables.snaps.filter(kept), injuries=tables.injuries.filter(kept))


@pytest.mark.parametrize("change", [garbled, removed])
@pytest.mark.parametrize("week", [2, 8, 15])
def test_this_week_and_later_data_change_nothing(tables, calls, week, change):
    listed = in_week(calls, week)
    normal = forecast.forecasts(tables, 2026, week, listed)
    assert normal.height == listed.height > 0
    assert forecast.forecasts(change(tables, week), 2026, week, listed).equals(normal)
    # The same changes do move the next week, so the test can see a leak.
    if week < 15:
        later = in_week(calls, week + 1)
        moved = forecast.features(garbled(tables, week), 2026, week + 1, later)
        assert not moved.equals(forecast.features(tables, 2026, week + 1, later))


@pytest.mark.parametrize("week", [3, 15])
def test_a_lock_gives_the_same_forecasts_as_the_full_snapshot(tables, calls, tmp_path, week):
    """One function serves both: the lock's saved sheet and earlier weeks are all it needs."""
    listed = in_week(calls, week)
    listed.with_columns(pl.col("kickoff").dt.strftime("%Y-%m-%dT%H:%M:%SZ")).write_csv(
        tmp_path / "calls.csv"
    )
    sheet = pl.read_csv(tmp_path / "calls.csv", schema=lock.CALL_SHEET)
    from_lock = forecast.forecasts(removed(tables, week), 2026, week, sheet)
    assert from_lock.equals(forecast.forecasts(tables, 2026, week, listed))


def test_every_call_gets_a_forecast(tables, calls):
    rows = calls.filter(OURS, pl.col("week") <= 14)
    built = [
        forecast.forecasts(tables, 2026, w, in_week(rows, w)) for w in rows["week"].unique().sort()
    ]
    every = pl.concat(built)
    assert every.height == 891 and every["forecast"].is_between(0, 100).all()
    assert not any(every[c].null_count() for c in every.columns)


# The features, on a season small enough to check by hand


def small_season():
    """AAA plays weeks 1, 2, 4 and 5 (bye in 3), then week 6 four days later. BBB plays every
    week. Player p1 moved from BBB to AAA after week 1."""
    schedule = [
        (1, "2026-09-13", "AAA", "CCC"), (2, "2026-09-20", "AAA", "CCC"),
        (4, "2026-10-04", "AAA", "CCC"), (5, "2026-10-11", "AAA", "CCC"),
        (6, "2026-10-15", "AAA", "BBB"), (1, "2026-09-13", "BBB", "DDD"),
        (2, "2026-09-20", "BBB", "DDD"), (3, "2026-09-27", "BBB", "DDD"),
        (4, "2026-10-04", "BBB", "DDD"), (5, "2026-10-11", "BBB", "DDD"),
    ]  # fmt: skip
    schedules = pl.DataFrame(
        [
            {"game_id": f"{w}_{home}", "season": 2026, "game_type": "REG", "week": w,
             "gameday": day, "gametime": "13:00", "away_team": away, "home_team": home}
            for w, day, home, away in schedule
        ]
    )  # fmt: skip
    # Week, home team, player, his team, offense share, defense share. Everyone else is filler,
    # so both teams have snaps and the game counts as finished.
    snaps = [
        (1, "BBB", "p1", "BBB", 0.2, 0.0), (2, "AAA", "p1", "AAA", 0.4, 0.1),
        (4, "AAA", "p1", "AAA", 0.6, 0.9), (5, "AAA", "p1", "AAA", 0.3, 0.0),
        (5, "BBB", "p2", "BBB", 0.0, 0.0),
    ]  # fmt: skip
    snaps += [(w, h, "x", t, 0.5, 0.0) for w, _, h, a in schedule if w < 6 for t in (h, a)]
    snap_rows = pl.DataFrame(
        [
            {"game_id": f"{w}_{home}", "season": 2026, "game_type": "REG", "week": w, "player": p,
             "pfr_player_id": f"pfr-{p}", "team": team, "offense_snaps": 60 * off,
             "offense_pct": off, "defense_snaps": 60 * defense, "defense_pct": defense,
             "st_snaps": 5.0}
            for w, home, p, team, off, defense in snaps
        ]
    )  # fmt: skip
    # p1: Questionable in weeks 2 (played), 4 (played) and 5 (played); on the report each week
    # his team played but the first. p2: Questionable and out in week 4, no listing in week 5.
    reports = [
        (2, "AAA", "p1", "Questionable"), (4, "AAA", "p1", "Questionable"),
        (5, "AAA", "p1", "Questionable"), (4, "BBB", "p2", "Questionable"),
        (3, "BBB", "p2", None),
    ]  # fmt: skip
    injuries = pl.DataFrame(
        [
            {"season": 2026, "game_type": "REG", "team": team, "week": w, "gsis_id": p,
             "position": "WR", "full_name": p, "report_primary_injury": "Knee",
             "report_status": status, "practice_status": "Full Participation in Practice"}
            for w, team, p, status in reports
        ]
    )  # fmt: skip
    players = pl.DataFrame({"gsis_id": ["p1", "p2"], "pfr_id": ["pfr-p1", "pfr-p2"]})
    return Tables(injuries, snap_rows, schedules, players)


def listed_row(**changes):
    row = {
        "game_id": "g", "gsis_id": "p1", "name": "p1", "team": "AAA", "position": "FB",
        "status": "Questionable", "practice": "Limited", "injury": "Illness", "home": True,
    }  # fmt: skip
    return row | changes


def test_features_match_a_hand_count():
    listed = pl.DataFrame(
        [listed_row(), listed_row(gsis_id="p2", name="p2", team="BBB", home=False, injury="Knee")]
    )
    one, two = forecast.features(small_season(), 2026, 6, listed).select(FEATURES).to_dicts()
    # Four earlier Questionable listings in the league, three played: a rate of 0.75.
    assert one == pytest.approx({
        "listing": "Questionable, Limited", "position_group": "RB", "injury_group": "Illness",
        "illness_or_rest": 1, "last_share": 0.3, "last_three_share": (0.4 + 0.9 + 0.3) / 3,
        "games_played": 4, "weeks_in_a_row": 3, "week": 6, "questionable_before": 3,
        "player_rate": (3 + 5 * 0.75) / 8, "team_rate": (3 + 50 * 0.75) / 53,
        "short_week": 1, "after_bye": 0, "home": 1,
    })  # fmt: skip
    assert two == pytest.approx({
        "listing": "Questionable, Limited", "position_group": "RB", "injury_group": "Knee",
        "illness_or_rest": 0, "last_share": 0.0, "last_three_share": 0.0,
        "games_played": 1, "weeks_in_a_row": 0, "week": 6, "questionable_before": 1,
        "player_rate": (0 + 5 * 0.75) / 6, "team_rate": (0 + 50 * 0.75) / 51,
        "short_week": 1, "after_bye": 0, "home": 0,
    })  # fmt: skip


def test_after_a_bye_with_two_games_played():
    row = forecast.features(small_season(), 2026, 4, pl.DataFrame([listed_row()])).row(
        0, named=True
    )
    assert (row["after_bye"], row["short_week"]) == (1, 0)
    assert (row["games_played"], row["last_three_share"]) == (2, pytest.approx(0.3))
    # The bye neither counts nor breaks the run: on the report in week 2, not in week 1.
    assert row["weeks_in_a_row"] == 1


# The lookup


def features_for(**changes):
    return forecast.features(small_season(), 2026, 6, pl.DataFrame([listed_row(**changes)])).row(
        0, named=True
    )


def test_unknown_injury_uses_other():
    unknown, none = features_for(injury="Turf Wrist"), features_for(injury=None)
    assert unknown["injury_group"] == none["injury_group"] == "Other"
    assert forecast.chance(unknown) == forecast.chance(none)
    assert forecast.chance(unknown) != forecast.chance(features_for(injury="Knee"))


@pytest.mark.parametrize("change", [{"status": "Out"}, {"status": None}, {"practice": "Note"}])
def test_unknown_listing_is_an_error(change):
    with pytest.raises(ValueError):
        features_for(**change)


def test_player_with_no_earlier_snaps_is_an_error():
    with pytest.raises(ValueError, match="no earlier 2026 snaps for New Man"):
        features_for(gsis_id="p9", name="New Man")


def test_result_is_always_a_whole_percent():
    model = forecast.read_model()
    row = features_for()
    for size in (-20, 0, 20):
        extreme = {n: d["mean"] + size * d["scale"] for n, d in model["numbers"].items()}
        for listing in forecast.LISTINGS:
            percent = round(100 * forecast.chance(row | extreme | {"listing": listing}))
            assert type(percent) is int and 0 <= percent <= 100


# The command, in a temporary repo. Week 15's games stand in for week 17's.


@pytest.fixture(scope="session")
def moved():
    return renumber(read_snapshot(ROOT / "data/snapshots/2026-12-29"), WEEK)


@pytest.fixture
def run(repo, monkeypatch, capsys):
    """Run `snap forecast` at a given time; return its exit code (0 if fine) and all its text."""
    monkeypatch.chdir(repo)

    def go(command, *times):
        times = list(times or [SUNDAY_10AM])

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return (times.pop(0) if len(times) > 1 else times[0]).astimezone(tz)

        monkeypatch.setattr(cli, "datetime", Clock)
        monkeypatch.setattr("sys.argv", ["snap", "forecast", *command.split()])
        code, message = 0, ""
        try:
            cli.main()
        except SystemExit as stop:
            code, message = (1, stop.code) if isinstance(stop.code, str) else (stop.code, "")
        out = capsys.readouterr()
        return code, out.out + out.err + message

    return go


def add_lock(repo, tables, week=WEEK, games=(GAME, OTHER)):
    before = replace(tables, snaps=tables.snaps.filter(~(OURS & (pl.col("week") >= week))))
    root = repo / "data/locked"
    plan = lock.plan_lock(
        before, 2026, week, SUNDAY_10AM, SUNDAY_2AM, only=frozenset(games), root=root
    )
    return lock.write_lock(plan, root)


@pytest.fixture
def ready(repo, moved):
    """A committed snapshot and a committed lock of two games. Returns the lock folder."""
    save_snapshot(moved, repo / "data/snapshots", et("2026-12-19T12:00"))
    folder = add_lock(repo, moved)
    commit(repo, SUNDAY_10AM)
    return folder


def saved(repo):
    return sorted(repo.glob("data/forecasts/*/*"))


def test_preview_shows_every_locked_player_and_saves_nothing(repo, ready, run):
    code, text = run(f"--week 17 --game {GAME}")
    assert code == 0 and "Preview only" in text
    sheet = pl.read_csv(ready / "calls.csv").filter(pl.col("game_id") == GAME)
    shown = [row for row in text.splitlines() if "%  " in row]
    assert len(shown) == sheet.height > 0
    assert all(any(name in row for row in shown) for name in sheet["name"])
    assert not (repo / "data/forecasts").exists()


def test_write_saves_the_forecasts_and_their_sources(repo, ready, moved, run):
    code, text = run(f"--week 17 --write --game {GAME} --game {OTHER}")
    assert code == 0, text
    [folder] = saved(repo)
    assert folder == repo / "data/forecasts/2026-week-17/20261220T150000Z"
    assert "git add data/forecasts/2026-week-17/20261220T150000Z" in text

    sheet = pl.read_csv(ready / "calls.csv", schema=lock.CALL_SHEET)
    rows = pl.read_csv(folder / "forecasts.csv")
    assert rows.columns == ["game_id", "gsis_id", "name", "team", "forecast", *FEATURES]
    assert sorted(rows["gsis_id"]) == sorted(sheet["gsis_id"])
    # The saved features are enough to work each forecast out again.
    again = [round(100 * forecast.chance(r)) for r in rows.iter_rows(named=True)]
    assert rows["forecast"].to_list() == again
    built = in_week(build_calls(replace(moved, injuries=in_week(moved.injuries, WEEK))), WEEK)
    direct = forecast.forecasts(moved, 2026, WEEK, built)
    both = dict(direct.select("gsis_id", "forecast").iter_rows())
    assert dict(rows.select("gsis_id", "forecast").iter_rows()).items() <= both.items()

    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    assert b"\r" not in (folder / "forecasts.csv").read_bytes()
    assert meta["sha256"] == {"forecasts.csv": digest(folder / "forecasts.csv")}
    assert [g["game_id"] for g in meta["games"]] == [GAME, OTHER]
    for g in meta["games"]:
        assert g["lock"] == ready.relative_to(repo).as_posix()
        assert g["calls_sha256"] == digest(ready / "calls.csv")
        assert g["injuries_sha256"] == digest(ready / "injuries.csv")
    assert (meta["forecast_version"], meta["snapshot"]) == ("f1", "2026-12-19")
    assert meta["forecast_at"] == "2026-12-20T15:00:00+00:00"


def test_a_game_is_saved_only_once(repo, ready, run):
    assert run(f"--week 17 --write --game {GAME}")[0] == 0
    before = [(p, p.read_bytes()) for p in saved(repo)[0].iterdir()]
    later = SUNDAY_10AM + timedelta(minutes=5)
    for command in (f"--game {GAME}", f"--write --game {GAME}", f"--write --game {GAME} {OTHER}"):
        code, text = run(f"--week 17 {command}", later)
        assert code != 0 and f"{GAME} already has a saved forecast" in text
    assert len(saved(repo)) == 1
    assert [(p, p.read_bytes()) for p in saved(repo)[0].iterdir()] == before
    assert run(f"--week 17 --write --game {OTHER}", later)[0] == 0
    assert len(saved(repo)) == 2


@pytest.mark.parametrize("write", ["", "--write "])
def test_refuses_after_kickoff(repo, ready, run, write):
    code, text = run(f"--week 17 {write}--game {GAME}", AFTER_KICKOFF)
    assert code != 0 and f"{GAME} already kicked off" in text
    assert not saved(repo)


def test_refuses_a_kickoff_during_the_run(repo, ready, run):
    code, text = run(f"--week 17 --write --game {GAME}", SUNDAY_10AM, AFTER_KICKOFF)
    assert code != 0 and "already kicked off" in text
    assert not saved(repo)


def test_refuses_a_game_with_no_valid_lock(repo, moved, run):
    save_snapshot(moved, repo / "data/snapshots", et("2026-12-19T12:00"))
    commit(repo, SUNDAY_2AM)
    code, text = run(f"--week 17 --write --game {GAME}")
    assert code != 0 and f"{GAME} has no valid lock" in text
    # Saved but not committed yet, so it doesn't count yet.
    add_lock(repo, moved)
    code, text = run(f"--week 17 --write --game {GAME}")
    assert code != 0 and "has no valid lock" in text and "not committed" in text
    # Committed, but after kickoff.
    commit(repo, AFTER_KICKOFF)
    code, text = run(f"--week 17 --write --game {GAME}")
    assert code != 0 and "committed after kickoff" in text
    assert not saved(repo)


@pytest.mark.parametrize("name", ["calls.csv", "injuries.csv"])
def test_refuses_a_lock_changed_before_its_commit(repo, moved, run, name):
    save_snapshot(moved, repo / "data/snapshots", et("2026-12-19T12:00"))
    file = add_lock(repo, moved) / name
    file.write_bytes(file.read_bytes().replace(b"Questionable", b"Doubtful", 1))
    commit(repo, SUNDAY_10AM)
    code, text = run(f"--week 17 --game {GAME}")
    assert code != 0 and f"the lock's {name} doesn't match its meta.json" in text


def test_two_games_saved_in_the_same_second(repo, ready, run):
    assert run(f"--week 17 --write --game {GAME}")[0] == 0
    code, text = run(f"--week 17 --write --game {OTHER}")
    assert code != 0 and "was saved this second. Try again. Nothing saved." in text
    assert len(saved(repo)) == 1


def test_windows_line_ends_keep_the_same_hash(tmp_path):
    for name, end in (("a", b"\n"), ("b", b"\r\n")):
        (tmp_path / name).write_bytes(b"one" + end + b"two" + end)
    assert forecast.sha256(tmp_path / "a") == forecast.sha256(tmp_path / "b")


def test_refuses_a_snapshot_that_cannot_be_used(repo, moved, run):
    no_week_16 = replace(moved, snaps=moved.snaps.filter(~(OURS & (pl.col("week") == 16))))
    path = save_snapshot(no_week_16, repo / "data/snapshots", et("2026-12-19T12:00"))
    command = f"--week 17 --write --game {GAME}"
    code, text = run(command)
    assert code != 0 and "is not committed" in text
    add_lock(repo, moved)
    commit(repo, SUNDAY_10AM)
    code, text = run(command)
    assert code != 0 and "lacks week 16 snap counts" in text
    shutil.rmtree(path)
    this_season = Tables(*(t.filter(OURS) for t in (moved.injuries, moved.snaps, moved.schedules)),
                         moved.players)  # fmt: skip
    save_snapshot(this_season, repo / "data/snapshots", et("2026-12-20T12:00"))
    commit(repo, SUNDAY_10AM)
    code, text = run(command)
    assert code != 0 and "lacks seasons [2022, 2023, 2024, 2025]" in text
    assert not saved(repo)


def test_early_weeks_can_be_previewed_but_not_saved(repo, tables, run):
    save_snapshot(tables, repo / "data/snapshots", et("2026-12-19T12:00"))
    add_lock(repo, tables, week=15)
    commit(repo, SUNDAY_10AM)
    assert run(f"--week 15 --game {GAME}")[0] == 0
    code, text = run(f"--week 15 --write --game {GAME}")
    assert code != 0 and "only from week 17" in text
    assert not saved(repo)


def test_unknown_game_is_refused(repo, ready, run):
    code, text = run("--week 17 --game NOT_A_GAME")
    assert code != 0 and "Not a week 17 game: NOT_A_GAME" in text


# Checking saved forecasts

SAVED_AT = SUNDAY_10AM + timedelta(minutes=5)
SAME_TIME = "20261220T150500Z"


@pytest.fixture
def save(repo, ready, run):
    """Save forecasts, uncommitted, and return their folder."""

    def go(*games, when=SAVED_AT):
        code, text = run(f"--week 17 --write --game {' '.join(games or (GAME, OTHER))}", when)
        assert code == 0, text
        return saved(repo)[-1]

    return go


@pytest.fixture
def verify(repo, moved):
    def go(tables=moved):
        return forecast.read_verified(
            tables.schedules, 2026, WEEK, repo / "data/forecasts", repo / "data/locked"
        )

    return go


def edit_meta(folder, change):
    meta = json.loads((folder / "meta.json").read_text())
    change(meta)
    (folder / "meta.json").write_text(json.dumps(meta))


def edit_rows(folder, change, rehash=True):
    """Change the saved rows before the commit, with a matching sha256 unless told not to."""
    file = folder / "forecasts.csv"
    change(pl.read_csv(file)).write_csv(file)
    if rehash:
        edit_meta(folder, lambda m: m["sha256"].update({file.name: forecast.sha256(file)}))


def ids_in(rows):
    return sorted(rows["gsis_id"])


def players_in(ready, *games):
    sheet = pl.read_csv(ready / "calls.csv", schema=lock.CALL_SHEET)
    return ids_in(sheet.filter(pl.col("game_id").is_in(games)))


def test_good_forecasts_count(repo, ready, save, verify):
    first = save(GAME)
    second = save(OTHER, when=SAVED_AT + timedelta(minutes=1))
    commit(repo, SAVED_AT + timedelta(minutes=2))
    rows, problems = verify()
    assert problems == []
    assert rows.columns == ["game_id", "gsis_id", "name", "team", "forecast"]
    files = pl.concat(pl.read_csv(f / "forecasts.csv") for f in (first, second))
    assert rows.rows() == files.select(rows.columns).rows()
    assert ids_in(rows) == players_in(ready, GAME, OTHER)


def test_windows_line_ends_still_count(repo, ready, save, verify):
    """Git on Windows changes the line ends on disk, and sees no change."""
    folder = save()
    commit(repo, SAVED_AT)
    before = verify()[0]
    subprocess.run(["git", "config", "core.autocrlf", "true"], cwd=repo, check=True)
    for file in [*ready.iterdir(), *folder.iterdir()]:
        file.unlink()
    subprocess.run(["git", "checkout", "--", "."], cwd=repo, check=True)
    for file in (ready / "calls.csv", ready / "injuries.csv", folder / "forecasts.csv"):
        assert b"\r\n" in file.read_bytes()
    rows, problems = verify()
    assert problems == [] and rows.equals(before) and rows.height


@pytest.mark.parametrize(
    "how", ["uncommitted", "edited", "twice", "at kickoff", "after kickoff", "no kickoff time"]
)
def test_forecasts_not_committed_once_before_kickoff(repo, moved, save, verify, how):
    folder = save()
    times = {"at kickoff": AFTER_KICKOFF, "after kickoff": AFTER_KICKOFF + timedelta(minutes=1)}
    if how != "uncommitted":
        commit(repo, times.get(how, SAVED_AT))
    if how in ("edited", "twice"):
        edit_rows(folder, lambda rows: rows.with_columns(forecast=50))
    if how == "twice":
        commit(repo, SAVED_AT)
    tables = without_kickoff(moved, GAME) if how == "no kickoff time" else moved
    rows, problems = verify(tables)
    bad = [p for p in problems if p.startswith(f"forecast {SAME_TIME}: {GAME}: ")]
    assert len(bad) == 1 and GAME not in rows["game_id"]
    if how in ("uncommitted", "edited", "twice"):
        # The folder's own fault, so each of its games is named.
        reason = "not committed, or changed after its first commit"
        assert problems == [f"forecast {SAME_TIME}: {g}: {reason}" for g in (GAME, OTHER)]
        assert not rows.height
    else:
        reason = "has no kickoff time" if how == "no kickoff time" else "was committed after"
        assert reason in bad[0]
        assert set(rows["game_id"]) == {OTHER}


def test_forecast_file_changed_before_its_commit(repo, save, verify):
    edit_rows(save(), lambda rows: rows.with_columns(forecast=50), rehash=False)
    commit(repo, SAVED_AT)
    rows, problems = verify()
    reason = "forecasts.csv doesn't match its meta.json"
    assert problems == [f"forecast {SAME_TIME}: {g}: {reason}" for g in (GAME, OTHER)]
    assert not rows.height


@pytest.mark.parametrize("how", ["missing", "empty", "no column", "not text"])
def test_forecast_file_missing_or_unreadable(repo, save, verify, how):
    folder = save()
    file = folder / "forecasts.csv"
    if how == "missing":
        file.unlink()
    else:
        content = {"empty": b"", "no column": b"game_id,name\na,b\n", "not text": b"\xff\xfe\n\x80"}
        file.write_bytes(content[how])
        edit_meta(folder, lambda m: m["sha256"].update({file.name: forecast.sha256(file)}))
    commit(repo, SAVED_AT)
    rows, problems = verify()
    assert len(problems) == 2 and not rows.height
    assert all("forecasts.csv is missing or can't be read" in p for p in problems)


@pytest.mark.parametrize("change", [{"forecast_version": "f2"}, {"week": 18}, {"season": 2025}])
def test_another_version_season_or_week(repo, save, verify, change):
    edit_meta(save(), lambda m: m.update(change))
    commit(repo, SAVED_AT)
    rows, problems = verify()
    assert len(problems) == 2 and not rows.height
    assert all("its meta.json is not for f1, 2026 week 17" in p for p in problems)


LOCK_FAULTS = {
    "lock": ("data/locked/2026-week-17/20261220T140000Z", "not made from the lock that counts"),
    "calls_sha256": ("0" * 64, "the lock's calls.csv is not the one it was made from"),
    "injuries_sha256": ("0" * 64, "the lock's injuries.csv is not the one it was made from"),
}


@pytest.mark.parametrize("field", LOCK_FAULTS)
def test_another_lock_loses_only_its_game(repo, ready, save, verify, field):
    value, reason = LOCK_FAULTS[field]
    edit_meta(save(), lambda m: m["games"][0].update({field: value}))
    commit(repo, SAVED_AT)
    rows, [problem] = verify()
    assert problem.startswith(f"forecast {SAME_TIME}: {GAME}: ") and reason in problem
    assert set(rows["game_id"]) == {OTHER}
    assert ids_in(rows) == players_in(ready, OTHER)


def test_lock_that_does_not_count(repo, ready, save, verify):
    save()
    commit(repo, SAVED_AT)
    (ready / "calls.csv").write_text((ready / "calls.csv").read_text() + "\n")
    rows, problems = verify()
    assert problems == [
        f"forecast {SAME_TIME}: {g}: it has no lock that counts" for g in (GAME, OTHER)
    ]
    assert not rows.height


def first_of_game(rows):
    return rows.filter(pl.col("game_id") == GAME).head(1)


PLAYER_FAULTS = {
    "missing": lambda r: r.join(first_of_game(r), on="gsis_id", how="anti"),
    "added": lambda r: pl.concat([r, first_of_game(r).with_columns(gsis_id=pl.lit("00-1"))]),
    "repeated": lambda r: pl.concat([r, first_of_game(r)]),
    "renamed": lambda r: r.with_columns(
        name=pl.when(pl.col("game_id") == GAME).then(pl.lit("Someone")).otherwise("name")
    ),
    "other team": lambda r: r.with_columns(
        team=pl.when(pl.col("game_id") == GAME).then(pl.lit("NE")).otherwise("team")
    ),
}


@pytest.mark.parametrize("fault", PLAYER_FAULTS)
def test_other_players_lose_only_their_game(repo, save, verify, fault):
    edit_rows(save(), PLAYER_FAULTS[fault])
    commit(repo, SAVED_AT)
    rows, problems = verify()
    assert problems == [f"forecast {SAME_TIME}: {GAME}: its players don't match the lock's"]
    assert set(rows["game_id"]) == {OTHER}


@pytest.mark.parametrize("value", ["101", "-1", "70.5", "", "high"])
def test_forecast_must_be_a_whole_percent(repo, save, verify, value):
    def change(rows):
        text = pl.col("forecast").cast(pl.String)
        return rows.with_columns(
            forecast=pl.when(pl.col("game_id") == GAME).then(pl.lit(value)).otherwise(text)
        )

    edit_rows(save(), change)
    commit(repo, SAVED_AT)
    rows, [problem] = verify()
    assert f"{GAME}: a forecast is not a whole number from 0 to 100" in problem
    assert set(rows["game_id"]) == {OTHER}


def test_locked_game_with_no_saved_forecast(repo, ready, save, verify):
    rows, problems = verify()
    assert not rows.height
    assert problems == [f"forecast: {g} has no saved forecast" for g in sorted((GAME, OTHER))]
    save(OTHER)
    commit(repo, SAVED_AT)
    rows, problems = verify()
    assert problems == [f"forecast: {GAME} has no saved forecast"]
    assert ids_in(rows) == players_in(ready, OTHER)


def test_locked_game_with_no_players_needs_no_forecast(repo, moved, verify):
    before = replace(moved, snaps=moved.snaps.filter(~(OURS & (pl.col("week") >= WEEK))))
    root = repo / "data/locked"
    plan = lock.plan_lock(
        before, 2026, WEEK, SUNDAY_10AM, SUNDAY_2AM, only=frozenset([GAME]), root=root
    )
    lock.write_lock(replace(plan, calls=plan.calls.clear()), root)
    commit(repo, SUNDAY_10AM)
    rows, problems = verify()
    assert (rows.height, problems) == (0, [])


def test_weeks_before_17_are_never_read(monkeypatch, moved, tmp_path):
    monkeypatch.setattr(lock, "_verified_folders", None)
    rows, problems = forecast.read_verified(moved.schedules, 2026, 16, tmp_path, tmp_path)
    assert (rows.height, problems) == (0, [])


def test_shallow_clone_raises_the_usual_error(repo, moved, save, tmp_path_factory):
    save()
    commit(repo, SAVED_AT)
    clone = tmp_path_factory.mktemp("clone") / "repo"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", clone], check=True)
    with pytest.raises(lock.ShallowClone, match="git fetch --unshallow"):
        forecast.read_verified(
            moved.schedules, 2026, WEEK, clone / "data/forecasts", clone / "none"
        )


# Grading, worked out by hand


def graded(*rows):
    names = ("record", "week", "status", "practice", "played", "forecast")
    types = (pl.String, pl.Int64, pl.String, pl.String, pl.Boolean, pl.Int64)
    schema = {"season": pl.Int64, "gsis_id": pl.String} | dict(zip(names, types, strict=True))
    full = [(2026, f"p{i}", *row) for i, row in enumerate(rows)]
    return pl.DataFrame(full, schema=schema, orient="row")


PLAYED = ("locked", 17, "Questionable", "Full", True, 80)
SAT = ("locked", 17, "Questionable", "DNP", False, 50)
DOUBTFUL = ("locked", 17, "Doubtful", "DNP", False, 0)
WAITING = ("locked", 17, "Questionable", "Full", None, 60)
# Neither belongs in the locked line, so their wrong forecasts mustn't move it.
NOT_COUNTED = [
    ("backtest", 17, "Questionable", "Full", True, 0),
    ("locked", 16, "Questionable", "Full", True, None),
]


def test_locked_line_matches_a_hand_count():
    # f1 (0.04 + 0.25 + 0) / 3. By group, 770/982, 451/864 and 3/519: (0.0466 + 0.2725 + 0) / 3.
    # Status alone, 3482/5084: (0.0993 + 0.4691 + 0) / 3. Overall, 3485/5603: 0.9166 / 3.
    result = (
        "  3 players   f1 0.097   past play rate 0.106   status alone 0.189   "
        "one overall rate 0.306"
    )
    rows = [PLAYED, SAT, DOUBTFUL]
    assert forecast.locked_text(graded(*rows, *NOT_COUNTED)) == result
    assert forecast.locked_text(graded(*rows, WAITING, *NOT_COUNTED)) == f"{result}   pending 1"


def test_locked_line_with_nobody_graded():
    assert forecast.locked_text(graded()) == "no graded players yet"
    assert forecast.locked_text(graded(*NOT_COUNTED)) == "no graded players yet"
    assert forecast.locked_text(graded(WAITING)) == "no graded players yet   pending 1"


@pytest.fixture
def given(monkeypatch):
    """Backtest lines for chances given by hand in place of the model's."""

    def go(*rows):
        scored = graded(
            *(("backtest", w, *listing, played, None) for w, *listing, played, _ in rows)
        )
        chances = {f"p{i}": row[-1] for i, row in enumerate(rows)}
        monkeypatch.setattr(forecast, "training_rows", lambda tables, done, model: done)
        monkeypatch.setattr(forecast, "chance", lambda row, model: chances[row["gsis_id"]])
        return forecast.backtest_lines(None, scored)

    return go


FULL, DNP = ("Questionable", "Full"), ("Questionable", "DNP")


def test_backtest_brier_matches_a_hand_count(given):
    lines = given(
        (16, *DNP, False, 0.505), (2, *FULL, True, 0.9), (14, *DNP, False, 0.5),
        (15, *FULL, True, 0.795), (16, *FULL, None, 0.1),
    )  # fmt: skip
    # Weeks 2-14: (0.01 + 0.25) / 2. Week 15: 0.205 squared. Weeks 15+: with 0.505 squared.
    assert lines[:4] == [
        "Forecast f1, from 2022-2025. BACKTEST. Brier score, lower is better:",
        "2026 weeks 2-14     2 players   f1 0.130   past play rate 0.160   status alone 0.284   "
        "one overall rate 0.265",
        "2026 week 15        1 players   f1 0.042   past play rate 0.047   status alone 0.099   "
        "one overall rate 0.143",
        "2026 weeks 15+      2 players   f1 0.149   past play rate 0.160   status alone 0.284   "
        "one overall rate 0.265   pending 1",
    ]


def test_backtest_with_nobody_graded(given):
    assert given((2, *FULL, None, 0.9))[1:] == ["no graded players yet"]
    assert given((2, *FULL, True, 0.9))[2:4] == [
        "2026 week 15      no graded players yet",
        "2026 weeks 15+    no graded players yet",
    ]


def test_calibration_matches_a_hand_count(given):
    rows = [(2, 0.0, False), (3, 0.1, True), (4, 0.2, False), (5, 0.3, True), (6, 0.6, True),
            (7, 0.7, False), (8, 0.79, True), (9, 0.8, True), (10, 0.9, False), (14, 1.0, True),
            (15, 0.5, True)]  # fmt: skip
    *_, title, bands = given(*((week, *FULL, played, c) for week, c, played in rows))
    assert title == (
        "Calibration, 2026 weeks 2-14: forecast, players, average forecast, share who played"
    )
    # A chance on an edge is in the band above it, and 100% is in the last. Week 15 is left out,
    # so 40-60% is empty.
    assert bands.split("   ") == [
        "0-20% 2, 5%, 50%", "20-40% 2, 25%, 50%", "40-60% 0, -, -", "60-80% 3, 70%, 67%",
        "80-90% 1, 80%, 100%", "90-100% 2, 95%, 50%",
    ]  # fmt: skip
