"""The chance a listed player takes a snap, from his listing and earlier games.

A logistic regression frozen as f1 in `forecast_f1.json`. A refit with other data or features
would be a new version, for later weeks only. Everything but `fit` runs without scikit-learn.
"""

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cache
from pathlib import Path, PurePosixPath

import polars as pl

from . import lock, play_rate
from .join import appearances, build_calls, designated, games, team_games
from .load import Tables
from .play_rate import counts
from .score import attach_outcomes, finished_games

VERSION = "f1"
SEASONS = (2022, 2025)
# Calls locked before this week were locked before f1 was published.
FIRST_LOCKED_WEEK = 17
MODEL = Path(__file__).with_name(f"forecast_{VERSION}.json")
FORECAST_ROOT = Path("data/forecasts")

LISTINGS = ["Doubtful", "Questionable, DNP", "Questionable, Full", "Questionable, Limited",
            "Questionable, none"]  # fmt: skip
POSITIONS = {
    "QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE", "T": "OL", "G": "OL", "C": "OL",
    "DE": "DL", "DT": "DL", "LB": "LB", "CB": "DB", "S": "DB", "K": "ST", "P": "ST", "LS": "ST",
}  # fmt: skip
ILLNESS_OR_REST = ["Illness", "Not injury related - resting player"]
OTHER = "Other"
INJURIES_KEPT = 14
# A rate counts as this many extra listings at the league rate. Set beforehand, not tuned.
PLAYER_SHRINK, TEAM_SHRINK = 5, 50
MOST_LISTINGS = 10
SHORT_WEEK = 5
# The penalty on large coefficients. The one with the best 2025 Brier score is used.
STRENGTHS = (0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0)

GROUPS = {"listing": pl.String, "position_group": pl.String, "injury_group": pl.String}
NUMBERS = {
    "illness_or_rest": pl.Int64, "last_share": pl.Float64, "last_three_share": pl.Float64,
    "games_played": pl.Int64, "weeks_in_a_row": pl.Int64, "week": pl.Int64,
    "questionable_before": pl.Int64, "player_rate": pl.Float64, "team_rate": pl.Float64,
    "short_week": pl.Int64, "after_bye": pl.Int64, "home": pl.Int64,
}  # fmt: skip
IDS = {"game_id": pl.String, "gsis_id": pl.String, "name": pl.String, "team": pl.String}


@cache
def read_model() -> dict:
    return json.loads(MODEL.read_text(encoding="utf-8"))


def listing_group(status: str, practice: str | None) -> str:
    """The same groups as the past play rate, with the same errors for any other listing."""
    counts(status, practice)
    return status if status == "Doubtful" else f"{status}, {practice or 'none'}"


