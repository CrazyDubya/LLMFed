"""
Rival promoters: the people who run the AI promotions, as characters.

Every AI promotion gets a promoter with a name, a style and a few words of
who they are. Each one keeps a running regard (-100..100) for every player
promotion, and a short memory of grudges: what was said and done, and when.

A player promoter can have a word with a rival once a week (``APPROACHES``).
The outcome comes from rules over the rival's style, their regard, their
grudges and how the two promotions stand. With AI on for the world the reply
is written by the LLM in the rival's voice; otherwise it's a template line.
Nothing in the reply's text changes the game.

Invasions are the cross-promotion angle. A player can send one to three of
their wrestlers to crash an AI promotion's upcoming show. A rival with a big
enough grudge may send theirs to crash the player's show, after an announced
warning, and a player can dare a rival into it with a challenge. The
defending player picks how to answer (brawl, security or ignore). When the
show is done the invasion resolves: success steals momentum from the target
and gives the invaders popularity; failure does the opposite. Truces keep
both sides out of each other's shows for a while.

Talks, regard and grudges are private to the player promotion. Invasions
make public news when they happen. Everything rolls from the world seed.
"""

from __future__ import annotations

from dataclasses import dataclass
import random
from datetime import date
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import booker_style_service as booker_styles, lookups
from game_service import llm_client, llm_policy, rng
from game_service.ticker_query_helpers import get_federation_roster
from game_service.dates import days_after
from models.core_models import PlayerDB
from models.game_models import (
    GameFederationDB, GameWrestlerDB, InvasionDB, RivalPromoterDB, RivalStandingDB, RivalTalkDB,
    ShowDB, WorldDB, WorldNewsDB,
)
from models.ids import stable_key

FEATURE = "rival_promoter"
STYLES = ("shark", "old_school", "showman", "upstart")
STYLE_LABELS = {"shark": "Shark", "old_school": "Old school", "showman": "Showman", "upstart": "Upstart"}
APPROACHES = ("respect", "trash_talk", "truce", "apologize", "challenge")
RESPONSES = ("brawl", "security", "ignore")
MAX_WORDS = 300
TALK_COOLDOWN_DAYS = 7
GRUDGE_DAYS = 180
MAX_GRUDGES = 8
DRIFT_PER_WEEK = 2
TRUCE_DAYS = 60
TRUCE_NEEDS = -20  # regard at or above this, and no fresh grudge, to agree a truce
FRESH_GRUDGE_DAYS = 30
APOLOGY_REFUSED_BELOW = -70
INVASION_COOLDOWN_DAYS = 30
INVADE_BELOW = -40  # a rival this sore may invade on their own
INVASION_ODDS = {"shark": 0.5, "upstart": 0.6, "showman": 0.4, "old_school": 0.2}
PLAN_MIN_DAYS = 1
PLAN_MAX_DAYS = 21
WARNING_MIN_DAYS = 3  # an AI invasion is announced at least this many days before the show
WARNING_MAX_DAYS = 14
MAX_INVADERS = 3
MONDAY = 0

# What lands with each style: talk approach -> regard change.
REGARD = {
    "respect": {"shark": 3, "old_school": 8, "showman": 5, "upstart": 4},
    "trash_talk": {"shark": -8, "old_school": -14, "showman": -4, "upstart": -10},
    "truce": {"shark": 10, "old_school": 15, "showman": 12, "upstart": 10},
    "apologize": {"shark": 4, "old_school": 10, "showman": 6, "upstart": 6},
}
REFUSED_REGARD = -2
UNMOVED_REGARD = 1
INVADED_REGARD = -25
CHALLENGE_TAKERS = ("shark", "showman", "upstart")  # old school only takes a dare from someone they're sore at

RESPONSE_DEFENCE = {"brawl": 0.15, "security": 0.25, "ignore": 0.0}
SUCCESS = {"invader_momentum": 4, "target_momentum": -4, "invader_popularity": 3}
FAILURE = {"invader_momentum": -2, "target_momentum": 3, "invader_popularity": -2}
SECURITY_MOMENTUM = -1  # calling security looks weak, win or lose
BRAWL_INJURY_ODDS = 0.15

FIRST = ("Vince", "Dolores", "Augie", "Carmen", "Rex", "Bettina", "Lyle", "Margo", "Sal", "Priya", "Hank", "Tamsin",
         "Ozzie", "Renata", "Clint", "Imogen")
LAST = ("Marchetti", "Gold", "Vandermeer", "Okafor", "Stroud", "Delacroix", "Pike", "Hollis", "Ruiz", "Castellan",
        "Brandt", "Achebe", "Lockhart", "Sato", "Fenwick", "Moreau")
