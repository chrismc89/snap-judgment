"""How often players with the same listing played in past seasons. History, not a call.

The counts are frozen as r1. New counts would be a new version, for later weeks only.
"""

import polars as pl

VERSION = "r1"
SEASONS = (2022, 2025)
# Calls locked before this week were locked before the rates were published.
FIRST_LOCKED_WEEK = 17

# Played and players, by last practice status. A test rebuilds these from the data.
QUESTIONABLE = {"Full": (770, 982), "Limited": (2196, 3143), None: (65, 95), "DNP": (451, 864)}
DOUBTFUL = (3, 519)


def counts(status: str, practice: str | None) -> tuple[int, int]:
    """Played and players for one listing. It never receives snap counts."""
    if practice not in QUESTIONABLE:
        raise ValueError(f"unknown practice status: {practice!r}")
    if status == "Doubtful":
        return DOUBTFUL
    if status != "Questionable":
        raise ValueError(f"status out of scope: {status!r}")
    return QUESTIONABLE[practice]


def play_rate(status: str, practice: str | None) -> int:
    """The past play rate as a whole percent."""
    played, players = counts(status, practice)
    return round(100 * played / players)


def share(*groups: tuple[int, int]) -> float:
    return sum(played for played, _ in groups) / sum(players for _, players in groups)


def brier(scored: pl.DataFrame) -> dict[str, float] | None:
    """Brier scores for the players with a result, from exact counts; None if there are none."""
    done = scored.filter(pl.col("played").is_not_null())
    if not done.height:
        return None
    alone = {"Questionable": share(*QUESTIONABLE.values()), "Doubtful": share(DOUBTFUL)}
    overall = share(*QUESTIONABLE.values(), DOUBTFUL)
    totals = {"by group": 0.0, "status alone": 0.0, "one overall rate": 0.0}
    for status, practice, played in done.select("status", "practice", "played").iter_rows():
        chances = (share(counts(status, practice)), alone[status], overall)
        for name, chance in zip(totals, chances, strict=True):
            totals[name] += (chance - played) ** 2
    return {name: total / done.height for name, total in totals.items()}


def brier_text(scored: pl.DataFrame) -> str:
    """The Brier scores in words, with any players still waiting for a result."""
    pending = scored["played"].null_count()
    scores = brier(scored)
    if scores is None:
        text = "no graded players yet"
    else:
        shown = "   ".join(f"{name} {score:.3f}" for name, score in scores.items())
        text = f"{scored.height - pending:>3} players   {shown}"
    return text + (f"   pending {pending}" if pending else "")
