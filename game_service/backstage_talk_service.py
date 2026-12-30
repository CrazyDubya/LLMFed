"""Backstage talks: a promoter's word with one of their wrestlers.

The promoter picks an approach from a fixed menu (``APPROACHES``) and may add
a few words of their own. The outcome comes from rules over the wrestler's
state: their morale, their pay against the market, how often they've been
booked, how they've been doing, and whether this promoter broke a promise to
them lately. The reply is only the wrestler's voice. With AI on for the
world it is written by the LLM in character; otherwise it is a line from a
template. Nothing in the reply's text changes the game.

* ``praise``: morale up, unless the wrestler is too unhappy for words to help.
* ``listen``: the wrestler airs what's bothering them (pay, bookings, losing)
  and feels a little better for being heard.
* ``promise_match``: a match on one of the federation's shows within 14 days.
* ``promise_title_shot``: a title match within 30 days, for a title they
  don't hold.
* ``discuss_contract``: opens contract talks early, for a deal that ends
  within ``CONTRACT_TALK_DAYS``.

A promise lifts morale now. Each day the ticker checks open promises: one is
kept when the wrestler has a completed match (a title match, for a title
shot) on the federation's show after the talk and by the deadline. A broken
promise costs morale, goes into the wrestler's history (and so their
memories), and makes the next promise from this federation less believable.

One talk per wrestler every ``COOLDOWN_DAYS`` days, and one open promise per
wrestler at a time. Talks, their outcomes and promises are private to the
federation's promoter.
"""

from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Callable, Dict, List, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from game_service import contract_renewal_service as renewals
from game_service import llm_client
from game_service.formatting import format_usd
from game_service.inter_federation_service import advance_game_date
from models.game_models import (
    BackstageTalkDB, ChampionshipDB, ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, ShowDB, ShowSegmentDB, WrestlerHistoryDB,
)

FEATURE = "backstage_talk"
APPROACHES = ("praise", "listen", "promise_match", "promise_title_shot", "discuss_contract")
PROMISE_APPROACHES = {"promise_match": "match", "promise_title_shot": "title_shot"}
PROMISE_DAYS = {"match": 14, "title_shot": 30}
COOLDOWN_DAYS = 7
CONTRACT_TALK_DAYS = 180  # a deal ending further out than this is too early to discuss
MAX_WORDS = 500
RECENT_DAYS = 28  # how far back "bookings" and "losing" look
DOUBT_DAYS = 90  # a promise broken this recently makes the next one less believable
UNMOVED_MORALE = 30  # below this, praise doesn't land
UNDERPAID_SHARE = 0.85  # paid less than this share of market value: a pay grievance
FEW_MATCHES = 2  # fewer completed matches than this in RECENT_DAYS: a bookings grievance
LOSING_RATE = 0.34  # at least 3 matches and winning less than this: a losing grievance

MORALE = {
    "pleased": 4,
    "unmoved": 1,
    "grievance": 2,
    "content": 1,
    "promised_match": 5,
    "promised_title_shot": 8,
    "doubtful": 1,
    "contract_talks": 2,
}
KEPT_MORALE = 3
BROKEN_MORALE = 8

OUTCOME_LABELS = {
    "pleased": "Pleased",
    "unmoved": "Unmoved",
    "grievance": "Aired a grievance",
    "content": "Content",
    "promised": "Holding you to a promise",
    "doubtful": "Doubts your promise",
    "contract_talks": "Contract talks opened",
}
GRIEVANCE_LABELS = {"pay": "pay", "bookings": "not being booked", "losing": "losing"}

