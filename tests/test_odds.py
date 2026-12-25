"""The frozen odds table matches the data it was counted from."""

import polars as pl
import pytest

from snap_judgment import odds
from snap_judgment.export import PAST_SEASONS


def test_table_matches_past_seasons(scored):
    # The page names these seasons for the odds, taking them from the export.
    in_past = pl.col("season").is_between(*PAST_SEASONS)
    past = scored.filter(in_past & pl.col("played").is_not_null())
    # Doubtful players share one rate, whatever they did in practice.
    practice = pl.when(pl.col("status") != "Doubtful").then("practice")
    counts = past.group_by("status", practice.alias("practice")).agg(
        played=pl.col("played").sum(), players=pl.len()
    )
    assert {(s, p): (played, n) for s, p, played, n in counts.rows()} == odds.TABLE


@pytest.mark.parametrize(
    ("status", "practice", "shown"),
    [
        ("Questionable", "Full", 78),
        ("Questionable", "Limited", 70),
        ("Questionable", None, 68),
        ("Questionable", "DNP", 52),
        ("Doubtful", None, 1),
        ("Doubtful", "Full", 1),
    ],
)
def test_percent(status, practice, shown):
    assert odds.percent(status, practice) == shown


@pytest.mark.parametrize(
    ("weeks", "expected"),
    [((2, 14), (891, "0.189", "0.227")), ((15, 18), (75, "0.220", "0.234"))],
)
def test_brier_on_2026(scored, weeks, expected):
    rows = scored.filter((pl.col("season") == 2026) & pl.col("week").is_between(*weeks))
    players, model, flat = odds.brier(rows)
    assert (players, f"{model:.3f}", f"{flat:.3f}") == expected


@pytest.mark.parametrize(("weeks", "expected"), [((2, 14), "0.198"), ((15, 18), "0.219")])
def test_status_only_brier_in_the_readme(scored, weeks, expected):
    """The README compares o1 with one rate per game status, from the same counts."""
    rows = scored.filter(
        (pl.col("season") == 2026)
        & pl.col("week").is_between(*weeks)
        & pl.col("played").is_not_null()
    )
    rates = {}
    for status in ("Questionable", "Doubtful"):
        counts = [c for (s, _), c in odds.TABLE.items() if s == status]
        rates[status] = sum(p for p, _ in counts) / sum(n for _, n in counts)
    gaps = [(rates[s] - p) ** 2 for s, p in rows.select("status", "played").rows()]
    assert f"{sum(gaps) / len(gaps):.3f}" == expected


def test_brier_without_results(scored):
    assert odds.brier(scored.clear()) == (0, None, None)


def test_out_is_out_of_scope():
    with pytest.raises(ValueError):
        odds.percent("Out", None)
