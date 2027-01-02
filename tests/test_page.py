"""The scorecard page: same totals as Python, records kept apart, and usable by everyone."""

import copy
import json
import re
import subprocess
from dataclasses import replace

import polars as pl
import pytest
from conftest import ROOT
from playwright.sync_api import expect
from test_cli import add_null_id, drop_mapping
from test_export import GAME, before_games, export, lock_week
from test_lock import WEEK, plan

from snap_judgment.rules import VERSIONS
from snap_judgment.score import grade, signal, summarize

ERROR = "The scorecard data didn't load"
BACKTEST, LOCKED = "Backtest", "Locked before kickoff"
CALL_TEXT = {"plays": "Plays", "sits": "Sits", "no_call": "No call"}
RESULT_TEXT = {
    "correct": "Correct", "miss": "Missed", "no_call": "No call", "pending": "Pending",
}  # fmt: skip
PRACTICE_TEXT = {
    "Full": "Full", "Limited": "Limited", "DNP": "Did not practice", None: "None listed",
}  # fmt: skip
# City, then nickname. Typed here as well, so a wrong name in the page can't pass.
TEAMS = {
    "ARI": ("Arizona", "Cardinals"),
    "ATL": ("Atlanta", "Falcons"),
    "BAL": ("Baltimore", "Ravens"),
    "BUF": ("Buffalo", "Bills"),
    "CAR": ("Carolina", "Panthers"),
    "CHI": ("Chicago", "Bears"),
    "CIN": ("Cincinnati", "Bengals"),
    "CLE": ("Cleveland", "Browns"),
    "DAL": ("Dallas", "Cowboys"),
    "DEN": ("Denver", "Broncos"),
    "DET": ("Detroit", "Lions"),
    "GB": ("Green Bay", "Packers"),
    "HOU": ("Houston", "Texans"),
    "IND": ("Indianapolis", "Colts"),
    "JAX": ("Jacksonville", "Jaguars"),
    "KC": ("Kansas City", "Chiefs"),
    "LA": ("Los Angeles", "Rams"),
    "LAC": ("Los Angeles", "Chargers"),
    "LV": ("Las Vegas", "Raiders"),
    "MIA": ("Miami", "Dolphins"),
    "MIN": ("Minnesota", "Vikings"),
    "NE": ("New England", "Patriots"),
    "NO": ("New Orleans", "Saints"),
    "NYG": ("New York", "Giants"),
    "NYJ": ("New York", "Jets"),
    "PHI": ("Philadelphia", "Eagles"),
    "PIT": ("Pittsburgh", "Steelers"),
    "SEA": ("Seattle", "Seahawks"),
    "SF": ("San Francisco", "49ers"),
    "TB": ("Tampa Bay", "Buccaneers"),
    "TEN": ("Tennessee", "Titans"),
    "WAS": ("Washington", "Commanders"),
}

# Everything the tests compare, read in one round trip.
READ_PAGE = """() => {
  const text = (id) => document.getElementById(id).innerText.replaceAll('\\u00a0', ' ').trim();
  const ids = ['headlineRecord', 'correctPct', 'correctCount', 'basePct', 'baseCount',
    'calledPct', 'calledCount', 'pendingCount', 'notes', 'signalRecord', 'sheetRecord',
    'shownCount', 'leftOut', 'sheetEmpty', 'pastLabel', 'pastPct', 'pastText', 'pastV1', 'whyV2'];
  return {
    ...Object.fromEntries(ids.map((id) => [id, text(id)])),
    filters: Object.fromEntries([...document.querySelectorAll('#filters button')].map(
      (b) => [b.dataset.filter, Number(b.querySelector('span').textContent.replace(',', ''))])),
    signal: [...document.querySelectorAll('#signalRows tr')].map(
      (tr) => [...tr.cells].map((c) => c.innerText.trim())),
  };
}"""


# Data


@pytest.fixture(scope="session")
def datasets(tables, season, calls, tmp_path_factory):
    """Exports with no locks, both records, only pending locks, and a lock with no players."""

    def repo():
        folder = tmp_path_factory.mktemp("page")
        subprocess.run(["git", "init", "-q", folder], check=True)
        return folder

    # Week 15 in both records: one locked game half loaded, and one of its players left out.
    him = calls.filter(pl.col("game_id") == GAME).row(0, named=True)
    both, pending, empty = repo(), repo(), repo()
    lock_week(drop_mapping(season, him["gsis_id"]), both)
    lock_week(season, pending)
    lock_week(season, empty, calls=plan(season, empty).calls.clear())
    half = tables.snaps.filter((pl.col("game_id") != GAME) | (pl.col("team") == "NO"))
    return {
        "no_locks": export(tables, repo()),
        "both": export(replace(tables, snaps=half), both),
        "pending": export(before_games(tables), pending),
        "empty_lock": export(before_games(tables), empty),
        "left_out": export(add_null_id(tables), repo()),
    }


def frame(data):
    """The exported rows in the shape `summarize` and `signal` read."""
    schema = dict.fromkeys(("record", "status", "practice", *VERSIONS), pl.String)
    schema |= {"week": pl.Int64, "played": pl.Boolean}
    rows = [c | {v: c[v]["call"] for v in VERSIONS} for c in data["calls"]]
    return pl.DataFrame([{k: r[k] for k in schema} for r in rows], schema=schema)


def pct(n, total):
    return f"{(200 * n + total) // (2 * total)}%" if total else "–"


def view_id(record, week=None):
    return f"{record}-{week or 'season'}"


def result(row, version="v2"):
    return "pending" if row["played"] is None else row[version]["grade"]


def key(row):
    return f"{row['game_id']} {row['gsis_id']}"


@pytest.fixture
def open_page(page, server, datasets):
    def go(data, wait="aside"):
        if isinstance(data, str):
            data = datasets[data]
        server.serve_json(data)
        page.goto(server.url)
        page.locator(wait).wait_for()
        return page

    return go


def choose(page, view=None, version=None, filter=None):
    if view:
        page.select_option("#view", view)
    if version:
        page.click(f"[data-version={version}]")
    if filter:
        page.click(f"[data-filter={filter}]")


def show_all(page):
    while page.locator("#more").is_visible():
        page.click("#more")


def team_name(team):
    return " ".join(TEAMS.get(team, (team,)))


def nickname(team):
    return TEAMS.get(team, (team,))[-1]


def matchup(row):
    return f"{nickname(row['team'])} {'vs' if row['home'] else '@'} {nickname(row['opponent'])}"


def card(page, row):
    return page.locator(f'.player[data-key="{key(row)}"]')


# Totals and views


