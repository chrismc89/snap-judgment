"""The frozen odds table matches the data it was counted from."""

import polars as pl
import pytest

from snap_judgment import odds


def test_table_matches_past_seasons(scored):
    past = scored.filter((pl.col("season") < 2026) & pl.col("played").is_not_null())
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


def test_out_is_out_of_scope():
    with pytest.raises(ValueError):
        odds.percent("Out", None)
