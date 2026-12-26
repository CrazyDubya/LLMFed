"""Play as a manager: sign clients, talk for them, get them title shots and take a cut.

A manager player owns one ``ManagerDB`` row that belongs to no promotion, so
clients can come from anywhere. The ordinary manager bond does the ringside
work it always did (charisma, heat, a hand on the opponent's ankle). What's
new lives in ``ManagerDB.career``: money, a name in the business
(reputation, 0-100), each client's cut and what was done when.

* **Sign someone.** They weigh your name against theirs, what you ask, and how
  badly they need someone to talk for them. A wrestler somebody plays gets the
  offer and answers it themselves.
* **Talk.** Once a week per client. Your words are judged like any written
  promo, and your own delivery counts for the rest.
* **Pitch a title shot.** An AI booker weighs it with your name and cunning on
  the scale. A promoter who is a person finds it in their Locker Room.
* **Get paid.** Mondays, your cut of each client's weekly pay.
* **Keep them.** An unhappy client, or one who has outgrown you, walks.
"""

from __future__ import annotations

import random
from datetime import date
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import intent_service, manager_service, notification_service, promo_judge, rng
from game_service.lifecycle_constants import INTENT_GRANT_THRESHOLD
from models.core_models import PlayerDB
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, ManagerClientDB, ManagerDB, WorldDB, WrestlerStatsDB,
)
from models.ids import stable_key

START_MONEY, START_NAME = 2_000, 15
CUT_MIN, CUT_MAX, CUT_FAIR = 5, 25, 10
ASK_AGAIN_DAYS = 14          # after a no
PITCH_DAYS = 14              # between title pitches for one client
PROMO_DAYS = 7               # between promos for one client
LESSON_COST, LESSON_DAYS, LESSON_CAP = 1_500, 7, 95
LESSONS = ("mic_skill", "charisma", "cunning", "interference_skill")
TITLE_NAME, PROMO_NAME, SHOT_NAME, LEFT_NAME = 6, 1, 1, -3
WALK_MORALE = 20
PROMO_TEXT = 2_000
LOG_KEEP = 30


class ManagerCareerError(ValueError):
    """Can't be done; the text says why."""


# -- whose manager is whose -----------------------------------------------------

def player_of(db: Session, manager_id: Optional[str]) -> Optional[PlayerDB]:
    if not manager_id:
        return None
    return db.query(PlayerDB).filter(PlayerDB.manager_id == manager_id, PlayerDB.is_active.is_(True)).first()


def mine(db: Session, world_id: str, user_id: str) -> Optional[ManagerDB]:
    player = db.query(PlayerDB).filter_by(world_id=world_id, user_id=user_id, player_type="manager",
                                          is_active=True).first()
    return db.get(ManagerDB, player.manager_id) if player and player.manager_id else None


def create(db: Session, world: WorldDB, *, name: Optional[str], gender: Optional[str] = None,
           alignment: Optional[str] = None, archetype: Optional[str] = None,
           catchphrase: Optional[str] = None) -> ManagerDB:
    """A new manager: good on the mic, unknown in the business."""
    manager = ManagerDB(
        world_id=world.id, federation_id=None, name=(name or "").strip() or "The Agent", gender=gender or "male",
        alignment=alignment or "heel", archetype=archetype or "scheming_manager", personality_traits=[],
        catchphrase=(catchphrase or "").strip() or None, charisma=60, mic_skill=60, cunning=50, interference_skill=35,
        popularity=10, career={"money": START_MONEY, "name": START_NAME, "earned": 0, "cuts": {}, "done": {}, "log": []},
    )
    db.add(manager)
    db.flush()
    return manager


# -- the career record -------------------------------------------------------------

def _career(manager: ManagerDB) -> dict:
    c = dict(manager.career or {})
    for key in ("cuts", "done", "offers"):
        c[key] = dict(c.get(key) or {})
    for key in ("belts", "log"):
        c[key] = list(c.get(key) or [])
    c.setdefault("money", START_MONEY)
    c.setdefault("name", START_NAME)
    c.setdefault("earned", 0)
    return c


def _note(c: dict, day: str, text: str) -> None:
    c["log"] = [{"date": day, "text": text}, *c["log"]][:LOG_KEEP]


def _days(since: Optional[str], today: str) -> int:
    return (date.fromisoformat(today) - date.fromisoformat(since)).days if since else 10_000


