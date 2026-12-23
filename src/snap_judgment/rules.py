"""Versioned call rules.

Rules see only the game status and the last practice status. They never receive
snap counts, so a call cannot depend on the outcome it is graded against.
A published version is frozen: change behaviour by adding a new version.
"""

PLAYS, SITS, NO_CALL = "plays", "sits", "no_call"
VERSIONS = ("v1", "v2")
CURRENT = "v2"


def make_call(version: str, status: str, practice: str | None) -> str:
    """Return a call for one player.

    status: "Questionable" or "Doubtful"; practice: "Full", "Limited", "DNP" or None.
    """
    if version not in VERSIONS:
        raise ValueError(f"unknown rule version: {version}")
    if status == "Doubtful":
        return SITS
    if status != "Questionable":
        raise ValueError(f"status out of scope: {status}")
    if practice == "Full":
        return PLAYS
    if practice == "DNP" and version == "v1":
        return SITS
    return NO_CALL
