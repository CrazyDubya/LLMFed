"""
Play your own match: a wrestler player calls the big moments of their next
booked match before the show runs.

The match has five beats: the opening, the heat (the opponent takes over),
the comeback, the near fall and the finish. At each beat the player picks one
call (go for the finisher, cheat, sell, kick out and so on). Each call is
rolled against the player's stats and the opponent's, and the roll comes from
the world's seed, the match and the beat, so the same calls replay the same
way. A call can't be taken back.

What the calls add up to goes into the match when the show runs it:

* ``edge`` starts the player with more or less momentum (3 points per edge,
  between -30 and +30), so it tilts who wins without deciding it;
* ``crowd`` moves the match rating (0.05 stars a point, between -0.3 and +0.5).

Beats the player didn't get to are left to the match engine. Once the show
has run the match, the calls are spent.

When another player is on the other side, picks stay sealed until both have
made one for the same beat (see ``shared_call_service``). When another player
is their tag partner, the two split the beats between them (see
``player_team_service``).
"""

from __future__ import annotations

import random
from typing import Any, Optional

from sqlalchemy.orm import Session

from game_service import rng
from models.defaults import unless_none
from models.game_models import (
    GameWrestlerDB, MatchDB, MatchParticipantDB, PlayedMatchDB, ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

EDGE_TO_MOMENTUM = 3
MAX_MOMENTUM_SWING = 30
CROWD_TO_STARS = 0.05
MIN_RATING_SWING, MAX_RATING_SWING = -0.3, 0.5
SAFE = None  # a call that isn't rolled

# Each beat: what's happening, then its calls. A rolled call names the player's
# stat, the opponent's stat it's measured against, a nudge to the odds, and what
# success and failure are worth as (edge, crowd). "cheat" calls roll whether the
# referee sees it instead.
BEATS: tuple[dict[str, Any], ...] = (
    {"key": "opening", "title": "The opening", "text": "The bell rings. How do you start?", "calls": (
        {"key": "lock_up", "label": "Lock up and out-wrestle them", "mine": "technical", "theirs": "technical",
         "nudge": 0.0, "win": (1, 0), "lose": (-1, 0)},
        {"key": "brawl", "label": "Brawl from the bell", "mine": "brawling", "theirs": "brawling",
         "nudge": 0.0, "win": (1, 1), "lose": (-1, 0)},
        {"key": "fly", "label": "Take to the air early", "mine": "aerial", "theirs": "speed",
         "nudge": -0.1, "win": (2, 1), "lose": (-1, 0)},
        {"key": "feel_out", "label": "Feel them out", "mine": SAFE, "win": (0, 0)},
    )},
    {"key": "heat", "title": "The heat", "text": "{opp} cuts you off and takes control.", "calls": (
        {"key": "sell", "label": "Sell it and win the crowd's sympathy", "mine": "selling", "theirs": "psychology",
         "nudge": 0.1, "win": (0, 2), "lose": (-1, 0)},
        {"key": "fight_back", "label": "Fight back right away", "mine": "stamina", "theirs": "power",
         "nudge": 0.0, "win": (1, 0), "lose": (-2, 0)},
        {"key": "cheat", "label": "Rake the eyes behind the referee's back", "cheat": True,
         "win": (2, -1), "lose": (-1, -1)},
    )},
    {"key": "comeback", "title": "The comeback", "text": "The crowd is behind you. Time to fire up.", "calls": (
        {"key": "signature", "label": "Hit your signature moves", "mine": "best", "theirs": "toughness",
         "nudge": 0.0, "win": (1, 2), "lose": (-1, 0)},
        {"key": "high_risk", "label": "Go up top for something big", "mine": "aerial", "theirs": "speed",
         "nudge": -0.15, "win": (2, 3), "lose": (-2, 1)},
        {"key": "rally", "label": "Rally the crowd", "mine": "charisma", "theirs": "charisma",
         "nudge": 0.05, "win": (1, 2), "lose": (0, 0)},
    )},
    {"key": "near_fall", "title": "The near fall", "text": "{opp} hits their finisher. One... two...", "calls": (
        {"key": "kick_out", "label": "Kick out at two", "mine": "toughness", "theirs": "power",
         "nudge": 0.0, "win": (2, 2), "lose": (-3, 0)},
        {"key": "grab_rope", "label": "Get a foot on the rope", "mine": SAFE, "win": (-1, 0)},
        {"key": "possum", "label": "Play possum and wait", "mine": "psychology", "theirs": "psychology",
         "nudge": -0.05, "win": (2, 1), "lose": (-2, 0)},
    )},
    {"key": "finish", "title": "The finish", "text": "You're both down. This is it.", "calls": (
        {"key": "finisher", "label": "Go for {finisher}", "mine": "finisher", "theirs": "toughness",
         "nudge": 0.0, "win": (3, 1), "lose": (-2, 0)},
        {"key": "cheat", "label": "Low blow while the referee is down", "cheat": True,
         "win": (3, -1), "lose": (-3, -1)},
        {"key": "counter", "label": "Wait for their move and counter it", "mine": "technical", "theirs": "technical",
         "nudge": -0.05, "win": (2, 2), "lose": (-2, 0)},
    )},
)
FINISHER_STAT = {"power": "power", "submission": "submission", "aerial": "aerial"}


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _stats(db: Session, wrestler_id: str) -> Optional[WrestlerStatsDB]:
    return db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id == wrestler_id).first()


