"""The player's own promoter persona: shark, old school, showman or upstart.

AI promotions are run by people with a style (``rival_service``). A player can pick
one too. It's a public reputation and changes how others take the same words:

* rivals weigh a talk or a deal by who's asking (``rival_shift``, ``deal_margin``);
* wrestlers hear a talk backstage differently (``talk_shift``);
* reporters forgive some answers and not others (``press_shift``, ``press_momentum``).

Every edge comes with a cost, no persona changes nothing, and a reputation takes a
season to change. The choice sits in the promotion's ``ai_personality`` beside the
AI bookers' own settings.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, GameWrestlerDB, RivalPromoterDB

KEY = "promoter_persona"
KEEP_DAYS = 90
NAME_MAX = 40
YOUNG, VETERAN = 28, 36

PERSONAS: Dict[str, Dict[str, Any]] = {
    "shark": {
        "label": "Shark", "blurb": "Everything has a price, and you know it.",
        "rivals": "AI promoters settle for 3 points less on a deal, but a truce with you warms them less.",
        "wrestlers": "Praise from you sounds like a sales pitch. Contract talks go down better.",
        "press": "Nobody expects a comment, so staying silent costs you nothing.",
    },
    "old_school": {
        "label": "Old school", "blurb": "You protect the business and keep your word.",
        "rivals": "Your respect counts for more, most of all with other old hands. Trash talk from you stings more.",
        "wrestlers": "Veterans like every talk with you a little more, and people open up when you listen.",
        "press": "When you deny a story, reporters take it better.",
    },
    "showman": {
        "label": "Showman", "blurb": "If they're talking about you, you're winning.",
        "rivals": "Trash talk costs you less because it's all part of the show. Apologies count for less.",
        "wrestlers": "Praise and promises lift people more. They don't open up to you as easily.",
        "press": "Firing back at a critic gives the promotion more of a lift.",
    },
    "upstart": {
        "label": "Upstart", "blurb": "Old ideas, old promotions. Not yours.",
        "rivals": "Other upstarts warm to you faster and old hands slower. Even old school promoters will take your dare.",
        "wrestlers": "People under 28 like every talk with you a little more, and veterans a little less.",
        "press": "A sharp answer to a critic is forgiven sooner.",
    },
}

# (persona, approach) -> regard points on top, whoever the rival is.
RIVAL = {("shark", "truce"): -4, ("shark", "respect"): -1, ("old_school", "respect"): 2, ("old_school", "trash_talk"): -4,
         ("showman", "trash_talk"): 3, ("showman", "apologize"): -3}
# (persona, their style, approach) -> on top of that.
PAIRED = {("shark", "shark", "respect"): 3, ("old_school", "old_school", "respect"): 2,
          ("upstart", "upstart", "respect"): 3, ("upstart", "old_school", "respect"): -3}
TALK = {("shark", "praise"): -2, ("shark", "discuss_contract"): 2, ("old_school", "listen"): 2,
        ("showman", "praise"): 2, ("showman", "promise_match"): 1, ("showman", "promise_title_shot"): 2,
        ("showman", "listen"): -1}
PRESS = {("shark", "no_comment"): 3, ("old_school", "deny"): 3, ("upstart", "fire_back"): 7}
MOMENTUM = {("showman", "fire_back"): 2}
DEAL = {"shark": -0.03}


class PersonaError(ValueError):
    pass


def _saved(fed: Optional[GameFederationDB]) -> Dict[str, Any]:
    saved = (fed.ai_personality or {}).get(KEY) if fed is not None and isinstance(fed.ai_personality, dict) else None
    return saved if isinstance(saved, dict) and saved.get("style") in PERSONAS else {}


def style_of(fed: Optional[GameFederationDB]) -> Optional[str]:
    return _saved(fed).get("style")


def boss_name(fed: GameFederationDB) -> Optional[str]:
    return _saved(fed).get("name") or None


def _until(fed: GameFederationDB) -> Optional[str]:
    since = _saved(fed).get("since")
    return (date.fromisoformat(since) + timedelta(days=KEEP_DAYS)).isoformat() if since else None


def set_persona(fed: GameFederationDB, today: str, style: str, name: Optional[str] = None) -> None:
    """Pick or change it. The name can change any time; the style only once a season."""
    if style not in PERSONAS:
        raise PersonaError(f"Pick one of: {', '.join(p['label'] for p in PERSONAS.values())}.")
    saved, until = _saved(fed), _until(fed)
    if saved and style != saved["style"] and until and today < until:
        raise PersonaError(f"People know you as a {PERSONAS[saved['style']]['label'].lower()} for now. "
                           f"You can change that from {until}.")
    fed.ai_personality = {**(fed.ai_personality or {}), KEY: {
        "style": style, "since": saved["since"] if saved.get("style") == style else today,
        "name": " ".join((name if name is not None else saved.get("name") or "").split())[:NAME_MAX]}}


# -- what it changes ----------------------------------------------------------------------

def rival_shift(fed: Optional[GameFederationDB], their_style: str, approach: str) -> int:
    mine = style_of(fed)
    return 0 if mine is None else RIVAL.get((mine, approach), 0) + PAIRED.get((mine, their_style, approach), 0)


def dares_everyone(fed: Optional[GameFederationDB]) -> bool:
    return style_of(fed) == "upstart"


def deal_margin(fed: Optional[GameFederationDB]) -> float:
    return DEAL.get(style_of(fed) or "", 0.0)


def talk_shift(fed: GameFederationDB, wrestler: GameWrestlerDB, approach: str) -> int:
    mine, age = style_of(fed), wrestler.age or 30
    if mine is None:
        return 0
    change = TALK.get((mine, approach), 0)
    if mine == "old_school" and age >= VETERAN:
        change += 1
    elif mine == "upstart":
        change += 2 if age < YOUNG else -1 if age >= VETERAN else 0
    return change


def press_shift(fed: GameFederationDB, answer: str) -> int:
    return PRESS.get((style_of(fed) or "", answer), 0)


def press_momentum(fed: GameFederationDB, answer: str) -> int:
    return MOMENTUM.get((style_of(fed) or "", answer), 0)


def describe(db: Session, fed: GameFederationDB, today: str) -> Dict[str, Any]:
    """The choices in words, what's picked, and which rivals share the style."""
    saved, until = _saved(fed), _until(fed)
    like_minded: List[str] = []
    if saved:
        like_minded = [name for (name,) in db.query(RivalPromoterDB.name).filter(
            RivalPromoterDB.world_id == fed.world_id, RivalPromoterDB.style == saved["style"],
            RivalPromoterDB.federation_id != fed.id).order_by(RivalPromoterDB.name)]
    return {"federation_id": fed.id, "style": saved.get("style"), "name": saved.get("name") or "",
            "since": saved.get("since"), "can_change_from": until if until and today < until else None,
            "like_minded": like_minded,
            "options": [{"key": key, **persona} for key, persona in PERSONAS.items()]}