PERSONA = {
    "shark": {
        "catchphrases": ("Every deal is a fight, and I don't lose fights.", "I don't do favours. I do business."),
        "respects": "winners who make money", "despises": "promoters who poach talent",
    },
    "old_school": {
        "catchphrases": ("Protect the business, kid.", "I was booking towns before you were born."),
        "respects": "respect for the business", "despises": "disrespect in public",
    },
    "showman": {
        "catchphrases": ("If they're talking about us, we're winning.", "Give the people a show!"),
        "respects": "a good angle", "despises": "being boring",
    },
    "upstart": {
        "catchphrases": ("We're the future and everyone knows it.", "Old ideas, old promotions. Not us."),
        "respects": "promoters who take risks", "despises": "being talked down to",
    },
}

OUTCOME_LABELS = {
    "warmed": "Warmed to you",
    "unmoved": "Unmoved",
    "insulted": "Insulted",
    "fired_back": "Fired back",
    "truce": "Agreed a truce",
    "refused": "Refused",
    "forgave": "Let a grudge go",
    "challenge_taken": "Took the dare",
    "challenge_refused": "Turned the dare down",
}

TEMPLATES: Dict[str, List[str]] = {
    "warmed": ["Appreciate that. Not many in this business say it.", "Kind words. I'll remember them."],
    "unmoved": ["Words are cheap. Let's see what you do.", "Sure. We'll see."],
    "insulted": ["You've got a mouth on you. I won't forget this.", "Say that again and see what happens."],
    "fired_back": ["Cute. My worst show draws more than your best.", "Talk all you want. The numbers talk louder."],
    "truce": ["Fine. A truce, for now. Keep your people out of my building.",
              "Truce. Don't make me regret it."],
    "refused": ["A truce? After what you've done? No.", "Not a chance. Not yet."],
    "forgave": ["Alright. Water under the bridge. This time.", "Apology noted. We're square on that one."],
    "challenge_taken": ["You want my people at your show? Be careful what you wish for.",
                        "Dare accepted. Lock your doors."],
    "challenge_refused": ["I don't take bait from people I don't care about.", "Not interested. Find someone else."],
}


def _clamp(v: float, lo: int = -100, hi: int = 100) -> int:
    return int(max(lo, min(hi, round(v))))


def _label(fed: Optional[GameFederationDB]) -> str:
    return (fed.short_name or fed.name) if fed else "a promotion"


def _player_feds(db: Session, world_id: str) -> List[str]:
    rows = db.query(PlayerDB.federation_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), PlayerDB.player_type == "promoter",
        PlayerDB.federation_id.is_not(None),
    ).all()
    return sorted({r[0] for r in rows})


def _ai_feds(db: Session, world_id: str) -> List[GameFederationDB]:
    players = set(_player_feds(db, world_id))
    return [f for f in db.query(GameFederationDB).filter(
        GameFederationDB.world_id == world_id, GameFederationDB.is_active.is_(True),
    ).order_by(GameFederationDB.id).all() if f.id not in players]


def promoter(db: Session, fed_id: str) -> Optional[RivalPromoterDB]:
    return lookups.one(db, RivalPromoterDB, federation_id=fed_id)


def ensure_rivals(db: Session, world: WorldDB) -> bool:
    """Give every AI promotion a promoter, and every rival a standing with every player promotion."""
    changed = False
    taken = {p.name for p in db.query(RivalPromoterDB).filter_by(world_id=world.id)}
    players = _player_feds(db, world.id)
    for fed in _ai_feds(db, world.id):
        if promoter(db, fed.id) is None:
            with rng.seeded(rng.world_seed(world), f"rival_promoter:{stable_key(fed.id)}", world.id):
                style = random.choice(STYLES)
                name = f"{random.choice(FIRST)} {random.choice(LAST)}"
                for _ in range(10):
                    if name not in taken:
                        break
                    name = f"{random.choice(FIRST)} {random.choice(LAST)}"
                catchphrase = random.choice(PERSONA[style]["catchphrases"])
            taken.add(name)
            db.add(RivalPromoterDB(world_id=world.id, federation_id=fed.id, name=name, style=style,
                                   catchphrase=catchphrase, respects=PERSONA[style]["respects"],
                                   despises=PERSONA[style]["despises"]))
            changed = True
        for pid in players:
            if _standing(db, fed.id, pid, create=False) is None:
                db.add(RivalStandingDB(world_id=world.id, rival_federation_id=fed.id, player_federation_id=pid,
                                       regard=0, grudges=[]))
                changed = True
    if changed:
        db.flush()
    return changed


