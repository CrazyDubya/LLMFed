"""Annual event prestige: a pay-per-view that comes back each year builds a name.

A promotion's pay-per-view with the same name as earlier ones (the same
event, a year on) carries the reputation of its last five editions. Each
edition adds 8 points per star above 3 (and takes 8 per star below), from a
start of 50, kept between 20 and 100. A first edition, or a show that isn't a
pay-per-view, sits at 50 and changes nothing.

Buys scale with it: 1 + (prestige - 50) / 250, so a 100-prestige event sells
20% more and a 20-prestige one 12% fewer. Nothing here is random.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.game_models import ShowDB

START = 50
PER_STAR = 8
FLOOR, CAP = 20, 100
LAST_EDITIONS = 5
SCALE = 250.0


def editions(db: Session, show: ShowDB) -> List[ShowDB]:
    if show is None or show.show_type != "ppv" or not show.name or not show.game_date:
        return []
    return (db.query(ShowDB)
            .filter(ShowDB.federation_id == show.federation_id, ShowDB.id != show.id, ShowDB.show_type == "ppv",
                    func.lower(ShowDB.name) == show.name.lower(), ShowDB.is_completed.is_(True),
                    ShowDB.is_canceled.is_(False), ShowDB.overall_rating.isnot(None),
                    ShowDB.game_date < show.game_date)
            .order_by(ShowDB.game_date.desc()).limit(LAST_EDITIONS).all())


def prestige(db: Session, show: ShowDB) -> Dict:
    past = editions(db, show)
    score = START + sum(round((s.overall_rating - 3.0) * PER_STAR) for s in past)
    score = max(FLOOR, min(CAP, score))
    return {"prestige": score, "editions": len(past),
            "buys_multiplier": round(1.0 + (score - START) / SCALE, 3),
            "past": [{"date": s.game_date[:4], "rating": round(s.overall_rating, 1)} for s in past]}


def buys_multiplier(db: Session, show: ShowDB) -> float:
    if show is None or show.show_type != "ppv":
        return 1.0
    return prestige(db, show)["buys_multiplier"]