def features(
    tables: Tables, season: int, week: int, listed: pl.DataFrame, model: dict | None = None
) -> pl.DataFrame:
    """One row of features per player in `listed`, the week's calls, in the same order.

    The first step drops every snap count and injury report from this week on, so nothing
    below can see them. This week's report comes only from `listed`.
    """
    model = model or read_model()
    this_season = pl.col("season") == season
    before = (pl.col("season") < season) | (this_season & (pl.col("week") < week))
    past = replace(
        tables,
        snaps=tables.snaps.filter(before),
        injuries=tables.injuries.filter(before & (pl.col("game_type") == "REG")),
    )

    # Snap share is the higher of offense and defense, in games this season where he took a
    # snap, for any team. A player with fewer than three such games gets the mean of those.
    shares = dict(
        appearances(past)
        .filter(this_season)
        .sort("week")
        .group_by("gsis_id")
        .agg(pl.max_horizontal("offense_pct", "defense_pct"))
        .iter_rows()
    )
    # On the report means any row, even with no game status, for any team, this season.
    reports = set(past.injuries.filter(this_season).select("gsis_id", "week").iter_rows())
    schedule: dict[str, list] = {}
    for team, when, kickoff in (
        team_games(tables.schedules)
        .filter(this_season & (pl.col("week") <= week))
        .sort("week")
        .select("team", "week", "kickoff")
        .iter_rows()
    ):
        schedule.setdefault(team, []).append((when, kickoff))

    # Earlier Questionable listings, this season and before, whether or not he was in scope.
    earlier = attach_outcomes(designated(past), past).filter(
        pl.col("report_status") == "Questionable", pl.col("played").is_not_null()
    )
    league = earlier["played"].mean()

    def played_and_listed(key: str) -> dict:
        found = earlier.group_by(key).agg(pl.col("played").sum(), pl.len())
        return {k: (played, n) for k, played, n in found.iter_rows()}

    # The player's history follows him to a new team; the team's rate is his current team's.
    players, teams = played_and_listed("gsis_id"), played_and_listed("team")

    def shrunk(found: tuple[int, int], extra: int) -> float:
        """With no earlier listings this is the league rate."""
        played, n = found
        return (played + extra * league) / (n + extra)

    rows = []
    for r in listed.iter_rows(named=True):
        him, team = r["gsis_id"], r["team"]
        if him not in shares:
            raise ValueError(f"no earlier {season} snaps for {r['name']} ({team}).")
        kickoff = next((k for w, k in schedule.get(team, []) if w == week), None)
        team_past = [(w, k) for w, k in schedule.get(team, []) if w < week]
        # Weeks in a row: back through the weeks his current team played, so a bye neither
        # counts nor breaks the run, until a week when he isn't on a report.
        in_a_row = 0
        for w, _ in reversed(team_past):
            if (him, w) not in reports:
                break
            in_a_row += 1
        # A team's first game, or one with no time set, is neither a short week nor after a bye.
        last_week, last_kickoff = team_past[-1] if team_past else (week - 1, None)
        short = kickoff and last_kickoff and (kickoff.date() - last_kickoff.date()).days
        mine = players.get(him, (0, 0))
        rows.append(
            {k: r[k] for k in IDS}
            | {
                "listing": listing_group(r["status"], r["practice"]),
                # A position not in the map has no group, which adds nothing to the sum.
                "position_group": model["positions"].get(r["position"]),
                "injury_group": r["injury"] if r["injury"] in model["injuries"] else OTHER,
                "illness_or_rest": int(r["injury"] in model["illness_or_rest"]),
                "last_share": shares[him][-1],
                "last_three_share": math.fsum(shares[him][-3:]) / len(shares[him][-3:]),
                "games_played": len(shares[him]),
                "weeks_in_a_row": in_a_row,
                "week": week,
                "questionable_before": min(mine[1], MOST_LISTINGS),
                "player_rate": shrunk(mine, PLAYER_SHRINK),
                "team_rate": shrunk(teams.get(team, (0, 0)), TEAM_SHRINK),
                "short_week": int(bool(short) and short <= SHORT_WEEK),
                "after_bye": int(last_week < week - 1),
                "home": int(r["home"]),
            }
        )
    return pl.DataFrame(rows, schema=IDS | GROUPS | NUMBERS)


def chance(row: dict, model: dict | None = None) -> float:
    """The chance he plays, from 0 to 1, for one row of features."""
    model = model or read_model()
    total = model["intercept"]
    for name, weights in model["groups"].items():
        total += weights.get(row[name], 0.0)
    for name, n in model["numbers"].items():
        total += n["weight"] * (row[name] - n["mean"]) / n["scale"]
    return 1 / (1 + math.exp(-total))


def forecasts(tables: Tables, season: int, week: int, listed: pl.DataFrame) -> pl.DataFrame:
    """The features, with `forecast` as a whole percent."""
    found = features(tables, season, week, listed)
    whole = [round(100 * chance(r)) for r in found.iter_rows(named=True)]
    return found.select(*IDS, pl.Series("forecast", whole, pl.Int64), *GROUPS, *NUMBERS)


# Fitting


def past_calls(tables: Tables) -> pl.DataFrame:
    """Calls and results for the seasons f1 is fitted on. Later seasons are never read."""
    past = tables.injuries.filter(pl.col("season").is_between(*SEASONS))
    scored = attach_outcomes(build_calls(replace(tables, injuries=past)), tables)
    return scored.filter(pl.col("played").is_not_null()).sort("season", "week", "gsis_id")


