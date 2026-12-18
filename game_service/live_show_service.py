"""Live show night: run a show one segment at a time and call audibles between segments.

The promoter who books a show can take it live on show day (or later, if the
world hasn't run it yet). Each step runs the next segment on its own seed, so a
live night with no audibles plays out exactly as the same show run whole
(``show_simulation_service.simulate_show``). Between segments the promoter can
call one audible on the next match, at a cost:

- ``cut_short``: keep it brief. The rating is held between 2.0 and 3.5 and a
  cold match can't cool the crowd. Free, but the match can't steal the show.
- ``run_in``: a wrestler from the roster who isn't in the match runs in for one
  side, who becomes the planned winner. Costs an appearance fee and a little of
  the helper's condition; the crowd pops.
- ``change_finish``: switch the planned winner. The wrestler who was meant to
  win loses morale.

Players and watchers follow the same night and can react to each segment. If
the day moves on before the promoter finishes, the rest of the show runs as
booked, with any audibles already called.
"""

from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from core_engine import match_rules
from game_service import show_simulation_service as sim, show_storytelling
from game_service.show_service import lock_open_show
from models.federation_models import GameFederationDB
from models.show_models import MatchDB, MatchEventDB, MatchParticipantDB, PromoDB, ShowDB
from models.wrestler_models import ContractDB, GameWrestlerDB
from models.core_models import WorldDB

AUDIBLES = ("cut_short", "run_in", "change_finish")
MAX_AUDIBLES = 3
RUN_IN_FEE = 1500
CHANGE_FINISH_MORALE = 8
REACTIONS = ("cheer", "boo", "fire", "sleep")


class LiveShowError(ValueError):
    """A live-show step that can't happen; the message says why."""


def _state(show: ShowDB) -> Optional[dict]:
    return copy.deepcopy(show.live_state) if show.live_state else None


def is_live(show: ShowDB) -> bool:
    return bool(show.live_state) and not show.is_completed and not show.is_canceled


def _require_open(db: Session, show: ShowDB) -> None:
    if show.is_completed or show.is_canceled:
        raise LiveShowError("This show has already run or was called off")
    if not lock_open_show(db, show.id):
        raise LiveShowError("This show has already run or was called off")


def start(db: Session, world: WorldDB, show: ShowDB) -> dict:
    """Take a show live. It has to be show day or later, with at least one segment booked."""
    _require_open(db, show)
    if show.live_state:
        raise LiveShowError("This show is already live")
    if str(show.game_date) > str(world.current_game_date):
        raise LiveShowError(f"This show is on {show.game_date}; it can go live on the night")
    if not sim.card_segments(db, show):
        raise LiveShowError("Book at least one segment before going live")
    show.live_state = sim.fresh_state()
    db.flush()
    return view(db, show)


def step(db: Session, world: WorldDB, show: ShowDB, log_event: Callable) -> dict:
    """Run the next segment. After the last one the show's totals are worked out and it's over."""
    _require_open(db, show)
    state = _state(show)
    if state is None:
        raise LiveShowError("This show isn't live")
    segments = sim.card_segments(db, show)
    seg = sim.next_segment(segments, state)
    events: List[str] = []
    if seg is not None:
        seg_events, title_change = sim.run_segment(db, show, world, segments, seg, state, log_event)
        events.extend(seg_events)
        if title_change is not None:
            db.flush()
            state["title_change_ids"] = list(state.get("title_change_ids", [])) + [title_change.id]
        state["log"] = list(state.get("log", [])) + events
        if state.pop("refresh_card", False):
            segments = sim.card_segments(db, show)
        show.live_state = state
    if seg is None or sim.next_segment(segments, state) is None:
        show.live_state = state
        result = sim.finish_show(db, show, world, segments, state, log_event, [], [])
        events.extend(e for e in result.get("events", []) if e not in events)
    db.flush()
    return view(db, show)


def _next_match(db: Session, show: ShowDB, state: dict):
    seg = sim.next_segment(sim.card_segments(db, show), state)
    if seg is None:
        raise LiveShowError("Nothing left to run")
    if seg.segment_type != "match" or not seg.match_id:
        raise LiveShowError("Audibles are for matches, and the next segment isn't one")
    match = db.get(MatchDB, seg.match_id)
    if match is None or match.is_completed:
        raise LiveShowError("The next match has already happened")
    return seg, match


def _competitors(db: Session, match_id: str) -> List[MatchParticipantDB]:
    return db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match_id, MatchParticipantDB.role == "competitor",
    ).order_by(MatchParticipantDB.id).all()


def _name(db: Session, wrestler_id: Optional[str]) -> str:
    w = db.get(GameWrestlerDB, wrestler_id) if wrestler_id else None
    return w.name if w else "someone"


