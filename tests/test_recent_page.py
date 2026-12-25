"""The recent weeks page: the right weeks, records kept apart, and usable by everyone."""

import copy
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import polars as pl
import pytest
from conftest import ROOT
from playwright.sync_api import expect
from test_page import (
    BACKTEST,
    CALL_TEXT,
    CONTRAST,
    ERROR,
    LOCKED,
    PRACTICE_TEXT,
    RESULT_TEXT,
    actual,
    datasets,  # noqa: F401  (a fixture)
    frame,
    key,
    pct,
    result,
    view_id,
)

from snap_judgment.rules import VERSIONS
from snap_judgment.score import summarize

NO_LOCKS = "No locked games yet"
FLATTERING = "v2 was chosen on weeks 2–14, so its score on those weeks is flattering."
SECTIONS = ("#locked", "#results", "#players")
FILTERS = ("all", "correct", "miss", "no_call", "pending")

# Everything the tests compare, read in one round trip.
READ_PAGE = """() => {
  const clean = (e) => e.innerText.replaceAll('\\u00a0', ' ').replaceAll('\\u202f', ' ').trim();
  const text = (id) => {
    const e = document.getElementById(id);
    return e.checkVisibility() ? clean(e) : '';
  };
  const all = (selector, from = document) => [...from.querySelectorAll(selector)];
  const people = (from) => all('.people li', from).map((li) => ({
    key: li.dataset.key,
    name: clean(li.querySelector('.name')),
    evidence: clean(li.querySelector('.evidence')),
    actual: clean(li.querySelector('.actual')),
    call: clean(li.querySelector('.call')),
    result: li.querySelector('.tag').textContent,
  }));
  const ids = ['badge', 'lockedTitle', 'dataAge', 'notLocked', 'resultsTitle', 'playersTitle',
    'listRecord', 'matchCount', 'leftOut', 'listEmpty'];
  return {
    ...Object.fromEntries(ids.map((id) => [id, text(id)])),
    games: all('.game').map((g) => ({
      id: g.dataset.game,
      title: clean(g.querySelector('h3')),
      tag: clean(g.querySelector('.ph .tag')),
      kickoff: g.querySelector('.kickoff') && clean(g.querySelector('.kickoff')),
      text: clean(g),
      people: people(g),
    })),
    blocks: Object.fromEntries(all('.block').map((b) => [b.dataset.block, {
      title: clean(b.querySelector('h3')),
      big: clean(b.querySelector('.big')),
      score: clean(b.querySelector('.score')),
      bars: all('.bar span + span', b).map(clean),
      lines: all('.line', b).map(clean),
    }])),
    menu: all('#block option').map((o) => [o.value, o.textContent]),
    filters: Object.fromEntries(all('#filters button').map(
      (b) => [b.dataset.filter, Number(b.querySelector('span').textContent)])),
    list: people(document.getElementById('players')),
  };
}"""


@pytest.fixture
def open_recent(page, server, datasets):  # noqa: F811
    def go(data):
        server.serve_json(datasets[data] if isinstance(data, str) else data)
        page.goto(server.url + "recent.html")
        page.locator("aside").wait_for()
        return page

    return go


def read(page):
    return page.evaluate(READ_PAGE)


def choose(page, block=None, version=None, filter=None, search=None):
    if block:
        page.select_option("#block", block)
    if version:
        page.click(f"[data-version={version}]")
    if filter:
        page.click(f"[data-filter={filter}]")
    if search is not None:
        page.fill("#search", search)


def pick(data, record, week=None):
    return [c for c in data["calls"] if c["record"] == record and week in (None, c["week"])]


def calls_first(rows, version):
    return sorted(rows, key=lambda c: (c[version]["call"] == "no_call", c["team"]))