def common_injuries(scored: pl.DataFrame) -> list[str]:
    found = scored.drop_nulls("injury").group_by("injury").len()
    return found.sort("len", "injury", descending=[True, False])["injury"][:INJURIES_KEPT].to_list()


def training_rows(tables: Tables, scored: pl.DataFrame, maps: dict) -> pl.DataFrame:
    """Features one week at a time, by the same function the forecasts use, and the result."""
    weeks = scored.partition_by("season", "week", as_dict=True, maintain_order=True)
    built = [features(tables, s, w, rows, maps) for (s, w), rows in weeks.items()]
    return pl.concat(built).with_columns(scored["season"], scored["played"])


def solve(rows: pl.DataFrame, maps: dict, strength: float) -> dict:
    """Fit one model. Its numbers are centered and scaled by these rows alone."""
    from sklearn.linear_model import LogisticRegression

    options = {
        "listing": LISTINGS,
        "position_group": sorted(set(POSITIONS.values())),
        "injury_group": [*sorted(maps["injuries"]), OTHER],
    }
    numbers = {n: (rows[n].mean(), rows[n].std(ddof=0)) for n in NUMBERS}
    columns = [(rows[g] == o).cast(pl.Float64).alias(f"{g}={o}") for g in options
               for o in options[g]]  # fmt: skip
    columns += [((rows[n] - mean) / scale).alias(n) for n, (mean, scale) in numbers.items()]
    # The penalty gives one solution, and the tight tolerance reaches it on any machine.
    fitted = LogisticRegression(alpha=strength, solver="newton-cholesky", tol=1e-10, max_iter=1000)
    fitted.fit(pl.DataFrame(columns).to_numpy(), rows["played"].to_numpy())

    def tidy(value: float) -> float:
        return round(float(value), 10)

    weights = iter(fitted.coef_[0])
    return maps | {
        "intercept": tidy(fitted.intercept_[0]),
        "groups": {g: {o: tidy(next(weights)) for o in options[g]} for g in options},
        "numbers": {
            n: {"weight": tidy(next(weights)), "mean": tidy(mean), "scale": tidy(scale)}
            for n, (mean, scale) in numbers.items()
        },
    }


def scores(rows: pl.DataFrame, model: dict) -> tuple[float, float]:
    """Brier score and log loss, lower is better."""
    pairs = [(chance(r, model), r["played"]) for r in rows.iter_rows(named=True)]
    brier = math.fsum((c - played) ** 2 for c, played in pairs) / len(pairs)
    log_loss = -math.fsum(math.log(c if played else 1 - c) for c, played in pairs) / len(pairs)
    return brier, log_loss


def fit(tables: Tables) -> tuple[dict, dict[float, tuple[float, float]]]:
    """Choose the strength on the last season, then fit on all of them."""
    scored = past_calls(tables)
    maps = {
        "positions": POSITIONS,
        "injuries": common_injuries(scored),
        "illness_or_rest": ILLNESS_OR_REST,
    }
    rows = training_rows(tables, scored, maps)
    last = pl.col("season") == SEASONS[1]
    check = {s: scores(rows.filter(last), solve(rows.filter(~last), maps, s)) for s in STRENGTHS}
    best = min(check, key=lambda s: check[s][0])
    model = {"version": VERSION, "seasons": list(SEASONS), "players": rows.height, "strength": best}
    return model | solve(rows, maps, best), check


def values(model: dict) -> dict[str, float]:
    """Every fitted number by name, to print or compare."""
    named = {"intercept": model["intercept"]}
    named |= {f"{g}: {o}": w for g, found in model["groups"].items() for o, w in found.items()}
    return named | {f"{n} {k}": v for n, d in model["numbers"].items() for k, v in d.items()}


def write_model(model: dict) -> Path:
    if MODEL.exists():
        raise FileExistsError(f"{MODEL.name} exists, and {VERSION} is frozen. Nothing saved.")
    MODEL.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8", newline="\n")
    return MODEL


