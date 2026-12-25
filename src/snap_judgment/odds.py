"""Versioned odds of playing: past play rates by game status and last practice.

Frozen. A change is a new version that applies only to later weeks.
"""

import polars as pl

VERSION = "o1"
FIRST_LOCKED_WEEK = 17
# (played, players), 2022-2025. Practice None means none listed.
TABLE = {
    ("Questionable", "Full"): (770, 982),
    ("Questionable", "Limited"): (2196, 3143),
    ("Questionable", None): (65, 95),
    ("Questionable", "DNP"): (451, 864),
    ("Doubtful", None): (3, 519),  # any practice
}


def rate(status: str, practice: str | None) -> float:
    if status == "Doubtful":
        practice = None
    elif status != "Questionable":
        raise ValueError(f"status out of scope: {status}")
    played, players = TABLE[status, practice]
    return played / players


def percent(status: str, practice: str | None) -> int:
    return round(100 * rate(status, practice))


def brier(scored: pl.DataFrame) -> tuple[int, float | None, float | None]:
    """Players with a result, then the Brier score of these odds and of one rate for all.

    The score is the mean squared gap between the rate and what happened; lower is better.
    """
    rows = scored.filter(pl.col("played").is_not_null()).select("status", "practice", "played")
    if not rows.height:
        return 0, None, None
    flat = sum(p for p, _ in TABLE.values()) / sum(n for _, n in TABLE.values())
    model = sum((rate(status, practice) - played) ** 2 for status, practice, played in rows.rows())
    one = sum((flat - played) ** 2 for played in rows["played"])
    return rows.height, model / rows.height, one / rows.height