def person(row, version="v2"):
    evidence = [row["status"], f"Last practice: {PRACTICE_TEXT[row['practice']]}"]
    return {
        "key": key(row),
        "name": row["name"],
        "evidence": " · ".join(evidence + [row["injury"]] * bool(row["injury"])),
        "actual": f"Actual: {', '.join(actual(row))}",
        "call": CALL_TEXT[row[version]["call"]],
        "result": RESULT_TEXT[result(row, version)],
    }


def check_blocks(page, data, expected):
    """Every block, in order, matches `summarize` for both versions."""
    rows = frame(data)
    for version in VERSIONS:
        choose(page, version=version)
        seen = read(page)
        assert list(seen["blocks"]) == [view_id(*b) for b in expected]
        assert [value for value, _ in seen["menu"]] == list(seen["blocks"])
        for record, week in expected:
            chosen = rows.filter(pl.col("record") == record, pl.col("week") == week)
            s, block = summarize(chosen, version), seen["blocks"][view_id(record, week)]
            label = LOCKED if record == "locked" else BACKTEST
            assert block["title"] == f"Week {week} · {label}"
            assert block["big"] == pct(s["correct"], s["calls"])
            if s["calls"]:
                assert block["score"] == f"{s['correct']} / {s['calls']} {version} calls correct"
                assert block["bars"] == [
                    f"{pct(n, s['calls'])} ({n} / {s['calls']})"
                    for n in (s["correct"], s["baseline_correct"])
                ]
            else:
                assert block["score"] == "No graded calls"
                assert block["bars"] == ["–", "–"]
            lines = ["No players with results"]
            if s["players"]:
                lines = [f"No call on {s['players'] - s['calls']} of {s['players']} players"]
            lines += [f"{s['pending']} pending, not counted"] * bool(s["pending"])
            lines += [FLATTERING] * (record == "backtest" and 2 <= week <= 14)
            assert block["lines"] == lines


def check_games(page, data):
    """One card for each locked game, in the file's order, with its players."""
    for version in VERSIONS:
        choose(page, version=version)
        games = read(page)["games"]
        assert [g["id"] for g in games] == [g["game_id"] for g in data["locked_games"]]
        for game in games:
            _, _, away, home = game["id"].split("_")
            assert (game["title"], game["tag"]) == (f"{away} at {home}", LOCKED)
            rows = [c for c in pick(data, "locked") if c["game_id"] == game["id"]]
            assert game["people"] == [person(c, version) for c in calls_first(rows, version)]
            assert bool(game["kickoff"]) == bool(rows)
            assert ("no calls to show" in game["text"]) == (not rows)


# Which weeks, and their totals


def test_no_locks(open_recent, datasets):  # noqa: F811
    page = open_recent("no_locks")
    expect(page.locator("#lockedEmpty")).to_have_text(NO_LOCKS)
    expect(page.locator("#lockedEmpty")).to_be_visible()
    expect(page.locator("#notLocked")).to_be_hidden()
    expect(page.locator("[data-version=v2]")).to_have_attribute("aria-pressed", "true")
    published = {
        ("v2", 15): ("73%", "16 / 22", "59% (13 / 22)", "53 of 75"),
        ("v1", 15): ("65%", "20 / 31", "58% (18 / 31)", "44 of 75"),
        ("v2", 14): ("79%", "15 / 19", "53% (10 / 19)", "40 of 59"),
        ("v1", 14): ("63%", "20 / 32", "56% (18 / 32)", "27 of 59"),
    }
    for (version, week), (share, count, always, no_call) in published.items():
        choose(page, version=version)
        block = read(page)["blocks"][f"backtest-{week}"]
        assert (block["big"], block["bars"][1]) == (share, always)
        assert block["score"] == f"{count} {version} calls correct"
        assert block["lines"][0] == f"No call on {no_call} players"
        assert (FLATTERING in block["lines"]) == (week == 14)
    seen = read(page)
    assert seen["games"] == []
    assert seen["badge"] == "Real 2026 data · as of Dec 23, 2026"
    assert seen["resultsTitle"] == "Results for weeks 14 and 15"
    check_blocks(page, datasets["no_locks"], [("backtest", 15), ("backtest", 14)])