TEMPLATES: Dict[str, List[str]] = {
    "pleased": [
        "Means a lot coming from you. Keep putting me out there and I'll keep delivering.",
        "Good to hear. I'll keep tearing the house down every time you send me through that curtain.",
    ],
    "unmoved": [
        "Nice words. Words don't fix how things have been around here.",
        "Save it. Show me on the card, not in a hallway.",
    ],
    "grievance:pay": [
        "Since you asked: I'm underpaid for what I bring, and everyone in that locker room knows it.",
        "Look at what I draw and look at my cheque. Those two numbers don't match.",
    ],
    "grievance:bookings": [
        "I'm sitting in catering while the show goes on without me. Put me on the card.",
        "I can't get over with anyone from the back. I need matches.",
    ],
    "grievance:losing": [
        "I'm tired of being the one who takes the fall every week. Let me win one.",
        "Every week I do the job. The fans are starting to believe I'm a loser.",
    ],
    "content": [
        "Honestly? I'm good. Keep doing what you're doing.",
        "No complaints from me. Let's keep it rolling.",
    ],
    "promised:match": [
        "A match in the next two weeks. I'm holding you to that.",
        "Two weeks. I'll be ready, so make sure my name is on that card.",
    ],
    "promised:title_shot": [
        "A shot at the {title}. Don't make me wait, and don't make me regret believing you.",
        "The {title}. That's all I needed to hear. I'll be ready.",
    ],
    "doubtful": [
        "You said something like that last time. I'll believe it when I see it on the card.",
        "Heard that before. Prove it this time.",
    ],
    "contract_talks": [
        "Glad you brought it up. I want {ask} a week to stay.",
        "Let's talk. My number is {ask} a week.",
    ],
}


def _active_contract(db: Session, federation_id: str, wrestler_id: str) -> Optional[ContractDB]:
    return db.query(ContractDB).filter_by(
        federation_id=federation_id, wrestler_id=wrestler_id, status="active",
    ).order_by(ContractDB.start_date.desc()).first()


def _recent_matches(db: Session, federation_id: str, wrestler_id: str, since: str, until: str) -> List[MatchParticipantDB]:
    return db.query(MatchParticipantDB).join(
        MatchDB, MatchDB.id == MatchParticipantDB.match_id,
    ).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id,
    ).filter(
        MatchParticipantDB.wrestler_id == wrestler_id,
        or_(MatchParticipantDB.role == "competitor", MatchParticipantDB.role.is_(None)),
        MatchDB.is_completed.is_(True),
        ShowDB.federation_id == federation_id,
        ShowDB.game_date >= since,
        ShowDB.game_date <= until,
    ).all()


def grievance(db: Session, federation_id: str, wrestler: GameWrestlerDB, game_date: str) -> Optional[str]:
    """What's bothering the wrestler most, if anything: pay, bookings or losing."""
    contract = _active_contract(db, federation_id, wrestler.id)
    if contract is not None and (contract.salary_weekly or 0) < UNDERPAID_SHARE * renewals.market_salary(db, wrestler):
        return "pay"
    since = advance_game_date(game_date, -RECENT_DAYS)
    matches = _recent_matches(db, federation_id, wrestler.id, since, game_date)
    if len(matches) < FEW_MATCHES:
        return "bookings"
    if len(matches) >= 3 and sum(1 for m in matches if m.is_winner) / len(matches) < LOSING_RATE:
        return "losing"
    return None


def _broke_a_promise_lately(db: Session, federation_id: str, wrestler_id: str, game_date: str) -> bool:
    since = advance_game_date(game_date, -DOUBT_DAYS)
    return db.query(BackstageTalkDB.id).filter(
        BackstageTalkDB.federation_id == federation_id,
        BackstageTalkDB.wrestler_id == wrestler_id,
        BackstageTalkDB.promise_status == "broken",
        BackstageTalkDB.promise_closed_date >= since,
    ).first() is not None


def open_promise(db: Session, federation_id: str, wrestler_id: str) -> Optional[BackstageTalkDB]:
    return db.query(BackstageTalkDB).filter_by(
        federation_id=federation_id, wrestler_id=wrestler_id, promise_status="open",
    ).order_by(BackstageTalkDB.created_at, BackstageTalkDB.id).first()


def last_talk(db: Session, federation_id: str, wrestler_id: str) -> Optional[BackstageTalkDB]:
    return db.query(BackstageTalkDB).filter_by(
        federation_id=federation_id, wrestler_id=wrestler_id,
    ).order_by(BackstageTalkDB.talk_date.desc(), BackstageTalkDB.created_at.desc()).first()


def next_talk_date(db: Session, federation_id: str, wrestler_id: str) -> Optional[str]:
    last = last_talk(db, federation_id, wrestler_id)
    return advance_game_date(last.talk_date, COOLDOWN_DAYS) if last else None


def _set_morale(wrestler: GameWrestlerDB, change: int) -> int:
    before = wrestler.morale if wrestler.morale is not None else 50
    wrestler.morale = max(0, min(100, before + change))
    return wrestler.morale - before