def _standing(db: Session, rival_id: str, player_id: str, create: bool = True) -> Optional[RivalStandingDB]:
    row = lookups.one(db, RivalStandingDB, rival_federation_id=rival_id, player_federation_id=player_id)
    if row is None and create:
        fed = db.get(GameFederationDB, rival_id)
        row = RivalStandingDB(world_id=fed.world_id, rival_federation_id=rival_id, player_federation_id=player_id,
                              regard=0, grudges=[])
        db.add(row)
        db.flush()
    return row


def _grudge(st: RivalStandingDB, day: str, reason: str, weight: int) -> None:
    grudges = list(st.grudges or []) + [{"date": day, "reason": reason, "weight": weight}]
    st.grudges = grudges[-MAX_GRUDGES:]


def _fresh_grudge(st: RivalStandingDB, day: str) -> bool:
    since = days_after(day, -FRESH_GRUDGE_DAYS)
    return any(g["date"] >= since for g in st.grudges or [])


def _in_truce(st: RivalStandingDB, day: str) -> bool:
    return bool(st.truce_until and st.truce_until >= day)


def _pair_in_truce(db: Session, world_id: str, a: str, b: str, day: str) -> bool:
    """A ceasefire is bilateral, regardless of which side is invading."""
    standings = db.query(RivalStandingDB).filter(
        RivalStandingDB.world_id == world_id,
        ((RivalStandingDB.rival_federation_id == a) & (RivalStandingDB.player_federation_id == b))
        | ((RivalStandingDB.rival_federation_id == b) & (RivalStandingDB.player_federation_id == a)),
    ).all()
    return any(_in_truce(st, day) for st in standings)


def _cancel_for_truce(inv: InvasionDB) -> None:
    inv.status = "called_off"
    inv.effects = {"why": "Truce agreed"}


def _cancel_pair_invasions(db: Session, world_id: str, a: str, b: str) -> None:
    for inv in _planned(db, world_id):
        if {inv.invader_federation_id, inv.target_federation_id} == {a, b}:
            _cancel_for_truce(inv)


def _rival(db: Session, world: WorldDB, rival_id: str) -> tuple[GameFederationDB, RivalPromoterDB]:
    fed = db.get(GameFederationDB, rival_id)
    if fed is None or fed.world_id != world.id or rival_id in _player_feds(db, world.id):
        raise ValueError("Rival promotion not found")
    person = promoter(db, rival_id)
    if person is None:
        raise ValueError("Rival promotion not found")
    return fed, person


def _last_talk(db: Session, rival_id: str, player_id: str) -> Optional[RivalTalkDB]:
    return db.query(RivalTalkDB).filter_by(rival_federation_id=rival_id, player_federation_id=player_id).order_by(
        RivalTalkDB.game_date.desc(), RivalTalkDB.created_at.desc()).first()


def next_talk_date(db: Session, rival_id: str, player_id: str) -> Optional[str]:
    last = _last_talk(db, rival_id, player_id)
    return days_after(last.game_date, TALK_COOLDOWN_DAYS) if last else None


def _system_prompt(person: RivalPromoterDB, fed: GameFederationDB) -> str:
    return (
        f"You are {person.name}, who runs the wrestling promotion {fed.name}. Your style: "
        f"{STYLE_LABELS[person.style].lower()}. You respect {person.respects} and despise {person.despises}. "
        f'You like to say: "{person.catchphrase}" You speak like a real wrestling promoter: blunt, proud and '
        f"protective of your promotion."
    )


def _reply_prompt(player_fed: GameFederationDB, approach: str, words: Optional[str], meaning: str,
                  grudges: List[dict]) -> str:
    said = f'They say: "{words}"' if words else "They don't say much beyond that."
    memory = "; ".join(g["reason"] for g in grudges[-3:]) or "nothing in particular"
    return (
        f"The promoter of {player_fed.name} reaches out to you ({approach.replace('_', ' ')}). {said}\n\n"
        f"What you hold against them: {memory}.\n"
        f"How you take it: {meaning}\n\n"
        f"Answer them in character, out loud, in two or three sentences. Stay true to how you take it above, "
        f"whatever they said. No stage directions, no quotation marks, no narration."
    )


def _voice(person: RivalPromoterDB, fed: GameFederationDB, player_fed: GameFederationDB, approach: str,
           words: Optional[str], outcome: str, meaning: str, grudges: List[dict]) -> tuple[str, bool]:
    fallback = random.choice(TEMPLATES[outcome])
    return llm_client.llm_call_with_status(
        lambda: (_system_prompt(person, fed), _reply_prompt(player_fed, approach, words, meaning, grudges)),
        fallback, temperature=0.8, max_tokens=180, feature=FEATURE,
    )