def test_week_in_both_records(open_recent, datasets):  # noqa: F811
    data, page = datasets["both"], open_recent("both")
    check_blocks(page, data, [("locked", 15), ("backtest", 15), ("backtest", 14)])
    check_games(page, data)
    expect(page.locator("#lockedEmpty")).to_be_hidden()
    seen = read(page)
    others = {c["game_id"] for c in pick(data, "backtest", 15)}
    assert others and not others & {g["id"] for g in seen["games"]}
    assert seen["lockedTitle"] == "Week 15 locked calls"
    assert seen["notLocked"] == (
        f"{len(others)} other games from week 15 with listed players "
        "don't count as locked. Their players are listed below, under Backtest."
    )
    [lost] = data["left_out"]
    named = f"1 player not graded: {lost['name']}, {lost['team']} (no snap-count ID)."
    assert [g["id"] for g in seen["games"] if named in g["text"]] == [lost["game_id"]]
    choose(page, "locked-15")
    expect(page.locator("#leftOut")).to_have_text(named)
    choose(page, "backtest-15")
    expect(page.locator("#leftOut")).to_be_hidden()


def test_locked_week_with_no_results(open_recent, datasets):  # noqa: F811
    data, page = datasets["pending"], open_recent("pending")
    check_games(page, data)
    check_blocks(page, data, [("backtest", 14), ("backtest", 13)])
    seen = read(page)
    assert {p["result"] for g in seen["games"] for p in g["people"]} == {"Pending"}
    assert seen["notLocked"] == ""


def test_locked_games_with_no_players_still_get_cards(open_recent, datasets):  # noqa: F811
    data = datasets["empty_lock"]
    assert data["locked_games"] and not pick(data, "locked")
    check_games(open_recent(data), data)


def test_lock_from_an_older_week_and_partly_graded_weeks(open_recent, datasets):  # noqa: F811
    """Only the newest locked week has cards, and a week counts once anyone has a result."""
    data = copy.deepcopy(datasets["both"])
    for c in pick(data, "backtest", 14):
        c["week"] = 16
    [first, *_] = pick(data, "backtest", 13)
    data["locked_games"].insert(0, {"week": 13, "game_id": first["game_id"]})
    first["record"] = "locked"
    waiting = pick(data, "backtest", 16)[0]
    waiting["played"] = None
    page = open_recent(data)
    seen = read(page)
    assert first["game_id"] not in {g["id"] for g in seen["games"]}
    assert list(seen["blocks"]) == ["backtest-16", "locked-15", "backtest-15"]
    assert "1 pending, not counted" in seen["blocks"]["backtest-16"]["lines"]


def test_backtest_record_outside_the_last_two_weeks_is_not_called_below(
    open_recent,
    datasets,  # noqa: F811
):
    data = copy.deepcopy(datasets["both"])
    data["calls"] += [c | {"week": w} for c in pick(data, "backtest", 14) for w in (16, 17)]
    assert read(open_recent(data))["notLocked"].endswith(
        "Their players are on the full scorecard, under Backtest."
    )


def test_block_without_graded_calls_does_not_say_yet(open_recent, datasets):  # noqa: F811
    data = copy.deepcopy(datasets["both"])
    for c in pick(data, "locked", 15):
        c["played"] = None
    page = open_recent(data)
    choose(page, version="v2")
    block = read(page)["blocks"]["locked-15"]
    assert (block["big"], block["score"]) == ("–", "No graded calls")
    waiting = len(pick(data, "locked", 15))
    assert block["lines"] == ["No players with results", f"{waiting} pending, not counted"]
    expect(page.locator("#announce")).to_contain_text(f"Week 15 · {LOCKED}: No graded calls.")
    assert "yet" not in page.locator("#weeks").inner_text()


