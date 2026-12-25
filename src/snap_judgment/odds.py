"""Versioned odds of playing: past play rates by game status and last practice.

Frozen. A change is a new version that applies only to later weeks.
"""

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