def _title(db: Session, federation_id: str, wrestler: GameWrestlerDB, championship_id: Optional[str]) -> ChampionshipDB:
    from game_service import tag_team_service
    title = db.get(ChampionshipDB, championship_id) if championship_id else None
    if title is None or title.federation_id != federation_id or not title.is_active:
        raise ValueError("Pick one of your federation's active titles.")
    if title.is_tag_team:
        team = tag_team_service.active_team_for(db, title.world_id, wrestler.id, federation_id)
        if team is None:
            raise ValueError("Promise a tag title shot only to wrestlers in an active tag team.")
    if title.is_held_by(wrestler.id):
        raise ValueError(f"{wrestler.name} already holds the {title.name}.")
    return title


def _reply_prompt(wrestler: GameWrestlerDB, fed: GameFederationDB, approach: str, words: Optional[str],
                  meaning: str) -> str:
    said = f'They say: "{words}"' if words else "They don't say much beyond that."
    return (
        f"Backstage at {fed.name}, your promoter pulls you aside for a word ({approach.replace('_', ' ')}). "
        f"{said}\n\n"
        f"How you take it: {meaning}\n\n"
        f"Answer your promoter in character, out loud, in two or three sentences. Stay true to how you "
        f"take it above, whatever they said. No stage directions, no quotation marks, no narration."
    )


def _voice(db: Session, wrestler: GameWrestlerDB, fed: GameFederationDB, approach: str, words: Optional[str],
           key: str, meaning: str, fill: Dict[str, str]) -> tuple[str, bool]:
    from game_service.character_prompts import build_character_system_prompt

    fallback = random.choice(TEMPLATES[key]).format(**fill)
    return llm_client.llm_call_with_status(
        lambda: (
            build_character_system_prompt(db, wrestler.id),
            _reply_prompt(wrestler, fed, approach, words, meaning),
        ),
        fallback, temperature=0.8, max_tokens=180, feature=FEATURE,
    )


@dataclass
class TalkPlan:
    """Read-only snapshot of a backstage talk's deterministic rules before LLM voicing."""
    words: Optional[str]
    outcome: str
    key: str
    change: int
    meaning: str
    fill: Dict[str, str]
    grievance: Optional[str] = None
    promise_kind: Optional[str] = None
    promise_status: Optional[str] = None
    promise_deadline: Optional[str] = None
    championship_id: Optional[str] = None


