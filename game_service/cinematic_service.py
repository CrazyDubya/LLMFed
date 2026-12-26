"""A match filmed off site: no ring, no live crowd, and rated on the story.

A promoter can film a singles or tag team match instead of having it wrestled
in front of the crowd. They pick a story and a place. The match engine isn't
used: whoever was meant to win wins, nobody gets hurt, and the stars come from

    2.0 + 1.4 x how well the story fits these people
        + 1.4 x how well they act (charisma, talking and ring sense)
        + 0.2 if the place suits the story, and a little luck

less :data:`STALE` for each other one the promotion showed in the last half a
year, because it only works when it's rare. It costs what the place costs, once
the night comes. The crowd in the building watches it on a screen, so it
neither heats them up nor cools them down.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import house_shows
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WrestlerRelationshipDB,
    WrestlerStatsDB,
)

BASE, STORY_WORTH, ACTING_WORTH, PLACE_WORTH = 2.0, 1.4, 1.4, 0.2
STALE, STALE_DAYS = 0.5, 182
MINUTES = (9, 16)
TYPES = ("singles", "tag_team")

PLACES: Dict[str, Dict[str, Any]] = {
    "arena": {"label": "An empty arena", "cost": 5_000.0, "suits": ("score", "memories")},
    "scrapyard": {"label": "A scrapyard at night", "cost": 10_000.0, "suits": ("score", "hunt")},
    "house": {"label": "A house in the woods", "cost": 15_000.0, "suits": ("nightmare", "hunt")},
    "town": {"label": "All over town", "cost": 20_000.0, "suits": ("chase",)},
    "harbor": {"label": "A harbor and a boat", "cost": 25_000.0, "suits": ("chase", "nightmare")},
}
STORIES: Dict[str, Dict[str, Any]] = {
    "score": {"label": "A score to settle", "wants": "two people who hate each other", "scenes": (
        "{a} is already waiting at {place}. Nobody rings a bell.",
        "{b} throws the first punch before a word is said, and it goes through a window.",
        "They stop to breathe on opposite sides of the lot, and {a} says the thing nobody was supposed to say.",
        "{b} picks up something heavy, looks at it, and puts it down.",
        "{w} stands over {l} and says it's finished. This time it sounds true.")},
    "nightmare": {"label": "A nightmare", "wants": "somebody good against somebody bad", "scenes": (
        "{a} arrives at {place}. Every light goes out but one.",
        "There are three doors. {b} is laughing behind all of them.",
        "{a} opens the wrong one and finds a ring with nobody in the seats.",
        "The same ten seconds happen twice, and only {b} seems to notice.",
        "{l} goes down into the dark. {w} walks out as the sun comes up.")},
    "chase": {"label": "The chase", "wants": "people who can make a camera like them", "scenes": (
        "It starts in a parked car at {place}, and the car doesn't stay parked.",
        "{a} loses {b} in a kitchen. The chef has opinions.",
        "Two scooters, one shopping cart and a very patient dog.",
        "{b} orders a coffee in the middle of it, pays, and tips.",
        "{w} catches {l} exactly where they began, and gets the count on the bonnet.")},
    "memories": {"label": "A long history", "wants": "a long career or a long rivalry", "scenes": (
        "{place}. {a} walks past old posters, and {b} is on half of them.",
        "They argue about a night that only the two of them remember.",
        "For a minute it's the match they had years ago, move for move.",
        "{a} offers a hand. {b} thinks about it for a long time.",
        "{w} gets the win and sits down next to {l}. Neither of them gets up for a while.")},
    "hunt": {"label": "The hunt", "wants": "one of them far bigger than the other", "scenes": (
        "{a} has until the lights go out to get away from {place}.",
        "Something falls over. It isn't the wind.",
        "{b} runs, stops, and realizes the footsteps didn't.",
        "It comes through the wall instead of the door.",
        "{l} has nowhere left to go. {w} ends it, and the camera drops.")},
}


class CinematicError(ValueError):
    """Can't be filmed; the text says why."""


def plan(match: Optional[MatchDB]) -> Optional[Dict[str, Any]]:
    """What was booked, or None for an ordinary match."""
    value = (match.notes or {}).get("cinematic") if match is not None else None
    return dict(value) if isinstance(value, dict) else None