def _wait(c: dict, key: str, today: str, every: int) -> int:
    """Days until this may be done again; 0 when it may be now."""
    return max(0, every - _days(c["done"].get(key), today))


def _name(c: dict, change: int) -> None:
    c["name"] = max(0, min(100, c["name"] + change))


def _bounded(value: Optional[int], change: int) -> int:
    return max(0, min(100, (50 if value is None else value) + change))


def room(c: dict) -> int:
    """How many clients your name can carry."""
    return 2 + c["name"] // 25


def _bonds(db: Session, manager: ManagerDB) -> List[ManagerClientDB]:
    return db.query(ManagerClientDB).filter_by(manager_id=manager.id, is_active=True).order_by(ManagerClientDB.id).all()


def _client(db: Session, manager: ManagerDB, wrestler_id: str) -> GameWrestlerDB:
    if not db.query(ManagerClientDB).filter_by(manager_id=manager.id, client_wrestler_id=wrestler_id,
                                               is_active=True).first():
        raise ManagerCareerError("They aren't your client.")
    return db.get(GameWrestlerDB, wrestler_id)


def _roll(world: WorldDB, label: str, manager: ManagerDB, wrestler: GameWrestlerDB) -> int:
    key = f"{label}:{stable_key(manager.id)}:{stable_key(wrestler.id)}:{world.current_game_date}"
    with rng.seeded(rng.world_seed(world), key, world.id):
        return random.randint(1, 100)


# -- signing ------------------------------------------------------------------------

def interest(manager: ManagerDB, c: dict, wrestler: GameWrestlerDB, mic: int, cut: int) -> int:
    """The chance, 0-100, that this wrestler says yes."""
    points = 60 + (c["name"] - (wrestler.popularity or 0)) * 0.9 - (cut - CUT_FAIR) * 3
    points += max(0, min(40, (manager.mic_skill or 0) - mic)) * 0.5
    points += (50 - (50 if wrestler.morale is None else wrestler.morale)) * 0.2
    return round(max(0, min(95, points)))


def _free_to_sign(db: Session, world: WorldDB, manager: ManagerDB, c: dict, wrestler_id: str) -> GameWrestlerDB:
    w = db.query(GameWrestlerDB).filter_by(id=wrestler_id, world_id=world.id).first()
    if w is None:
        raise ManagerCareerError("Wrestler not found.")
    if not w.is_active:
        raise ManagerCareerError(f"{w.name} has retired.")
    if db.query(ManagerClientDB.id).filter_by(client_wrestler_id=w.id, is_active=True).first():
        raise ManagerCareerError(f"{w.name} already has a manager.")
    if len(_bonds(db, manager)) >= room(c):
        raise ManagerCareerError(f"Your name carries {room(c)} clients at most for now. Make it bigger or let someone go.")
    return w


def _sign(db: Session, world: WorldDB, manager: ManagerDB, c: dict, w: GameWrestlerDB, cut: int) -> str:
    manager_service.assign_manager(db, world.id, manager.id, w.id, game_date=world.current_game_date, commit=False)
    c["cuts"][w.id] = cut
    text = f"{w.name} signed with you for {cut}%."
    _note(c, world.current_game_date, text)
    return text


def approach(db: Session, world: WorldDB, manager: ManagerDB, wrestler_id: str, cut: int) -> Dict:
    """Ask a wrestler to sign. A wrestler somebody plays gets the offer instead."""
    if not CUT_MIN <= cut <= CUT_MAX:
        raise ManagerCareerError(f"Ask for between {CUT_MIN}% and {CUT_MAX}%.")
    c, today = _career(manager), world.current_game_date
    w = _free_to_sign(db, world, manager, c, wrestler_id)
    wait = _wait(c, f"ask:{w.id}", today, ASK_AGAIN_DAYS)
    if wait:
        raise ManagerCareerError(f"You asked {w.name} already. Try again in {wait} days.")
    c["done"][f"ask:{w.id}"] = today
    if w.is_npc is False:
        c["offers"][w.id] = {"cut": cut, "date": today}
        text = f"Your offer of {cut}% is with {w.name}. They answer it themselves."
        notification_service.notify_players(
            db, world.id, "offer", f"{manager.name} wants to manage you", f"They ask {cut}% of your pay.",
            wrestler_ids=[w.id], link="/wrestler")
        signed = None
    else:
        stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=w.id).first()
        chance = interest(manager, c, w, stats.mic_skill if stats and stats.mic_skill is not None else 50, cut)
        signed = _roll(world, "manager-ask", manager, w) <= chance
        if signed:
            text = _sign(db, world, manager, c, w, cut)
        else:
            text = (f"{w.name} says you're not big enough for them yet." if (w.popularity or 0) > c["name"] + 20
                    else f"{w.name} says {cut}% is too much." if cut > CUT_FAIR else f"{w.name} says no for now.")
            _note(c, today, text)
    manager.career = c
    db.flush()
    return {"signed": signed, "text": text}