# Saving forecasts beside a lock


class NotReady(RuntimeError):
    """A game can't be forecast now. The message says why."""


@dataclass(frozen=True)
class Plan:
    season: int
    week: int
    snapshot: str
    # Each game's ID, first known kickoff, lock folder and the hashes of its two files.
    games: list[dict]
    rows: pl.DataFrame
    listed: pl.DataFrame


def sha256(path: Path) -> str:
    """Hash with \\n line ends, so a Windows checkout gives the hash the lock saved."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def plan_forecast(
    tables: Tables,
    season: int,
    week: int,
    now: datetime,
    only: list[str],
    snapshot: str,
    lock_root: Path = lock.LOCK_ROOT,
    root: Path = FORECAST_ROOT,
) -> Plan:
    """Forecast every player in the locks of the chosen games. Writes nothing."""
    schedule = games(tables.schedules).filter(pl.col("season") == season)
    kickoffs = dict(schedule.filter(pl.col("week") == week).select("game_id", "kickoff").rows())
    unknown = sorted(set(only) - set(kickoffs))
    if unknown:
        raise NotReady(f"Not a week {week} game: {', '.join(unknown)}.")
    done = finished_games(tables.snaps)
    gaps = schedule.filter(pl.col("week") == week - 1, ~pl.col("game_id").is_in(done))
    if gaps.height:
        raise NotReady(f"Snapshot {snapshot} lacks week {week - 1} snap counts.")

    # What `lock.read_verified` accepts, with the folder each game counts from.
    counted, problems = lock._verified_folders(tables.schedules, season, week, lock_root)
    locks = {game: (folder, meta) for folder, meta, ids in counted for game in ids}
    saved = lock.locked_game_ids(root, season, week)
    chosen, sheets, blocked = [], [], []
    for game in dict.fromkeys(only):
        if game in saved:
            blocked.append(f"{game} already has a saved forecast")
            continue
        # The snapshot may be older than the lock, so either kickoff time can stop a forecast.
        known = [kickoffs[game]] if kickoffs[game] else []
        if game in locks:
            folder, meta = locks[game]
            known += [
                datetime.fromisoformat(g["kickoff"]) for g in meta["games"] if g["game_id"] == game
            ]
        if known and min(known) <= now:
            blocked.append(f"{game} already kicked off")
            continue
        if game not in locks:
            why = [p for p in problems if game in p or "not committed" in p]
            blocked.append(f"{game} has no valid lock" + (f" ({'; '.join(why)})" if why else ""))
            continue
        hashes = {f: sha256(folder / f) for f in ("calls.csv", "injuries.csv")}
        changed = [f for f, found in hashes.items() if found != meta["sha256"][f]]
        if changed:
            blocked.append(
                f"{game}: the lock's {' and '.join(changed)} doesn't match its meta.json"
            )
            continue
        chosen.append(
            {
                "game_id": game,
                "kickoff": min(known).astimezone(UTC).isoformat(),
                "lock": folder.as_posix(),
                "calls_sha256": hashes["calls.csv"],
                "injuries_sha256": hashes["injuries.csv"],
            }
        )
        sheet = pl.read_csv(folder / "calls.csv", schema=lock.CALL_SHEET)
        sheets.append(sheet.filter(pl.col("game_id") == game))
    if blocked:
        raise NotReady(f"Not ready: {', '.join(blocked)}.")
    listed = pl.concat(sheets)
    rows = forecasts(tables, season, week, listed)
    return Plan(season, week, snapshot, chosen, rows, listed)


def write_forecast(plan: Plan, now: datetime, root: Path = FORECAST_ROOT) -> Path:
    if plan.week < FIRST_LOCKED_WEEK:
        raise NotReady(f"{VERSION} forecasts are saved only from week {FIRST_LOCKED_WEEK}.")
    if any(datetime.fromisoformat(g["kickoff"]) <= now for g in plan.games):
        raise NotReady("A game in this forecast has already kicked off.")
    saved_at = now.astimezone(UTC)
    folder = root / f"{plan.season}-week-{plan.week:02d}" / saved_at.strftime("%Y%m%dT%H%M%SZ")
    if folder.exists():
        raise NotReady(f"{folder.as_posix()} was saved this second. Try again.")
    folder.mkdir(parents=True)
    plan.rows.write_csv(folder / "forecasts.csv")
    meta = {
        "season": plan.season,
        "week": plan.week,
        "forecast_at": saved_at.isoformat(),
        "forecast_version": VERSION,
        "snapshot": plan.snapshot,
        "games": plan.games,
        "sha256": {"forecasts.csv": sha256(folder / "forecasts.csv")},
    }
    text = json.dumps(meta, indent=2) + "\n"
    (folder / "meta.json").write_text(text, encoding="utf-8", newline="\n")
    return folder


# Checking saved forecasts

SAVED = IDS | {"forecast": pl.Int64}


def read_verified(
    schedules: pl.DataFrame,
    season: int,
    week: int,
    root: Path = FORECAST_ROOT,
    lock_root: Path = lock.LOCK_ROOT,
) -> tuple[pl.DataFrame, list[str]]:
    """Return the saved forecasts that hold up, and why any others don't.

    A forecast counts if it was committed once, before kickoff, and not changed since, and if it
    covers exactly the players in the lock that counts for its game.
    """
    rows, problems = [], []
    if week < FIRST_LOCKED_WEEK:
        return pl.DataFrame(schema=SAVED), problems
    locks = {
        game: (folder, sheet_players(folder, game))
        for folder, _, ids in lock._verified_folders(schedules, season, week, lock_root)[0]
        for game in ids
    }
    counted, found = lock._verified_folders(schedules, season, week, root)
    for problem in found:
        name, _, reason = problem.partition(": ")
        meta = json.loads((root / f"{season}-week-{week:02d}" / name / "meta.json").read_bytes())
        ids = [g["game_id"] for g in meta["games"]]
        # A fault in one game starts with its ID. Any other fault is the whole folder's.
        game, _, rest = reason.partition(" ")
        named = [(game, rest)] if game in ids else [(i, reason) for i in ids]
        problems += [f"forecast {name}: {i}: {why}" for i, why in named]
    for folder, meta, ids in counted:
        saved, fault = saved_rows(folder, meta, season, week)
        sources = {g["game_id"]: g for g in meta["games"] if g["game_id"] in ids}
        for game, source in sources.items():
            reason = fault or game_fault(source, saved[game], locks.get(game))
            if reason:
                problems.append(f"forecast {folder.name}: {game}: {reason}")
            else:
                rows += [(game, *him, int(percent)) for *him, percent in saved[game]]
    missing = set(locks) - lock.locked_game_ids(root, season, week)
    problems += [
        f"forecast: {game} has no saved forecast" for game in sorted(missing) if locks[game][1]
    ]
    return pl.DataFrame(rows, schema=SAVED, orient="row"), problems


def sheet_players(folder: Path, game: str) -> list[tuple]:
    sheet = pl.read_csv(folder / "calls.csv", schema=lock.CALL_SHEET)
    return sheet.filter(pl.col("game_id") == game).select("gsis_id", "name", "team").rows()


def saved_rows(
    folder: Path, meta: dict, season: int, week: int
) -> tuple[dict[str, list[tuple]], str | None]:
    """Each game's saved ID, name, team and forecast as text, or what is wrong with the folder."""
    file = folder / "forecasts.csv"
    wanted = (VERSION, season, week)
    if tuple(meta.get(k) for k in ("forecast_version", "season", "week")) != wanted:
        return {}, f"its meta.json is not for {VERSION}, {season} week {week}"
    try:
        if sha256(file) != meta.get("sha256", {}).get(file.name):
            return {}, f"{file.name} doesn't match its meta.json"
        table = pl.read_csv(file, infer_schema=False).select(list(SAVED))
    except (OSError, pl.exceptions.PolarsError) as error:
        return {}, f"{file.name} is missing or can't be read ({type(error).__name__})"
    saved = {g["game_id"]: [] for g in meta["games"]}
    for game, *rest in table.iter_rows():
        saved.setdefault(game, []).append(tuple(rest))
    return saved, None


