"""Card forecast: what a booked show is likely to do, before it runs.

For each booked match the real match engine runs the bout 15 times in a
sealed, seeded block (the world's random stream is put back afterwards, so
a forecast never changes what the show itself will do). The middle run is
the forecast and the 20th and 80th percentile runs are its range. The show
rating, attendance, gate, TV rating and PPV buys then use the same sums the
show will use, with their random swing replaced by its two ends.

What a forecast leaves out: the crowd's live read (hometowns, repeats, a
pushed favourite turning), chemistry earned in the ring, post-match angles,
live choices on a live show and promos. It says so in its note.

Nothing is written. A forecast reads the card, the wrestlers and the
promotion, and returns numbers.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from core_engine import crowd
from core_engine.match_db_integration import _build_stat_modifiers
from core_engine.match_engine import MatchParticipantState, MatchSimulator
from game_service import business_office, card_balance_service, culture_service, kickoff_service, house_shows, rng, running_order_service
from game_service import viewership_service as vs
from game_service.divisions import PRONOUNS
from game_service.show_simulation_service import _calculate_card_psychology_bonus
from models.defaults import unless_none
from models.game_models import (
    ChampionshipDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
    WrestlerRelationshipDB, WrestlerStatsDB,
)

RUNS = 15
LOW_PCT, HIGH_PCT = 0.2, 0.8
PPV_PRICE = 49.99
STATS = ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness", "speed",
         "charisma", "psychology", "selling")
NOTE = ("An estimate from 15 runs of each match and the show's own sums. The crowd's live read, chemistry, "
        "post-match angles, live choices and promos can move the real result.")


class ForecastError(ValueError):
    """A show that can't be forecast (it already ran, or was canceled)."""


def _seed(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256(":".join(parts).encode("utf-8")).digest()[:6], "big")


def _pct(values: List[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[int(round(q * (len(ordered) - 1)))]


def _states(wrestlers: List[GameWrestlerDB], stats: Dict[str, WrestlerStatsDB],
            parts: List[MatchParticipantDB]) -> List[MatchParticipantState]:
    out = []
    for p in parts:
        w = next((x for x in wrestlers if x.id == p.wrestler_id), None)
        st = stats.get(p.wrestler_id)
        if w is None or st is None:
            continue
        morale = w.morale if w.morale is not None else 50
        conditioning = st.conditioning_level if st.conditioning_level is not None else 70
        mod = _build_stat_modifiers(morale, w, conditioning)
        sigs = [tuple(s) for s in (w.signature_moves or []) if isinstance(s, (list, tuple)) and len(s) >= 3]
        personality = w.personality_traits if isinstance(w.personality_traits, dict) else {}
        out.append(MatchParticipantState(
            wrestler_id=w.id, name=w.name,
            health=w.condition if w.condition is not None else 100,
            stats={k: int(unless_none(getattr(st, k, None), 50) * mod) for k in STATS},
            finisher_name=w.finisher_name or "Finisher", alignment=w.alignment or "face", team=p.team,
            signature_moves=sigs, charisma_style=personality.get("charisma_style", "humble"),
            pronouns=PRONOUNS.get(w.gender or "male", "he/him"),
            weight_kg=w.weight_kg or 100, height_cm=w.height_cm or 185,
        ))
    return out


def _rivalry(db: Session, world_id: str, ids: List[str]) -> int:
    if len(ids) < 2:
        return 0
    rel = db.query(WrestlerRelationshipDB).filter(
        WrestlerRelationshipDB.world_id == world_id,
        WrestlerRelationshipDB.wrestler1_id.in_(ids[:2]), WrestlerRelationshipDB.wrestler2_id.in_(ids[:2]),
    ).first()
    return (rel.rivalry_heat or 0) if rel else 0


def _match_forecast(db: Session, show: ShowDB, seg: ShowSegmentDB, match: MatchDB, main_event: bool) -> Dict:
    parts = (db.query(MatchParticipantDB)
             .filter(MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")
             .order_by(MatchParticipantDB.id).all())
    ids = [p.wrestler_id for p in parts]
    wrestlers = db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).all() if ids else []
    names = {w.id: w.name for w in wrestlers}
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(ids))} \
        if ids else {}
    base = {"segment_id": seg.id, "match_id": match.id, "position": seg.position, "match_type": match.match_type,
            "is_title_match": bool(match.is_title_match), "wrestlers": [names.get(i, "?") for i in ids],
            "main_event": main_event, "kickoff": kickoff_service.is_kickoff(match),
            "decider": len(ids) == 2 and crowd.is_decider(crowd.series_tally(db, match, ids))}
    if len(_states(wrestlers, stats, parts)) < 2:
        return {**base, "rating": None, "reason": "Needs two wrestlers with stats."}

    prestige = None
    if match.is_title_match and match.championship_id:
        title = db.get(ChampionshipDB, match.championship_id)
        prestige = title.prestige if title else None
    heat = _rivalry(db, show.world_id, ids)
    position = "main_event" if main_event or match.is_title_match else "midcard"
    ratings: List[float] = []
    winners: Counter = Counter()
    with rng.seeded(_seed("forecast", show.id, match.id), "forecast"):
        for _ in range(RUNS):
            result = MatchSimulator(
                planned_winner_id=match.winner_id, planned_finish=match.finish_type, card_position=position,
                is_title_match=bool(match.is_title_match), stipulation=match.stipulation, rivalry_heat=heat,
                venue_capacity=show.capacity, match_type=match.match_type, title_prestige=prestige,
            ).simulate(_states(wrestlers, stats, parts))
            ratings.append(round(result.match_rating, 2))
            if result.winner_id:
                winners[result.winner_id] += 1
    favourite, wins = (winners.most_common(1)[0] if winners else (None, 0))
    return {
        **base,
        "rating": {"low": _pct(ratings, LOW_PCT), "mid": _pct(ratings, 0.5), "high": _pct(ratings, HIGH_PCT)},
        "planned_winner": names.get(match.winner_id) if match.winner_id else None,
        "likely_winner": names.get(favourite) if favourite else None,
        "likely_winner_share": round(wins / RUNS, 2) if favourite else None,
    }


