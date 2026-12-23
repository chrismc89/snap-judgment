"""Save calls before kickoff, and check afterwards that they really were saved in time.

Each run writes a new folder under data/locked/ and never edits an old one. A lock
counts only if Git shows it was committed once, before kickoff, and not changed since.
"""

import hashlib
import json
import subprocess
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import polars as pl

from .join import EASTERN, build_calls, games, leave_out_unmatched
from .load import Tables
from .rules import CURRENT

LOCK_ROOT = Path("data/locked")
# Fixed types, so a lock with no players or no injuries listed still reads back the same way.
CALL_SHEET = {
    "season": pl.Int32, "week": pl.Int32, "game_id": pl.String, "kickoff": pl.String,
    "gsis_id": pl.String, "name": pl.String, "position": pl.String, "team": pl.String,
    "opponent": pl.String, "home": pl.Boolean, "status": pl.String, "practice": pl.String,
    "injury": pl.String, "last_week": pl.Int32, "last_snaps": pl.Float64,
    "v1": pl.String, "v2": pl.String,
}  # fmt: skip


class ShallowClone(RuntimeError):
    """Git history is cut short, so commit times and counts can't be trusted."""


@dataclass(frozen=True)
class GameStatus:
    game_id: str
    kickoff: datetime | None
    ready: bool
    reason: str


@dataclass(frozen=True)
class Plan:
    season: int
    week: int
    now: datetime
    source_updated_at: datetime
    games: list[GameStatus]
    calls: pl.DataFrame
    injuries: pl.DataFrame
    left_out: list[dict]
    warnings: list[str]

    @property
    def ready(self) -> list[GameStatus]:
        return [g for g in self.games if g.ready]


def report_due(kickoff: datetime) -> datetime:
    """When the final injury report should be out: 6 pm ET the day before kickoff,
    or two days before for Sunday and Monday games."""
    local = kickoff.astimezone(EASTERN)
    days = 2 if local.weekday() in (6, 0) else 1
    return datetime.combine(local.date() - timedelta(days=days), time(18), EASTERN)


def lock_folders(root: Path, season: int, week: int) -> list[Path]:
    return sorted(p.parent for p in root.glob(f"{season}-week-{week:02d}/*/meta.json"))


def locked_game_ids(root: Path, season: int, week: int) -> set[str]:
    ids: set[str] = set()
    for folder in lock_folders(root, season, week):
        meta = json.loads((folder / "meta.json").read_text())
        ids |= {g["game_id"] for g in meta["games"]}
    return ids


def plan_lock(
    tables: Tables,
    season: int,
    week: int,
    now: datetime,
    source_updated_at: datetime,
    allow_empty: frozenset[str] = frozenset(),
    only: frozenset[str] = frozenset(),
    root: Path = LOCK_ROOT,
) -> Plan:
    """Decide which games can be locked now, and build their calls. Writes nothing.

    `only` limits the plan to those game IDs; empty means the whole week.
    """
    this_week = (pl.col("season") == season) & (pl.col("week") == week)
    injuries = tables.injuries.filter(this_week & (pl.col("game_type") == "REG"))
    designated_teams = set(injuries.filter(pl.col("report_status").is_not_null())["team"])
    already = locked_game_ids(root, season, week)
    warnings = []

    statuses = []
    schedule = games(tables.schedules)
    listed = schedule.filter(this_week).sort("kickoff", "game_id", nulls_last=True)
    if only:
        listed = listed.filter(pl.col("game_id").is_in(list(only)))
    for g in listed.iter_rows(named=True):
        empty = [
            t
            for t in (g["away_team"], g["home_team"])
            if t not in designated_teams and t not in allow_empty
        ]
        if g["game_id"] in already:
            reason = "already locked"
        elif g["kickoff"] is None:
            reason = "no kickoff time yet"
        elif g["kickoff"] <= now:
            reason = "already kicked off"
        elif source_updated_at < report_due(g["kickoff"]):
            due = report_due(g["kickoff"])
            reason = f"waiting for data newer than {due:%a %b %d %H:%M} ET"
        elif empty:
            reason = f"no designations listed for {', '.join(empty)}"
        else:
            reason = ""
        statuses.append(GameStatus(g["game_id"], g["kickoff"], not reason, reason or "ready"))

    # Scope depends on earlier games, so say so if any of their snap counts are missing.
    earlier = schedule.filter((pl.col("season") == season) & (pl.col("week") < week))
    gaps = earlier.join(tables.snaps, on="game_id", how="anti")["game_id"].to_list()
    if gaps:
        warnings.append(f"no snap counts yet for earlier games: {', '.join(gaps)}")

    # One unknown player must not block a whole slate: leave him out and report it.
    usable, lost = leave_out_unmatched(replace(tables, injuries=injuries))
    lost = lost.filter(pl.col("game_id").is_in(listed["game_id"].to_list()))
    if lost.height:
        warnings.append(f"left out, no snap-count ID: {', '.join(lost['name'])}")

    ready_ids = [s.game_id for s in statuses if s.ready]
    left_out = lost.filter(pl.col("game_id").is_in(ready_ids)).to_dicts()
    calls = build_calls(usable).filter(this_week & pl.col("game_id").is_in(ready_ids))
    return Plan(season, week, now, source_updated_at, statuses, calls, injuries, left_out, warnings)


