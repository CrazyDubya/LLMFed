"""What the booker's assistant sets up: an offer, a backstage talk or a feud plan, ready to confirm.

Each draft says what it would do, why, and what to send. It changes nothing: the
promoter's confirm goes through the same route, with the same checks, as doing it by
hand. Drafts come from the world's rules and never from the AI's words, so an answer
can't talk its way into an offer.
"""
from __future__ import annotations

import re
from math import ceil
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import clause_service, contract_renewal_service as renewals, drive_service
from models.game_models import ContractRenewalDB, GameFederationDB, GameWrestlerDB, WorldDB
from models.social_models import StorylineDB, StorylineParticipantDB

MAX_DRAFTS = 3
LOW_MORALE = 45
VALUED_CLAUSE = 0.12  # a clause worth this much to them is offered in place of money
_WANTS = {
    "offer": r"offer|renew|re-?sign|contract|new deal|keep (him|her|them)|expir",
    "talk": r"talk|unhappy|morale|speak|cheer .*up|locker room|mood",
    "feud": r"feud|storyline|rivalry|programme|program\b|angle",
}


def _wants(question: str) -> List[str]:
    return [kind for kind, words in _WANTS.items() if re.search(words, question.lower())]


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def _offers(db: Session, fed: GameFederationDB, named: List[str]) -> List[Dict[str, Any]]:
    """An offer they'd sign, for the deal that ends soonest (or the wrestler named)."""
    rows = (db.query(ContractRenewalDB).filter(ContractRenewalDB.federation_id == fed.id,
                                               ContractRenewalDB.status.in_(("open", "countered")))
            .order_by(ContractRenewalDB.deadline, ContractRenewalDB.id).all())
    rows = [r for r in rows if not named or r.wrestler_id in named]
    out = []
    for row in rows[:2]:
        wrestler = db.get(GameWrestlerDB, row.wrestler_id)
        if wrestler is None:
            continue
        drive = drive_service.of_wrestler(db, wrestler.id)
        clause = max(clause_service.CLAUSES, key=lambda c: drive_service.clause_worth(drive, c))
        clauses = [clause] if drive_service.clause_worth(drive, clause) >= VALUED_CLAUSE else []
        salary = ceil(clause_service.effective_ask(row.ask_salary, clauses, drive) * drive.settle / 50) * 50
        why = f"They ask {_money(row.ask_salary)} and the deal ends {row.deadline}."
        if clauses:
            worth = drive_service.clause_worth(drive, clause)
            why += f" What drives them is {drive.label.lower()}, so this clause is worth {worth:.0%} to them."
        with_clause = f", with {clause_service.LABELS[clause].lower()}" if clauses else ""
        out.append({
            "kind": "offer", "label": f"Offer {wrestler.name} {_money(salary)} a week for a year{with_clause}",
            "why": why, "confirm": "Make the offer",
            "body": {"renewal_id": row.id, "salary_weekly": salary, "length_weeks": renewals.DEFAULT_LENGTH_WEEKS,
                     "clauses": clauses},
        })
    return out


def _talks(db: Session, world: WorldDB, fed: GameFederationDB, named: List[str]) -> List[Dict[str, Any]]:
    """A word with whoever needs it most and can be spoken to today."""
    from game_service import backstage_talk_service as talks
    people = [p for p in talks.roster(db, fed)
              if not p["next_talk_date"] or p["next_talk_date"] <= world.current_game_date]
    people = ([p for p in people if p["wrestler_id"] in named] if named
              else [p for p in people if (p["morale"] if p["morale"] is not None else 50) < LOW_MORALE])
    out = []
    for person in sorted(people, key=lambda p: (p["morale"] if p["morale"] is not None else 50, p["name"]))[:2]:
        morale = person["morale"] if person["morale"] is not None else 50
        approach = "listen" if morale < LOW_MORALE else "praise"
        out.append({
            "kind": "talk",
            "label": f"Hear {person['name']} out" if approach == "listen" else f"Tell {person['name']} they're doing well",
            "why": f"Their morale is {morale}.", "confirm": "Have the talk",
            "body": {"wrestler_id": person["wrestler_id"], "approach": approach},
        })
    return out


def _free_for_a_feud(db: Session, fed: GameFederationDB) -> List[GameWrestlerDB]:
    from game_service.creative_plan_service import roster
    busy = {wid for (wid,) in db.query(StorylineParticipantDB.wrestler_id).join(
        StorylineDB, StorylineDB.id == StorylineParticipantDB.storyline_id).filter(
        StorylineDB.federation_id == fed.id, StorylineDB.status == "active",
        StorylineParticipantDB.left_date.is_(None))}
    return [w for w in roster(db, fed) if w.id not in busy and not w.is_injured]


def _pair(db: Session, world: WorldDB, fed: GameFederationDB, named: List[str]):
    """Two people to put together: those named, or the hottest hero and villain close in standing."""
    from game_service import divisions, respect_service
    from game_service.creative_plan_service import roster
    if len(named) >= 2:
        signed = {w.id: w for w in roster(db, fed)}
        pair = [signed[wid] for wid in named if wid in signed][:2]
        return tuple(pair) if len(pair) == 2 else None
    free, mixed = _free_for_a_feud(db, fed), divisions.intergender(world)
    pairs = []
    for a in free:
        for b in free:
            if a.alignment != "face" or b.alignment != "heel" or (named and not {a.id, b.id} & set(named)):
                continue
            if divisions.can_face(a, b, mixed):
                gap = abs((a.popularity or 0) - (b.popularity or 0))
                pairs.append((gap * 1.5 - (a.popularity or 0) - (b.popularity or 0), a.name, b.name, a, b))
    for *_, a, b in sorted(pairs, key=lambda p: p[:3]):
        if not respect_service.at_peace(db, a.id, b.id, world.current_game_date):
            return a, b
    return None


def _feud(db: Session, world: WorldDB, fed: GameFederationDB, named: List[str]) -> List[Dict[str, Any]]:
    from game_service import feud_template_service as templates
    pair = _pair(db, world, fed, named)
    if pair is None:
        return []
    a, b = pair
    if a.alignment == "heel" and b.alignment != "heel":
        a, b = b, a  # the hero is the one the story follows
    gap = (b.popularity or 0) - (a.popularity or 0)
    kind = "underdog" if gap >= 15 else "jealousy" if gap <= -15 else "revenge"
    try:
        plan = templates.plan(db, world, fed, kind, a.id, b.id)
    except templates.TemplateError:
        return []
    end = plan["destination"]
    why = (f"{a.name} is at {a.popularity} popularity and {b.name} at {b.popularity}. {len(plan['beats'])} beats, "
           + (f"ending at {end['name']} on {end['date']}." if end else "with no PPV set to end on yet."))
    return [{"kind": "feud", "label": f"Start a {plan['label'].lower()} feud: {a.name} against {b.name}", "why": why,
             "confirm": "Start the feud", "steps": [beat["title"] for beat in plan["beats"]],
             "body": {"kind": kind, "protagonist_id": a.id, "antagonist_id": b.id}}]


def prepare(db: Session, world: WorldDB, fed: GameFederationDB, question: str,
            named: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """The drafts a question calls for, at most ``MAX_DRAFTS``. Writes nothing."""
    ids = list(named or [])
    out: List[Dict[str, Any]] = []
    for want in _wants(question):
        if want == "offer":
            out += _offers(db, fed, ids)
        elif want == "talk":
            out += _talks(db, world, fed, ids)
        else:
            out += _feud(db, world, fed, ids)
    return out[:MAX_DRAFTS]