@pytest.mark.parametrize("games", [0, 1, 2])
def test_other_games_with_only_left_out_players_are_counted(
    open_recent,
    datasets,  # noqa: F811
    games,
):
    data = copy.deepcopy(datasets["both"])
    data["calls"] = [c for c in data["calls"] if (c["record"], c["week"]) != ("backtest", 15)]
    [lost] = data["left_out"]
    for n in range(games):
        # Two players from each game, which still counts once.
        for name in ("A", "B"):
            game = {"game_id": f"2026_15_X{n}_Y{n}", "record": "backtest", "name": f"{name}{n}"}
            data["left_out"].append(lost | game)
    page = open_recent(data)
    assert (
        read(page)["notLocked"]
        == [
            "",
            "1 other game from week 15 with listed players doesn't count as locked. "
            "Its players are listed below, under Backtest.",
            "2 other games from week 15 with listed players don't count as locked. "
            "Their players are listed below, under Backtest.",
        ][games]
    )
    if games:
        choose(page, "backtest-15")
        assert read(page)["leftOut"].startswith(f"{2 * games} players not graded: A0,")


def test_data_older_than_the_locked_games(open_recent, datasets):  # noqa: F811
    def note(data_date, games=None):
        data = copy.deepcopy(datasets["pending"]) | {"data_date": data_date}
        if games:
            data["locked_games"] = [g for g in data["locked_games"] if g["game_id"] in games]
        return read(open_recent(data))["dataAge"]

    rows = pick(datasets["pending"], "locked")
    monday = {c["game_id"] for c in rows if c["kickoff"] >= "2026-12-22"}
    sunday = {c["game_id"] for c in rows} - monday
    assert monday and len(sunday) > 1
    text = "Snap counts and results are as of Dec {}, 2026, before {}."
    assert note("2026-12-19", sunday) == text.format(19, "these games")
    assert note("2026-12-20") == text.format(20, "some of these games")
    assert note("2026-12-20", list(monday)[:1]) == text.format(20, "this game")
    # Monday night is already Tuesday in UTC, but not in ET.
    assert note("2026-12-21") == note("2026-12-23") == ""
    assert read(open_recent("no_locks"))["dataAge"] == ""
    # With no players there is no kickoff to compare.
    assert read(open_recent(datasets["empty_lock"] | {"data_date": "2026-12-01"}))["dataAge"] == ""


def test_no_results_at_all(open_recent, datasets):  # noqa: F811
    page = open_recent(datasets["no_locks"] | {"calls": []})
    expect(page.locator("#resultsTitle")).to_have_text("No results yet")
    for hidden in page.locator("#players, [href='#players']").all():
        expect(hidden).to_be_hidden()
    assert not re.search("infinity|nan|undefined|%", page.locator("body").inner_text(), re.I)


# The page shows the data and does not grade


def test_changed_data_changes_the_page(open_recent, datasets):  # noqa: F811
    data = copy.deepcopy(datasets["both"])
    for item in (*data["calls"], *data["left_out"], *data["locked_games"]):
        item["week"] += 20
    data["season"], data["data_date"], data["tuned_weeks"] = 2035, "2035-10-02", [35, 36]
    data["rule_version"] = "v1"
    row = next(c for c in pick(data, "locked") if c["v1"]["grade"] == "correct")
    row["v1"]["grade"] = "miss"
    page = open_recent(data)
    seen = read(page)
    assert list(seen["blocks"]) == ["locked-35", "backtest-35", "backtest-34"]
    assert seen["listRecord"] == f"Week 35 · {LOCKED} · v1"
    assert seen["badge"] == "Real 2035 data · as of Oct 2, 2035"
    assert seen["lockedTitle"] == "Week 35 locked calls"
    assert seen["resultsTitle"] == "Results for weeks 34 and 35"
    note = "v2 was chosen on weeks 35–36, so its score on those weeks is flattering."
    noted = [name for name, block in seen["blocks"].items() if note in block["lines"]]
    assert noted == ["backtest-35"]
    body = page.locator("body").inner_text()
    assert "data as of Oct 2, 2035" in body
    assert not re.search(r"2–14|Dec 23|2026|\bweeks? 1[3-6]\b", body, re.I)

    before = summarize(frame(datasets["both"]).filter(pl.col("record") == "locked"), "v1")
    score = f"{before['correct'] - 1} / {before['calls']} v1 calls correct"
    assert seen["blocks"]["locked-35"]["score"] == score
    shown = [p for g in seen["games"] for p in g["people"]] + seen["list"]
    assert [p["result"] for p in shown if p["key"] == key(row)] == ["Missed", "Missed"]