@pytest.mark.parametrize("name", ["no_locks", "both", "pending"])
def test_every_view_matches_python(open_page, datasets, name):
    data, page = datasets[name], open_page(name)
    rows = frame(data)
    weeks = sorted({(-c["week"], c["record"]) for c in data["calls"]})
    expected = [("backtest", None), ("locked", None)] + [(r, -w) for w, r in weeks]
    ids = page.eval_on_selector_all("#view option", "all => all.map(o => o.value)")
    assert ids == [view_id(*v) for v in expected]
    assert page.input_value("#view") == "backtest-season"

    for record, week in expected:
        if record == "locked" and not data["locked_games"]:
            continue
        chosen = rows.filter(pl.col("record") == record)
        other = rows.filter(pl.col("record") != record)
        if week:
            chosen, other = (f.filter(pl.col("week") == week) for f in (chosen, other))
        label = f"{f'Week {week}' if week else 'Season to date'} · "
        label += LOCKED if record == "locked" else BACKTEST
        choose(page, view_id(record, week))
        for version in VERSIONS:
            choose(page, version=version)
            seen, s = page.evaluate(READ_PAGE), summarize(chosen, version)
            assert seen["headlineRecord"] == seen["sheetRecord"] == f"{label} · {version}"
            about = [label] + ["One week is a small sample"] * bool(week)
            if s["pending"]:
                players = "player" if s["pending"] == 1 else "players"
                about.append(f"{s['pending']} pending {players} not counted")
            assert seen["signalRecord"] == ". ".join(about) + "." * (len(about) > 1)
            assert seen["correctPct"] == pct(s["correct"], s["calls"])
            assert seen["basePct"] == pct(s["baseline_correct"], s["calls"])
            assert seen["calledPct"] == pct(s["calls"], s["players"])
            if s["calls"]:
                assert seen["correctCount"] == f"{s['correct']} / {s['calls']} calls"
                assert seen["baseCount"] == f"{s['baseline_correct']} / {s['calls']}"
                assert seen["calledCount"] == f"{s['calls']} / {s['players']} players"
            else:
                assert seen["correctCount"] == "No graded calls yet"
            waiting = f"{s['pending']} pending, not counted" if s["pending"] else ""
            assert seen["pendingCount"] == waiting

            made = chosen.filter(pl.col("played").is_not_null())
            grades = made.select(g=grade(version))["g"].to_list()
            assert seen["filters"] == {
                "all": chosen.height,
                "correct": s["correct"],
                "miss": s["calls"] - s["correct"],
                "no_call": grades.count("no_call"),
                "pending": s["pending"],
            }
            separate = re.search(r"(\d+) players? in the (\w+) record", seen["notes"])
            if other.height:
                assert int(separate[1]) == other.height
                assert separate[2] != record and "counted separately" in seen["notes"]
            else:
                assert separate is None
            assert ("flattering" in seen["notes"]) == (record == "backtest" and week != 15)
            # Said only where something is graded, and in words that hold for any score.
            tie = version == "v2" and s["calls"] > 0
            assert ('v2 always ties "always plays"' in seen["notes"]) == tie
            difference = "Any difference from the baseline comes from Doubtful tags."
            assert (difference in seen["notes"]) == tie
            assert ("percentage points" in seen["notes"]) == (s["calls"] > 0)
            assert "lift" not in seen["notes"]
        assert seen["signal"] == signal_rows(chosen)


def signal_rows(rows):
    """The table as `signal` counts it, with Doubtful players in one row."""
    counted = {(r["status"], r["practice"]): r for r in signal(rows).to_dicts()}
    expected = []
    for status, practices in (
        ("Questionable", ["Full"]), ("Questionable", ["Limited"]), ("Questionable", ["DNP"]),
        ("Questionable", [None]), ("Doubtful", list(PRACTICE_TEXT)),
    ):  # fmt: skip
        same = pl.col("practice").is_in(practices, nulls_equal=True)
        group = rows.filter(same, pl.col("status") == status)
        if not group.height:
            continue
        found = [counted[status, p] for p in practices if (status, p) in counted]
        players, played = (sum(r[k] for r in found) for k in ("players", "played"))
        practice = "Any" if status == "Doubtful" else PRACTICE_TEXT[practices[0]]
        versions = [CALL_TEXT[group[v][0]] for v in VERSIONS]
        expected.append([status, practice, str(players), pct(played, players), "", *versions])
    return expected


def test_published_numbers(open_page):
    page = open_page("no_locks")
    seen = page.evaluate(READ_PAGE)
    assert [seen[k] for k in ("correctPct", "correctCount", "basePct", "baseCount")] == [
        "87%", "249 / 285 calls", "67%", "191 / 285",
    ]  # fmt: skip
    assert (seen["calledPct"], seen["calledCount"]) == ("30%", "285 / 966 players")
    assert seen["pastLabel"] == "2022–2025 · Backtest on final injury reports"
    assert seen["pastPct"] == "86%"
    assert "(1,286 / 1,501), against 51%" in seen["pastText"]
    assert seen["pastV1"] == "v1: 72% (1,699 / 2,365), against 52%"
    assert "weeks 2–14, 61 of 117 (52%) played, so v1 was right on 48%" in seen["whyV2"]

    choose(page, "backtest-15")
    later = page.evaluate(READ_PAGE)
    assert [later[k] for k in ("correctPct", "correctCount", "basePct", "baseCount")] == [
        "73%", "16 / 22 calls", "59%", "13 / 22",
    ]  # fmt: skip
    assert (later["calledPct"], later["calledCount"]) == ("29%", "22 / 75 players")
    for fixed in ("pastPct", "pastText", "pastV1", "whyV2"):
        assert later[fixed] == seen[fixed]


# The page shows the data and does not grade