def call_audible(db: Session, world: WorldDB, show: ShowDB, kind: str,
                 wrestler_id: Optional[str] = None, for_wrestler_id: Optional[str] = None) -> dict:
    """Call an audible on the next match. One per match, three per show."""
    _require_open(db, show)
    state = _state(show)
    if state is None:
        raise LiveShowError("This show isn't live")
    if kind not in AUDIBLES:
        raise LiveShowError(f"Unknown audible: {kind}")
    audibles = dict(state.get("audibles") or {})
    if len(audibles) >= MAX_AUDIBLES:
        raise LiveShowError(f"You've used all {MAX_AUDIBLES} audibles for this show")
    seg, match = _next_match(db, show, state)
    if seg.id in audibles:
        raise LiveShowError("You've already called an audible on this match")
    competitors = _competitors(db, match.id)
    in_match = {p.wrestler_id for p in competitors}
    entry: Dict = {"kind": kind}

    if kind == "cut_short":
        entry["summary"] = "Kept it short"
    elif kind == "change_finish":
        if wrestler_id not in in_match:
            raise LiveShowError("Pick a wrestler in this match to go over")
        if wrestler_id == match.winner_id:
            raise LiveShowError("That's already the planned finish")
        old = db.get(GameWrestlerDB, match.winner_id) if match.winner_id else None
        if old is not None:
            old.morale = max(0, (50 if old.morale is None else old.morale) - CHANGE_FINISH_MORALE)
        match.winner_id = wrestler_id
        entry.update(wrestler_id=wrestler_id, was=old.id if old else None,
                     summary=f"Changed the finish: {_name(db, wrestler_id)} goes over"
                     + (f" ({old.name} loses {CHANGE_FINISH_MORALE} morale)" if old else ""))
    else:  # run_in
        if for_wrestler_id not in in_match:
            raise LiveShowError("Pick who the run-in helps")
        if not wrestler_id or wrestler_id in in_match:
            raise LiveShowError("Pick a wrestler who isn't in this match to run in")
        helper = db.get(GameWrestlerDB, wrestler_id)
        signed = db.query(ContractDB.id).filter(
            ContractDB.wrestler_id == wrestler_id, ContractDB.federation_id == show.federation_id,
        ).first()
        if helper is None or helper.world_id != world.id or not signed:
            raise LiveShowError("The run-in has to come from your own roster")
        if helper.is_injured or not helper.is_active:
            raise LiveShowError(f"{helper.name} can't run in tonight")
        fed = db.get(GameFederationDB, show.federation_id)
        if fed is not None:
            if (fed.budget or 0) < RUN_IN_FEE:
                raise LiveShowError(f"A run-in costs ${RUN_IN_FEE:,} and the budget can't cover it")
            fed.budget = (fed.budget or 0) - RUN_IN_FEE
        match.winner_id = for_wrestler_id
        entry.update(wrestler_id=wrestler_id, for_wrestler_id=for_wrestler_id, fee=RUN_IN_FEE,
                     summary=f"{helper.name} runs in for {_name(db, for_wrestler_id)} (${RUN_IN_FEE:,})")
    audibles[seg.id] = entry
    state["audibles"] = audibles
    show.live_state = state
    db.flush()
    return view(db, show)


def react(db: Session, show: ShowDB, user_id: str, segment_id: str, reaction: str) -> dict:
    """React to a segment that has run. One reaction per person per segment; a new one replaces it."""
    state = _state(show)
    if state is None:
        raise LiveShowError("This show didn't run live")
    if reaction not in REACTIONS:
        raise LiveShowError(f"Unknown reaction: {reaction}")
    if segment_id not in state.get("done", []):
        raise LiveShowError("You can react once a segment has run")
    reactions = state.setdefault("reactions", {})
    reacted = state.setdefault("reacted", {})
    key = f"{segment_id}:{user_id}"
    counts = reactions.setdefault(segment_id, {})
    previous = reacted.get(key)
    if previous:
        counts[previous] = max(0, counts.get(previous, 0) - 1)
    counts[reaction] = counts.get(reaction, 0) + 1
    reacted[key] = reaction
    show.live_state = state
    db.flush()
    return view(db, show, user_id)


def _segment_title(db: Session, seg, names: Dict[str, str]) -> str:
    if seg.segment_type == "match" and seg.match_id:
        parts = _competitors(db, seg.match_id)
        match = db.get(MatchDB, seg.match_id)
        sides: Dict = {}
        for p in parts:
            key = p.booked_team if match and match_rules.wins_as_side(match.match_type) and p.booked_team is not None \
                else p.wrestler_id
            sides.setdefault(key, []).append(names.get(p.wrestler_id, "Unknown"))
        title = " vs ".join(" & ".join(side) for side in sides.values()) or "Match"
        if match and match.is_title_match:
            title += " (title match)"
        return title
    if seg.segment_type == "promo" and seg.promo_id:
        promo = db.get(PromoDB, seg.promo_id)
        if promo is not None:
            return f"Promo: {names.get(promo.wrestler_id, 'Unknown')}"
    return (seg.description or seg.segment_type.replace("_", " ")).strip()[:80] or "Segment"