# Player list


@pytest.mark.parametrize("version", VERSIONS)
def test_menu_and_filters_show_the_right_players(open_recent, datasets, version):  # noqa: F811
    data, page = datasets["both"], open_recent("both")
    choose(page, version=version)
    assert read(page)["menu"] == [
        ["locked-15", f"Week 15 · {LOCKED}"],
        ["backtest-15", f"Week 15 · {BACKTEST}"],
        ["backtest-14", f"Week 14 · {BACKTEST}"],
    ]
    assert page.input_value("#block") == "locked-15"
    for block, label in read(page)["menu"]:
        record, week = block.split("-")
        rows = calls_first(pick(data, record, int(week)), version)
        choose(page, block)
        for name in FILTERS:
            choose(page, filter=name)
            wanted = [c for c in rows if name in ("all", result(c, version))]
            seen = read(page)
            assert seen["list"] == [person(c, version) for c in wanted]
            assert seen["listRecord"] == f"{label} · {version}"
            assert seen["matchCount"] == f"Showing {len(wanted)} of {len(rows)} players"
            assert seen["filters"][name] == len(wanted)
            assert bool(seen["listEmpty"]) == (not wanted)


def test_search(open_recent, datasets):  # noqa: F811
    page, rows = open_recent("no_locks"), pick(datasets["no_locks"], "backtest", 15)
    rows = calls_first(rows, "v2")

    def keys():
        return [p["key"] for p in read(page)["list"]]

    for text in ("ne", " NE ", rows[0]["name"][2:6].upper(), rows[0]["team"].lower()):
        query = text.strip().lower()
        wanted = [c for c in rows if query in c["name"].lower() or query == c["team"].lower()]
        choose(page, search=text)
        assert wanted and keys() == [key(c) for c in wanted]
        expect(page.locator("#matchCount")).to_have_text(
            f"Showing {len(wanted)} of {len(rows)} players"
        )
    # Part of a team code is not a match, and a filter narrows the search.
    choose(page, search="t")
    assert keys() == [key(c) for c in rows if "t" in c["name"].lower()]
    choose(page, filter="correct")
    both = [c for c in rows if "t" in c["name"].lower() and result(c) == "correct"]
    assert both and keys() == [key(c) for c in both]

    choose(page, search="no such player")
    expect(page.locator("#listEmpty")).to_have_text("No players match. Clear the search.")
    expect(page.locator("#announce")).to_have_text("Search. Showing 0 of 75 players.")
    choose(page, search="", filter="all")
    expect(page.locator("#listEmpty")).to_be_hidden()
    assert len(keys()) == 75


def test_empty_message_names_what_would_help(open_recent, datasets):  # noqa: F811
    page = open_recent("no_locks")
    missed = next(c for c in pick(datasets["no_locks"], "backtest", 15) if result(c) == "miss")
    for name, search, wanted in (
        ("all", "no such player", "Clear the search."),
        ("pending", "", "Choose All."),
        ("correct", missed["name"], "Clear the search or choose All."),
        # Both are set, but only one step would bring anyone back, or both are needed.
        ("correct", "no such player", "Clear the search."),
        ("pending", missed["name"], "Choose All."),
        ("pending", "no such player", "Clear the search and choose All."),
    ):
        choose(page, filter=name, search=search)
        assert read(page)["listEmpty"] == f"No players match. {wanted}"


# Text