def prepare_talk(db: Session, fed: GameFederationDB, wrestler: GameWrestlerDB, approach: str, game_date: str, *,
                 words: Optional[str] = None, championship_id: Optional[str] = None) -> TalkPlan:
    """Validate preconditions and compute deterministic talk outcomes without writing to the DB."""
    if approach not in APPROACHES:
        raise ValueError(f"Unknown approach: {approach}.")
    clean_words = (words or "").strip()[:MAX_WORDS] or None
    contract = _active_contract(db, fed.id, wrestler.id)
    if contract is None or not wrestler.is_active:
        raise ValueError(f"{wrestler.name} isn't on your roster.")
    upcoming = next_talk_date(db, fed.id, wrestler.id)
    if upcoming and upcoming > game_date:
        raise ValueError(f"You talked with {wrestler.name} lately. Your next talk can be on {upcoming}.")

    fill = {"title": "", "ask": ""}
    gripe_value: Optional[str] = None
    promise_kind: Optional[str] = None
    promise_status: Optional[str] = None
    promise_deadline: Optional[str] = None
    resolved_championship_id: Optional[str] = None

    if approach == "praise":
        outcome = "unmoved" if (wrestler.morale if wrestler.morale is not None else 50) < UNMOVED_MORALE else "pleased"
        key, change = outcome, MORALE[outcome]
        meaning = ("Kind words don't fix things for you right now; you're polite at best."
                   if outcome == "unmoved" else "You're glad the boss noticed.")
    elif approach == "listen":
        gripe = grievance(db, fed.id, wrestler, game_date)
        gripe_value = gripe or "none"
        outcome = "grievance" if gripe else "content"
        key, change = (f"grievance:{gripe}" if gripe else "content"), MORALE[outcome]
        meaning = (f"You tell them plainly what's bothering you: {GRIEVANCE_LABELS[gripe]}."
                   if gripe else "You're happy with how things are going.")
    elif approach in PROMISE_APPROACHES:
        kind = PROMISE_APPROACHES[approach]
        held = open_promise(db, fed.id, wrestler.id)
        if held is not None:
            raise ValueError(f"You already promised {wrestler.name} a {held.promise_kind.replace('_', ' ')} "
                             f"by {held.promise_deadline}.")
        if kind == "title_shot":
            title = _title(db, fed.id, wrestler, championship_id)
            resolved_championship_id, fill["title"] = title.id, title.name
        promise_kind, promise_status = kind, "open"
        promise_deadline = advance_game_date(game_date, PROMISE_DAYS[kind])
        doubtful = _broke_a_promise_lately(db, fed.id, wrestler.id, game_date)
        outcome = "doubtful" if doubtful else "promised"
        key = "doubtful" if doubtful else f"promised:{kind}"
        change = MORALE["doubtful"] if doubtful else MORALE[f"promised_{kind}"]
        what = f"a shot at the {fill['title']}" if kind == "title_shot" else "a match"
        meaning = (f"They promise you {what} by {promise_deadline}. They broke a promise to you lately, "
                   f"so you don't believe it yet." if doubtful else
                   f"They promise you {what} by {promise_deadline}. You'll hold them to it.")
    else:  # discuss_contract
        if not contract.end_date:
            raise ValueError(f"{wrestler.name}'s deal has no end date, so there's nothing to renew.")
        if contract.end_date > advance_game_date(game_date, CONTRACT_TALK_DAYS):
            raise ValueError(f"{wrestler.name}'s deal runs to {contract.end_date}. "
                             f"Talks can start {CONTRACT_TALK_DAYS} days before that.")
        if contract.status != "active" or contract.end_date <= game_date:
            raise ValueError(f"{wrestler.name} has no deal with an end date to talk about.")
        if contract.loan_deal_id:
            raise ValueError(f"{wrestler.name} is here on loan, so their contract isn't yours to talk about.")
        if renewals.talks_for(db, contract) is not None:
            raise ValueError(f"Contract talks with {wrestler.name} are already under way.")
        fill["ask"] = format_usd(renewals.wrestler_ask(db, contract, wrestler, game_date))
        outcome, key, change = "contract_talks", "contract_talks", MORALE["contract_talks"]
        meaning = f"You're glad to talk about a new deal. You want {fill['ask']} a week to stay."

    return TalkPlan(
        words=clean_words,
        outcome=outcome,
        key=key,
        change=change,
        meaning=meaning,
        fill=fill,
        grievance=gripe_value,
        promise_kind=promise_kind,
        promise_status=promise_status,
        promise_deadline=promise_deadline,
        championship_id=resolved_championship_id,
    )


def commit_talk(db: Session, fed: GameFederationDB, wrestler: GameWrestlerDB, approach: str, game_date: str, *,
                words: Optional[str] = None, championship_id: Optional[str] = None,
                reply: str, voiced_by_ai: bool) -> BackstageTalkDB:
    """Re-verify preconditions under a write lock, persist the talk row, and update morale."""
    plan = prepare_talk(db, fed, wrestler, approach, game_date, words=words, championship_id=championship_id)
    if approach == "discuss_contract":
        contract = _active_contract(db, fed.id, wrestler.id)
        if contract is None:
            raise ValueError(f"{wrestler.name} isn't on your roster.")
        renewals.open_early(db, contract, wrestler, game_date)

    row = BackstageTalkDB(
        world_id=fed.world_id,
        federation_id=fed.id,
        wrestler_id=wrestler.id,
        talk_date=game_date,
        approach=approach,
        words=plan.words,
        grievance=plan.grievance,
        championship_id=plan.championship_id,
        promise_kind=plan.promise_kind,
        promise_status=plan.promise_status,
        promise_deadline=plan.promise_deadline,
        reply=reply,
        voiced_by_ai=voiced_by_ai,
        outcome=plan.outcome,
    )
    from game_service import promoter_persona_service
    row.morale_change = _set_morale(
        wrestler, plan.change + promoter_persona_service.talk_shift(fed, wrestler, approach),
    )
    db.add(row)
    db.flush()
    return row


