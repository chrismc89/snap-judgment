"""Fetch nflverse tables, keep only the columns we use, and save dated snapshots."""

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import polars as pl

SNAPSHOT_ROOT = Path("data/snapshots")
INJURIES_URL = (
    "https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.parquet"
)
# The schedule file also carries betting lines; they are deliberately not listed here.
COLUMNS = {
    "injuries": [
        "season", "game_type", "team", "week", "gsis_id", "position", "full_name",
        "report_primary_injury", "report_status", "practice_status",
    ],
    "snaps": [
        "game_id", "season", "game_type", "week", "player", "pfr_player_id", "team",
        "offense_snaps", "offense_pct", "defense_snaps", "defense_pct", "st_snaps",
    ],
    "schedules": [
        "game_id", "season", "game_type", "week", "gameday", "gametime", "away_team", "home_team",
    ],
    "players": ["gsis_id", "pfr_id"],
}  # fmt: skip


@dataclass(frozen=True)
class Tables:
    injuries: pl.DataFrame
    snaps: pl.DataFrame
    schedules: pl.DataFrame
    players: pl.DataFrame


def fetch(seasons: list[int]) -> Tables:
    """Download current tables. Caching is off so a lock never uses stale data."""
    import nflreadpy as nfl
    from nflreadpy.config import update_config

    update_config(cache_mode="off", verbose=False)
    raw = {
        "injuries": nfl.load_injuries(seasons),
        "snaps": nfl.load_snap_counts(seasons),
        "schedules": nfl.load_schedules(seasons),
        "players": nfl.load_players(),
    }
    return Tables(**{name: df.select(COLUMNS[name]) for name, df in raw.items()})


def injuries_updated_at(season: int) -> datetime:
    """When nflverse last replaced the season's injury file."""
    import requests

    resp = requests.head(INJURIES_URL.format(season=season), allow_redirects=True, timeout=30)
    resp.raise_for_status()
    return parsedate_to_datetime(resp.headers["Last-Modified"]).astimezone(UTC)


def save_snapshot(tables: Tables, root: Path = SNAPSHOT_ROOT, now: datetime | None = None) -> Path:
    path = root / (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    if path.exists():
        raise FileExistsError(f"{path} already exists; snapshots are never overwritten")
    path.mkdir(parents=True)
    for name in COLUMNS:
        getattr(tables, name).write_parquet(path / f"{name}.parquet", compression="zstd")
    return path


def newest_snapshot() -> Path:
    found = sorted(p for p in SNAPSHOT_ROOT.glob("*") if p.is_dir())
    if not found:
        raise FileNotFoundError("no snapshot found; run `snap fetch` first")
    return found[-1]


def read_snapshot(path: Path | None = None) -> Tables:
    """Read a snapshot; the newest one by default."""
    path = path or newest_snapshot()
    return Tables(**{name: pl.read_parquet(path / f"{name}.parquet") for name in COLUMNS})
