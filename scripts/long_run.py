"""Play whole worlds for years and chart how the numbers drift.

    python scripts/long_run.py --years 5 --seeds 1 2 3 --out long-run

Each seed is a fresh world with only AI promotions and no LLM. Every four
weeks it writes down popularity, morale, money, title changes and the like, so
a rule that slowly pushes everybody to 100 (or to zero) shows up here before a
player feels it. ``LIMITS`` are wide on purpose: they catch a runaway number,
not a matter of taste. The run exits 1 when a final value is outside them.
"""

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.pop("LLMFED_USE_LLM", None)

from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

from game_service import day_health
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, WorldStateDB,
)

SAMPLE_DAYS = 28
# final value of each measure: (lowest, highest) we'd call healthy
LIMITS = {
    "popularity_mean": (25, 85),
    "popularity_at_top": (0, 0.35),     # share of the roster at 95 or more
    "morale_mean": (30, 95),
    "morale_at_zero": (0, 0.10),        # share of the roster at 5 or less
    "broke_promotions": (0, 0.5),       # share of promotions under $0
    "signed_share": (0.4, 1.0),
    "match_rating_mean": (1.5, 4.5),
    "failed_steps": (0, 0),             # parts of a day that broke (game_service.day_health)
}


def sample(db, world) -> dict:
    """One row of the chart: how the world stands today."""
    wrestlers = db.query(GameWrestlerDB.popularity, GameWrestlerDB.morale, GameWrestlerDB.is_injured).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active).all()
    feds = db.query(GameFederationDB.budget, GameFederationDB.prestige).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_active).all()
    signed = db.query(func.count(func.distinct(ContractDB.wrestler_id))).filter(
        ContractDB.world_id == world.id, ContractDB.status == "active").scalar() or 0
    reigns = db.query(func.count(ChampionshipHistoryDB.id)).join(
        ChampionshipDB, ChampionshipHistoryDB.championship_id == ChampionshipDB.id).filter(
        ChampionshipDB.world_id == world.id).scalar() or 0
    matches, rating = db.query(func.count(MatchDB.id), func.avg(MatchDB.match_rating)).filter(
        MatchDB.world_id == world.id, MatchDB.is_completed).one()
    problems = db.query(WorldStateDB).filter_by(world_id=world.id, key=day_health.STATE_KEY).first()
    pops = [w.popularity or 0 for w in wrestlers] or [0]
    morale = [w.morale or 0 for w in wrestlers] or [0]
    n = max(1, len(wrestlers))
    return {
        "date": world.current_game_date,
        "wrestlers": len(wrestlers),
        "popularity_mean": round(statistics.mean(pops), 1),
        "popularity_at_top": round(sum(p >= 95 for p in pops) / n, 3),
        "morale_mean": round(statistics.mean(morale), 1),
        "morale_at_zero": round(sum(m <= 5 for m in morale) / n, 3),
        "injured": round(sum(bool(w.is_injured) for w in wrestlers) / n, 3),
        "budget_median": round(statistics.median([f.budget or 0 for f in feds] or [0])),
        "broke_promotions": round(sum((f.budget or 0) < 0 for f in feds) / max(1, len(feds)), 3),
        "prestige_mean": round(statistics.mean([f.prestige or 0 for f in feds] or [0]), 1),
        "signed_share": round(min(1.0, signed / n), 3),
        "title_reigns": reigns,
        "matches": matches,
        "match_rating_mean": round(rating or 0, 2),
        "failed_steps": len(problems.value) if problems else 0,
    }


def problems(row: dict, limits: dict = LIMITS) -> list:
    """Which measures ended outside their limits, in plain words."""
    return [
        f"{key} ended at {row[key]}, outside {low} to {high}"
        for key, (low, high) in limits.items() if not low <= row[key] <= high
    ]


def play(seed: int, days: int) -> dict:
    """Play one seeded world and return its samples."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    try:
        world = create_world(db, f"Long run {seed}", world_config={"seed": seed})
        rows, start, left = [sample(db, world)], time.perf_counter(), days
        while left > 0:
            step = min(SAMPLE_DAYS, left)
            WorldTicker(db, world.id).tick(days=step)
            left -= step
            db.expire_all()
            rows.append(sample(db, world))
        return {"seed": seed, "days": days, "seconds": round(time.perf_counter() - start, 1),
                "samples": rows, "problems": problems(rows[-1])}
    finally:
        db.close()
        engine.dispose()


def table(runs: list) -> str:
    """The runs as Markdown: the start, each year, and the end."""
    keys = [k for k in runs[0]["samples"][0] if k != "date"]
    out = ["| seed | date | " + " | ".join(keys) + " |", "|" + " --- |" * (len(keys) + 2)]
    for run in runs:
        rows = run["samples"]
        shown = rows[::13] + ([rows[-1]] if (len(rows) - 1) % 13 else [])
        out += [f"| {run['seed']} | {r['date']} | " + " | ".join(str(r[k]) for k in keys) + " |" for r in shown]
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--years", type=float, default=5)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--out", type=Path, default=None, help="folder for long-run.json and long-run.md")
    args = parser.parse_args(argv)
    runs = [play(seed, max(1, round(args.years * 364))) for seed in args.seeds]
    text = table(runs)
    print(text)
    for run in runs:
        print(f"seed {run['seed']}: {run['seconds']}s; " + ("; ".join(run["problems"]) or "all within limits"))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "long-run.json").write_text(json.dumps(runs, indent=2) + "\n")
        (args.out / "long-run.md").write_text(text + "\n")
    return 1 if any(run["problems"] for run in runs) else 0


if __name__ == "__main__":
    raise SystemExit(main())