def talk(db: Session, fed: GameFederationDB, wrestler: GameWrestlerDB, approach: str, game_date: str, *,
         words: Optional[str] = None, championship_id: Optional[str] = None) -> BackstageTalkDB:
    """Hold one talk. Raises ValueError (with a reason to show) when it can't happen."""
    plan = prepare_talk(db, fed, wrestler, approach, game_date, words=words, championship_id=championship_id)
    reply, voiced_by_ai = _voice(db, wrestler, fed, approach, plan.words, plan.key, plan.meaning, plan.fill)
    return commit_talk(
        db, fed, wrestler, approach, game_date,
        words=words, championship_id=championship_id,
        reply=reply, voiced_by_ai=voiced_by_ai,
    )


def _kept(db: Session, row: BackstageTalkDB, game_date: str) -> bool:
    for part in _recent_matches(db, row.federation_id, row.wrestler_id,
                                advance_game_date(row.talk_date, 1), min(game_date, row.promise_deadline)):
        if row.promise_kind == "match":
            return True
        match = db.get(MatchDB, part.match_id)
        if match.is_title_match and match.championship_id == row.championship_id:
            return True
    return False


def check_promises(db: Session, world_id: str, game_date: str, private_event: Callable) -> None:
    """Close open promises that were kept, broken, or can't be kept because the wrestler left."""
    rows = db.query(BackstageTalkDB).filter(
        BackstageTalkDB.world_id == world_id, BackstageTalkDB.promise_status == "open",
    ).order_by(BackstageTalkDB.promise_deadline, BackstageTalkDB.id).all()
    for row in rows:
        wrestler = db.get(GameWrestlerDB, row.wrestler_id)
        fed = db.get(GameFederationDB, row.federation_id)
        fed_name = (fed.short_name or fed.name) if fed else "the federation"
        what = "a title shot" if row.promise_kind == "title_shot" else "a match"
        if wrestler is None or _active_contract(db, row.federation_id, row.wrestler_id) is None:
            row.promise_status, row.promise_closed_date = "void", game_date
            continue
        if _kept(db, row, game_date):
            row.promise_status, row.promise_closed_date = "kept", game_date
            _set_morale(wrestler, KEPT_MORALE)
            db.add(WrestlerHistoryDB(
                wrestler_id=wrestler.id, game_date=game_date, event_type="promise_kept",
                description=f"{fed_name} kept its promise of {what}.", details={"talk_id": row.id},
            ))
            private_event(f"[BACKSTAGE] You kept your promise to {wrestler.name}: {what}.",
                          federation_ids=[row.federation_id])
        elif game_date > row.promise_deadline:
            row.promise_status, row.promise_closed_date = "broken", game_date
            _set_morale(wrestler, -BROKEN_MORALE)
            db.add(WrestlerHistoryDB(
                wrestler_id=wrestler.id, game_date=game_date, event_type="broken_promise",
                description=f"{fed_name} promised {what} by {row.promise_deadline} and didn't deliver.",
                details={"talk_id": row.id},
            ))
            private_event(f"[BACKSTAGE] {wrestler.name} didn't get the {what.removeprefix('a ')} you promised by "
                          f"{row.promise_deadline}, and won't forget it.", federation_ids=[row.federation_id])


def serialize(db: Session, row: BackstageTalkDB) -> dict:
    wrestler = db.get(GameWrestlerDB, row.wrestler_id)
    title = db.get(ChampionshipDB, row.championship_id) if row.championship_id else None
    return _serialize(row, wrestler.name if wrestler else None, title.name if title else None)


def _serialize(row: BackstageTalkDB, wrestler_name: Optional[str], championship_name: Optional[str]) -> dict:
    return {
        "id": row.id,
        "wrestler_id": row.wrestler_id,
        "wrestler_name": wrestler_name,
        "talk_date": row.talk_date,
        "approach": row.approach,
        "words": row.words,
        "reply": row.reply,
        "voiced_by_ai": bool(row.voiced_by_ai),
        "outcome": row.outcome,
        "outcome_label": OUTCOME_LABELS.get(row.outcome, row.outcome),
        "grievance": row.grievance,
        "morale_change": row.morale_change,
        "promise_kind": row.promise_kind,
        "championship_id": row.championship_id,
        "championship_name": championship_name,
        "promise_deadline": row.promise_deadline,
        "promise_status": row.promise_status,
        "promise_closed_date": row.promise_closed_date,
    }


