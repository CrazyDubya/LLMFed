"""Rival promoters who ring first: a complaint, an offer or a dare.

On a Monday a rival may call a player promotion, at most one call a fortnight:

* a **complaint** after something the player said or did in the last few weeks.
  Apologise and they let it go, pay for it and they warm to you, or brush them
  off and they like you less. Letting it ring counts as a brush-off.
* an **offer** to pay for one night with one of the player's wrestlers. Take it,
  hold out for more (a tough promoter may walk away), or pass.
* a **dare**: whose next show is better? The loser pays the winner and loses a
  little momentum.

Everything rolls from the world seed, and the lines are templates, never the AI.
Money only moves between the two promotions.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import rng
from game_service.ticker_query_helpers import get_federation_roster
from models.game_models import (
    GameFederationDB, GameWrestlerDB, RivalCallDB, RivalPromoterDB, RivalStandingDB, ShowDB, WorldDB,
)
from models.ids import stable_key

RINGS_DAYS = 6
QUIET_DAYS = 14  # after a call, before anyone rings again
COMPLAINT_ODDS, OFFER_ODDS, DARE_ODDS = 0.6, 0.06, 0.06
OFFER_REGARD = -10  # nobody this sore pays you for anything
AMENDS_COST = 10_000
AMENDS_REGARD, BRUSH_OFF_REGARD, TURN_DOWN_REGARD, TOOK_IT_REGARD = 12, -5, -1, 4
DARE_STAKE, DARE_DAYS, DARE_MOMENTUM = 10_000, 21, 2
NIGHT_FEE_BASE, NIGHT_FEE_PER_POPULARITY = 2_000, 150
MORE = 1.4  # what holding out gets you when they agree
MORE_ODDS = {"shark": 0.35, "old_school": 0.5, "showman": 0.7, "upstart": 0.55}
NIGHT_CONDITION, NIGHT_POPULARITY = -8, 1
OPEN = ("ringing", "running")

LINES: Dict[str, Dict[str, List[str]]] = {
    "complaint": {
        "shark": ["You {reason}. That costs me money, and I don't let that go."],
        "old_school": ["You {reason}. In my day a promoter picked up the phone and put that right."],
        "showman": ["You {reason}, and everybody saw it! What are you going to do about it?"],
        "upstart": ["You {reason}. We're not some little outfit you can push around."],
    },
    "offer": {
        "shark": ["I want {who} for one night. {money}. That's business."],
        "old_school": ["Lend me {who} for one night and I'll see you right. {money}."],
        "showman": ["Picture it: {who}, my building, one night only! {money} says yes."],
        "upstart": ["Our crowd would lose it for {who}. One night, {money}?"],
    },
    "dare": {
        "shark": ["{money} says my next show is better than yours."],
        "old_school": ["Your next show against mine, and the loser pays {money}. Settle it in the ring."],
        "showman": ["My next show against yours, {money} to the winner. Give the people something to argue about!"],
        "upstart": ["Bet you {money} our next show beats yours. Scared?"],
    },
}
CHOICES: Dict[str, Dict[str, str]] = {
    "complaint": {"sorry": "Say sorry", "pay": f"Make it right (${AMENDS_COST:,})", "brush_off": "Brush them off"},
    "offer": {"take": "Take the money", "more": "Ask for more", "pass": "Say no"},
    "dare": {"take": f"Take the bet (${DARE_STAKE:,})", "pass": "Turn it down"},
}


class CallError(ValueError):
    pass


def _after(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def _calls(db: Session, player_id: str, *statuses: str):
    q = db.query(RivalCallDB).filter(RivalCallDB.player_federation_id == player_id)
    return q.filter(RivalCallDB.status.in_(statuses)) if statuses else q


def _standing(db: Session, call: RivalCallDB) -> RivalStandingDB:
    from game_service import rival_service
    row = rival_service._standing(db, str(call.rival_federation_id), str(call.player_federation_id))
    assert row is not None  # made when it's missing
    return row


def _move_regard(st: RivalStandingDB, by: int) -> int:
    st.regard = max(-100, min(100, (st.regard or 0) + by))
    return by


def _ring(db: Session, world: WorldDB, person: RivalPromoterDB, st: RivalStandingDB, day: str) -> Optional[RivalCallDB]:
    """What this rival would call about today, if anything. Called inside the seeded block."""
    from game_service import rival_service
    since = _after(day, -rival_service.FRESH_GRUDGE_DAYS)
    fresh = [g for g in st.grudges or [] if g["date"] >= since]
    heard = {(c.topic or {}).get("date") for c in _calls(db, st.player_federation_id).filter_by(
        rival_federation_id=st.rival_federation_id, kind="complaint")}
    fresh = [g for g in fresh if g["date"] not in heard]
    roll = random.random()
    kind: str
    topic: Dict[str, Any]
    if fresh and roll < COMPLAINT_ODDS:
        kind, topic = "complaint", dict(fresh[-1])
        said = {"reason": topic["reason"].replace(" about us", " about me").replace(" our ", " my ")}
    elif (st.regard or 0) >= OFFER_REGARD and roll < OFFER_ODDS + max(0, st.regard or 0) / 500:
        stars = sorted(
            (w for w in get_federation_roster(
                db, st.player_federation_id, active_only=True, exclude_loans=True,
                order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
            ) if not w.is_injured),
            key=lambda w: (-(w.popularity or 0), w.name),
        )[:5]
        if not stars:
            return None
        who = random.choice(stars)
        fee = round(NIGHT_FEE_BASE + NIGHT_FEE_PER_POPULARITY * (who.popularity or 0), -2)
        kind, topic = "offer", {"wrestler_id": who.id, "wrestler": who.name, "fee": fee}
        said = {"who": who.name, "money": _money(fee)}
    elif person.style in rival_service.CHALLENGE_TAKERS and roll > 1 - DARE_ODDS:
        kind, topic = "dare", {"stake": DARE_STAKE}
        said = {"money": _money(DARE_STAKE)}
    else:
        return None
    line = random.choice(LINES[kind][str(person.style)]).format(**said)
    call = RivalCallDB(world_id=world.id, rival_federation_id=st.rival_federation_id,
                       player_federation_id=st.player_federation_id, game_date=day, answer_by=_after(day, RINGS_DAYS),
                       kind=kind, topic=topic, line=line, status="ringing")
    db.add(call)
    return call


def monday(db: Session, world: WorldDB, day: str, private_event: Callable) -> None:
    """Rivals who feel like calling. One call a fortnight for each player promotion."""
    from game_service import rival_service
    for pid in rival_service._player_feds(db, world.id):
        latest = _calls(db, pid).order_by(RivalCallDB.game_date.desc()).first()
        if latest is not None and (latest.status in OPEN or latest.game_date > _after(day, -QUIET_DAYS)):
            continue
        for fed in rival_service._ai_feds(db, world.id):
            person = rival_service.promoter(db, fed.id)
            st = rival_service._standing(db, fed.id, pid, create=False)
            if person is None or st is None:
                continue
            with rng.seeded(rng.world_seed(world), f"rival_call:{day}:{stable_key(fed.id)}:{stable_key(pid)}", world.id):
                call = _ring(db, world, person, st, day)
            if call is not None:
                private_event(f"{person.name} of {rival_service._label(fed)} is on the phone: \"{call.line}\"",
                              federation_ids=[pid])
                break
    db.flush()


def daily(db: Session, world: WorldDB, day: str, private_event: Callable) -> None:
    """Calls nobody picked up stop ringing, and dares with both shows run are settled."""
    for call in db.query(RivalCallDB).filter(RivalCallDB.world_id == world.id, RivalCallDB.status.in_(OPEN)).order_by(
            RivalCallDB.game_date, RivalCallDB.id).all():
        if call.status == "running":
            _settle_dare(db, call, day, private_event)
        elif day > call.answer_by:
            call.status, call.closed_on = "missed", day
            call.regard_change = _move_regard(_standing(db, call), BRUSH_OFF_REGARD) if call.kind == "complaint" else 0
            call.outcome = "You let it ring."
    db.flush()


def answer(db: Session, world: WorldDB, player_id: str, call_id: str, choice: str) -> RivalCallDB:
    from game_service import rival_service
    call = db.get(RivalCallDB, call_id)
    if call is None or call.world_id != world.id or call.player_federation_id != player_id:
        raise CallError("Call not found")
    if call.status != "ringing":
        raise CallError("That call is over")
    if choice not in CHOICES[str(call.kind)]:
        raise CallError("Pick one of the answers")
    day = str(world.current_game_date)
    me, them = db.get(GameFederationDB, player_id), db.get(GameFederationDB, call.rival_federation_id)
    person = rival_service.promoter(db, str(call.rival_federation_id))
    if me is None or them is None or person is None:
        raise CallError("That call is over")
    st = _standing(db, call)
    status, change = "answered", 0
    if call.kind == "complaint":
        if choice == "brush_off":
            change, outcome = BRUSH_OFF_REGARD, f"{person.name} hung up on you."
        else:
            if choice == "pay":
                _pay(me, them, AMENDS_COST)
            change = AMENDS_REGARD if choice == "pay" else rival_service.REGARD["apologize"][str(person.style)]
            st.grudges = [g for g in st.grudges or [] if g != call.topic]
            outcome = f"{person.name} let it go."
    elif call.kind == "offer":
        change, outcome = _answer_offer(db, world, call, choice, person, me, them)
    elif choice == "pass":
        change, outcome = TURN_DOWN_REGARD, f"{person.name} calls it a win anyway."
    else:
        if (me.budget or 0) < DARE_STAKE:
            raise CallError(f"You can't cover a {_money(DARE_STAKE)} bet")
        status = "running"
        outcome = f"It's on. Your next show against {rival_service._label(them)}'s next one."
    call.status, call.answer, call.outcome = status, choice, outcome
    call.answered_on = day
    call.closed_on = None if status == "running" else day
    call.regard_change = _move_regard(st, change)
    db.flush()
    return call


def _pay(payer: GameFederationDB, payee: GameFederationDB, amount: float) -> None:
    if (payer.budget or 0) < amount:
        raise CallError(f"You can't afford {_money(amount)}")
    payer.budget = (payer.budget or 0) - amount
    payee.budget = (payee.budget or 0) + amount


def _answer_offer(db: Session, world: WorldDB, call: RivalCallDB, choice: str, person: RivalPromoterDB,
                  me: GameFederationDB, them: GameFederationDB) -> tuple[int, str]:
    if choice == "pass":
        return TURN_DOWN_REGARD, f"{person.name} will ask someone else."
    topic = dict(call.topic or {})
    who = db.get(GameWrestlerDB, topic["wrestler_id"])
    roster_ids = {
        w.id for w in get_federation_roster(
            db, me.id, active_only=True, exclude_loans=True,
            order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
        )
    }
    if who is None or who.is_injured or who.id not in roster_ids:
        raise CallError(f"{topic['wrestler']} can't make it any more; turn the offer down")
    if choice == "more":
        with rng.seeded(rng.world_seed(world), f"rival_more:{call.game_date}:{stable_key(them.id)}:{stable_key(me.id)}", world.id):
            agreed = random.random() < MORE_ODDS[str(person.style)]
        if not agreed:
            return TURN_DOWN_REGARD, f"{person.name} walked away."
        topic["fee"] = round(topic["fee"] * MORE, -2)
    if (them.budget or 0) < topic["fee"]:
        return 0, f"{person.name} couldn't find the money after all."
    _pay(them, me, topic["fee"])
    call.topic = topic
    who.condition = max(0, (100 if who.condition is None else who.condition) + NIGHT_CONDITION)
    who.popularity = min(100, (who.popularity or 0) + NIGHT_POPULARITY)
    return TOOK_IT_REGARD, f"{who.name} worked one night for them and you banked {_money(topic['fee'])}."


def _next_show(db: Session, fed_id: str, after: str, until: str) -> Optional[ShowDB]:
    return db.query(ShowDB).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(True), ShowDB.overall_rating.isnot(None),
        ShowDB.game_date > after, ShowDB.game_date <= until,
    ).order_by(ShowDB.game_date, ShowDB.id).first()


def _settle_dare(db: Session, call: RivalCallDB, day: str, private_event: Callable) -> None:
    me = db.get(GameFederationDB, call.player_federation_id)
    them = db.get(GameFederationDB, call.rival_federation_id)
    if me is None or them is None:
        return
    until = _after(str(call.answered_on), DARE_DAYS)
    mine, theirs = (_next_show(db, f.id, str(call.answered_on), min(day, until)) for f in (me, them))
    if mine is None or theirs is None:
        if day <= until:
            return
        outcome = "One of you never ran a show in time, so the bet is off."
    else:
        a, b = round(float(mine.overall_rating), 2), round(float(theirs.overall_rating), 2)
        score = f"{mine.name} {a:.2f} stars, {theirs.name} {b:.2f}"
        if a == b:
            outcome = f"A dead heat: {score}. Nobody pays."
        else:
            winner, loser = (me, them) if a > b else (them, me)
            stake = min(float((call.topic or {}).get("stake", DARE_STAKE)), max(0.0, float(loser.budget or 0)))
            _pay(loser, winner, stake)
            winner.momentum = min(100, (50 if winner.momentum is None else winner.momentum) + DARE_MOMENTUM)
            loser.momentum = max(0, (50 if loser.momentum is None else loser.momentum) - DARE_MOMENTUM)
            outcome = f"You {'won' if winner is me else 'lost'} the bet, {_money(stake)}: {score}."
    call.status, call.outcome, call.closed_on = "answered", outcome, day
    private_event(outcome, federation_ids=[me.id])


def view(db: Session, player_id: str) -> List[Dict[str, Any]]:
    """The call that's ringing, the dare that's running and the last few, newest first."""
    rows = _calls(db, player_id).order_by(RivalCallDB.game_date.desc(), RivalCallDB.id).limit(5).all()
    return [{
        "id": c.id, "rival_federation_id": c.rival_federation_id, "kind": c.kind, "line": c.line, "status": c.status,
        "game_date": c.game_date, "answer_by": c.answer_by, "outcome": c.outcome, "regard_change": c.regard_change or 0,
        "choices": [{"key": k, "label": v} for k, v in CHOICES[str(c.kind)].items()] if c.status == "ringing" else [],
    } for c in rows]