def fits(db: Session, world_id: str, people: List[GameWrestlerDB]) -> Dict[str, float]:
    """How well each story suits these people, 0 to 1. People come side by side: the first half against the second."""
    if len(people) < 2:
        return {story: 0.0 for story in STORIES}
    half = len(people) // 2
    one, two = people[:half], people[half:]
    pair = [one[0].id, two[0].id]
    bond = db.query(WrestlerRelationshipDB).filter(
        WrestlerRelationshipDB.world_id == world_id, WrestlerRelationshipDB.wrestler1_id.in_(pair),
        WrestlerRelationshipDB.wrestler2_id.in_(pair)).first()
    heat, met = (bond.rivalry_heat or 0, bond.matches_together or 0) if bond is not None else (0, 0)
    sides = {one[0].alignment or "face", two[0].alignment or "face"}
    charm = [s.charisma or 0 for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_([w.id for w in people]))]
    weight = [sum(w.weight_kg or 100 for w in side) / len(side) for side in (one, two)]
    years = max(w.experience_years or 0 for w in people)
    values = {
        "score": heat / 80,
        "nightmare": 1.0 if sides == {"face", "heel"} else 0.5 if len(sides) == 2 else 0.15,
        "chase": (sum(charm) / len(charm) - 30) / 50 if charm else 0.0,
        "memories": min(1.0, years / 16) * 0.6 + min(1.0, met / 5) * 0.4,
        "hunt": abs(weight[0] - weight[1]) / 45,
    }
    return {story: round(max(0.0, min(1.0, v)), 2) for story, v in values.items()}


def _people(db: Session, match: MatchDB) -> List[GameWrestlerDB]:
    rows = db.query(MatchParticipantDB).filter_by(match_id=match.id, role="competitor").order_by(
        MatchParticipantDB.team, MatchParticipantDB.id).all()
    by_id = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_([r.wrestler_id for r in rows]))}
    return [by_id[r.wrestler_id] for r in rows if r.wrestler_id in by_id]


def mark(db: Session, show: ShowDB, seg: ShowSegmentDB, story: str, place: str) -> None:
    """Make a just-booked match a filmed one."""
    match = db.get(MatchDB, seg.match_id) if seg.match_id else None
    if story not in STORIES or place not in PLACES:
        raise CinematicError("Pick a story and a place to film it.")
    if match is None or match.match_type not in TYPES:
        raise CinematicError("Only a singles or a tag team match can be filmed off site.")
    if house_shows.is_house(show):
        raise CinematicError("A house show has no cameras. Film it for television.")
    if (match.notes or {}).get("interference"):
        raise CinematicError("A run-in needs a live crowd. Take it off, or don't film this one.")
    players = [w.name for w in _people(db, match) if not w.is_npc]
    if players:
        raise CinematicError(f"{players[0]} calls their own matches, so they can't be filmed ahead of time.")
    on_card = db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show.id, MatchDB.id != match.id)
    if any(plan(m) for m in on_card):
        raise CinematicError("One filmed match a show is plenty.")
    fed = db.get(GameFederationDB, show.federation_id)
    if (fed.budget or 0) < PLACES[place]["cost"]:
        raise CinematicError(f"{PLACES[place]['label']} costs ${PLACES[place]['cost']:,.0f}, and that's more than you have.")
    match.notes = {**(match.notes or {}), "cinematic": {"story": story, "place": place}}
    match.stipulation = match.stipulation or "Filmed off site"  # how it reads on the card and in the record books
    db.flush()


def shown_lately(db: Session, federation_id: str, today: str, except_id: str = "") -> int:
    """How many filmed matches the promotion has shown in the last half a year."""
    since = (date.fromisoformat(today) - timedelta(days=STALE_DAYS)).isoformat()
    rows = db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        ShowDB.federation_id == federation_id, ShowDB.game_date >= since, ShowDB.game_date <= today,
        MatchDB.is_completed.is_(True), MatchDB.notes.isnot(None), MatchDB.id != except_id)
    return sum(1 for m in rows if plan(m))