def test_kickoffs_are_in_eastern_time(open_recent, datasets):  # noqa: F811
    data = datasets["pending"]
    kickoffs = {c["game_id"]: c["kickoff"] for c in pick(data, "locked")}
    crossed = 0
    for game in read(open_recent(data))["games"]:
        if game["id"] not in kickoffs:
            continue
        utc = datetime.fromisoformat(kickoffs[game["id"]])
        et = utc.astimezone(ZoneInfo("America/New_York"))
        assert game["kickoff"] == f"{et:%A, %B} {et.day}, {et.hour % 12 or 12}:{et:%M %p} ET"
        crossed += utc.date() != et.date()
    assert crossed


def test_text_from_the_data_is_escaped(open_recent, datasets):  # noqa: F811
    data = copy.deepcopy(datasets["both"])
    bad = '"><img src=x onerror=alert(1)>'
    row = pick(data, "locked")[0]
    old = row["game_id"]
    for item in (*data["calls"], *data["left_out"], *data["locked_games"]):
        if item["game_id"] == old:
            item["game_id"] = f"2026_15_{bad}_TB"
    row |= {k: bad for k in ("name", "position", "team", "injury", "status", "gsis_id")}
    data["left_out"][0] |= {"name": bad, "team": bad, "reason": bad}
    page = open_recent(data)
    choose(page, "locked-15")
    expect(page.locator("img")).to_have_count(0)
    seen = read(page)
    shown = [p for p in seen["list"] if p["name"] == bad]
    assert shown == [p for g in seen["games"] for p in g["people"] if p["name"] == bad]
    assert len(shown) == 1 and shown[0]["evidence"].count(bad) == 2
    assert f"{bad} at TB" in [g["title"] for g in seen["games"]]
    assert seen["leftOut"] == f"1 player not graded: {bad}, {bad} ({bad})."


# States


@pytest.mark.parametrize("problem", ["missing", "broken", "schema", "null", "incomplete"])
def test_unusable_data_shows_a_message_and_no_results(
    page,
    server,
    datasets,  # noqa: F811
    problem,
):
    server.body = {
        "missing": None,
        "broken": b'{"schema": 1, "calls": [',
        "schema": json.dumps(datasets["no_locks"] | {"schema": 2}).encode(),
        "null": b"null",
        "incomplete": b'{"schema": 1}',
    }[problem]
    page.goto(server.url + "recent.html")
    expect(page.locator("#status")).to_contain_text(ERROR)
    for hidden in ("aside", "#badge", *SECTIONS):
        expect(page.locator(hidden)).to_be_hidden()
    text = page.locator("body").inner_text()
    assert "%" not in text and "Loading" not in text


def test_loading(page, server, datasets):  # noqa: F811
    server.serve_json(datasets["no_locks"])
    held = []
    page.route("**/data/scorecard.json", lambda route: held.append(route))
    with page.expect_request("**/data/scorecard.json"):
        page.goto(server.url + "recent.html")
    expect(page.locator("#status")).to_have_text("Loading the calls…")
    expect(page.locator("#results")).to_be_hidden()
    held[0].continue_()
    expect(page.locator("#results")).to_be_visible()
    expect(page.locator("#status")).to_be_hidden()


# Phone, keyboard and color