def game_fault(
    source: dict, saved: list[tuple], locked: tuple[Path, list[tuple]] | None
) -> str | None:
    """Why one game's forecasts don't count, or None. `source` is the lock they were made from."""
    if locked is None:
        return "it has no lock that counts"
    folder, players = locked
    if PurePosixPath(source.get("lock", "")).name != folder.name:
        return f"it was not made from the lock that counts, {folder.name}"
    for name in ("calls", "injuries"):
        if source.get(f"{name}_sha256") != sha256(folder / f"{name}.csv"):
            return f"the lock's {name}.csv is not the one it was made from"
    if Counter(row[:3] for row in saved) != Counter(players):
        return "its players don't match the lock's"
    if not all(p and p.isascii() and p.isdigit() and int(p) <= 100 for *_, p in saved):
        return "a forecast is not a whole number from 0 to 100"
    return None


# Grading


def brier_text(scored: pl.DataFrame, brier: float | None) -> str:
    """The forecast's Brier score beside simpler ones, all for the players with a result."""
    pending = scored["played"].null_count()
    others = play_rate.brier(scored)
    if others is None:
        text = "no graded players yet"
    else:
        shown = {VERSION: brier, "past play rate": others.pop("by group"), **others}
        scores_text = "   ".join(f"{name} {score:.3f}" for name, score in shown.items())
        text = f"{scored.height - pending:>3} players   {scores_text}"
    return text + (f"   pending {pending}" if pending else "")