def _stat(db: Session, w: GameWrestlerDB, name: str) -> int:
    s = _stats(db, w.id)
    if s is None:
        return 50
    if name == "best":
        return max(unless_none(s.power, 50), unless_none(s.technical, 50), unless_none(s.aerial, 50), unless_none(s.brawling, 50))
    if name == "finisher":
        return unless_none(getattr(s, FINISHER_STAT.get(w.finisher_type or "", "power"), 50), 50)
    return unless_none(getattr(s, name, 50), 50)


def _competitors(db: Session, match: MatchDB) -> list[GameWrestlerDB]:
    return db.query(GameWrestlerDB).join(
        MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id,
    ).filter(MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor").order_by(
        MatchParticipantDB.id).all()


def show_of(db: Session, match: MatchDB) -> Optional[ShowDB]:
    seg = db.query(ShowSegmentDB).filter(ShowSegmentDB.match_id == match.id).first()
    return db.get(ShowDB, seg.show_id) if seg else None


def next_match(db: Session, world: WorldDB, wrestler_id: str) -> Optional[tuple[MatchDB, ShowDB]]:
    """The wrestler's next booked match on a show that hasn't run yet."""
    rows = db.query(MatchDB, ShowDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).join(
        MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id).filter(
        MatchDB.world_id == world.id, MatchParticipantDB.wrestler_id == wrestler_id,
        MatchParticipantDB.role == "competitor", ~MatchDB.is_completed, ~ShowDB.is_completed,
        ~ShowDB.is_canceled, ShowDB.game_date >= world.current_game_date).order_by(
        ShowDB.game_date, ShowDB.id, ShowSegmentDB.position).all()
    return rows[0] if rows else None


