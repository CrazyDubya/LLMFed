"""Live show night: run a show one segment at a time and call audibles between segments.

The promoter who books a show can take it live on show day (or later, if the
world hasn't run it yet). Each step runs the next segment on its own seed, so a
live night with no audibles plays out exactly as the same show run whole
(``show_simulation_service.simulate_show``). Between segments the promoter can
call an audible on the next match, or on what comes next. Three a night, each at a cost:

- ``cut_short``: keep it brief. The rating is held between 2.0 and 3.5 and a
  cold match can't cool the crowd. Free, but the match can't steal the show.
- ``run_in``: a wrestler from the roster who isn't in the match runs in for one
  side, who becomes the planned winner. Costs an appearance fee and a little of
  the helper's condition; the crowd pops.
- ``change_finish``: switch the planned winner. The wrestler who was meant to
  win loses morale.
- ``go_long``: give the match more time. A good one (3 stars or better) gets better
  and lifts the crowd, a poor one drags. Everyone in it tires.
- ``send_doctor``: the doctor stays at ringside. Nobody is injured in this match, but
  if the doctor has to step in, that wrestler ends the night more worn down.
- ``swap_next``: run the segment after next first. The main event can't be moved.
- ``cut_to_promo``: someone from the roster talks before the match goes on.

Players and watchers follow the same night and can react to each segment. If
the day moves on before the promoter finishes, the rest of the show runs as
booked, with any audibles already called.
"""

from __future__ import annotations

import copy
from typing import Callable, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from core_engine import match_rules
from game_service import show_simulation_service as sim, show_storytelling
from game_service import team_name_service, trouble_service
from game_service.show_service import lock_open_show
from game_service.ticker_query_helpers import get_match_competitors
from models.federation_models import GameFederationDB
from models.show_models import MatchDB, MatchEventDB, MatchParticipantDB, PromoDB, ShowDB, ShowSegmentDB
from models.wrestler_models import ContractDB, GameWrestlerDB
from models.core_models import WorldDB

AUDIBLES = ("cut_short", "run_in", "change_finish", "go_long", "send_doctor", "swap_next", "cut_to_promo")
MATCH_AUDIBLES = ("cut_short", "run_in", "change_finish", "go_long", "send_doctor")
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


def step(db: Session, world: WorldDB, show: ShowDB, log_event: Callable, *,
         release_lock_for_llm: bool = False) -> dict:
    """Run the next segment. After the last one the show's totals are worked out and it's over."""
    _require_open(db, show)
    state = _state(show)
    if state is None:
        raise LiveShowError("This show isn't live")
    if trouble_service.waiting(state):
        raise LiveShowError("Something has gone wrong and needs you first")
    segments = sim.card_segments(db, show)
    seg = sim.next_segment(segments, state)
    events: List[str] = []
    if seg is not None:
        seg_events, title_change = sim.run_segment(
            db, show, world, segments, seg, state, log_event,
            release_lock_for_llm=release_lock_for_llm,
        )
        events.extend(seg_events)
        if title_change is not None:
            db.flush()
            state["title_change_ids"] = list(state.get("title_change_ids", [])) + [title_change.id]
        state["log"] = list(state.get("log", [])) + events
        if state.pop("refresh_card", False):
            segments = sim.card_segments(db, show)
        trouble_service.strike(db, world, show, state, segments, _booked(db, segments))
        show.live_state = state
    if seg is None or sim.next_segment(segments, state) is None:
        show.live_state = state
        result = sim.finish_show(
            db, show, world, segments, state, log_event, [], [],
            release_lock_for_llm=release_lock_for_llm,
        )
        events.extend(e for e in result.get("events", []) if e not in events)
    db.flush()
    return view(db, show)


def answer_trouble(db: Session, world: WorldDB, show: ShowDB, choice: str) -> dict:
    """The promoter's one choice when something goes wrong at the building (``trouble_service``)."""
    _require_open(db, show)
    state = _state(show)
    if state is None:
        raise LiveShowError("This show isn't live")
    trouble_service.answer(db, show, state, choice,
                           lambda: _change_card(db, world, show, state, "swap_next", None))
    show.live_state = state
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


def competitors_by_match(db: Session, match_ids: Iterable[str]) -> dict[str, List[MatchParticipantDB]]:
    """match id -> ``get_match_competitors``, for a whole card in one query."""
    out: dict[str, List[MatchParticipantDB]] = {match_id: [] for match_id in match_ids}
    if out:
        for p in db.query(MatchParticipantDB).filter(
            MatchParticipantDB.match_id.in_(out), MatchParticipantDB.role == "competitor",
        ).order_by(MatchParticipantDB.id):
            out[p.match_id].append(p)
    return out


def _name(db: Session, wrestler_id: Optional[str]) -> str:
    w = db.get(GameWrestlerDB, wrestler_id) if wrestler_id else None
    return w.name if w else "someone"


def call_audible(db: Session, world: WorldDB, show: ShowDB, kind: str,
                 wrestler_id: Optional[str] = None, for_wrestler_id: Optional[str] = None) -> dict:
    """Call an audible. One on each match, and three in a show, card changes included."""
    _require_open(db, show)
    state = _state(show)
    if state is None:
        raise LiveShowError("This show isn't live")
    if kind not in AUDIBLES:
        raise LiveShowError(f"Unknown audible: {kind}")
    audibles = dict(state.get("audibles") or {})
    if len(audibles) >= MAX_AUDIBLES:
        raise LiveShowError(f"You've used all {MAX_AUDIBLES} audibles for this show")
    if kind not in MATCH_AUDIBLES:
        audibles[f"card:{len(audibles)}"] = _change_card(db, world, show, state, kind, wrestler_id)
        state["audibles"] = audibles
        show.live_state = state
        db.flush()
        return view(db, show)
    seg, match = _next_match(db, show, state)
    if seg.id in audibles:
        raise LiveShowError("You've already called an audible on this match")
    competitors = get_match_competitors(db, match.id)
    in_match = {p.wrestler_id for p in competitors}
    entry: Dict = {"kind": kind}

    if kind == "cut_short":
        entry["summary"] = "Kept it short"
    elif kind == "go_long":
        entry["summary"] = "Gave them more time"
    elif kind == "send_doctor":
        entry["summary"] = "Sent the doctor to ringside"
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
            ContractDB.status == "active",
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