def _talks_with_title(db: Session, fed: GameFederationDB):
    return db.query(BackstageTalkDB, ChampionshipDB.name).outerjoin(ChampionshipDB, and_(
        ChampionshipDB.id == BackstageTalkDB.championship_id,
        ChampionshipDB.world_id == BackstageTalkDB.world_id,
    )).filter(BackstageTalkDB.world_id == fed.world_id, BackstageTalkDB.federation_id == fed.id)


def recent_talks(db: Session, fed: GameFederationDB) -> List[dict]:
    rows = _talks_with_title(db, fed).add_columns(GameWrestlerDB.name).outerjoin(GameWrestlerDB, and_(
        GameWrestlerDB.id == BackstageTalkDB.wrestler_id,
        GameWrestlerDB.world_id == BackstageTalkDB.world_id,
    )).order_by(BackstageTalkDB.talk_date.desc(), BackstageTalkDB.created_at.desc()).limit(30).all()
    return [_serialize(row, wrestler_name, title_name) for row, title_name, wrestler_name in rows]


def roster(db: Session, fed: GameFederationDB) -> List[dict]:
    """Who the promoter can talk to, with each wrestler's morale, next talk date and open promise."""
    rows = db.query(ContractDB, GameWrestlerDB).join(
        GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id,
    ).filter(
        ContractDB.federation_id == fed.id, ContractDB.world_id == fed.world_id, ContractDB.status == "active",
        GameWrestlerDB.world_id == fed.world_id, GameWrestlerDB.is_active.is_(True),
    ).order_by(GameWrestlerDB.name, GameWrestlerDB.id).all()
    roster_rows: dict[str, tuple[ContractDB, GameWrestlerDB]] = {}
    for contract, wrestler in rows:
        roster_rows.setdefault(wrestler.id, (contract, wrestler))
    if not roster_rows:
        return []

    renewable_ids = [contract.id for contract, _ in roster_rows.values() if contract.end_date]
    renewing_ids = set()
    if renewable_ids:
        renewing_ids = {contract_id for (contract_id,) in db.query(ContractRenewalDB.contract_id).join(
            ContractDB, and_(ContractDB.id == ContractRenewalDB.contract_id,
                             ContractDB.end_date == ContractRenewalDB.deadline),
        ).filter(
            ContractRenewalDB.world_id == fed.world_id, ContractRenewalDB.contract_id.in_(renewable_ids),
        )}

    roster_talks = db.query(BackstageTalkDB).filter(
        BackstageTalkDB.world_id == fed.world_id, BackstageTalkDB.federation_id == fed.id,
        BackstageTalkDB.wrestler_id.in_(roster_rows),
    )
    next_dates = {
        wrestler_id: advance_game_date(talk_date, COOLDOWN_DAYS)
        for wrestler_id, talk_date in roster_talks.with_entities(
            BackstageTalkDB.wrestler_id, func.max(BackstageTalkDB.talk_date),
        ).group_by(BackstageTalkDB.wrestler_id)
    }
    promises: dict[str, tuple[BackstageTalkDB, str | None]] = {}
    for promise, title_name in _talks_with_title(db, fed).filter(
        BackstageTalkDB.wrestler_id.in_(roster_rows), BackstageTalkDB.promise_status == "open",
    ).order_by(BackstageTalkDB.created_at, BackstageTalkDB.id):
        promises.setdefault(promise.wrestler_id, (promise, title_name))

    out = []
    for contract, wrestler in roster_rows.values():
        promise, title_name = promises.get(wrestler.id, (None, None))
        out.append({
            "wrestler_id": wrestler.id,
            "name": wrestler.name,
            "morale": wrestler.morale,
            "contract_end": contract.end_date,
            "contract_talks": contract.id in renewing_ids,
            "next_talk_date": next_dates.get(wrestler.id),
            "open_promise": _serialize(promise, wrestler.name, title_name) if promise else None,
        })
    return out


def titles(db: Session, fed: GameFederationDB) -> List[dict]:
    rows = db.query(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True).order_by(
        ChampionshipDB.prestige.desc(), ChampionshipDB.name).all()
    return [{"id": t.id, "name": t.name, "holder_id": t.current_holder_id} for t in rows]