def offers_for(db: Session, world_id: str, wrestler_id: str) -> List[Dict]:
    """Managers waiting on this wrestler player's answer."""
    out = []
    for m in db.query(ManagerDB).filter(ManagerDB.world_id == world_id, ManagerDB.career.is_not(None)).order_by(ManagerDB.id):
        offer = _career(m)["offers"].get(wrestler_id)
        if offer:
            out.append({"manager_id": m.id, "name": m.name, "cut": offer["cut"], "date": offer["date"],
                        "mic_skill": m.mic_skill, "charisma": m.charisma, "standing": _career(m)["name"]})
    return out


def answer_offer(db: Session, world: WorldDB, wrestler_id: str, manager_id: str, accept: bool) -> str:
    m = db.query(ManagerDB).filter_by(id=manager_id, world_id=world.id).first()
    c = _career(m) if m else None
    if m is None or c is None or wrestler_id not in c["offers"]:
        raise ManagerCareerError("That offer is gone.")
    w = db.get(GameWrestlerDB, wrestler_id)
    if accept:
        w = _free_to_sign(db, world, m, c, wrestler_id)
        cut = c["offers"].pop(wrestler_id)["cut"]
        _sign(db, world, m, c, w, cut)
        text = f"{m.name} is your manager now, for {cut}%."
    else:
        c["offers"].pop(wrestler_id)
        text = f"You turned {m.name} down."
        _note(c, world.current_game_date, f"{w.name} turned you down.")
    m.career = c
    player = player_of(db, m.id)
    if player:
        notification_service.notify(db, player.user_id, "answer", f"{w.name} said {'yes' if accept else 'no'}",
                                    world_id=world.id, link="/manager")
    db.flush()
    return text


def drop(db: Session, world: WorldDB, manager: ManagerDB, wrestler_id: str) -> str:
    w = _client(db, manager, wrestler_id)
    c = _career(manager)
    _part(db, world, manager, c, w, f"You let {w.name} go.")
    manager.career = c
    db.flush()
    return f"You let {w.name} go."


def leave(db: Session, world: WorldDB, wrestler_id: str) -> str:
    """A wrestler player fires the manager who is also a player."""
    bond = db.query(ManagerClientDB).filter_by(client_wrestler_id=wrestler_id, world_id=world.id, is_active=True).first()
    if bond is None or player_of(db, bond.manager_id) is None:
        raise ManagerCareerError("You have no manager to let go.")
    m, w = db.get(ManagerDB, bond.manager_id), db.get(GameWrestlerDB, wrestler_id)
    c = _career(m)
    _part(db, world, m, c, w, f"{w.name} let you go.")
    _name(c, LEFT_NAME)
    m.career = c
    db.flush()
    return f"You let {m.name} go."


def _part(db: Session, world: WorldDB, manager: ManagerDB, c: dict, w: GameWrestlerDB, text: str) -> None:
    bond = db.query(ManagerClientDB).filter_by(manager_id=manager.id, client_wrestler_id=w.id, is_active=True).first()
    if bond is not None:
        manager_service.remove_manager(db, bond.id, world.current_game_date, commit=False)
    c["cuts"].pop(w.id, None)
    _note(c, world.current_game_date, text)


# -- the work -------------------------------------------------------------------------