def locked_text(calls: pl.DataFrame) -> str:
    """Grade the whole percents published for locked calls, not exact values."""
    shown = calls.filter(pl.col("record") == "locked", pl.col("forecast").is_not_null())
    pairs = shown.filter(pl.col("played").is_not_null()).select("forecast", "played").rows()
    brier = math.fsum((f / 100 - played) ** 2 for f, played in pairs) / (len(pairs) or 1)
    return brier_text(shown, brier)


# Each band includes its lower end, and the last includes 100%.
BANDS = (0, 20, 40, 60, 80, 90, 100)


def calibration_text(pairs: list[tuple[float, bool]]) -> str:
    """Players, average chance and share who played, for each band of exact chances."""
    shown = []
    for low, high in zip(BANDS, BANDS[1:], strict=False):
        band = [
            (c, played)
            for c, played in pairs
            if low / 100 <= c and (c < high / 100 or high == BANDS[-1])
        ]
        n, average, share = len(band), "-", "-"
        if n:
            average = f"{math.fsum(c for c, _ in band) / n:.0%}"
            share = f"{sum(played for _, played in band) / n:.0%}"
        shown.append(f"{low}-{high}% {n}, {average}, {share}")
    return "   ".join(shown)


def backtest_lines(tables: Tables, scored: pl.DataFrame) -> list[str]:
    """Brier scores from exact values. `scored` is one season's backtest calls with results."""
    first, last = SEASONS
    lines = [f"Forecast {VERSION}, from {first}-{last}. BACKTEST. Brier score, lower is better:"]
    done = scored.filter(pl.col("played").is_not_null()).sort("season", "week", "gsis_id")
    if not done.height:
        return [*lines, "no graded players yet"]
    model = read_model()
    rows = training_rows(tables, done, model)
    for label, weeks in (
        ("2026 weeks 2-14", pl.col("week") <= 14),
        ("2026 week 15", pl.col("week") == 15),
        ("2026 weeks 15+", pl.col("week") >= 15),
    ):
        graded = rows.filter(weeks)
        brier = scores(graded, model)[0] if graded.height else None
        lines.append(f"{label:<15}   {brier_text(scored.filter(weeks), brier)}")
    tuned = rows.filter(pl.col("week") <= 14)
    pairs = [(chance(r, model), r["played"]) for r in tuned.iter_rows(named=True)]
    return [
        *lines,
        "Calibration, 2026 weeks 2-14: forecast, players, average forecast, share who played",
        calibration_text(pairs),
    ]