def film(db: Session, match: MatchDB, participants: List[MatchParticipantDB], show: Optional[ShowDB]) -> Any:
    """Show it on the night: settles the match the way the engine would, and returns the same kind of result."""
    from core_engine import match_rules
    from core_engine.match_engine import MatchResult

    booked = plan(match)
    assert booked is not None
    story, place = STORIES[booked["story"]], PLACES[booked["place"]]
    people = _people(db, match)
    fit = fits(db, match.world_id, people)[booked["story"]]
    talent = [((s.charisma or 0) + (s.mic_skill or 0) + (s.psychology or 0)) / 3 for s in db.query(WrestlerStatsDB).filter(
        WrestlerStatsDB.wrestler_id.in_([w.id for w in people]))]
    acting = sum(talent) / len(talent) / 100 if talent else 0.4
    before = shown_lately(db, show.federation_id, show.game_date, match.id) if show is not None else 0
    stars = (BASE + STORY_WORTH * fit + ACTING_WORTH * acting + (PLACE_WORTH if booked["story"] in place["suits"] else 0.0)
             + random.uniform(-0.4, 0.4) - STALE * before)
    stars = round(max(0.5, min(5.0, stars)), 2)

    ids = [p.wrestler_id for p in participants]
    winner_id = match.winner_id if match.winner_id in ids else random.choice(sorted(ids))
    lead = next(p for p in participants if p.wrestler_id == winner_id)
    for p in participants:
        p.is_winner = p is lead or (match_rules.wins_as_side(match.match_type) and p.team is not None and p.team == lead.team)
        p.performance_rating = stars
    names = {w.id: w.name for w in people}
    loser_id = next((p.wrestler_id for p in participants if not p.is_winner), winner_id)
    words = {"a": people[0].name, "b": people[len(people) // 2].name, "w": names[winner_id], "l": names[loser_id],
             "place": place["label"][0].lower() + place["label"][1:]}
    minutes = random.randint(*MINUTES)
    scenes = []
    for i, line in enumerate(story["scenes"]):
        text = line.format(**words)
        scenes.append({
            "tick": 1 + i * max(1, (minutes - 1) // (len(story["scenes"]) - 1)), "attacker": winner_id, "defender": loser_id,
            "move": "", "move_type": "scene", "damage": 0, "reversed": False, "is_near_fall": False, "is_finisher": False,
            "is_finish": i == len(story["scenes"]) - 1, "crowd_reaction": "", "highlight_tier": 3 if i in (0, 4) else 2,
            "description": text[0].upper() + text[1:], "is_botch": False, "botch_severity": None, "is_shoot": False,
        })
    if show is not None:
        fed = db.get(GameFederationDB, show.federation_id)
        fed.budget = (fed.budget or 0) - place["cost"]
    match.winner_id, match.finish_type, match.match_rating = winner_id, "pinfall", stars
    match.finish_description = scenes[-1]["description"]
    match.crowd_heat, match.duration_minutes, match.is_completed, match.simulation_log = 50, minutes, True, scenes
    match.notes = {**(match.notes or {}), "cinematic": {
        **booked, "title": story["label"], "where": place["label"], "fit": fit, "seen_lately": before}}
    db.flush()
    return MatchResult(winner_id=winner_id, finish_type="pinfall", finish_description=match.finish_description or "",
                       match_rating=stars, crowd_heat=50, duration_ticks=minutes, narrative_summary=story["label"])


def word(fit: float) -> str:
    return "a great fit" if fit >= 0.7 else "it works" if fit >= 0.4 else "a stretch"


def options(db: Session, show: ShowDB, wrestler_ids: List[str]) -> Dict[str, Any]:
    """The stories with how well each suits these people, the places with what they cost, and how tired the idea is."""
    by_id = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(wrestler_ids), GameWrestlerDB.world_id == show.world_id)}
    fit = fits(db, show.world_id, [by_id[i] for i in wrestler_ids if i in by_id])
    return {
        "stories": [{"id": k, "label": s["label"], "wants": s["wants"], "fit": word(fit[k])} for k, s in STORIES.items()],
        "places": [{"id": k, "label": p["label"], "cost": p["cost"], "suits": list(p["suits"])} for k, p in PLACES.items()],
        "shown_lately": shown_lately(db, show.federation_id, show.game_date),
    }