def talk(db: Session, world: WorldDB, manager: ManagerDB, wrestler_id: str, words: str,
         target_id: Optional[str] = None) -> Dict:
    """Your words, for your client, judged like any written promo."""
    w = _client(db, manager, wrestler_id)
    c, today = _career(manager), world.current_game_date
    words = (words or "").strip()
    if not words:
        raise ManagerCareerError("Write what you say first.")
    wait = _wait(c, f"talk:{w.id}", today, PROMO_DAYS)
    if wait:
        raise ManagerCareerError(f"You spoke for {w.name} this week. Again in {wait} days.")
    target = None
    if target_id:
        target = db.query(GameWrestlerDB).filter_by(id=target_id, world_id=world.id).first()
        if target is None or target.id == w.id:
            raise ManagerCareerError("Pick a rival in this world.")
    context = promo_judge.build_context(db, w, target)
    context.speaker_name, context.catchphrase = f"{manager.name}, speaking for {w.name}", manager.catchphrase
    context.alignment = manager.alignment
    verdict = promo_judge.judge(words[:PROMO_TEXT], context)
    quality = promo_judge.combine(verdict.score, promo_judge.delivery_score(manager))
    pop = 3 if quality >= 4 else 2 if quality >= 3 else 1 if quality >= 2 else 0
    w.popularity = _bounded(w.popularity, pop)
    w.morale = _bounded(w.morale, 2 if quality >= 2.5 else -1)
    manager.heat = _bounded(manager.heat, round((quality - 2) * 2))
    manager.popularity = _bounded(manager.popularity, 1 if quality >= 3.5 else 0)
    if quality >= 3.5:
        _name(c, PROMO_NAME)
    if target is not None:
        for story in promo_judge.contested_storylines(db, w.id, target.id):
            story.heat = min(100, (story.heat or 0) + 3)
    c["done"][f"talk:{w.id}"] = today
    text = f"You spoke for {w.name}: {quality:.1f} stars, popularity +{pop}."
    _note(c, today, text)
    manager.career = c
    db.flush()
    return {"quality": quality, "reason": verdict.reason, "popularity": pop, "text": text}


def _title_for(db: Session, world: WorldDB, w: GameWrestlerDB) -> tuple:
    fed_id = intent_service.active_federation_id(db, world.id, w.id)
    if fed_id is None:
        raise ManagerCareerError(f"{w.name} isn't signed anywhere.")
    title = intent_service._top_title_for(db, world.id, fed_id, w)
    if title is None:
        raise ManagerCareerError(f"There's no title {w.name} could go for.")
    return db.get(GameFederationDB, fed_id), title


def pitch(db: Session, world: WorldDB, manager: ManagerDB, wrestler_id: str) -> Dict:
    """Push for a title shot at your client's promotion."""
    w = _client(db, manager, wrestler_id)
    c, today = _career(manager), world.current_game_date
    wait = _wait(c, f"pitch:{w.id}", today, PITCH_DAYS)
    if wait:
        raise ManagerCareerError(f"You pushed for {w.name} lately. Again in {wait} days.")
    fed, title = _title_for(db, world, w)
    intent = intent_service.create_intent(
        db, world.id, w.id, "title_shot", today, federation_id=fed.id, championship_id=title.id,
        payload={"action": "manager_pitch", "manager_id": manager.id,
                 "reasoning": f"{manager.name} made the case for them."},
        source="player")
    if intent is None:
        raise ManagerCareerError(f"{w.name} already has something in front of the booker.")
    c["done"][f"pitch:{w.id}"] = today
    granted = None
    if fed.is_npc is False:
        text = f"You made the case for {w.name} and the {title.name}. The promoter decides."
    else:
        _decision, score, _note_text = intent_service.evaluate_intent(db, intent)
        score += (manager.cunning or 0) // 10 + c["name"] // 10 + _roll(world, "manager-pitch", manager, w) // 10
        granted = score >= INTENT_GRANT_THRESHOLD
        intent_service.resolve_intent(db, intent, "grant" if granted else "deny", today,
                                      note=f"{manager.name} made the case for them")
        text = (f"{fed.name} gives {w.name} a shot at the {title.name}." if granted
                else f"{fed.name} says {w.name} isn't ready for the {title.name}.")
        if granted:
            _name(c, SHOT_NAME)
    _note(c, today, text)
    manager.career = c
    db.flush()
    return {"granted": granted, "text": text}