def view(db: Session, show: ShowDB, viewer_id: Optional[str] = None) -> dict:
    """The live night as anyone following it sees it. Planned finishes of unplayed matches stay hidden."""
    state = show.live_state or {}
    segments = sim.card_segments(db, show)
    wrestler_ids = set()
    for seg in segments:
        if seg.match_id:
            wrestler_ids |= {p.wrestler_id for p in _competitors(db, seg.match_id)}
        if seg.promo_id:
            promo = db.get(PromoDB, seg.promo_id)
            if promo is not None:
                wrestler_ids.add(promo.wrestler_id)
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_(wrestler_ids)).all()) if wrestler_ids else {}
    done = set(state.get("done", []))
    nxt = sim.next_segment(segments, state) if state and not show.is_completed else None
    audibles = state.get("audibles") or {}
    pending_promos = state.get("pending_promos", {})
    fan_mix = show_storytelling.fan_mix_for(db, show) if done else None
    rows = []
    for seg in segments:
        ran = seg.id in done
        row = {
            "segment_id": seg.id,
            "position": seg.position,
            "type": seg.segment_type,
            "title": _segment_title(db, seg, names),
            "status": "done" if ran else ("next" if nxt is not None and seg.id == nxt.id else "waiting"),
            "rating": pending_promos.get(seg.id, seg.rating) if ran else None,
            "crowd": seg.crowd_reaction if ran else None,
            "audible": (audibles.get(seg.id) or {}).get("summary"),
            "reactions": (state.get("reactions") or {}).get(seg.id, {}) if ran else {},
            "your_reaction": (state.get("reacted") or {}).get(f"{seg.id}:{viewer_id}") if ran and viewer_id else None,
        }
        if seg.match_id:
            row["entrants"] = [{"wrestler_id": p.wrestler_id, "name": names.get(p.wrestler_id, "Unknown")}
                               for p in _competitors(db, seg.match_id)]
        match = db.get(MatchDB, seg.match_id) if ran and seg.match_id else None
        winner_name = None
        if ran and match is not None and match.is_completed:
            winner_name = names.get(match.winner_id) if match.winner_id else None
            row["winner"] = winner_name
            row["finish"] = match.finish_description
            spots = db.query(MatchEventDB).filter(MatchEventDB.match_id == match.id).order_by(
                MatchEventDB.heat_change.desc(), MatchEventDB.tick).limit(3).all()
            row["highlights"] = [e.description for e in sorted(spots, key=lambda e: e.tick)]
        row.update(show_storytelling.segment_storytelling(
            seg, match, completed=ran, winner_name=winner_name, fan_mix=fan_mix,
        ))
        rows.append(row)
    if show.is_completed:
        status = "finished"
    elif show.is_canceled:
        status = "canceled"
    elif state:
        status = "live"
    else:
        status = "not_started"
    story = show_storytelling.show_storytelling(db, show)
    return {
        "show_id": show.id,
        "name": show.name,
        "game_date": show.game_date,
        "status": status,
        "crowd": state.get("momentum") if state else None,
        "segments": rows,
        "audibles_left": max(0, MAX_AUDIBLES - len(audibles)) if state else MAX_AUDIBLES,
        "next_is_match": bool(nxt is not None and nxt.segment_type == "match" and nxt.match_id),
        "overall_rating": show.overall_rating if show.is_completed else None,
        "attendance": show.attendance if show.is_completed else None,
        "run_in_fee": RUN_IN_FEE,
        "change_finish_morale": CHANGE_FINISH_MORALE,
        "reactions": list(REACTIONS),
        **story,
    }


def bench(db: Session, show: ShowDB) -> List[dict]:
    """Who on the promotion's roster could run in on the next match: fit, active, and not in it."""
    state = show.live_state or {}
    seg = sim.next_segment(sim.card_segments(db, show), state) if state else None
    busy = {p.wrestler_id for p in _competitors(db, seg.match_id)} if seg is not None and seg.match_id else set()
    rows = db.query(GameWrestlerDB.id, GameWrestlerDB.name).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        ContractDB.federation_id == show.federation_id, GameWrestlerDB.world_id == show.world_id,
        GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(False),
    ).order_by(GameWrestlerDB.name).all()
    seen, out = set(), []
    for wid, name in rows:
        if wid in busy or wid in seen:
            continue
        seen.add(wid)
        out.append({"wrestler_id": wid, "name": name})
    return out


def tonight(db: Session, world: WorldDB, federation_id: Optional[str]) -> List[dict]:
    """Shows that are live or could go live now: on or before today and not yet run."""
    q = db.query(ShowDB).filter(
        ShowDB.world_id == world.id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.game_date <= world.current_game_date,
    )
    out = []
    for show in q.order_by(ShowDB.game_date, ShowDB.created_at).all():
        live = bool(show.live_state)
        yours = federation_id is not None and show.federation_id == federation_id
        if not live and not yours:
            continue
        out.append({"show_id": show.id, "name": show.name, "game_date": show.game_date,
                    "status": "live" if live else "not_started", "yours": yours})
    return out


def narrative_logger(db: Session, world: WorldDB) -> Callable:
    """A ``log_event`` for steps run outside the day's tick, written like the ticker's."""
    from models.show_models import GameNarrativeLogDB

    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description,
            involved_entities=involved or [], importance=importance,
        ))
    return log_event