def _change_card(db: Session, world: WorldDB, show: ShowDB, state: dict, kind: str,
                 wrestler_id: Optional[str]) -> Dict:
    """Move what comes next. Returns the audible, kept apart from the matches' own."""
    segments = sim.card_segments(db, show)
    left = [s for s in segments if s.id not in set(state.get("done", []))]
    if not left:
        raise LiveShowError("Nothing left to run")
    names = {w.id: w.name for w in _booked(db, segments)}
    if kind == "swap_next":
        if len(left) < 2:
            raise LiveShowError("There's nothing to swap with: only the last segment is left")
        first, second = left[0], left[1]
        if second is segments[-1] and second.segment_type == "match":
            raise LiveShowError("The main event stays where it is. People paid to see it close the show")
        first.position, second.position = second.position, first.position
        db.flush()
        title = _segment_title(db, second, names)
        return {"kind": kind, "segment_id": second.id, "summary": f"Moved up: {title}"}

    speaker = db.get(GameWrestlerDB, wrestler_id) if wrestler_id else None
    if speaker is None or speaker.world_id != world.id or not db.query(ContractDB.id).filter(
            ContractDB.wrestler_id == wrestler_id, ContractDB.federation_id == show.federation_id,
            ContractDB.status == "active").first():
        raise LiveShowError("Pick someone from your own roster to talk")
    if not speaker.is_active:
        raise LiveShowError(f"{speaker.name} isn't here tonight")
    from game_service.show_service import book_promo_segment
    at = left[0].position
    for seg in db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id, ShowSegmentDB.position >= at):
        seg.position += 1
    db.flush()
    promo = book_promo_segment(
        db, show.id, f"{speaker.name} walks out unannounced and takes the microphone.", position=at,
        wrestler_id=speaker.id, world_id=world.id, game_date=show.game_date)
    return {"kind": kind, "segment_id": promo.id, "wrestler_id": speaker.id,
                "summary": f"Cut to {speaker.name} on the microphone"}


def _booked(db: Session, segments: List[ShowSegmentDB]) -> List[GameWrestlerDB]:
    """Everyone wrestling or talking on the card."""
    matches = [s.match_id for s in segments if s.match_id]
    promos = [s.promo_id for s in segments if s.promo_id]
    ids = {wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter(MatchParticipantDB.match_id.in_(matches))}
    ids |= {wid for (wid,) in db.query(PromoDB.wrestler_id).filter(PromoDB.id.in_(promos))}
    return db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).all()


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
        parts = get_match_competitors(db, seg.match_id)
        match = db.get(MatchDB, seg.match_id)
        sides: Dict = {}
        side_ids: Dict = {}
        for p in parts:
            key = p.booked_team if match and match_rules.wins_as_side(match.match_type) and p.booked_team is not None \
                else p.wrestler_id
            sides.setdefault(key, []).append(names.get(p.wrestler_id, "Unknown"))
            side_ids.setdefault(key, []).append(p.wrestler_id)
        labels = []
        for key, side in sides.items():
            team = team_name_service.team_for(db, side_ids[key]) if len(side) == 2 else None
            labels.append(f"{team.name} ({' & '.join(side)})" if team is not None else " & ".join(side))
        title = " vs ".join(labels) or "Match"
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
    casts = competitors_by_match(db, {s.match_id for s in segments if s.match_id})
    wrestler_ids = {p.wrestler_id for cast in casts.values() for p in cast}
    for seg in segments:
        if seg.promo_id:
            promo = db.get(PromoDB, seg.promo_id)
            if promo is not None:
                wrestler_ids.add(promo.wrestler_id)
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(
        GameWrestlerDB.id.in_(wrestler_ids)).all()) if wrestler_ids else {}
    done = set(state.get("done", []))
    nxt = sim.next_segment(segments, state) if state and not show.is_completed else None
    audibles = state.get("audibles") or {}
    moved = {a["segment_id"]: a["summary"] for a in audibles.values() if a.get("segment_id")}
    left = [s for s in segments if s.id not in done]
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
            "audible": ". ".join(filter(None, (moved.get(seg.id), (audibles.get(seg.id) or {}).get("summary")))) or None,
            "reactions": (state.get("reactions") or {}).get(seg.id, {}) if ran else {},
            "your_reaction": (state.get("reacted") or {}).get(f"{seg.id}:{viewer_id}") if ran and viewer_id else None,
        }
        if seg.match_id:
            row["entrants"] = [{"wrestler_id": p.wrestler_id, "name": names.get(p.wrestler_id, "Unknown")}
                               for p in casts.get(seg.match_id, [])]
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
        "trouble": trouble_service.public(state),
        "next_called": bool(nxt is not None and nxt.id in audibles),
        "can_swap": len(left) > 2 or (len(left) == 2 and left[1].segment_type != "match"),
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
    busy = {p.wrestler_id for p in get_match_competitors(db, seg.match_id)} if seg is not None and seg.match_id else set()
    rows = db.query(GameWrestlerDB.id, GameWrestlerDB.name).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).filter(
        ContractDB.federation_id == show.federation_id, GameWrestlerDB.world_id == show.world_id,
        ContractDB.status == "active",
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
