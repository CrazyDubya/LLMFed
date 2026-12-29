"""Two wrestler players as one tag team.

One player asks another in the same promotion to team up, and the other says yes or
no. The team is an ordinary tag team, so rankings, titles and names all work. They
train together once a week each to build chemistry, an AI booker with nobody else to
put them against makes them a match at least every two weeks, and in the ring they
split the calls: each big moment belongs to whoever didn't call the last one, and
good chemistry makes every call likelier to work.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import divisions, notification_service, stakes_service, team_name_service
from models.game_models import (
    CareerMoveDB, ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PlayedMatchDB, PlayerDB, ShowDB,
    ShowSegmentDB, TagTeamDB, WorldDB,
)

ASK, TRAIN, LEFT = "team_ask", "team_train", "team_left"
TRAIN_DAYS = 7
TRAIN_GAIN, TRAIN_GAIN_LATE, LATE_FROM = 4, 2, 60
TRAIN_CONDITION = 3
BOOK_EVERY_DAYS = 14
CHEMISTRY_TO_ODDS = 600   # a perfect team's calls are about 17 points likelier


def _players(db: Session, world_id: str) -> Dict[str, str]:
    """Wrestler id -> user id for every wrestler someone plays."""
    return dict(db.query(PlayerDB.wrestler_id, PlayerDB.user_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.wrestler_id.isnot(None)))


def _home(db: Session, wrestler_id: str) -> Optional[str]:
    return db.query(ContractDB.federation_id).filter(
        ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active").order_by(ContractDB.id).limit(1).scalar()


def team_of(db: Session, wrestler_id: str) -> Optional[TagTeamDB]:
    return db.query(TagTeamDB).filter(
        TagTeamDB.is_active.is_(True),
        (TagTeamDB.wrestler1_id == wrestler_id) | (TagTeamDB.wrestler2_id == wrestler_id)).order_by(TagTeamDB.id).first()


def _partner_id(team: TagTeamDB, wrestler_id: str) -> str:
    return str(team.wrestler2_id if team.wrestler1_id == wrestler_id else team.wrestler1_id)


def _why_not(db: Session, world: WorldDB, me: GameWrestlerDB, them: GameWrestlerDB) -> Optional[str]:
    if _home(db, str(me.id)) is None or _home(db, str(me.id)) != _home(db, str(them.id)):
        return f"You and {them.name} work for different promotions."
    if not divisions.can_share_match([me, them], divisions.intergender(world)):
        return "This world keeps men's and women's matches apart."
    if me.alignment != them.alignment and "tweener" not in (me.alignment, them.alignment):
        return f"The crowd cheers one of you and boos the other. A team with {them.name} wouldn't last."
    if "|".join(sorted((str(me.id), str(them.id)))) in stakes_service.split_until(
            db, str(world.id), str(world.current_game_date)):
        return f"You and {them.name} lost your team in the ring and can't team up yet."
    return None


def _pending(db: Session, world_id: str) -> List[CareerMoveDB]:
    return db.query(CareerMoveDB).filter(CareerMoveDB.world_id == world_id, CareerMoveDB.kind == ASK,
                                         CareerMoveDB.status == "pending").order_by(CareerMoveDB.created_at).all()


def ask(db: Session, world: WorldDB, wrestler_id: str, partner_id: str) -> CareerMoveDB:
    """Ask another player to team up."""
    players = _players(db, str(world.id))
    me, them = db.get(GameWrestlerDB, wrestler_id), db.get(GameWrestlerDB, partner_id)
    if me is None or them is None or partner_id == wrestler_id or partner_id not in players:
        raise ValueError("Partner not found")
    for who, person in ((wrestler_id, "You already have"), (partner_id, f"{them.name} already has")):
        if team_of(db, who) is not None:
            raise ValueError(f"{person} a partner.")
    why = _why_not(db, world, me, them)
    if why:
        raise ValueError(why)
    if any(m.wrestler_id == wrestler_id for m in _pending(db, str(world.id))):
        raise ValueError("You've already asked someone. Wait for their answer or take it back.")
    move = CareerMoveDB(world_id=world.id, wrestler_id=me.id, federation_id=_home(db, wrestler_id), kind=ASK,
                        status="pending", detail={"partner_id": partner_id}, move_date=world.current_game_date,
                        outcome=f"Asked {them.name} to team up.")
    db.add(move)
    db.flush()
    notification_service.notify_players(db, str(world.id), "request", f"{me.name} wants to team up with you",
                                        "Say yes or no in your career.", wrestler_ids=[partner_id],
                                        link=notification_service.WRESTLER, key=f"team-ask:{move.id}")
    return move


def answer(db: Session, world: WorldDB, wrestler_id: str, move_id: str, yes: bool, log_event=None) -> Optional[TagTeamDB]:
    """The one who was asked says yes or no; the one who asked can only take it back."""
    move = next((m for m in _pending(db, str(world.id)) if m.id == move_id), None)
    if move is None or wrestler_id not in (move.wrestler_id, move.detail["partner_id"]):
        raise ValueError("That offer was not found")
    today = str(world.current_game_date)
    me, them = db.get(GameWrestlerDB, move.wrestler_id), db.get(GameWrestlerDB, move.detail["partner_id"])
    if not yes:
        move.status, move.decided_date = "turned_down", today
        db.flush()
        return None
    if wrestler_id == move.wrestler_id:
        raise ValueError("They have to answer that, not you.")
    why = "One of you already has a partner." if team_of(db, me.id) or team_of(db, them.id) else _why_not(db, world, me, them)
    if why:
        raise ValueError(why)
    team = db.query(TagTeamDB).filter(TagTeamDB.world_id == world.id, TagTeamDB.wrestler1_id.in_([me.id, them.id]),
                                      TagTeamDB.wrestler2_id.in_([me.id, them.id])).order_by(TagTeamDB.id).first()
    if team is None:
        team = TagTeamDB(world_id=world.id, wrestler1_id=me.id, wrestler2_id=them.id, formed_date=today, wins=0,
                         losses=0, team_chemistry=30, name=team_name_service.suggest(db, str(world.id), me, them)[0])
        db.add(team)
    team.is_active, team.dissolved_date = True, None
    move.status, move.decided_date = "approved", today
    db.flush()
    if log_event is not None:
        log_event("tag_team_formed", f"{me.name} and {them.name} are a team now: {team.name}.", [me.id, them.id],
                  importance=6)
    notification_service.notify_players(db, str(world.id), "answer", f"{them.name} said yes", f"You're {team.name} now.",
                                        wrestler_ids=[me.id], link=notification_service.WRESTLER)
    return team


def can_train_from(db: Session, wrestler_id: str) -> Optional[str]:
    last = db.query(CareerMoveDB.move_date).filter(CareerMoveDB.wrestler_id == wrestler_id, CareerMoveDB.kind == TRAIN
                                                   ).order_by(CareerMoveDB.move_date.desc()).first()
    return (date.fromisoformat(last[0]) + timedelta(days=TRAIN_DAYS)).isoformat() if last else None


def _player_team(db: Session, world: WorldDB, wrestler_id: str) -> TagTeamDB:
    team = team_of(db, wrestler_id)
    if team is None or _partner_id(team, wrestler_id) not in _players(db, str(world.id)):
        raise ValueError("You're not in a team with another player.")
    return team


def train(db: Session, world: WorldDB, wrestler_id: str) -> int:
    """A session together. Each partner can call one a week. Returns the chemistry gained."""
    team = _player_team(db, world, wrestler_id)
    wait = can_train_from(db, wrestler_id)
    if wait and wait > world.current_game_date:
        raise ValueError(f"You trained together this week. The next session is from {wait}.")
    pair = [db.get(GameWrestlerDB, wid) for wid in (team.wrestler1_id, team.wrestler2_id)]
    hurt = next((w for w in pair if w.is_injured), None)
    if hurt is not None:
        raise ValueError(f"{hurt.name} is hurt. Training waits until they're back.")
    before = team.team_chemistry or 0
    team.team_chemistry = min(100, before + (TRAIN_GAIN if before < LATE_FROM else TRAIN_GAIN_LATE))
    for w in pair:
        w.condition = max(0, (100 if w.condition is None else w.condition) - TRAIN_CONDITION)
    gained = team.team_chemistry - before
    db.add(CareerMoveDB(world_id=world.id, wrestler_id=wrestler_id, kind=TRAIN, status="done", detail={"team_id": team.id},
                        outcome=f"Trained with {team.name}: chemistry {before} to {team.team_chemistry}.",
                        move_date=world.current_game_date, decided_date=world.current_game_date))
    db.flush()
    return gained


def leave(db: Session, world: WorldDB, wrestler_id: str, log_event=None) -> None:
    team = _player_team(db, world, wrestler_id)
    team.is_active, team.dissolved_date = False, world.current_game_date
    me = db.get(GameWrestlerDB, wrestler_id)
    db.add(CareerMoveDB(world_id=world.id, wrestler_id=wrestler_id, kind=LEFT, status="done", detail={"team_id": team.id},
                        outcome=f"Left {team.name}.", move_date=world.current_game_date,
                        decided_date=world.current_game_date))
    db.flush()
    if log_event is not None:
        log_event("tag_team_dissolved", f"{me.name} walked away from {team.name}.",
                  [team.wrestler1_id, team.wrestler2_id], importance=6)
    notification_service.notify_players(db, str(world.id), "answer", f"{me.name} left the team",
                                        f"{team.name} are done.", wrestler_ids=[_partner_id(team, wrestler_id)],
                                        link=notification_service.WRESTLER)


def view(db: Session, world: WorldDB, wrestler_id: str) -> Dict[str, Any]:
    players, team = _players(db, str(world.id)), team_of(db, wrestler_id)
    me = db.get(GameWrestlerDB, wrestler_id)
    names = dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(players)))
    mine = None
    if team is not None:
        partner = db.get(GameWrestlerDB, _partner_id(team, wrestler_id))
        wait = can_train_from(db, wrestler_id)
        mine = {"id": team.id, "name": team.name, "partner": partner.name, "with_player": partner.id in players,
                "chemistry": team.team_chemistry or 0, "wins": team.wins or 0, "losses": team.losses or 0,
                "can_train_from": wait if wait and wait > world.current_game_date else None}
    offers = [{"id": m.id, "from": names.get(m.wrestler_id, ""), "to": names.get(m.detail["partner_id"], ""),
               "yours": m.wrestler_id == wrestler_id} for m in _pending(db, str(world.id))
              if wrestler_id in (m.wrestler_id, m.detail["partner_id"])]
    choices = []
    if team is None:
        for wid in sorted(names, key=lambda i: (names[i], i)):
            if wid == wrestler_id or team_of(db, wid) is not None:
                continue
            choices.append({"wrestler_id": wid, "name": names[wid],
                            "why_not": _why_not(db, world, me, db.get(GameWrestlerDB, wid))})
    return {"team": mine, "offers": offers, "choices": choices}


# -- on the card and in the ring ----------------------------------------------------------

def booking_for(db: Session, show: ShowDB, wrestlers: List[GameWrestlerDB], used: set, mixed: bool) -> Optional[List[str]]:
    """Two partners who haven't teamed for a while, and two people for them. No dice, so other worlds don't change."""
    if sum(w.is_npc is False for w in wrestlers) < 2:   # players' wrestlers, without asking the database
        return None
    players = _players(db, str(show.world_id))
    free = {str(w.id): w for w in wrestlers if w.id not in used}
    since = (date.fromisoformat(show.game_date) - timedelta(days=BOOK_EVERY_DAYS)).isoformat()
    for team in db.query(TagTeamDB).filter(TagTeamDB.is_active.is_(True), TagTeamDB.wrestler1_id.in_(players),
                                           TagTeamDB.wrestler2_id.in_(players)).order_by(TagTeamDB.id):
        pair = [str(team.wrestler1_id), str(team.wrestler2_id)]
        if not set(pair) <= free.keys() or _teamed_since(db, pair, since):
            continue
        people = [free[wid] for wid in pair]
        others = [w for wid, w in free.items() if wid not in players
                  and divisions.can_share_match([*people, w], mixed)]
        target = sum(w.popularity or 0 for w in people) / 2
        others.sort(key=lambda w: (w.alignment == people[0].alignment, abs((w.popularity or 0) - target), w.name, w.id))
        if len(others) >= 2 and divisions.can_share_match([*people, *others[:2]], mixed):
            return [*pair, str(others[0].id), str(others[1].id)]
    return None


def _teamed_since(db: Session, pair: List[str], since: str) -> bool:
    """Whether the two were on one side of a match in that time, booked or done."""
    rows = db.query(MatchParticipantDB).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).join(
        ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        MatchParticipantDB.wrestler_id.in_(pair), MatchParticipantDB.role == "competitor",
        ShowDB.game_date > since)
    sides = [(p.match_id, p.booked_team) for p in rows if p.booked_team is not None]
    return len(set(sides)) < len(sides)


def partner_in(db: Session, match: MatchDB, wrestler_id: str) -> Optional[GameWrestlerDB]:
    """The player on your side of this match, if there's exactly one."""
    parts = db.query(MatchParticipantDB).filter(MatchParticipantDB.match_id == match.id,
                                                MatchParticipantDB.role == "competitor").all()
    side = next((p.booked_team for p in parts if p.wrestler_id == wrestler_id), None)
    if side is None:
        return None
    players = _players(db, str(match.world_id))
    mates = [p.wrestler_id for p in parts if p.booked_team == side and p.wrestler_id != wrestler_id
             and p.wrestler_id in players]
    return db.get(GameWrestlerDB, mates[0]) if len(mates) == 1 else None


def called_between(rows: List[Optional[PlayedMatchDB]], names: Dict[str, str], order: List[str]) -> List[dict]:
    """Both partners' calls in the order of the match, each with whose it was."""
    beats = {b["beat"]: {**b, "by": names.get(str(row.wrestler_id), ""), "by_id": row.wrestler_id}
             for row in rows if row is not None for b in (row.beats or [])}
    return [beats[key] for key in order if key in beats]


def odds(db: Session, a: str, b: str) -> float:
    team = team_name_service.team_for(db, [a, b])
    return (team.team_chemistry or 0) / CHEMISTRY_TO_ODDS if team is not None else 0.0