@pytest.mark.parametrize("width", [320, 360, 390, 1280])
@pytest.mark.parametrize("name", ["no_locks", "both", "pending"])
def test_nothing_leaves_the_screen(open_recent, page, datasets, width, name):  # noqa: F811
    page.set_viewport_size({"width": width, "height": 844})
    data = copy.deepcopy(datasets[name]) | {"data_date": "2026-12-19"}
    open_recent(data)
    choose(page, filter="pending", search="no such player")
    assert bool(read(page)["dataAge"]) == (name != "no_locks")
    assert bool(read(page)["notLocked"]) == (name == "both")
    expect(page.locator("#listEmpty")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    choose(page, filter="all", search="")
    for block, _ in read(page)["menu"]:
        choose(page, block)
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        outside = page.evaluate(
            """() => [...document.querySelectorAll('body *')].filter((e) => {
              const box = e.getBoundingClientRect();
              const spills = !e.matches('.sr-only, input, select') && e.clientWidth
                && e.scrollWidth > e.clientWidth + 1;
              return box.width && (box.left < 0 || box.right > innerWidth || spills);
            }).map((e) => e.outerHTML.slice(0, 80))"""
        )
        assert outside == []
    newest, older = (page.locator("#weeks > div").nth(i).bounding_box() for i in (0, 1))
    assert (newest["y"] == older["y"]) == (width == 1280)


def test_keyboard_alone(open_recent):
    page = open_recent("both")

    def tab_to(selector):
        for _ in range(60):
            page.keyboard.press("Tab")
            if page.evaluate("s => document.activeElement.matches(s)", selector):
                outline = "getComputedStyle(document.activeElement).outlineStyle"
                assert page.evaluate(outline) == "solid"
                return
        raise AssertionError(f"Tab never reached {selector}")

    tab_to("[data-version=v1]")
    page.keyboard.press("Enter")
    expect(page.locator("[data-version=v1]")).to_be_focused()
    expect(page.locator("[data-version=v1]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-version=v2]")).to_have_attribute("aria-pressed", "false")
    expect(page.locator("#announce")).to_contain_text("Showing v1. Week 15 · Locked")
    expect(page.locator("#announce")).to_contain_text("Week 14 · Backtest: 20 of 32 calls correct")
    expect(page.get_by_role("group", name="Rule version")).to_be_visible()

    tab_to("#block")
    page.keyboard.press("ArrowDown")
    assert page.input_value("#block") == "backtest-15"
    expect(page.locator("#block")).to_be_focused()
    expect(page.locator("#announce")).to_contain_text("Week 15 · Backtest. Showing")

    tab_to("#search")
    page.keyboard.type("a")
    expect(page.get_by_label("Search by name or team code")).to_be_focused()
    expect(page.locator("#announce")).to_contain_text("Search. Showing")

    tab_to("[data-filter=miss]")
    page.keyboard.press("Space")
    expect(page.locator("[data-filter=miss]")).to_be_focused()
    expect(page.locator("[data-filter=miss]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#announce")).to_contain_text("Missed")


def test_colors_follow_the_system_and_stay_readable(open_recent, page):
    backgrounds = set()
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        open_recent("both")
        choose(page, "locked-15")
        assert {p["result"] for p in read(page)["list"]} == set(RESULT_TEXT.values())
        backgrounds.add(page.evaluate("getComputedStyle(document.body).backgroundColor"))
        found = page.evaluate(CONTRAST)
        assert len(found) > 100
        assert [f for f in found if f[0] < 4.5] == []
    assert len(backgrounds) == 2


# Clean, self-contained and linked


def test_no_errors_or_outside_requests(open_recent, page, server):
    problems, requests = [], []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))
    open_recent("both")
    for version in VERSIONS:
        for name in FILTERS:
            choose(page, "locked-15", version, name, "a")
    text = page.locator("body").inner_text()
    page.get_by_role("link", name="Full scorecard").first.click()
    expect(page.locator("#headlineRecord")).to_be_visible()
    page.get_by_role("link", name="Recent weeks").click()
    expect(page.locator("#results")).to_be_visible()
    assert problems == []
    assert all(url.startswith((server.url, "data:")) for url in requests)
    for wanted in (
        "CC BY 4.0", "Non-commercial; no betting features", "took a snap earlier this season",
        "at least one snap on offense, defense or special teams", "One week is a small sample",
    ):  # fmt: skip
        assert wanted in text


def test_committed_data_loads(page, server):
    server.body = (ROOT / "web/data/scorecard.json").read_bytes()
    page.goto(server.url + "recent.html")
    expect(page.locator("#results")).to_be_visible()
    expect(page.locator("#status")).to_be_hidden()
    expect(page.locator(".block").first).to_be_visible()
    expect(page.locator("#list li").first).to_be_visible()