def learn(db: Session, world: WorldDB, manager: ManagerDB, skill: str) -> str:
    c, today = _career(manager), world.current_game_date
    if skill not in LESSONS:
        raise ManagerCareerError("Pick a skill to work on.")
    wait = _wait(c, "lesson", today, LESSON_DAYS)
    if wait:
        raise ManagerCareerError(f"One lesson a week. Again in {wait} days.")
    if c["money"] < LESSON_COST:
        raise ManagerCareerError(f"A lesson costs ${LESSON_COST:,}.")
    if (getattr(manager, skill) or 0) >= LESSON_CAP:
        raise ManagerCareerError("There's nothing left to teach you there.")
    setattr(manager, skill, min(LESSON_CAP, (getattr(manager, skill) or 0) + 2))
    c["money"] -= LESSON_COST
    c["done"]["lesson"] = today
    text = f"{skill.replace('_', ' ').capitalize()} is up 2 after a week of lessons."
    _note(c, today, text)
    manager.career = c
    db.flush()
    return text


# -- the week ---------------------------------------------------------------------------

def tick(db: Session, world: WorldDB, game_date: str, private: Callable) -> None:
    """Every day: belts your clients won. Mondays: your cut, and anyone who has had enough."""
    players = (db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.player_type == "manager",
                                         PlayerDB.is_active.is_(True), PlayerDB.manager_id.is_not(None))
               .order_by(PlayerDB.id).all())
    for player in players:
        manager = db.get(ManagerDB, player.manager_id)
        if manager is not None:
            _day(db, world, manager, player, game_date, private)


def _day(db: Session, world: WorldDB, manager: ManagerDB, player: PlayerDB, today: str, private: Callable) -> None:
    c, before = _career(manager), manager.career
    ids = {b.client_wrestler_id: b for b in _bonds(db, manager)}
    clients = {w.id: w for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).order_by(GameWrestlerDB.id)} if ids else {}
    for wid in set(c["cuts"]) - set(clients):
        c["cuts"].pop(wid)  # the bond ended somewhere else
    held = {t.id: t for t in db.query(ChampionshipDB).filter(
        ChampionshipDB.current_holder_id.in_(clients), ChampionshipDB.is_active.is_(True))} if clients else {}
    for tid, title in sorted(held.items()):
        mark = f"{tid}:{title.current_holder_id}"
        if mark not in c["belts"]:
            _name(c, TITLE_NAME)
            text = f"{clients[title.current_holder_id].name} is {title.name}, and the business knows who got them there."
            _note(c, today, text)
            private(text, player_ids=[player.id])
    c["belts"] = sorted(f"{tid}:{t.current_holder_id}" for tid, t in held.items())
    if date.fromisoformat(today).weekday() == 0:
        _payday(db, manager, c, clients, today)
        for w in list(clients.values()):
            why = _walks(world, manager, c, w)
            if why:
                _part(db, world, manager, c, w, why)
                _name(c, LEFT_NAME if w.is_active else 0)
                private(why, player_ids=[player.id])
        c["offers"] = {k: v for k, v in c["offers"].items() if _days(v["date"], today) < ASK_AGAIN_DAYS}
        c["done"] = {k: v for k, v in c["done"].items() if _days(v, today) < 60}
    if c != before:
        manager.career = c


def _payday(db: Session, manager: ManagerDB, c: dict, clients: Dict[str, GameWrestlerDB], today: str) -> None:
    pay = dict(db.query(ContractDB.wrestler_id, ContractDB.salary_weekly).filter(
        ContractDB.wrestler_id.in_(clients), ContractDB.status == "active")) if clients else {}
    total = round(sum((pay.get(wid) or 0) * c["cuts"].get(wid, 0) / 100 for wid in clients))
    if total:
        c["money"] += total
        c["earned"] += total
        _note(c, today, f"Payday: ${total:,}.")


def _walks(world: WorldDB, manager: ManagerDB, c: dict, w: GameWrestlerDB) -> Optional[str]:
    if not w.is_active:
        return f"{w.name} retired, and that's the end of the deal."
    if w.is_npc is False:
        return None  # their player decides
    morale = 50 if w.morale is None else w.morale
    if morale < WALK_MORALE and _roll(world, "manager-walk", manager, w) <= 25:
        return f"{w.name} is miserable and blames you. They've walked."
    if (w.popularity or 0) - c["name"] >= 45 and _roll(world, "manager-outgrown", manager, w) <= 10:
        return f"{w.name} has outgrown you and signed with a bigger agency."
    return None


# -- the page -----------------------------------------------------------------------------

def _odds(chance: int) -> str:
    return "very likely" if chance >= 75 else "likely" if chance >= 50 else "a long shot" if chance >= 20 else "no chance yet"