def opponent(db: Session, match: MatchDB, wrestler_id: str) -> Optional[GameWrestlerDB]:
    sides = {p.wrestler_id: p.booked_team for p in db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")}
    mine = sides.get(wrestler_id)
    others = [w for w in _competitors(db, match) if w.id != wrestler_id and (mine is None or sides[w.id] != mine)]
    return max(others, key=lambda w: (w.popularity or 0, w.id)) if others else None


def played(db: Session, match_id: str, wrestler_id: str) -> Optional[PlayedMatchDB]:
    return db.query(PlayedMatchDB).filter(PlayedMatchDB.match_id == match_id,
                                          PlayedMatchDB.wrestler_id == wrestler_id).first()


def _label(call: dict, w: GameWrestlerDB) -> str:
    return call["label"].replace("{finisher}", w.finisher_name or "your finisher")


def _roll(world: WorldDB, show: ShowDB, w: GameWrestlerDB, beat: str) -> float:
    """The beat's roll, from the world seed and things a replay keeps the same (not row ids)."""
    seed = rng.world_seed(world)
    if seed is None:
        return random.random()
    return random.Random(rng.derive(seed, f"play:{show.game_date}:{show.name}:{w.name}:{beat}")).random()


def _chance(db: Session, w: GameWrestlerDB, opp: Optional[GameWrestlerDB], call: dict) -> float:
    if call.get("cheat"):
        # The referee misses it more often for a wrestler who knows how to work.
        return _clamp(0.55 + _stat(db, w, "psychology") / 250, 0.4, 0.85)
    mine = _stat(db, w, call["mine"])
    theirs = _stat(db, opp, call["theirs"]) if opp is not None else 50
    return _clamp(0.5 + (mine - theirs) / 100 + call.get("nudge", 0.0), 0.1, 0.9)


def roll_call(db: Session, world: WorldDB, show: ShowDB, w: GameWrestlerDB, opp: Optional[GameWrestlerDB], beat: str,
              chosen: dict, nudge: float = 0.0) -> tuple[Optional[bool], tuple[int, int]]:
    """Whether a call works, and what it's worth as (edge, crowd). A safe call isn't rolled."""
    if chosen.get("mine", 1) is SAFE:
        return None, chosen["win"]
    success = _roll(world, show, w, beat) < _clamp(_chance(db, w, opp, chosen) + nudge, 0.05, 0.95)
    return success, chosen["win"] if success else chosen["lose"]


def outcome_line(call: dict, success: Optional[bool], w: GameWrestlerDB, opp: Optional[GameWrestlerDB]) -> str:
    them = opp.name if opp else "your opponent"
    if success is None:
        return "You play it safe."
    if call.get("cheat"):
        return "The referee never saw it." if success else "The referee caught you, and the crowd let you hear it."
    return f"It works, and {them} is reeling." if success else f"{them} saw it coming."


def view(db: Session, world: WorldDB, wrestler_id: str) -> dict:
    found = next_match(db, world, wrestler_id)
    if found is None:
        return {"match": None}
    match, show = found
    w = db.get(GameWrestlerDB, wrestler_id)
    opp = opponent(db, match, wrestler_id)
    row = played(db, match.id, wrestler_id)
    beats = list(row.beats or []) if row else []
    from game_service import player_team_service as player_teams
    partner = player_teams.partner_in(db, match, wrestler_id)
    nudge, wait_for = 0.0, None
    if partner is not None:
        beats = _between(db, match, w, partner)
        nudge = player_teams.odds(db, w.id, partner.id)
        wait_for = partner.name if not _your_turn(beats, wrestler_id) else None
    nxt = BEATS[len(beats)] if len(beats) < len(BEATS) else None
    edge, crowd = (row.edge, row.crowd) if row else (0, 0)
    from game_service import shared_call_service
    return {
        "match": {"id": match.id, "show": show.name, "date": show.game_date,
                  "opponents": [x.name for x in _competitors(db, match) if x.id != wrestler_id],
                  "stipulation": match.stipulation},
        "beats": beats,
        "next": None if nxt is None else {
            "key": nxt["key"], "title": nxt["title"],
            "text": nxt["text"].replace("{opp}", opp.name if opp else "Your opponent"),
            "calls": [{"key": c["key"], "label": _label(c, w),
                       "chance": None if c.get("mine", 1) is SAFE else round(_clamp(_chance(db, w, opp, c) + nudge, 0.05, 0.95) * 100)}
                      for c in nxt["calls"]],
        },
        "done": nxt is None,
        "edge": edge, "crowd": crowd,
        "momentum": momentum_boost(edge), "stars": rating_swing(crowd),
        "beats_total": len(BEATS), "with": shared_call_service.status(db, match, wrestler_id),
        "partner": partner.name if partner is not None else None, "wait_for": wait_for,
    }


def _between(db: Session, match: MatchDB, w: GameWrestlerDB, partner: GameWrestlerDB) -> list[dict]:
    """The team's beats so far, whoever called them."""
    from game_service import player_team_service as player_teams
    return player_teams.called_between([played(db, match.id, w.id), played(db, match.id, partner.id)],
                                       {w.id: w.name, partner.id: partner.name}, [b["key"] for b in BEATS])


def _your_turn(beats: list[dict], wrestler_id: str) -> bool:
    """Partners take turns. Until your partner has called one, you can go on alone."""
    joined = {b["by_id"] for b in beats} - {wrestler_id}
    return not beats or not joined or beats[-1]["by_id"] != wrestler_id


def call(db: Session, world: WorldDB, wrestler_id: str, match_id: str, key: str) -> PlayedMatchDB:
    """Make the next call in the wrestler's next match."""
    found = next_match(db, world, wrestler_id)
    if found is None or found[0].id != match_id:
        raise ValueError("That match isn't yours to play now")
    match, show = found
    row = played(db, match.id, wrestler_id)
    if row is None:
        row = PlayedMatchDB(world_id=world.id, match_id=match.id, wrestler_id=wrestler_id, beats=[], edge=0,
                            crowd=0, used=False, started_date=world.current_game_date)
        db.add(row)
    from game_service import player_team_service as player_teams
    beats = list(row.beats or [])
    partner = player_teams.partner_in(db, match, wrestler_id)
    done = _between(db, match, db.get(GameWrestlerDB, wrestler_id), partner) if partner is not None else beats
    if len(done) >= len(BEATS):
        raise ValueError("You've already called every beat of this match")
    if partner is not None and not _your_turn(done, wrestler_id):
        raise ValueError(f"The next call is {partner.name}'s")
    beat = BEATS[len(done)]
    chosen = next((c for c in beat["calls"] if c["key"] == key), None)
    if chosen is None:
        raise ValueError(f"That isn't a call for {beat['title'].lower()}")
    w = db.get(GameWrestlerDB, wrestler_id)
    opp = opponent(db, match, wrestler_id)
    from game_service import shared_call_service
    them = shared_call_service.other_player(db, match, wrestler_id)
    if them is not None:
        row.beats = [*beats, shared_call_service.seal(beat, chosen, _label(chosen, w), them)]
        db.flush()
        shared_call_service.after_pick(db, world, match, show, row, them)
        db.flush()
        return row
    nudge = player_teams.odds(db, w.id, partner.id) if partner is not None else 0.0
    success, (edge, crowd) = roll_call(db, world, show, w, opp, beat["key"], chosen, nudge)
    beats.append({"beat": beat["key"], "title": beat["title"], "call": chosen["key"], "label": _label(chosen, w),
                  "success": success, "edge": edge, "crowd": crowd,
                  "line": outcome_line(chosen, success, w, opp)})
    row.beats = beats
    row.edge = (row.edge or 0) + edge
    row.crowd = (row.crowd or 0) + crowd
    db.flush()
    return row


def momentum_boost(edge: int) -> int:
    return int(_clamp((edge or 0) * EDGE_TO_MOMENTUM, -MAX_MOMENTUM_SWING, MAX_MOMENTUM_SWING))


def rating_swing(crowd: int) -> float:
    return round(_clamp((crowd or 0) * CROWD_TO_STARS, MIN_RATING_SWING, MAX_RATING_SWING), 2)


def for_match(db: Session, match: MatchDB) -> list[PlayedMatchDB]:
    """Unspent calls for a match about to run, one row per wrestler who played it."""
    rows = db.query(PlayedMatchDB).filter(PlayedMatchDB.match_id == match.id, ~PlayedMatchDB.used).order_by(
        PlayedMatchDB.id).all()
    return [row for row in rows if row.beats]


def boosts(db: Session, match: MatchDB) -> dict[str, int]:
    from game_service import shared_call_service
    shared_call_service.open_sealed(db, match)
    return {row.wrestler_id: momentum_boost(row.edge) for row in for_match(db, match)}


def settle(db: Session, match: MatchDB, rating: float) -> tuple[float, list[tuple[str, str]]]:
    """After the match engine has run: move the rating by the crowd, spend the calls, and say what happened."""
    lines = []
    rows = for_match(db, match)
    swing = sum(rating_swing(row.crowd) for row in rows)
    if len(rows) > 1:
        from game_service import shared_call_service
        swing = _clamp(swing, shared_call_service.MIN_SWING, shared_call_service.MAX_SWING)
    if rows:
        rating = round(_clamp(rating + swing, 0.0, 5.0), 2)
    for row in rows:
        row.used = True
        w = db.get(GameWrestlerDB, row.wrestler_id)
        lines.append((f"{w.name if w else 'A wrestler'} called their own match ({len(row.beats)} of {len(BEATS)} "
                      f"beats, edge {row.edge:+d}, crowd {row.crowd:+d})", row.wrestler_id))
    db.flush()
    return rating, lines