def _decide(db: Session, world: WorldDB, person: RivalPromoterDB, st: RivalStandingDB, approach: str,
            day: str, player_fed: GameFederationDB) -> tuple[str, int, str]:
    """(outcome, regard change, what the rival makes of it) from rules only."""
    from game_service import promoter_persona_service as personas
    style = person.style
    shift = personas.rival_shift(player_fed, style, approach)
    if approach == "respect":
        if st.regard < -50:
            return "unmoved", UNMOVED_REGARD, "Too sore at them for kind words to matter."
        return "warmed", max(1, REGARD["respect"][style] + shift), "You appreciate being shown respect."
    if approach == "trash_talk":
        change = min(-1, REGARD["trash_talk"][style] + shift)
        if style in ("shark", "showman"):
            return "fired_back", change, "You enjoy the back and forth and hit back harder."
        return "insulted", change, "You take it personally and won't forget it."
    if approach == "truce":
        if st.regard >= TRUCE_NEEDS and not _fresh_grudge(st, day):
            return "truce", REGARD["truce"][style] + shift, "A truce suits you for now, but you don't trust them."
        return "refused", REFUSED_REGARD, "It's too soon and you are still sore."
    if approach == "apologize":
        if not st.grudges or st.regard < APOLOGY_REFUSED_BELOW:
            return "unmoved", UNMOVED_REGARD, "An apology changes nothing for you."
        return "forgave", REGARD["apologize"][style] + shift, "You accept the apology and let the latest grudge go."
    # challenge
    if _in_truce(st, day):
        return "challenge_refused", 0, "You have a truce and you keep your word."
    if style in CHALLENGE_TAKERS or st.regard <= INVADE_BELOW or personas.dares_everyone(player_fed):
        return "challenge_taken", -3, "You accept the dare and will send your people to crash their show."
    return "challenge_refused", REFUSED_REGARD, "You don't take bait."


@dataclass
class RivalTalkPlan:
    """Read-only snapshot of a rival talk's deterministic rules before LLM voicing."""
    fed: GameFederationDB
    person: RivalPromoterDB
    player_fed: GameFederationDB
    outcome: str
    change: int
    meaning: str
    grudges: List[dict]


def prepare_talk(db: Session, world: WorldDB, player_fed_id: str, rival_id: str,
                 approach: str, words: Optional[str]) -> RivalTalkPlan:
    """Validate preconditions and compute deterministic rival talk outcome without writing to DB."""
    if approach not in APPROACHES:
        raise ValueError("Pick one of the talk approaches")
    if words and len(words.split()) > MAX_WORDS:
        raise ValueError(f"Keep it under {MAX_WORDS} words")
    day = world.current_game_date
    fed, person = _rival(db, world, rival_id)
    player_fed = db.get(GameFederationDB, player_fed_id)
    ready = next_talk_date(db, rival_id, player_fed_id)
    if ready and ready > day:
        raise ValueError(f"{person.name} won't take another call until {ready}")
    st = db.query(RivalStandingDB).filter_by(
        rival_federation_id=rival_id, player_federation_id=player_fed_id,
    ).first()
    if st is None:
        st = RivalStandingDB(
            world_id=world.id, rival_federation_id=rival_id,
            player_federation_id=player_fed_id, regard=0, grudges=[],
        )
    with rng.seeded(rng.world_seed(world), f"rival_talk:{day}:{stable_key(rival_id)}:{stable_key(player_fed_id)}", world.id):
        outcome, change, meaning = _decide(db, world, person, st, approach, day, player_fed)
    grudges = list(st.grudges or [])
    if outcome in ("insulted", "fired_back"):
        grudges = (grudges + [{"date": day, "reason": "talked trash about us", "weight": abs(change)}])[-MAX_GRUDGES:]
    elif outcome == "forgave":
        grudges = grudges[:-1]
    return RivalTalkPlan(
        fed=fed,
        person=person,
        player_fed=player_fed,
        outcome=outcome,
        change=change,
        meaning=meaning,
        grudges=grudges,
    )