def view(db: Session, world: WorldDB, manager: ManagerDB) -> Dict:
    c, today = _career(manager), world.current_game_date
    bonds = {b.client_wrestler_id: b for b in _bonds(db, manager)}
    clients = db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(bonds)).order_by(
        GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).all() if bonds else []
    deals = {k.wrestler_id: k for k in db.query(ContractDB).filter(
        ContractDB.wrestler_id.in_(bonds), ContractDB.status == "active")} if bonds else {}
    feds = dict(db.query(GameFederationDB.id, GameFederationDB.name).filter(GameFederationDB.world_id == world.id))
    belts: Dict[str, List[str]] = {}
    if bonds:
        for name, holder in db.query(ChampionshipDB.name, ChampionshipDB.current_holder_id).filter(
                ChampionshipDB.current_holder_id.in_(bonds), ChampionshipDB.is_active.is_(True)):
            belts.setdefault(holder, []).append(name)

    def row(w: GameWrestlerDB) -> Dict:
        deal = deals.get(w.id)
        cut = c["cuts"].get(w.id, 0)
        return {"id": w.id, "name": w.name, "popularity": w.popularity, "morale": w.morale, "alignment": w.alignment,
                "promotion": feds.get(deal.federation_id) if deal else None, "titles": belts.get(w.id, []),
                "contract_ends": deal.end_date if deal else None, "cut": cut,
                "weekly": round((deal.salary_weekly or 0) * cut / 100) if deal else 0, "played": w.is_npc is False,
                "bond": bonds[w.id].effectiveness, "talk_in": _wait(c, f"talk:{w.id}", today, PROMO_DAYS),
                "pitch_in": _wait(c, f"pitch:{w.id}", today, PITCH_DAYS)}

    waiting = {w.id: w.name for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(c["offers"]))} if c["offers"] else {}
    return {
        "manager": {"id": manager.id, "name": manager.name, "alignment": manager.alignment, "archetype": manager.archetype,
                    "catchphrase": manager.catchphrase, "mic_skill": manager.mic_skill, "charisma": manager.charisma,
                    "cunning": manager.cunning, "interference_skill": manager.interference_skill},
        "money": c["money"], "earned": c["earned"], "standing": c["name"], "room": room(c),
        "clients": [row(w) for w in clients],
        "waiting": [{"id": wid, "name": waiting[wid], **c["offers"][wid]} for wid in sorted(c["offers"]) if wid in waiting],
        "lesson": {"cost": LESSON_COST, "wait": _wait(c, "lesson", today, LESSON_DAYS), "skills": list(LESSONS)},
        "cut": {"min": CUT_MIN, "max": CUT_MAX, "fair": CUT_FAIR}, "log": c["log"],
    }


def prospects(db: Session, world: WorldDB, manager: ManagerDB, search: str = "", limit: int = 12) -> List[Dict]:
    """Who has nobody to talk for them, best bets first."""
    c, today = _career(manager), world.current_game_date
    taken = db.query(ManagerClientDB.client_wrestler_id).filter_by(world_id=world.id, is_active=True)
    q = db.query(GameWrestlerDB, WrestlerStatsDB.mic_skill).outerjoin(
        WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True), GameWrestlerDB.id.not_in(taken))
    if search.strip():
        q = q.filter(GameWrestlerDB.name.ilike(f"%{search.strip()[:60]}%"))
    found = []
    for w, mic in q:
        chance = interest(manager, c, w, 50 if mic is None else mic, CUT_FAIR)
        found.append((chance * (w.popularity or 0), chance, w, 50 if mic is None else mic))
    found.sort(key=lambda f: (-f[0], f[2].name, f[2].id))
    top = found[:max(1, min(limit, 30))]
    deals = dict(db.query(ContractDB.wrestler_id, GameFederationDB.name).join(
        GameFederationDB, GameFederationDB.id == ContractDB.federation_id).filter(
        ContractDB.wrestler_id.in_([f[2].id for f in top]), ContractDB.status == "active"))
    return [{"id": w.id, "name": w.name, "popularity": w.popularity, "alignment": w.alignment, "mic_skill": mic,
             "promotion": deals.get(w.id), "played": w.is_npc is False,
             "odds": "up to them" if w.is_npc is False else _odds(chance),
             "ask_in": _wait(c, f"ask:{w.id}", today, ASK_AGAIN_DAYS)}
            for _, chance, w, mic in top]
