import subprocess
from dataclasses import replace
from pathlib import Path

import polars as pl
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


@pytest.fixture(scope="session")
def season(tables):
    """2026 only, with week 15 snap counts removed as they would be before the games."""
    this = pl.col("season") == 2026
    return replace(
        tables,
        injuries=tables.injuries.filter(this),
        schedules=tables.schedules.filter(this),
        snaps=tables.snaps.filter(this & (pl.col("week") < 15)),
    )


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    return tmp_path