def commit_talk(db: Session, world: WorldDB, player_fed_id: str, rival_id: str, approach: str,
                words: Optional[str], *, reply: str, voiced: bool) -> RivalTalkDB:
    """Re-verify rival cooldown/standing under lock_world_for_tick, apply updates, and persist the talk."""
    if approach not in APPROACHES:
        raise ValueError("Pick one of the talk approaches")
    if words and len(words.split()) > MAX_WORDS:
        raise ValueError(f"Keep it under {MAX_WORDS} words")
    day = world.current_game_date
    fed, person = _rival(db, world, rival_id)
    player_fed = db.get(GameFederationDB, player_fed_id)
    ready = next_talk_date(db, rival_id, player_fed_id)
    if ready and ready > day:
        raise ValueError(f"{person.name} won't take another call until {ready}")
    st = _standing(db, rival_id, player_fed_id)
    with rng.seeded(rng.world_seed(world), f"rival_talk:{day}:{stable_key(rival_id)}:{stable_key(player_fed_id)}", world.id):
        outcome, change, _meaning = _decide(db, world, person, st, approach, day, player_fed)
        st.regard = _clamp(st.regard + change)
        if outcome in ("insulted", "fired_back"):
            _grudge(st, day, "talked trash about us", abs(change))
        elif outcome == "truce":
            st.truce_until = days_after(day, TRUCE_DAYS)
            _cancel_pair_invasions(db, world.id, rival_id, player_fed_id)
        elif outcome == "forgave":
            st.grudges = list(st.grudges or [])[:-1]
        elif outcome == "challenge_taken":
            _schedule_ai_invasion(db, world, fed, player_fed, day, "challenge")
    row = RivalTalkDB(world_id=world.id, rival_federation_id=rival_id, player_federation_id=player_fed_id,
                      game_date=day, approach=approach, words=(words or None), outcome=outcome,
                      regard_change=change, reply=reply, voiced_by_ai=voiced)
    db.add(row)
    db.flush()
    return row


def talk(db: Session, world: WorldDB, player_fed_id: str, rival_id: str, approach: str, words: Optional[str],
         log_event: Optional[Callable] = None) -> RivalTalkDB:
    plan = prepare_talk(db, world, player_fed_id, rival_id, approach, words)
    # Direct service callers must obey the world policy too. Same-world scopes nest safely.
    with llm_policy.world_scope(db, world):
        reply, voiced = _voice(
            plan.person, plan.fed, plan.player_fed, approach, words,
            plan.outcome, plan.meaning, plan.grudges,
        )
    return commit_talk(db, world, player_fed_id, rival_id, approach, words, reply=reply, voiced=voiced)


# --- invasions -----------------------------------------------------------------------------------------------

def _or50(value: Optional[int]) -> int:
    """50 stands in only for an unset value; 0 is a real score."""
    return 50 if value is None else value


def _planned(db: Session, world_id: str) -> List[InvasionDB]:
    return db.query(InvasionDB).filter_by(world_id=world_id, status="planned").order_by(
        InvasionDB.show_date, InvasionDB.id).all()


def _upcoming_shows(db: Session, fed_id: str, start: str, end: str) -> List[ShowDB]:
    return db.query(ShowDB).filter(
        ShowDB.federation_id == fed_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= start, ShowDB.game_date <= end,
    ).order_by(ShowDB.game_date, ShowDB.id).all()


def plan_invasion(db: Session, world: WorldDB, player_fed_id: str, show_id: str,
                  wrestler_ids: List[str]) -> InvasionDB:
    day = world.current_game_date
    show = db.get(ShowDB, show_id)
    if show is None or show.world_id != world.id:
        raise ValueError("Show not found")
    target_id = show.federation_id
    if target_id in _player_feds(db, world.id):
        raise ValueError("Invasions are only into AI promotions' shows for now")
    fed, person = _rival(db, world, target_id)
    if show.is_completed or show.is_canceled:
        raise ValueError("That show is over")
    if not (days_after(day, PLAN_MIN_DAYS) <= show.game_date <= days_after(day, PLAN_MAX_DAYS)):
        raise ValueError(f"Pick a show between {PLAN_MIN_DAYS} and {PLAN_MAX_DAYS} days out")
    ids = list(dict.fromkeys(wrestler_ids or []))
    if not 1 <= len(ids) <= MAX_INVADERS:
        raise ValueError(f"Send one to {MAX_INVADERS} wrestlers")
    mine = {
        w.id for w in get_federation_roster(
            db, player_fed_id, active_only=True, exclude_loans=True,
            order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
        )
    }
    if any(w not in mine for w in ids):
        raise ValueError("Send only wrestlers signed to you")
    st = _standing(db, target_id, player_fed_id)
    if _in_truce(st, day):
        raise ValueError(f"You have a truce with {person.name} until {st.truce_until}")
    for inv in _planned(db, world.id):
        if inv.invader_federation_id == player_fed_id:
            raise ValueError("You already have an invasion planned")
        if inv.show_id == show_id:
            raise ValueError("Someone is already crashing that show")
    row = InvasionDB(world_id=world.id, invader_federation_id=player_fed_id, target_federation_id=target_id,
                     show_id=show_id, wrestler_ids=ids, planned_date=day, show_date=show.game_date,
                     reason="planned", status="planned")
    db.add(row)
    db.flush()
    return row