def write_lock(plan: Plan, root: Path = LOCK_ROOT) -> Path:
    if not plan.ready:
        raise ValueError("no games are ready to lock")
    locked_at = plan.now.astimezone(UTC)
    if any(g.kickoff <= locked_at for g in plan.ready):
        raise ValueError("a game in this plan has already kicked off")
    folder = root / f"{plan.season}-week-{plan.week:02d}" / locked_at.strftime("%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    plan.calls.with_columns(
        pl.col("kickoff").dt.convert_time_zone("UTC").dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    ).write_csv(folder / "calls.csv")
    plan.injuries.write_csv(folder / "injuries.csv")
    meta = {
        "season": plan.season,
        "week": plan.week,
        "locked_at": locked_at.isoformat(),
        "injuries_updated_at": plan.source_updated_at.astimezone(UTC).isoformat(),
        "rule_version": CURRENT,
        "games": [
            {"game_id": g.game_id, "kickoff": g.kickoff.astimezone(UTC).isoformat()}
            for g in plan.ready
        ],
        "left_out": plan.left_out,
        "warnings": plan.warnings,
        "sha256": {
            f: hashlib.sha256((folder / f).read_bytes()).hexdigest()
            for f in ("calls.csv", "injuries.csv")
        },
    }
    (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return folder


def _git(folder: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=folder, check=True, capture_output=True, text=True
    ).stdout.strip()


def refuse_shallow(folder: Path) -> None:
    if _git(folder, "rev-parse", "--is-shallow-repository") == "true":
        raise ShallowClone(
            "This is a shallow clone, so saved files can't be checked against Git history. "
            "Run `git fetch --unshallow` and try again."
        )


def committed_at(folder: Path) -> datetime | None:
    """Commit time of an untouched lock or snapshot folder; None if uncommitted or changed since."""
    if _git(folder, "status", "--porcelain", "--ignored", "--", "."):
        return None
    commits = _git(folder, "log", "--format=%cI", "--", ".").splitlines()
    return datetime.fromisoformat(commits[0]) if len(commits) == 1 else None


def _verified_folders(
    schedules: pl.DataFrame, season: int, week: int, root: Path
) -> tuple[list[tuple[Path, dict, set[str]]], list[str]]:
    """Each lock folder that holds up, its metadata and the games it counts for; and problems."""
    folders = lock_folders(root, season, week)
    if folders:
        refuse_shallow(folders[0])
    current = {g["game_id"]: g["kickoff"] for g in games(schedules).iter_rows(named=True)}
    counted, good, problems = [], set(), []
    for folder in folders:
        meta = json.loads((folder / "meta.json").read_text())
        when = committed_at(folder)
        if when is None:
            problems.append(f"{folder.name}: not committed, or changed after its first commit")
            continue
        ids = {g["game_id"] for g in meta["games"]} - good
        unknown = {i for i in ids if current.get(i) is None}
        late = {i for i in ids - unknown if when >= current[i]}
        problems += [
            f"{folder.name}: {i} has no kickoff time in the current schedule"
            for i in sorted(unknown)
        ]
        problems += [f"{folder.name}: {i} was committed after kickoff" for i in sorted(late)]
        ids -= unknown | late
        good |= ids
        counted.append((folder, meta, ids))
    return counted, problems


def read_verified(
    schedules: pl.DataFrame, season: int, week: int, root: Path = LOCK_ROOT
) -> tuple[pl.DataFrame | None, set[str], list[str]]:
    """Return locked calls that hold up, the games they cover, and why any others don't."""
    counted, problems = _verified_folders(schedules, season, week, root)
    frames = [
        pl.read_csv(folder / "calls.csv", schema=CALL_SHEET).filter(
            pl.col("game_id").is_in(list(ids))
        )
        for folder, _, ids in counted
    ]
    good = {i for _, _, ids in counted for i in ids}
    return (pl.concat(frames) if frames else None), good, problems


def read_left_out(
    schedules: pl.DataFrame, season: int, week: int, root: Path = LOCK_ROOT
) -> list[dict]:
    """Players left out of the locks that count, each from the folder that covers his game."""
    counted, _ = _verified_folders(schedules, season, week, root)
    return [p for _, meta, ids in counted for p in meta["left_out"] if p["game_id"] in ids]