def forecast(db: Session, show: ShowDB) -> Dict[str, Any]:
    """The show's forecast: each match's star range, the show rating, the house, the money."""
    if show.is_completed:
        raise ForecastError("This show has already happened.")
    if show.is_canceled:
        raise ForecastError("This show was canceled.")
    fed = db.get(GameFederationDB, show.federation_id)
    segments = (db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show.id)
                .order_by(ShowSegmentDB.position, ShowSegmentDB.id).all())
    match_segs = [s for s in segments if s.segment_type == "match" and s.match_id]
    matches = {m.id: m for m in db.query(MatchDB).filter(MatchDB.id.in_([s.match_id for s in match_segs]))} \
        if match_segs else {}
    rows = []
    for i, seg in enumerate(match_segs):
        match = matches.get(seg.match_id)
        if match is None or match.is_completed:
            continue
        rows.append(_match_forecast(db, show, seg, match, main_event=(i == len(match_segs) - 1)))

    rated = [r["rating"] for r in rows if r.get("rating") and not r.get("kickoff")]
    show_rating = None
    if rated:
        mids = [r["mid"] for r in rated]
        bonus = _calculate_card_psychology_bonus(mids)
        lift = (business_office.production_lift(db, show.federation_id)
                + culture_service.show_lift(db, show.federation_id))

        def _overall(values: List[float]) -> float:
            return round(min(5.0, max(0.0, sum(values) / len(values) + bonus + lift)), 1)

        show_rating = {"low": _overall([r["low"] for r in rated]), "mid": _overall(mids),
                       "high": _overall([r["high"] for r in rated]), "flow_bonus": bonus}

    money: Dict[str, Any] = {}
    if fed is not None:
        card_draw = vs.calculate_card_draw(db, show)
        att = [vs.attendance_for(db, show, fed, card_draw, n)
               for n in (-vs.ATTENDANCE_NOISE, 0.0, vs.ATTENDANCE_NOISE)]
        money["card_draw"] = round(card_draw, 1)
        money["capacity"] = show.capacity or 5000
        money["attendance"] = {"low": att[0][0], "mid": att[1][0], "high": att[2][0]}
        money["ticket_price"] = att[1][1]
        money["gate"] = {"low": att[0][2], "mid": att[1][2], "high": att[2][2]}
        cost = 0.0 if show.show_type == "ppv" else float(show.venue_cost or 0)
        money["venue_cost"] = cost
        ppv = None
        if show.show_type == "ppv":
            base = vs.ppv_buys_before_noise(db, show, fed, card_draw)
            ppv = {k: max(vs.PPV_FEWEST, round(base * (1 + n)))
                   for k, n in (("low", -vs.PPV_BUYS_NOISE), ("mid", 0.0), ("high", vs.PPV_BUYS_NOISE))}
            money["ppv_buys"] = ppv
            from game_service import event_prestige_service
            legacy = event_prestige_service.prestige(db, show)
            if legacy["editions"]:
                money["event_prestige"] = legacy
        money["revenue"] = {k: round(money["gate"][k] + (ppv[k] * PPV_PRICE if ppv else 0.0) - cost, 2)
                            for k in ("low", "mid", "high")}
        if show.show_type == "weekly":
            tv = vs.tv_rating_before_variance(db, show, fed, card_draw)
            money["tv_rating"] = {"low": round(max(0.1, tv - vs.TV_RATING_NOISE), 2),
                                  "mid": round(max(0.1, tv), 2),
                                  "high": round(max(0.1, tv + vs.TV_RATING_NOISE), 2)}
    running_order = None
    if not any(s.is_completed for s in segments):
        kickoff_ids = {r["segment_id"] for r in rows if r.get("kickoff")}
        running_order = running_order_service.advise(
            [{"id": s.id, "is_match": s.segment_type == "match" and bool(s.match_id) and s.id not in kickoff_ids}
             for s in segments], [r for r in rows if not r.get("kickoff")])
    return {"show_id": show.id, "name": show.name, "show_type": show.show_type, "game_date": show.game_date,
            "house_show": house_shows.is_house(show), "matches": rows, "show_rating": show_rating,
            "money": money, "runs": RUNS, "note": NOTE, "running_order": running_order,
            "balance": card_balance_service.check(db, show)}