def test_changed_data_changes_the_page(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    row = next(c for c in data["calls"] if c["week"] == 15 and c["v2"]["grade"] == "correct")
    row["v2"]["grade"] = "miss"
    row["name"] = "<img src=x onerror=alert(1)>"
    data["past"]["v2"] |= {"calls": 1000, "correct": 420, "baseline_correct": 310}
    data["past"]["seasons"] = [2031, 2034]
    data["season"], data["data_date"], data["tuned_weeks"] = 2035, "2035-10-02", [3, 5]
    page = open_page(data)
    body = page.locator("body").inner_text().replace("\u00a0", " ")
    assert "42%\nof v2 calls correct (420 / 1,000), against 31%" in body
    assert "Real 2035 data" in body and "Oct 2, 2035" in body and "2031–2034" in body
    assert "chosen on weeks 3–5" in body and "backtest of weeks 3–5" in body
    assert not re.search(r"2–14|Dec 23|202[2-6]", body)

    assert page.evaluate(READ_PAGE)["correctCount"] == "248 / 285 calls"
    choose(page, "backtest-15", filter="miss")
    changed = card(page, row)
    expect(changed.locator(".tag")).to_have_text("Missed")
    expect(changed.locator("h3")).to_have_text(row["name"])


# Closes an attribute or a tag first, so it would run wherever it landed unescaped.
SCRIPT = "\"'><img src=x onerror=window.ran=1>"


def leaf_paths(value, path=()):
    """Where every single value is. Calls share one entry for each field."""
    if isinstance(value, dict):
        return {p for k, v in value.items() for p in leaf_paths(v, (*path, k))}
    if isinstance(value, list):
        each = [leaf_paths(v, (*path, "*" if isinstance(v, dict) else i)) for i, v in
                enumerate(value)]  # fmt: skip
        return set().union(*each)
    return {path}


def put(value, path, new):
    """Set one value, or the same field in every item of a list."""
    first, *rest = path
    for target in value if first == "*" else [value]:
        if first == "*":
            put(target, rest, new)
        elif rest:
            put(target[first], rest, new)
        else:
            target[first] = new


@pytest.fixture(scope="module")
def every_field(datasets):
    """A few calls of every kind in both records, with every field filled in and shown."""
    data = copy.deepcopy(datasets["both"])
    kinds = {}
    for c in data["calls"]:
        kinds.setdefault((c["record"], c["week"] == 15, c["status"], c["practice"]), c)
    data["calls"] = list(kinds.values())
    for c in data["calls"]:
        c |= {"forecast": 43, "play_rate": 57, "injury": c["injury"] or "Knee", "played": True}
        c |= {f"{part}_snaps": 9 for part in ("offense", "defense", "st")}
        c |= {"snaps": 27, "offense_pct": 31, "defense_pct": 32}
        for version in VERSIONS:
            c[version]["grade"] = "correct"
    assert data["left_out"] and data["locked_games"]
    return data


def assert_no_script_runs(page):
    """Draw every view, version and card, and look for the image the script hangs on."""
    shown = ""
    for view in page.eval_on_selector_all(
        "#view option:not(:disabled)", "all => all.map(o => o.value)"
    ):
        choose(page, view)
        for version in VERSIONS:
            choose(page, version=version)
            show_all(page)
            page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
            shown += page.locator("body").inner_text()
            # The page has no images of its own, so this can't miss a slow one.
            assert page.locator("img, [onerror]").count() == 0
    assert page.evaluate("window.ran") is None
    return shown


def test_script_in_any_field_of_every_call_is_only_text(open_page, every_field):
    visible = {
        "name", "position", "team", "opponent", "status", "injury", "week", "last_week",
        "last_snaps", "play_rate", "forecast", "offense_pct", "defense_pct", "st_snaps",
    }  # fmt: skip
    paths = leaf_paths(every_field["calls"])
    fields = {path[1:] for path in paths}
    assert {(f,) for f in visible} | {(v, k) for v in VERSIONS for k in ("call", "grade")} <= fields
    for field in sorted(fields):
        data = copy.deepcopy(every_field)
        put(data["calls"], ("*", *field), SCRIPT)
        shown = assert_no_script_runs(open_page(data))
        if field[0] in visible or field[-1] == "call":
            assert SCRIPT in shown, field


def test_script_anywhere_else_in_the_data_is_only_text(page, server, every_field):
    rest = {k: v for k, v in every_field.items() if k != "calls"}
    paths = [[p] for p in sorted(leaf_paths(rest), key=str)]
    # The note about the tuned weeks needs a call in them, so those change together.
    tuned = [("tuned_weeks", 0), ("tuned_weeks", 1)]
    paths.append([*tuned, ("calls", "*", "week")])
    paths.append([p for p in leaf_paths(every_field) if p[0] not in ("schema", "rule_version")])
    for together in paths:
        data = copy.deepcopy(every_field)
        for path in together:
            put(data, path, SCRIPT)
        server.serve_json(data)
        page.goto(server.url)
        # Some of these leave nothing to show, and then the page says so.
        page.locator(f'aside:visible, #status:has-text("{ERROR}")').wait_for()
        if page.locator("aside").is_visible():
            shown = assert_no_script_runs(page)
            if together[:2] == tuned:
                assert f"v2 was chosen on week {SCRIPT}" in shown
        else:
            assert page.locator("img, [onerror]").count() == 0
            assert page.evaluate("window.ran") is None


def test_changed_call_is_shown(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    for c in data["calls"]:
        if c["status"] == "Doubtful":
            c["v2"]["call"] = "plays"
    page = open_page(data)
    assert page.evaluate(READ_PAGE)["signal"][-1][-2:] == ["Sits", "Plays"]


def test_why_v2_claims_only_what_the_numbers_show(open_page, datasets):
    worse = "It did worse than the baseline on that group"
    assert worse in open_page("no_locks").evaluate(READ_PAGE)["whyV2"]
    data = copy.deepcopy(datasets["no_locks"])
    for c in data["calls"]:
        if c["practice"] == "DNP" and c["status"] == "Questionable":
            c["played"], c["v1"]["grade"] = False, "correct"
    seen = open_page(data).evaluate(READ_PAGE)["whyV2"]
    assert "0 of 117 (0%) played, so v1 was right on 100%. v2 makes no call there." in seen
    assert worse not in seen


def test_no_calls_at_all(open_page, datasets):
    page = open_page(datasets["no_locks"] | {"calls": []})
    expect(page.locator("#badge")).to_have_text("Real 2026 data · as of Dec 23, 2026")
    assert not re.search("infinity|nan|undefined", page.locator("body").inner_text(), re.I)


# Call sheet


@pytest.mark.parametrize("version", VERSIONS)
def test_filters_show_the_right_cards_to_the_last_one(open_page, datasets, version):
    page = open_page("both")
    choose(page, "locked-15", version)
    rows = [c for c in datasets["both"]["calls"] if c["record"] == "locked"]
    assert {result(r, version) for r in rows} == {"correct", "miss", "no_call", "pending"}
    for name in ("all", "correct", "miss", "no_call", "pending"):
        choose(page, filter=name)
        show_all(page)
        wanted = [r for r in rows if name in ("all", result(r, version))]
        shown = page.eval_on_selector_all(
            ".player",
            "all => all.map(c => [c.dataset.key, c.querySelector('.tag').textContent,"
            " c.querySelector('dd').textContent])",
        )
        assert sorted(shown) == sorted(
            [key(r), RESULT_TEXT[result(r, version)], CALL_TEXT[r[version]["call"]]] for r in wanted
        )


def test_show_more_keeps_open_cards_and_reaches_the_end(open_page):
    page = open_page("no_locks")
    choose(page, "backtest-15")
    expect(page.locator(".player")).to_have_count(24)
    expect(page.locator("#shownCount")).to_have_text("24 of 75 players shown")
    page.locator("summary").first.click()
    page.click("#more")
    expect(page.locator(".player").nth(24).locator("summary")).to_be_focused()
    show_all(page)
    expect(page.locator(".player")).to_have_count(75)
    expect(page.locator("#shownCount")).to_have_text("75 of 75 players shown")
    expect(page.locator("details[open]")).to_have_count(1)
    keys = page.eval_on_selector_all(".player", "all => all.map(c => c.dataset.key)")
    assert len(set(keys)) == 75


@pytest.mark.parametrize("name, view", [("no_locks", "backtest-season"), ("both", "locked-15")])
def test_players_with_a_call_come_first_in_each_week(open_page, datasets, name, view):
    record = view.partition("-")[0]
    rows = [c for c in datasets[name]["calls"] if c["record"] == record]
    page, orders = open_page(name), []
    choose(page, view)
    for version in ("v2", "v1", "v2"):
        choose(page, version=version)
        # Stable sorts, so rows that tie keep the order of the JSON.
        wanted = sorted(rows, key=lambda c: c["team"])
        wanted.sort(key=lambda c: (-c["week"], c[version]["call"] == "no_call"))
        wanted = [key(c) for c in wanted]
        keys = "all => all.map(c => c.dataset.key)"
        assert page.eval_on_selector_all(".player", keys) == wanted[:24]
        show_all(page)
        assert page.eval_on_selector_all(".player", keys) == wanted
        orders.append(wanted)
    assert orders[0] == orders[2] != orders[1]
    if name == "both":
        assert any(c["played"] is None and c["v2"]["call"] != "no_call" for c in rows)


def actual(row):
    if row["played"] is None:
        return ["Pending"]
    if not row["played"]:
        return ["Did not play"]
    snaps = row["st_snaps"]
    return (
        [f"Offense {row['offense_pct']}%"] * bool(row["offense_snaps"])
        + [f"Defense {row['defense_pct']}%"] * bool(row["defense_snaps"])
        + [f"Special teams {snaps} snap{'s' * (snaps != 1)}"] * bool(snaps)
    )


def test_card_text(open_page, datasets):
    rows = [c for c in datasets["both"]["calls"] if c["week"] == 15]
    kinds = {
        "home": lambda c: c["home"],
        "away": lambda c: not c["home"],
        "special teams only": lambda c: c["snaps"] and c["snaps"] == c["st_snaps"],
        "two kinds": lambda c: c["offense_snaps"] and c["st_snaps"],
        "did not play": lambda c: c["played"] is False,
        "pending": lambda c: c["played"] is None,
    }
    page = open_page("both")
    for kind, matches in kinds.items():
        row = next((c for c in rows if matches(c)), None)
        assert row, kind
        choose(page, view_id(row["record"], 15))
        show_all(page)
        shown = card(page, row)
        shown.locator("summary").click()
        text = shown.inner_text()
        assert f"{row['position']} · {matchup(row)} · Week 15" in text
        assert shown.locator("dl div").nth(1).locator("dd").all_inner_texts() == actual(row)
        snaps = f"{row['last_snaps']} snap{'s' * (row['last_snaps'] != 1)}"
        assert f"Last game: Week {row['last_week']}, {snaps}" in text
        assert f"Last practice: {PRACTICE_TEXT[row['practice']]}" in text


@pytest.mark.parametrize("record", ["locked", "backtest"])
def test_past_play_rate_comes_from_the_data(open_page, datasets, record):
    data = copy.deepcopy(datasets["both"])
    rows = [c for c in data["calls"] if (c["record"], c["week"]) == (record, 15)]
    # Rates no listing really has, so a page that worked them out would differ.
    rows[0]["play_rate"], rows[1]["play_rate"], rows[2]["play_rate"] = 43, 0, None
    del rows[3]["play_rate"]
    page = open_page(data)
    choose(page, view_id(record, 15))
    show_all(page)
    for row, percent in zip(rows, ("43%", "0%", None, None), strict=False):
        text = card(page, row).text_content()
        if percent is None:
            assert "Past play rate" not in text
        else:
            shown = card(page, row).get_by_text(f"Past play rate: {percent}", exact=True)
            expect(shown).to_be_visible()
            assert text.index("Called") < text.index("Past play rate") < text.index("Evidence")


def test_past_play_rate_is_explained(open_page):
    line = open_page("no_locks").locator("#method p", has_text="Past play rate:")
    expect(line).to_have_text(
        "Past play rate: how often Questionable players with the same last practice status, or all "
        "Doubtful players, played in past seasons. It is history for similar listings, not a "
        "forecast about this injury."
    )


@pytest.mark.parametrize("record", ["locked", "backtest"])
def test_forecast_comes_from_the_data(open_page, datasets, record):
    data = copy.deepcopy(datasets["both"])
    rows = [c for c in data["calls"] if (c["record"], c["week"]) == (record, 15)]
    # Numbers set by hand, so a page that worked a forecast out would differ.
    rows[0]["forecast"], rows[1]["forecast"], rows[2]["forecast"] = 43, 0, None
    del rows[3]["forecast"]
    page = open_page(data)
    choose(page, view_id(record, 15))

    def check(row, percent):
        text = card(page, row).text_content()
        if percent is None:
            assert "Forecast" not in text
            return
        line = f"Forecast: {percent}% chance he plays"
        expect(card(page, row).get_by_text(line, exact=True)).to_be_visible()
        if row.get("play_rate") is not None:
            assert text.index("Past play rate") < text.index("Forecast") < text.index("Evidence")

    show_all(page)
    percents = (43, 0, None, None)
    for row, percent in zip(rows, percents, strict=False):
        check(row, percent)
    # The line belongs to the card, so choosing its team or game keeps it.
    for row, percent in zip(rows, percents, strict=False):
        for dropdown, value in (("#team", row["team"]), ("#game", row["game_id"])):
            page.select_option(dropdown, value)
            show_all(page)
            check(row, percent)


def test_forecast_is_explained(open_page):
    line = open_page("no_locks").locator("#method p", has_text="Forecast:")
    expect(line).to_have_text(
        "Forecast: the chance he takes a snap, from a model of past seasons. It uses his listing, "
        "position and injury, and his and his team's earlier games. It can't see late news or the "
        "inactive list, so treat it as a guide. On locked games it appears only if it was "
        "committed before kickoff. On backtest games it was calculated afterwards."
    )


def test_one_snap_and_both_sides_of_the_ball(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    row = max(data["calls"], key=lambda c: (c["week"], c["team"] == "ARI"))
    row |= {
        "played": True, "last_snaps": 1, "offense_snaps": 60, "offense_pct": 86,
        "defense_snaps": 1, "defense_pct": 0, "st_snaps": 1,
    }  # fmt: skip
    page = open_page(data)
    choose(page, "backtest-15")
    lines = card(page, row).locator("dl div").nth(1).locator("dd").all_inner_texts()
    assert lines == ["Offense 86%", "Defense under 1%", "Special teams 1 snap"]
    card(page, row).locator("summary").click()
    assert re.search(r"Week \d+, 1 snap$", card(page, row).inner_text(), re.M)


def test_player_with_two_games_in_a_week_has_two_cards(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    row = data["calls"][-1]
    twin = copy.deepcopy(row) | {"game_id": GAME, "team": "NO"}
    data["calls"].append(twin)
    page = open_page(data)
    choose(page, "backtest-15")
    show_all(page)
    for one in (row, twin):
        expect(card(page, one)).to_have_count(1)


def test_left_out_players_are_named_in_their_own_view(open_page, datasets):
    page = open_page("both")
    [lost] = datasets["both"]["left_out"]
    expect(page.locator("#leftOut")).to_be_hidden()
    for view in ("locked-season", "locked-15"):
        choose(page, view)
        expect(page.locator("#leftOut")).to_be_visible()
        assert page.evaluate(READ_PAGE)["leftOut"] == (
            f"1 player not graded: {lost['name']}, {nickname(lost['team'])}, week {WEEK} "
            "(no snap-count ID)."
        )
    choose(page, "backtest-15")
    expect(page.locator("#leftOut")).to_be_hidden()

    page = open_page("left_out")
    choose(page, "backtest-15")
    expect(page.locator("#leftOut")).to_contain_text(
        "not graded: unnamed player (NO), Saints, week 15"
    )


# States


@pytest.mark.parametrize("problem", ["missing", "broken", "html", "schema", "null", "incomplete"])
def test_unusable_data_shows_a_message_and_no_results(page, server, datasets, problem):
    server.body = {
        "missing": None,
        "broken": b'{"schema": 1, "calls": [',
        "html": b"<!doctype html><p>Not found</p>",
        "schema": json.dumps(datasets["no_locks"] | {"schema": 2}).encode(),
        "null": b"null",
        "incomplete": b'{"schema": 1}',
    }[problem]
    page.goto(server.url)
    expect(page.locator("#status")).to_contain_text(ERROR)
    for hidden in ("aside", "#groups", "#calls", "#badge"):
        expect(page.locator(hidden)).to_be_hidden()
    text = page.locator("body").inner_text()
    assert "%" not in text and "Loading" not in text
    expect(page.locator("#method")).to_be_visible()


def test_loading(page, server, datasets):
    server.serve_json(datasets["no_locks"])
    held = []
    page.route("**/data/scorecard.json", lambda route: held.append(route))
    with page.expect_request("**/data/scorecard.json"):
        page.goto(server.url)
    expect(page.locator("#status")).to_have_text("Loading the scorecard…")
    expect(page.locator("aside")).to_be_hidden()
    held[0].continue_()
    expect(page.locator("aside")).to_be_visible()
    expect(page.locator("#status")).to_be_hidden()


def test_no_locks_yet(open_page):
    page = open_page("no_locks")
    option = page.locator("#view option[value=locked-season]")
    assert option.text_content() == "Season to date · Locked before kickoff (no games yet)"
    assert option.is_disabled()


def test_locked_week_with_no_players(open_page):
    page = open_page("empty_lock")
    choose(page, "locked-15")
    seen = page.evaluate(READ_PAGE)
    assert seen["correctPct"] == seen["basePct"] == seen["calledPct"] == "–"
    assert seen["correctCount"] == "No graded calls yet"
    assert "there are no calls to show" in seen["sheetEmpty"]
    expect(page.locator("#signalEmpty")).to_be_visible()
    expect(page.locator("#signal")).to_be_hidden()
    assert "0%" not in page.locator("aside").inner_text()
    expect(page.locator("#notes")).to_be_hidden()


def test_other_record_with_no_players_is_not_mentioned(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    data["locked_games"] = [{"week": WEEK, "game_id": GAME}]
    page = open_page(data)
    for view in ("backtest-season", "backtest-15"):
        choose(page, view)
        assert "counted separately" not in page.evaluate(READ_PAGE)["notes"]
    choose(page, "locked-15")
    assert "75 players in the backtest record" in page.evaluate(READ_PAGE)["notes"]


def test_empty_filter(open_page):
    page = open_page("no_locks")
    choose(page, filter="pending")
    expect(page.locator("#sheetEmpty")).to_have_text("No pending players in this view.")
    expect(page.locator(".player")).to_have_count(0)
    choose(page, filter="all")
    expect(page.locator("#sheetEmpty")).to_be_hidden()


# Phone, keyboard and color


@pytest.mark.parametrize("width", [320, 360, 375, 390, 1280])
@pytest.mark.parametrize("name", ["no_locks", "both", "pending"])
def test_nothing_leaves_the_screen(open_page, page, width, name):
    page.set_viewport_size({"width": width, "height": 844})
    open_page(name)
    for view in page.eval_on_selector_all(
        "#view option:not(:disabled)", "all => all.slice(0, 4).map(o => o.value)"
    ):
        choose(page, view)
        page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        outside = page.evaluate(
            """() => [...document.querySelectorAll('body *')].filter((e) => {
              const box = e.getBoundingClientRect();
              return box.width && (box.left < 0 || box.right > innerWidth);
            }).map((e) => e.outerHTML.slice(0, 80))"""
        )
        assert outside == []
        # The big past-season number must not run into the words beside it.
        assert page.evaluate(
            """() => { const n = document.createRange(); n.selectNodeContents(pastPct);
              return n.getBoundingClientRect().right <= pastText.getBoundingClientRect().left; }"""
        )
        # The table stays inside the page margins, level with the text above it.
        table, text = (page.locator(s).bounding_box() for s in ("#signal", "#signalRecord"))
        assert table["x"] >= text["x"]
        assert table["x"] + table["width"] <= text["x"] + text["width"] + 0.5
        # Some room to spare, because system fonts differ in width between phones.
        narrowest = page.locator("#signal").evaluate(
            """(t) => { t.style.width = 'min-content'; const { width } = t.getBoundingClientRect();
              t.style.width = ''; return width; }"""
        )
        assert narrowest <= text["width"] - 8
        rows = page.locator("#signal tr").all()
        assert len(rows) > 1
        for row in rows:
            for cell in row.locator("th, td").all()[-2:]:
                box = cell.bounding_box()
                assert 0 <= box["x"] and box["x"] + box["width"] <= width
                # Text wider than its cell would spill without moving the cell.
                assert cell.evaluate("c => c.scrollWidth <= c.clientWidth")
    if width < 700:
        assert "Did not practice" in page.locator("#signalRows").inner_text()


def test_keyboard_alone(open_page):
    page = open_page("both")

    def tab_to(selector):
        for _ in range(60):
            page.keyboard.press("Tab")
            if page.evaluate("s => document.activeElement.matches(s)", selector):
                return
        raise AssertionError(f"Tab never reached {selector}")

    tab_to("#view")
    page.keyboard.press("ArrowDown")
    assert page.input_value("#view") == "locked-season"
    expect(page.locator("#view")).to_be_focused()
    expect(page.locator("#headlineRecord")).to_contain_text(LOCKED)
    expect(page.locator("#announce")).to_contain_text("Locked before kickoff, v2:")

    tab_to("[data-version=v1]")
    page.keyboard.press("Enter")
    expect(page.locator("[data-version=v1]")).to_be_focused()
    expect(page.locator("[data-version=v1]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-version=v2]")).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#announce")).to_contain_text("Locked before kickoff, v1:")
    expect(page.get_by_role("group", name="Rule version")).to_be_visible()

    tab_to("[data-filter=miss]")
    page.keyboard.press("Space")
    expect(page.locator("[data-filter=miss]")).to_be_focused()
    expect(page.locator("[data-filter=miss]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#announce")).to_contain_text("Missed")
    assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") == "solid"

    tab_to("summary")
    page.keyboard.press("Enter")
    expect(page.locator("details[open]")).to_have_count(1)
    expect(page.locator("summary").first).to_be_focused()


CONTRAST = """() => {
  const parts = (color) => color.match(/[\\d.]+/g).map(Number);
  const light = (color) => {
    const [r, g, b] = parts(color).slice(0, 3).map((c) => {
      c /= 255;
      return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const behind = (e) => {
    const color = getComputedStyle(e).backgroundColor;
    return (parts(color)[3] ?? 1) === 0 ? behind(e.parentElement) : color;
  };
  const found = [];
  for (const e of document.querySelectorAll('body *')) {
    const hasText = [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim());
    if (!hasText || !e.checkVisibility() || e.matches('option')) continue;
    const [a, b] = [light(getComputedStyle(e).color), light(behind(e))];
    found.push([(Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05), e.outerHTML.slice(0, 80)]);
  }
  return found;
}"""


def test_colors_follow_the_system_and_stay_readable(open_page, page):
    backgrounds = set()
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        open_page("both")
        choose(page, "locked-15")
        page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
        show_all(page)
        tags = page.eval_on_selector_all(".player .tag", "all => all.map(t => t.textContent)")
        assert set(tags) == set(RESULT_TEXT.values())
        backgrounds.add(page.evaluate("getComputedStyle(document.body).backgroundColor"))
        found = page.evaluate(CONTRAST)
        assert len(found) > 100
        assert [f for f in found if f[0] < 4.5] == []
    assert len(backgrounds) == 2


# Clean, self-contained and correctly worded


def test_no_errors_outside_requests_or_replaced_wording(open_page, page, server):
    problems, requests = [], []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    open_page("both")
    text = ""
    for view in ("backtest-season", "backtest-15", "locked-15"):
        for version in VERSIONS:
            choose(page, view, version, "all")
            show_all(page) if view != "backtest-season" else page.click("#more")
            page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
            text += page.locator("body").inner_text()
    assert problems == []
    assert all(url.startswith((server.url, "data:")) for url in requests)

    text += "".join((ROOT / "web" / f).read_text() for f in ("index.html", "app.js", "styles.css"))
    text = " ".join(text.split()).lower()
    for phrase in (
        "agent correct", "an agent that", "claude:search", "played the week before",
        "previous game", "dragged", "late scratch", "practice rest", "for veterans",
        "likely", "every questionable or doubtful", "only locked weeks",
        "not on the report", "tester", "freeze the evidence",
    ):  # fmt: skip
        assert phrase not in text
    assert not re.search(r"\d+ snaps? · \d+%", text)
    for wanted in (
        "calls correct", "took a snap earlier this season", "can't prove what was known",
        "only locked games can",
        "built with a planner, builder and reviewer in claude code", "cc by 4.0",
        "non-commercial; no betting features",
    ):  # fmt: skip
        assert wanted in text


def test_page_has_its_security_policy(open_page):
    page = open_page("no_locks")
    # A policy in the page covers only what comes after it, so it goes first.
    first = page.eval_on_selector_all("head > *", "all => all.slice(0, 3).map(e => e.outerHTML)")
    assert first[0] == '<meta charset="utf-8">'
    assert 'http-equiv="Content-Security-Policy"' in first[1]
    assert first[2] == '<meta name="referrer" content="no-referrer">'
    policy = page.locator("meta[http-equiv=Content-Security-Policy]").get_attribute("content")
    assert dict(rule.split(" ", 1) for rule in policy.split("; ")) == {
        "default-src": "'none'", "script-src": "'self'", "style-src": "'self'",
        "connect-src": "'self'", "img-src": "data:", "base-uri": "'none'",
        "form-action": "'none'",
    }  # fmt: skip


def test_policy_blocks_inline_scripts_and_styles(open_page):
    page = open_page("no_locks")
    blocked = page.evaluate(
        """async () => {
          const found = [];
          document.addEventListener('securitypolicyviolation',
            (e) => found.push(e.effectiveDirective));
          const script = document.createElement('script');
          script.textContent = 'window.ran = 1';
          document.body.append(script);
          document.body.insertAdjacentHTML('beforeend',
            '<img src="data:," onerror="window.ran = 1"><i style="width:1%"></i>');
          const { width } = document.body.lastElementChild.style;
          await new Promise((done) => { setTimeout(done, 300); });
          return { found: found.sort(), ran: window.ran ?? null, width };
        }"""
    )
    assert blocked == {
        "found": ["script-src-attr", "script-src-elem", "style-src-attr"], "ran": None, "width": "",
    }  # fmt: skip


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [1280, 390, 360])
def test_page_works_under_its_own_policy(open_page, page, datasets, width, scheme):
    problems = []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.set_viewport_size({"width": width, "height": 844})
    page.emulate_media(color_scheme=scheme)
    open_page("both")
    rows = frame(datasets["both"])
    for view, record, week in (
        ("backtest-season", "backtest", None), ("backtest-15", "backtest", 15),
        ("locked-15", "locked", 15),
    ):  # fmt: skip
        choose(page, view, "v1")
        choose(page, version="v2")
        show_all(page) if week else page.click("#more")
        page.evaluate("document.querySelectorAll('details').forEach(d => { d.open = true; })")
        chosen = rows.filter(pl.col("record") == record, pl.col("week") == (week or pl.col("week")))
        expected = []
        for status, practice in (
            ("Questionable", "Full"), ("Questionable", "Limited"), ("Questionable", "DNP"),
            ("Questionable", None), ("Doubtful", ...),
        ):  # fmt: skip
            group = chosen.filter(pl.col("status") == status)
            if practice is not ...:
                group = group.filter(pl.col("practice").eq_missing(practice))
            if group.height:
                expected.append(100 * (group["played"].mean() or 0))
        meters = page.locator(".meter i")
        styles = meters.evaluate_all("all => all.map(i => parseFloat(i.style.width))")
        assert styles == pytest.approx(expected, abs=0.001)
        if width == 1280:
            # Phones hide this column, so there is a drawn width only here.
            drawn = meters.evaluate_all(
                "all => all.map(i => 100 * i.getBoundingClientRect().width "
                "/ i.parentElement.getBoundingClientRect().width)"
            )
            assert drawn == pytest.approx(expected, abs=0.1)
        else:
            assert not meters.first.is_visible()
    assert problems == []


def test_committed_data_loads(page, server):
    server.body = (ROOT / "web/data/scorecard.json").read_bytes()
    page.goto(server.url)
    expect(page.locator("aside")).to_be_visible()
    expect(page.locator("#status")).to_be_hidden()
    expect(page.locator(".player").first).to_be_visible()


# Team and game dropdowns

OPTIONS = "all => all.map(o => o.text)"
KEYS = "all => all.map(c => c.dataset.key)"
HERE = "No Questionable or Doubtful player here took a snap earlier this season, "
IN_THESE_GAMES = HERE.replace("here", "in these games")
NO_CALLS = "so there are no calls to show."


def teams_of(game_id):
    return game_id.split("_")[-2:]


def game_text(game_id):
    return " @ ".join(map(nickname, teams_of(game_id)))


def views_of(data):
    """Each view's record, week, player rows and game IDs."""
    locked = [g | {"record": "locked"} for g in data["locked_games"]]
    items = data["calls"] + data["left_out"] + locked
    for record in ("backtest", "locked"):
        mine = [i for i in items if i["record"] == record]
        for week in [None, *sorted({i["week"] for i in mine})] if mine else []:
            rows, inside = (
                [i for i in group if i["record"] == record and week in (None, i["week"])]
                for group in (data["calls"], mine)
            )
            yield record, week, rows, {i["game_id"] for i in inside}


def in_page_order(rows, version="v2"):
    rows = sorted(rows, key=lambda c: c["team"])
    return sorted(rows, key=lambda c: (-c["week"], c[version]["call"] == "no_call"))


def scores(page):
    return [page.locator(s).inner_text() for s in ("aside", "#groups")]


def assert_sheet_shows(page, rows, version="v2"):
    """The counts, the number shown and every card, for all results."""
    seen, total = page.evaluate(READ_PAGE), len(rows)
    results = [result(r, version) for r in rows]
    assert seen["filters"] == {"all": total} | {name: results.count(name) for name in RESULT_TEXT}
    players = f"{total} player{'s' * (total != 1)} shown"
    assert seen["shownCount"] == f"{min(24, total)} of {players}"
    assert page.locator(".player").count() == min(24, total)
    show_all(page)
    assert page.locator("#shownCount").inner_text() == f"{total} of {players}"
    assert page.eval_on_selector_all(".player", KEYS) == [
        key(r) for r in in_page_order(rows, version)
    ]


@pytest.mark.parametrize("name", ["both", "empty_lock"])
def test_each_game_and_team_shows_its_own_players(open_page, datasets, name):
    page, seen = open_page(name), set()
    for record, week, rows, games in views_of(datasets[name]):
        choose(page, view_id(record, week))
        seen.add((record, week is None))
        teams = sorted({t for g in games for t in teams_of(g)}, key=team_name)
        texts = ["All teams", *map(team_name, teams)]
        assert page.eval_on_selector_all("#team option", OPTIONS) == texts
        label = page.locator("#headlineRecord").inner_text()
        if week is None:
            assert page.eval_on_selector_all("#game option", OPTIONS) == ["Pick a week first"]
            expect(page.locator("#game")).to_be_disabled()
            for team in teams:
                page.select_option("#team", team)
                assert page.locator("#sheetRecord").inner_text() == f"{label} · {nickname(team)}"
                assert_sheet_shows(page, [r for r in rows if r["team"] == team])
        else:
            expect(page.locator("#game")).to_be_enabled()
            texts = sorted(map(game_text, games))
            assert page.eval_on_selector_all("#game option", OPTIONS) == ["All games", *texts]
            for game in games:
                page.select_option("#game", game)
                assert page.locator("#sheetRecord").inner_text() == f"{label} · {game_text(game)}"
                assert_sheet_shows(page, [r for r in rows if r["game_id"] == game])
    assert len(seen) == 4


@pytest.mark.parametrize("version", VERSIONS)
def test_buttons_and_show_more_follow_the_team(open_page, datasets, version):
    page = open_page("both")
    choose(page, version=version)
    rows = [c for c in datasets["both"]["calls"] if c["record"] == "backtest"]
    by_team = {t: [r for r in rows if r["team"] == t] for t in {r["team"] for r in rows}}
    long = [t for t in sorted(by_team) if len(by_team[t]) > 24][:2]
    assert len(long) == 2
    # The second team starts again from 24 after the first one was opened to the end.
    for team in long:
        page.select_option("#team", team)
        assert_sheet_shows(page, by_team[team], version)
    for name in RESULT_TEXT:
        choose(page, filter=name)
        show_all(page)
        assert page.input_value("#team") == team
        wanted = [r for r in by_team[team] if result(r, version) == name]
        assert page.eval_on_selector_all(".player", KEYS) == [
            key(r) for r in in_page_order(wanted, version)
        ]
    # A result button in use still applies to the next team.
    choose(page, filter="no_call")
    page.select_option("#team", long[0])
    show_all(page)
    wanted = [r for r in by_team[long[0]] if result(r, version) == "no_call"]
    assert sorted(page.eval_on_selector_all(".player", KEYS)) == sorted(map(key, wanted))


def test_scores_ignore_the_team_and_game(open_page, datasets):
    page = open_page("both")
    line = "View also changes the scores above. Team and Game change only the cards below."
    expect(page.get_by_text(line, exact=True)).to_be_visible()
    for record, week, _, games in views_of(datasets["both"]):
        if week not in (None, WEEK):
            continue
        for version in VERSIONS:
            choose(page, view_id(record, week), version, "all")
            page.select_option("#team", "")
            before = scores(page)
            game = min(games)
            picks = [("#team", teams_of(game)[0])] + [("#game", game)] * (week is not None)
            for select, value in picks:
                page.select_option(select, value)
                assert scores(page) == before
                choose(page, filter="no_call")
                assert scores(page) == before
                # Redrawing everything with the choice still set must not filter them either.
                for other in (*(v for v in VERSIONS if v != version), version):
                    choose(page, version=other)
                assert page.input_value(select) == value
                assert scores(page) == before


def test_choices_reset_each_other_and_follow_the_view(open_page, datasets):
    page = open_page("both")
    views = {(r, w): games for r, w, _, games in views_of(datasets["both"])}
    game = min(views["backtest", WEEK])
    away, home = teams_of(game)
    here = [t for g in views["backtest", WEEK] for t in teams_of(g)]
    playing = {w: {t for g in games for t in teams_of(g)} for (r, w), games in views.items() if w}
    gone, week = next((t, w) for w in playing for t in here if t not in playing[w])

    def chosen():
        return page.input_value("#team"), page.input_value("#game")

    choose(page, "backtest-15")
    assert chosen() == ("", "")
    page.select_option("#team", home)
    page.select_option("#game", game)
    assert chosen() == ("", game)
    page.select_option("#team", away)
    assert chosen() == (away, "")

    page.select_option("#game", game)
    choose(page, version="v1", filter="no_call")
    assert chosen() == ("", game)
    choose(page, "backtest-season", version="v2", filter="all")
    assert chosen() == ("", "")
    assert page.locator("#sheetRecord").inner_text() == page.locator("#headlineRecord").inner_text()

    page.select_option("#team", gone)
    choose(page, "backtest-15")
    assert chosen() == (gone, "")
    assert page.locator("#sheetRecord").inner_text().endswith(f" · {nickname(gone)}")
    expect(page.locator("#announce")).to_contain_text(f"%. {team_name(gone)}. ")
    choose(page, view_id("backtest", week))
    assert chosen() == ("", "")
    rows = [c for c in datasets["both"]["calls"] if c["week"] == week]
    assert page.evaluate(READ_PAGE)["filters"]["all"] == len(rows)


def test_left_out_players_follow_the_choice(open_page, datasets):
    page = open_page("both")
    [lost] = datasets["both"]["left_out"]
    [games] = [g for r, w, _, g in views_of(datasets["both"]) if (r, w) == ("locked", WEEK)]
    choose(page, "locked-15")
    line = page.locator("#leftOut")
    for select, value in (("#team", lost["team"]), ("#game", lost["game_id"])):
        page.select_option(select, value)
        expect(line).to_contain_text(f"1 player not graded: {lost['name']}")
        other = min(games - {lost["game_id"]})
        page.select_option(select, other if select == "#game" else teams_of(other)[0])
        expect(line).to_be_hidden()


def test_choice_with_no_players_or_no_matches(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    away, home = teams_of(GAME)
    data["calls"] = [c for c in data["calls"] if (c["game_id"], c["team"]) != (GAME, away)]
    page = open_page(data)
    empty = page.locator("#sheetEmpty")
    choose(page, "backtest-15")
    page.select_option("#team", away)
    for name in ("all", "miss"):
        choose(page, filter=name)
        expect(empty).to_have_text(HERE + NO_CALLS)
        expect(page.locator(".player")).to_have_count(0)
    choose(page, filter="pending")
    page.select_option("#team", home)
    expect(empty).to_have_text("No pending players in this view.")
    choose(page, filter="all")
    expect(empty).to_be_hidden()

    # A locked game with no players, and the unchanged message when nothing is chosen.
    page = open_page("empty_lock")
    choose(page, "locked-15")
    expect(empty).to_have_text(IN_THESE_GAMES + NO_CALLS)
    page.select_option("#game", datasets["empty_lock"]["locked_games"][0]["game_id"])
    expect(empty).to_have_text(HERE + NO_CALLS)
    page.select_option("#game", "")
    expect(empty).to_have_text(IN_THESE_GAMES + NO_CALLS)


def test_lists_come_from_the_game_ids(open_page, datasets):
    data = copy.deepcopy(datasets["no_locks"])
    changed = "2026_15_<i>_ZZZ"
    rows = [c for c in data["calls"] if c["game_id"] == GAME]
    for c in rows:
        c["game_id"] = changed
    page = open_page(data)
    choose(page, "backtest-15")
    teams = page.eval_on_selector_all("#team option", OPTIONS)
    games = page.eval_on_selector_all("#game option", OPTIONS)
    assert {"<i>", "ZZZ"} < set(teams) and not set(map(team_name, teams_of(GAME))) & set(teams)
    assert "<i> @ ZZZ" in games and game_text(GAME) not in games
    page.select_option("#game", changed)
    assert_sheet_shows(page, rows)


def test_dropdowns_by_keyboard_and_screen_reader(open_page, datasets):
    page = open_page("both")
    views = {(r, w): (rows, games) for r, w, rows, games in views_of(datasets["both"])}

    def press(name, letters, value, text, rows):
        select = page.get_by_role("combobox", name=name, exact=True)
        for _ in range(60):
            page.keyboard.press("Tab")
            if select.evaluate("e => e === document.activeElement"):
                break
        page.keyboard.press(letters)
        expect(select).to_have_value(value)
        expect(select).to_be_focused()
        assert select.evaluate("e => getComputedStyle(e).outlineStyle") == "solid"
        total = len(rows)
        expect(page.locator("#announce")).to_have_text(
            f"{text}. {min(24, total)} of {total} player{'s' * (total != 1)} shown."
        )

    rows, games = views["backtest", None]
    first = min((t for g in games for t in teams_of(g)), key=team_name)
    press("Team", "ArrowDown", first, team_name(first), [r for r in rows if r["team"] == first])
    press("Team", "Home", "", "All teams", rows)

    choose(page, "backtest-15")
    rows, games = views["backtest", 15]
    game = min(games, key=game_text)
    mine = [r for r in rows if r["game_id"] == game]
    press("Game", "ArrowDown", game, game_text(game), mine)
    press("Game", "Home", "", "All games", rows)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_dropdowns_fit_and_stay_readable(open_page, page, datasets, scheme):
    def light(color):
        parts = [int(c) / 255 for c in re.findall(r"\d+", color)[:3]]
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return sum(c * k for c, k in zip(parts, (0.2126, 0.7152, 0.0722), strict=True))

    page.emulate_media(color_scheme=scheme)
    open_page("both")
    for view, select in (
        ("backtest-season", "#team"), ("backtest-15", "#game"), ("locked-15", "#game"),
    ):  # fmt: skip
        choose(page, view)
        page.select_option(select, index=1)
        for box in ("#sheetView", "#team", "#game"):
            color, back, opacity = page.locator(box).evaluate(
                "e => { const s = getComputedStyle(e);"
                " return [s.color, s.backgroundColor, s.opacity]; }"
            )
            assert opacity == "1"
            low, high = sorted((light(color), light(back)))
            assert (high + 0.05) / (low + 0.05) >= 4.5
        assert [f for f in page.evaluate(CONTRAST) if f[0] < 4.5] == []
        for width in (320, 360, 375, 390, 1280):
            page.set_viewport_size({"width": width, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            boxes = [page.locator(s).bounding_box() for s in ("#sheetView", "#team", "#game")]
            for box in boxes:
                assert box["x"] >= 0 and box["x"] + box["width"] <= width
                assert box["height"] >= 44
            if width == 1280:
                assert len({box["y"] for box in boxes}) == 1


# View in the call sheet, and team names


@pytest.fixture
def committed(page, server):
    """The page with the committed data, which is what visitors see."""
    server.body = (ROOT / "web/data/scorecard.json").read_bytes()
    page.goto(server.url)
    page.locator("aside").wait_for()
    return json.loads(server.body)


def chosen_views(page):
    return [page.input_value(s) for s in ("#view", "#sheetView")]


def test_either_view_dropdown_changes_the_whole_page(open_page, datasets):
    page = open_page("both")
    options = "all => all.map(o => [o.value, o.text, o.disabled])"
    top, sheet = (
        page.eval_on_selector_all(f"{s} option", options) for s in ("#view", "#sheetView")
    )
    assert top == sheet and len(top) > 2
    assert chosen_views(page) == ["backtest-season"] * 2

    views = list(views_of(datasets["both"]))
    pages = {}
    # Opposite orders, so each view is reached from a different one the second time.
    for select, order in (("#sheetView", views), ("#view", views[::-1])):
        page.select_option(select, "backtest-15" if select == "#view" else "locked-15")
        for record, week, rows, games in order:
            page.select_option(select, view_id(record, week))
            assert chosen_views(page) == [view_id(record, week)] * 2
            label = f"{f'Week {week}' if week else 'Season to date'} · "
            label += LOCKED if record == "locked" else BACKTEST
            seen = page.evaluate(READ_PAGE)
            s = summarize(frame({"calls": rows}), "v2")
            assert seen["headlineRecord"] == seen["sheetRecord"] == f"{label} · v2"
            assert seen["correctPct"] == pct(s["correct"], s["calls"])
            assert seen["signal"] == signal_rows(frame({"calls": rows}))
            teams = {team_name(t) for g in games for t in teams_of(g)}
            listed = [page.eval_on_selector_all(f"{s} option", OPTIONS) for s in ("#team", "#game")]
            texts = ["All games", *sorted(map(game_text, games))] if week else ["Pick a week first"]
            assert listed == [["All teams", *sorted(teams)], texts]
            assert page.locator("#announce").inner_text().startswith(f"{label}, v2: ")
            keys = page.eval_on_selector_all(".player", KEYS)
            assert keys == [key(r) for r in in_page_order(rows)][:24]
            everything = seen, listed, keys, page.locator("#announce").inner_text()
            assert pages.setdefault((record, week), everything) == everything


def test_view_dropdowns_agree_after_reload_and_back(open_page, server):
    page = open_page("both")

    def assert_agrees():
        page.locator("aside").wait_for()
        first, second = chosen_views(page)
        assert first == second
        label = page.locator("#view").evaluate("e => e.selectedOptions[0].text")
        assert page.locator("#sheetRecord").inner_text().startswith(f"{label} · v2")

    page.select_option("#sheetView", "backtest-15")
    page.reload()
    assert_agrees()
    page.select_option("#sheetView", "locked-15")
    page.goto(f"{server.url}styles.css")
    page.go_back()
    assert_agrees()


@pytest.mark.parametrize("size", [(1280, 800), (390, 844)])
@pytest.mark.parametrize("anchor", ["as shipped", "auto", "none"])
def test_view_in_the_call_sheet_stays_in_place(page, committed, size, anchor):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    # Safari never moves the page itself. Browsers that do must not move it twice.
    if anchor != "as shipped":
        # Added to the page's own stylesheet, because its policy blocks a new style tag.
        rule = f"html {{ overflow-anchor: {anchor} !important; }}"
        page.evaluate(
            "r => { const s = document.styleSheets[0]; s.insertRule(r, s.cssRules.length); }", rule
        )
        now = page.evaluate("getComputedStyle(document.documentElement).overflowAnchor")
        assert now == anchor
    settle = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
    top = "e => e.getBoundingClientRect().top"
    sheet = page.locator("#sheetView")
    fewest = min((len(rows), w) for r, w, rows, _ in views_of(committed) if r == "backtest" and w)[
        1
    ]
    order = [
        "locked-16",
        "backtest-season",
        view_id("backtest", fewest),
        "locked-16",
        "locked-season",
    ]
    order.append("backtest-season")
    corrected = 0
    for place in (20, size[1] // 2):
        for view in order:
            sheet.evaluate(f"e => scrollBy(0, e.getBoundingClientRect().top - {place})")
            page.evaluate(settle)
            sheet.focus()
            before, scroll = sheet.evaluate(top), page.evaluate("scrollY")
            assert abs(before - place) <= 1
            page.select_option("#sheetView", view)
            page.evaluate(settle)
            assert abs(sheet.evaluate(top) - before) <= 2, view
            expect(sheet).to_be_focused()
            corrected = max(corrected, abs(page.evaluate("scrollY") - scroll))
    # Without a correction it would have moved, so the check above means something.
    assert corrected > 20
    # Off for good, it would change where the page lands after a reload.
    if anchor == "as shipped":
        assert page.evaluate("getComputedStyle(document.documentElement).overflowAnchor") == "auto"


@pytest.mark.parametrize("size", [(1280, 800), (390, 844)])
def test_view_at_the_top_does_not_scroll(page, committed, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    select = page.locator("#view")
    for place in (20, size[1] // 2):
        for view in ("locked-16", "backtest-season", "locked-season", "backtest-season"):
            select.evaluate(f"e => scrollBy(0, e.getBoundingClientRect().top - {place})")
            page.wait_for_timeout(50)
            select.focus()
            before = page.evaluate("scrollY")
            page.select_option("#view", view)
            page.wait_for_timeout(50)
            assert page.evaluate("scrollY") == before
            expect(select).to_be_focused()


def test_every_team_in_the_data_has_its_name(page, committed):
    games = {g for *_, view_games in views_of(committed) for g in view_games}
    found = {t for g in games for t in teams_of(g)}
    found |= {c[k] for c in committed["calls"] for k in ("team", "opponent")}
    assert found == set(TEAMS) and len(found) == 32
    shown = page.eval_on_selector_all("#team option", "all => all.map(o => [o.value, o.text])")
    assert dict(shown[1:]) == {t: team_name(t) for t in found}
    assert len({text for _, text in shown[1:]}) == 32
    assert dict(shown)["LA"] == "Los Angeles Rams"
    assert dict(shown)["LAC"] == "Los Angeles Chargers"
    assert [text for _, text in shown[1:]] == sorted(text for _, text in shown[1:])


def test_names_are_shown_everywhere(page, committed):
    rows = [c for c in committed["calls"] if (c["record"], c["week"]) == ("backtest", 15)]
    game = "2026_15_SF_LAC"
    page.select_option("#sheetView", "backtest-15")
    page.select_option("#game", label="49ers @ Chargers")
    assert page.input_value("#game") == game
    expect(page.locator("#sheetRecord")).to_have_text("Week 15 · Backtest · v2 · 49ers @ Chargers")
    expect(page.locator("#announce")).to_contain_text("49ers @ Chargers. ")
    page.select_option("#team", label="Los Angeles Chargers")
    assert page.input_value("#team") == "LAC"
    expect(page.locator("#sheetRecord")).to_have_text("Week 15 · Backtest · v2 · Chargers")
    expect(page.locator("#announce")).to_contain_text("Los Angeles Chargers. ")
    page.select_option("#team", "")
    show_all(page)
    lines = page.eval_on_selector_all(".player .ph p", "all => all.map(p => p.textContent)")
    assert lines == [f"{r['position']} · {matchup(r)} · Week 15" for r in in_page_order(rows)]
    assert "T · Chargers vs 49ers · Week 15" in lines


def test_unknown_team_shows_its_abbreviation(open_page, datasets):
    data = copy.deepcopy(datasets["left_out"])
    [lost] = data["left_out"]
    old, new = lost["game_id"], "2026_15_QQQ_ZZZ"
    away, home = teams_of(old)
    swap = {away: "QQQ", home: "ZZZ"}
    lost |= {"game_id": new, "team": swap[lost["team"]]}
    rows = [c for c in data["calls"] if c["game_id"] == old]
    for c in rows:
        c |= {"game_id": new, "team": swap[c["team"]], "opponent": swap[c["opponent"]]}
    page = open_page(data)
    page.select_option("#sheetView", "backtest-15")
    page.select_option("#team", label=lost["team"])
    expect(page.locator("#announce")).to_contain_text(f"{lost['team']}. ")
    expect(page.locator("#leftOut")).to_contain_text(f", {lost['team']}, week 15")
    page.select_option("#game", label="QQQ @ ZZZ")
    expect(page.locator("#sheetRecord")).to_have_text("Week 15 · Backtest · v2 · QQQ @ ZZZ")
    expect(page.locator("#announce")).to_contain_text("QQQ @ ZZZ. ")
    row = rows[0]
    expect(card(page, row).locator(".ph p")).to_contain_text(matchup(row))
    assert_sheet_shows(page, rows)
    assert "undefined" not in page.locator("body").inner_text()


def test_call_sheet_dropdowns_in_keyboard_order(open_page):
    page = open_page("both")
    choose(page, "backtest-15")
    reached = []
    for _ in range(60):
        page.keyboard.press("Tab")
        reached.append(page.evaluate("document.activeElement.id"))
        if reached[-1] == "game":
            break
    assert reached[-3:] == ["sheetView", "team", "game"]
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Shift+Tab")
    expect(page.locator("#sheetView")).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(page.locator("#sheetView")).to_be_focused()
    assert chosen_views(page)[0] == chosen_views(page)[1] != "backtest-15"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 360, 390, 1280])
def test_widest_names_fit(open_page, page, datasets, width, scheme):
    data = copy.deepcopy(datasets["no_locks"])
    rows = [c for c in data["calls"] if c["game_id"] == GAME]
    game = "2026_15_TB_WAS"
    for c in rows:
        team, other = ("WAS", "TB") if c["home"] else ("TB", "WAS")
        c |= {"game_id": game, "team": team, "opponent": other}
    page.set_viewport_size({"width": width, "height": 844})
    page.emulate_media(color_scheme=scheme)
    open_page(data)
    page.select_option("#sheetView", "backtest-15")
    page.select_option("#team", label="Los Angeles Chargers")
    fits = """() => {
      const pen = document.createElement('canvas').getContext('2d');
      const cut = [...document.querySelectorAll('#team, #game')].filter((e) => {
        const style = getComputedStyle(e);
        pen.font = style.font;
        const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
        return pen.measureText(e.selectedOptions[0].text).width > e.clientWidth - padding;
      });
      const spilled = [...document.querySelectorAll('#calls *')].filter((e) => {
        const wide = e.matches('.ph *, .record') && e.scrollWidth > e.clientWidth;
        return wide || e.getBoundingClientRect().right > innerWidth;
      });
      return [...cut, ...spilled].map((e) => e.outerHTML.slice(0, 80));
    }"""
    assert page.evaluate(fits) == []
    page.select_option("#game", label="Buccaneers @ Commanders")
    lines = page.eval_on_selector_all(".player .ph p", "all => all.map(p => p.innerText)")
    assert any("Commanders vs Buccaneers" in line for line in lines)
    assert page.evaluate(fits) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= width
