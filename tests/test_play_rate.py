"""The frozen past play rates: counts the data can rebuild, one lookup, and honest Brier scores."""

import polars as pl
import pytest

from snap_judgment import play_rate

# Written out here, so the tests don't take the published percentages from the code they check.
SHOWN = {
    ("Questionable", "Full"): 78,
    ("Questionable", "Limited"): 70,
    ("Questionable", None): 68,
    ("Questionable", "DNP"): 52,
    ("Doubtful", "Full"): 1,
    ("Doubtful", "Limited"): 1,
    ("Doubtful", None): 1,
    ("Doubtful", "DNP"): 1,
}


def test_counts_rebuild_from_the_data(scored):
    past = scored.filter(pl.col("season").is_between(2022, 2025))
    assert past["played"].null_count() == 0
    rebuilt = {}
    for status, practice, played in past.select("status", "practice", "played").iter_rows():
        group = "Doubtful" if status == "Doubtful" else practice
        yes, players = rebuilt.get(group, (0, 0))
        rebuilt[group] = (yes + played, players + 1)
    assert rebuilt == play_rate.QUESTIONABLE | {"Doubtful": play_rate.DOUBTFUL}
    assert rebuilt == {
        "Full": (770, 982), "Limited": (2196, 3143), None: (65, 95), "DNP": (451, 864),
        "Doubtful": (3, 519),
    }  # fmt: skip
    assert tuple(map(sum, zip(*rebuilt.values(), strict=True))) == (3485, 5603)
    assert (play_rate.VERSION, play_rate.SEASONS) == ("r1", (2022, 2025))
    assert play_rate.FIRST_LOCKED_WEEK == 17


def test_lookup():
    for listing, percent in SHOWN.items():
        found = play_rate.play_rate(*listing)
        assert type(found) is int and found == percent


@pytest.mark.parametrize(
    ("status", "practice"),
    [
        ("Out", "Full"), ("Out", None), (None, "Full"), ("questionable", "Full"),
        ("Questionable", ""), ("Questionable", "None listed"), ("Doubtful", ""),
        ("Doubtful", "Rest"),
    ],
)  # fmt: skip
def test_any_other_listing_is_an_error(status, practice):
    with pytest.raises(ValueError):
        play_rate.play_rate(status, practice)


@pytest.mark.parametrize(
    ("first", "last", "players", "expected"),
    [
        (2, 14, 891, [0.18928, 0.19822, 0.22696]),
        (15, 15, 75, [0.21977, 0.21858, 0.23398]),
    ],
)
def test_brier_scores(scored, first, last, players, expected):
    rows = scored.filter(pl.col("season") == 2026, pl.col("week").is_between(first, last))
    assert rows.height == players
    scores = play_rate.brier(rows)
    assert list(scores) == ["by group", "status alone", "one overall rate"]
    # Five decimals, because whole percents instead of exact counts can match to three.
    assert [round(s, 5) for s in scores.values()] == expected

    waiting = rows.head(5).with_columns(played=pl.lit(None, pl.Boolean))
    assert play_rate.brier(pl.concat([rows, waiting])) == scores
    text = play_rate.brier_text(pl.concat([rows, waiting]))
    assert f"{players} players" in text and text.endswith("   pending 5")
    assert "pending" not in play_rate.brier_text(rows)


def test_no_graded_players_gives_no_score(scored):
    waiting = scored.head(2).with_columns(played=pl.lit(None, pl.Boolean))
    assert play_rate.brier(scored.clear()) is play_rate.brier(waiting) is None
    assert play_rate.brier_text(scored.clear()) == "no graded players yet"
    assert play_rate.brier_text(waiting) == "no graded players yet   pending 2"
