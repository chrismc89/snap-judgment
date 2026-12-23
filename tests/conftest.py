from pathlib import Path

import pytest

from snap_judgment.join import build_calls
from snap_judgment.load import read_snapshot
from snap_judgment.score import attach_outcomes

# Pinned, so a newer snapshot never moves the published numbers.
SNAPSHOT = Path(__file__).parent.parent / "data/snapshots/2026-12-23"


@pytest.fixture(scope="session")
def tables():
    return read_snapshot(SNAPSHOT)


@pytest.fixture(scope="session")
def calls(tables):
    return build_calls(tables)


@pytest.fixture(scope="session")
def scored(calls, tables):
    return attach_outcomes(calls, tables)