def _involving(db: Session, world: WorldDB, player_fed_id: str, invasion_id: str) -> InvasionDB:
    inv = db.get(InvasionDB, invasion_id)
    if inv is None or inv.world_id != world.id or player_fed_id not in (inv.invader_federation_id,
                                                                       inv.target_federation_id):
        raise ValueError("Invasion not found")
    return inv


def call_off(db: Session, world: WorldDB, player_fed_id: str, invasion_id: str) -> InvasionDB:
    inv = _involving(db, world, player_fed_id, invasion_id)
    if inv.invader_federation_id != player_fed_id:
        raise ValueError("Only the invading promotion can call it off")
    if inv.status != "planned":
        raise ValueError("That invasion is already over")
    inv.status = "called_off"
    db.flush()
    return inv


def respond(db: Session, world: WorldDB, player_fed_id: str, invasion_id: str, response: str) -> InvasionDB:
    if response not in RESPONSES:
        raise ValueError("Pick brawl, security or ignore")
    inv = _involving(db, world, player_fed_id, invasion_id)
    if inv.target_federation_id != player_fed_id:
        raise ValueError("Only the promotion being invaded can answer it")
    if inv.status != "planned":
        raise ValueError("That invasion is already over")
    inv.response = response
    db.flush()
    return inv


def _schedule_ai_invasion(db: Session, world: WorldDB, rival: GameFederationDB, player_fed: GameFederationDB,
                          day: str, reason: str) -> Optional[InvasionDB]:
    if _pair_in_truce(db, world.id, rival.id, player_fed.id, day):
        return None
    planned = _planned(db, world.id)
    if any(i.invader_federation_id == rival.id and i.target_federation_id == player_fed.id for i in planned):
        return None
    taken = {i.show_id for i in planned}
    shows = [s for s in _upcoming_shows(db, player_fed.id, days_after(day, WARNING_MIN_DAYS),
                                        days_after(day, WARNING_MAX_DAYS)) if s.id not in taken]
    invaders = get_federation_roster(
        db, rival.id, active_only=True, exclude_loans=True,
        order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
    )[:2]
    if not shows or not invaders:
        return None
    show = shows[0]
    row = InvasionDB(world_id=world.id, invader_federation_id=rival.id, target_federation_id=player_fed.id,
                     show_id=show.id, wrestler_ids=[w.id for w in invaders], planned_date=day,
                     show_date=show.game_date, reason=reason, status="planned")
    db.add(row)
    st = _standing(db, rival.id, player_fed.id)
    st.last_invasion_date = day
    db.flush()
    return row


def _stat(value: Optional[int], default: int) -> int:
    """Zero is a valid stat; only a missing value receives the legacy default."""
    return default if value is None else value


def _strength(wrestlers: List[GameWrestlerDB]) -> float:
    return sum(_or50(w.popularity) for w in wrestlers) / len(wrestlers) if wrestlers else 0.0


def _post(db: Session, world: WorldDB, day: str, headline: str, body: str, related: list) -> WorldNewsDB:
    item = WorldNewsDB(world_id=world.id, headline=headline[:200], body=body, category="invasion", game_date=day,
                       is_kayfabe=True, source="Invasion Watch", related_entities=[x for x in related if x])
    db.add(item)
    db.flush()
    return item


