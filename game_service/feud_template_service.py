"""Feud templates: pick a kind of feud and get its beats laid out on the calendar.

Four templates, each a run of four to six beats: revenge, jealousy, underdog
and betrayal. A plan casts the first wrestler as the protagonist and the
second as the antagonist, puts the last beat (the blowoff match) on the
promotion's next PPV at least two weeks away, and spreads the other beats
over its upcoming shows before that, earliest first. A beat with no show to
go on gets no date and says so. A plan only suggests: starting the feud
saves the plan on the storyline (``ai_notes["template_plan"]``), where the
feud page shows it, and books nothing.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PPVEventDB, ShowDB, WorldDB

# (segment kind, what happens, who leads: "a" protagonist, "b" antagonist, "both")
TEMPLATES: Dict[str, Dict] = {
    "revenge": {"label": "Revenge", "name": "Unfinished Business", "beats": [
        ("angle", "{b} jumps {a} from behind", "b"),
        ("promo", "{a} vows to make {b} pay", "a"),
        ("match", "{a} goes after {b}; it ends in chaos", "both"),
        ("angle", "{b} takes out {a}'s friend", "b"),
        ("match", "{a} gets revenge on {b}", "both"),
    ]},
    "jealousy": {"label": "Jealousy", "name": "Green With Envy", "beats": [
        ("promo", "{a} gets the spotlight; {b} isn't happy", "a"),
        ("angle", "{b} costs {a} a match", "b"),
        ("promo", "{b} says {a} is overrated", "b"),
        ("match", "{a} and {b} settle who is better", "both"),
    ]},
    "underdog": {"label": "Underdog", "name": "Against the Odds", "beats": [
        ("promo", "{b} brushes {a} off as nobody", "b"),
        ("match", "{a} upsets one of {b}'s friends", "a"),
        ("promo", "{a} asks {b} for a shot", "a"),
        ("angle", "{b} attacks {a} to stop the match", "b"),
        ("promo", "{a} refuses to back down", "a"),
        ("match", "{a} faces {b} with everything on the line", "both"),
    ]},
    "betrayal": {"label": "Betrayal", "name": "Broken Trust", "beats": [
        ("match", "{a} and {b} team up and win", "both"),
        ("angle", "{b} turns on {a}", "b"),
        ("promo", "{b} explains why", "b"),
        ("promo", "{a} wants answers", "a"),
        ("match", "Former partners {a} and {b} collide", "both"),
    ]},
}
PPV_LEAD_DAYS = 14


class TemplateError(ValueError):
    """A plan that can't be made."""


def _signed(db: Session, fed: GameFederationDB, wid: str) -> Optional[GameWrestlerDB]:
    if db.query(ContractDB.id).filter(ContractDB.federation_id == fed.id, ContractDB.wrestler_id == wid,
                                      ContractDB.status == "active").first() is None:
        return None
    return db.get(GameWrestlerDB, wid)


def plan(db: Session, world: WorldDB, fed: GameFederationDB, kind: str, a_id: str, b_id: str) -> Dict:
    if kind not in TEMPLATES:
        raise TemplateError("Pick revenge, jealousy, underdog or betrayal.")
    if a_id == b_id:
        raise TemplateError("A feud needs two different wrestlers.")
    a, b = _signed(db, fed, a_id), _signed(db, fed, b_id)
    if a is None or b is None:
        raise TemplateError("Both wrestlers need to be signed to your promotion.")
    tpl = TEMPLATES[kind]
    today = world.current_game_date
    try:
        floor = (date.fromisoformat(today) + timedelta(days=PPV_LEAD_DAYS)).isoformat()
    except (TypeError, ValueError):
        floor = today
    ppv = (db.query(PPVEventDB).filter(PPVEventDB.federation_id == fed.id, PPVEventDB.is_completed.isnot(True),
                                       PPVEventDB.scheduled_date >= floor)
           .order_by(PPVEventDB.scheduled_date).first())
    end = ppv.scheduled_date if ppv else None
    q = db.query(ShowDB).filter(ShowDB.federation_id == fed.id, ShowDB.is_completed.isnot(True),
                                ShowDB.is_canceled.isnot(True), ShowDB.game_date >= today)
    if end:
        q = q.filter(ShowDB.game_date < end)
    shows = q.order_by(ShowDB.game_date, ShowDB.id).all()
    build = tpl["beats"][:-1]
    slots: List[Optional[ShowDB]] = [None] * len(build)
    if shows:
        step = len(shows) / len(build)
        used = set()
        for i in range(len(build)):
            idx = min(len(shows) - 1, int(i * step))
            while idx in used and idx < len(shows) - 1:
                idx += 1
            if idx not in used:
                used.add(idx)
                slots[i] = shows[idx]
    names = {"a": a.name, "b": b.name}
    beats = []
    for i, ((seg, text, lead), show) in enumerate(zip(build, slots), 1):
        beats.append({"step": i, "segment": seg, "title": text.format(**names), "lead": lead,
                      "date": show.game_date if show else None, "show_id": show.id if show else None,
                      "show": show.name if show else None})
    seg, text, lead = tpl["beats"][-1]
    beats.append({"step": len(beats) + 1, "segment": seg, "title": text.format(**names), "lead": lead,
                  "date": end, "show_id": ppv.show_id if ppv else None, "show": ppv.name if ppv else None})
    return {"kind": kind, "label": tpl["label"], "name": tpl["name"],
            "protagonist": {"wrestler_id": a.id, "name": a.name}, "antagonist": {"wrestler_id": b.id, "name": b.name},
            "beats": beats, "destination": {"name": ppv.name, "date": ppv.scheduled_date} if ppv else None}


def start(db: Session, world: WorldDB, fed: GameFederationDB, kind: str, a_id: str, b_id: str) -> Dict:
    from game_service.storyline_service import create_storyline

    p = plan(db, world, fed, kind, a_id, b_id)
    from game_service import respect_service
    truce = respect_service.at_peace(db, a_id, b_id, world.current_game_date)
    if truce:
        raise TemplateError(f"They shook hands after their last feud; no new feud between them until {truce}")
    storyline = create_storyline(db, world.id, fed.id, wrestler_ids=[a_id, b_id], storyline_type="feud",
                                 name=p["name"], description=f"A {p['label'].lower()} feud: {p['beats'][0]['title']}.",
                                 game_date=world.current_game_date)
    storyline.ai_notes = {**(storyline.ai_notes or {}), "template_plan": p}
    db.flush()
    return {"storyline_id": storyline.id, **p}