def _resolve(db: Session, world: WorldDB, inv: InvasionDB, day: str, private_event: Callable) -> str:
    invader = db.get(GameFederationDB, inv.invader_federation_id)
    target = db.get(GameFederationDB, inv.target_federation_id)
    show = db.get(ShowDB, inv.show_id)
    signed = {
        w.id for w in get_federation_roster(
            db, invader.id, active_only=True, exclude_loans=True,
            order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
        )
    }
    team = [db.get(GameWrestlerDB, wid) for wid in inv.wrestler_ids if wid in signed]
    team = [w for w in team if w is not None]
    if not team:
        inv.status = "called_off"
        inv.effects = {"why": "No invaders left on the roster"}
        return f"Invasion of {_label(target)} called off: nobody left to send"
    defenders = get_federation_roster(
        db, target.id, active_only=True, exclude_loans=True,
        order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
    )[:3]
    player_defends = inv.target_federation_id in _player_feds(db, world.id)
    response = inv.response if player_defends else None
    odds = 0.5 + (_strength(team) - _strength(defenders)) / 100.0
    odds -= RESPONSE_DEFENCE.get(response or "", 0.0)
    odds = max(0.15, min(0.85, odds))
    with rng.seeded(rng.world_seed(world), f"invasion:{inv.id}", world.id):
        won = random.random() < odds
        hurt = None
        if response == "brawl" and random.random() < BRAWL_INJURY_ODDS:
            hurt = random.choice(defenders + team) if defenders else random.choice(team)
    fx = SUCCESS if won else FAILURE
    invader.momentum = _clamp(_or50(invader.momentum) + fx["invader_momentum"], 0, 100)
    target_change = fx["target_momentum"] + (SECURITY_MOMENTUM if response == "security" else 0)
    target.momentum = _clamp(_or50(target.momentum) + target_change, 0, 100)
    for w in team:
        w.popularity = _clamp(_or50(w.popularity) + fx["invader_popularity"], 0, 100)
    effects = {
        "odds": round(odds, 2), "invader_momentum": fx["invader_momentum"], "target_momentum": target_change,
        "invader_popularity": fx["invader_popularity"],
    }
    if hurt is not None:
        hurt.condition = max(0, _stat(hurt.condition, 100) - 15)
        effects["hurt"] = hurt.id
    inv.status, inv.succeeded, inv.effects = "done", won, effects
    names = ", ".join(w.name for w in team)
    show_name = show.name if show else "their show"
    if won:
        headline = f"{_label(invader)} invades {show_name} and leaves {_label(target)} reeling"
        body = f"{names} crashed {_label(target)}'s {show_name} and stood tall at the end of the night."
    else:
        headline = f"{_label(target)} fights off an invasion from {_label(invader)} at {show_name}"
        body = f"{names} tried to crash {show_name}, but {_label(target)}'s locker room ran them off."
    if response:
        body += {"brawl": " The locker room met them head on.", "security": " Security was waiting.",
                 "ignore": " The promotion let it play out."}[response]
    inv.news_id = _post(db, world, day, headline, body, [invader.id, target.id, inv.show_id] + [w.id for w in team]).id
    players = set(_player_feds(db, world.id))
    if invader.id in players:
        st = _standing(db, target.id, invader.id)
        st.regard = _clamp(st.regard + INVADED_REGARD)
        _grudge(st, day, f"invaded {show_name}", abs(INVADED_REGARD))
    for fid in (invader.id, target.id):
        if fid in players:
            private_event(headline, federation_ids=[fid])
    return headline


def _drift(db: Session, world: WorldDB, day: str) -> None:
    oldest = days_after(day, -GRUDGE_DAYS)
    for st in db.query(RivalStandingDB).filter_by(world_id=world.id):
        if st.regard > 0:
            st.regard = max(0, st.regard - DRIFT_PER_WEEK)
        elif st.regard < 0:
            st.regard = min(0, st.regard + DRIFT_PER_WEEK)
        kept = [g for g in st.grudges or [] if g["date"] >= oldest]
        if kept != list(st.grudges or []):
            st.grudges = kept
        if st.truce_until and st.truce_until < day:
            st.truce_until = None


def _ai_moves(db: Session, world: WorldDB, day: str, private_event: Callable) -> List[str]:
    events = []
    players = _player_feds(db, world.id)
    for fed in _ai_feds(db, world.id):
        person = promoter(db, fed.id)
        if person is None:
            continue
        for pid in players:
            st = _standing(db, fed.id, pid, create=False)
            if st is None or st.regard > INVADE_BELOW or _in_truce(st, day):
                continue
            if st.last_invasion_date and st.last_invasion_date > days_after(day, -INVASION_COOLDOWN_DAYS):
                continue
            with rng.seeded(rng.world_seed(world), f"rival_move:{day}:{stable_key(fed.id)}:{stable_key(pid)}", world.id):
                go = random.random() < INVASION_ODDS[person.style]
            if not go:
                continue
            player_fed = db.get(GameFederationDB, pid)
            inv = _schedule_ai_invasion(db, world, fed, player_fed, day, "grudge")
            if inv:
                show = db.get(ShowDB, inv.show_id)
                line = (f"{person.name} of {_label(fed)} says their people will crash {show.name} on "
                        f"{inv.show_date}. Pick how to answer.")
                private_event(line, federation_ids=[pid])
                events.append(f"{_label(fed)} plans to invade {_label(player_fed)}")
    return events


def tick(db: Session, world: WorldDB, game_date: str, private_event: Callable) -> List[str]:
    ensure_rivals(db, world)
    events = []
    for inv in _planned(db, world.id):
        if _pair_in_truce(db, world.id, inv.invader_federation_id, inv.target_federation_id, game_date):
            _cancel_for_truce(inv)
            continue
        show = db.get(ShowDB, inv.show_id)
        if show is None or show.is_canceled:
            inv.status = "called_off"
            inv.effects = {"why": "The show was cancelled"}
        elif show.is_completed:
            events.append(_resolve(db, world, inv, game_date, private_event))
        elif show.game_date < game_date:
            inv.status = "called_off"
            inv.effects = {"why": "The show never ran"}
    if date.fromisoformat(game_date).weekday() == MONDAY:
        _drift(db, world, game_date)
        events.extend(_ai_moves(db, world, game_date, private_event))
    from game_service import rival_calls
    rival_calls.daily(db, world, game_date, private_event)
    if date.fromisoformat(game_date).weekday() == MONDAY:
        rival_calls.monday(db, world, game_date, private_event)
    db.flush()
    return events


# --- what the player sees ------------------------------------------------------------------------------------

def _mood(regard: int) -> str:
    if regard >= 40:
        return "Friendly"
    if regard >= 10:
        return "Warm"
    if regard > -10:
        return "Neutral"
    if regard > -40:
        return "Cold"
    return "Hostile"


def _talk_row(row: RivalTalkDB) -> dict:
    return {
        "id": row.id, "rival_federation_id": row.rival_federation_id, "game_date": row.game_date,
        "approach": row.approach, "words": row.words, "outcome": row.outcome,
        "outcome_label": OUTCOME_LABELS.get(row.outcome, row.outcome), "regard_change": row.regard_change,
        "reply": row.reply, "voiced_by_ai": bool(row.voiced_by_ai),
    }


def _invasion_row(db: Session, inv: InvasionDB, player_fed_id: str) -> dict:
    show = db.get(ShowDB, inv.show_id)
    invader = db.get(GameFederationDB, inv.invader_federation_id)
    target = db.get(GameFederationDB, inv.target_federation_id)
    wrestlers = [db.get(GameWrestlerDB, w) for w in inv.wrestler_ids or []]
    return {
        "id": inv.id, "direction": "out" if inv.invader_federation_id == player_fed_id else "in",
        "invader": {"id": invader.id, "name": _label(invader)}, "target": {"id": target.id, "name": _label(target)},
        "show": {"id": inv.show_id, "name": show.name if show else "", "game_date": inv.show_date},
        "wrestlers": [{"id": w.id, "name": w.name} for w in wrestlers if w],
        "reason": inv.reason, "response": inv.response, "status": inv.status, "succeeded": inv.succeeded,
        "effects": inv.effects, "planned_date": inv.planned_date,
    }


def view(db: Session, world: WorldDB, player_fed_id: str) -> dict:
    from game_service import rival_calls
    day = world.current_game_date
    rivals = []
    for fed in _ai_feds(db, world.id):
        person = promoter(db, fed.id)
        if person is None:
            continue
        st = _standing(db, fed.id, player_fed_id, create=False)
        regard = st.regard if st else 0
        ready = next_talk_date(db, fed.id, player_fed_id)
        rivals.append({
            "federation_id": fed.id, "federation_name": fed.name, "short_name": _label(fed),
            "promoter": {"name": person.name, "style": person.style, "style_label": STYLE_LABELS[person.style],
                         "catchphrase": person.catchphrase, "respects": person.respects,
                         "despises": person.despises},
            "booker_style": booker_styles.describe(fed),
            "regard": regard, "mood": _mood(regard),
            "grudges": list(reversed(st.grudges or [])) if st else [],
            "truce_until": st.truce_until if st and _in_truce(st, day) else None,
            "next_talk_date": ready if ready and ready > day else None,
            "shows": [{"id": s.id, "name": s.name, "game_date": s.game_date} for s in _upcoming_shows(
                db, fed.id, days_after(day, PLAN_MIN_DAYS), days_after(day, PLAN_MAX_DAYS))],
        })
    talks = db.query(RivalTalkDB).filter_by(world_id=world.id, player_federation_id=player_fed_id).order_by(
        RivalTalkDB.game_date.desc(), RivalTalkDB.created_at.desc()).limit(10).all()
    invasions = db.query(InvasionDB).filter(
        InvasionDB.world_id == world.id,
        (InvasionDB.invader_federation_id == player_fed_id) | (InvasionDB.target_federation_id == player_fed_id),
    ).order_by(InvasionDB.show_date.desc(), InvasionDB.id).limit(10).all()
    return {
        "game_date": day,
        "approaches": list(APPROACHES),
        "responses": list(RESPONSES),
        "max_invaders": MAX_INVADERS,
        "rivals": rivals,
        "talks": [_talk_row(t) for t in talks],
        "calls": rival_calls.view(db, player_fed_id),
        "invasions": [_invasion_row(db, i, player_fed_id) for i in invasions],
        "roster": [
            {"id": w.id, "name": w.name, "popularity": w.popularity}
            for w in get_federation_roster(
                db, player_fed_id, active_only=True, exclude_loans=True,
                order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
            )
        ],
    }
