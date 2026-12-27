"""A promotion's kayfabe policy: how strictly its people stay in character.

Three settings the rest of the game already reads:

* how strict the office is (``kayfabe_strictness``): whether real life can
  become a feud (storyline_service) and whether going off script earns a
  suspension on top of the fine (match_aftermath);
* whether promos may blur the line (``allows_worked_shoots``, promo_service);
* what people may post (``social_media_policy``, social_media_service).

Only a person changes them; AI promotions keep what they were made with.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from models.game_models import GameFederationDB

LEVELS: Dict[str, Dict[str, Any]] = {
    "loose": {"label": "Loose", "strictness": 25,
              "blurb": "Real life often turns into a feud, and two people who truly can't stand each other can end up "
                       "in one. Going off script costs a fine."},
    "middle": {"label": "Somewhere between", "strictness": 50,
               "blurb": "Real life sometimes turns into a feud. Going off script costs a fine."},
    "strict": {"label": "Strict", "strictness": 85,
               "blurb": "Nothing from real life reaches the ring. Going off script costs a fine and a suspension."},
}
SOCIAL: Dict[str, Dict[str, str]] = {
    "strict_kayfabe": {"label": "In character only", "blurb": "Every post is the character talking, so none of them stir trouble."},
    "guided": {"label": "Guided", "blurb": "Mostly in character, with some real life mixed in."},
    "free": {"label": "Say what you like", "blurb": "Far fewer posts in character. More of them get noticed, for better and worse."},
}


class KayfabeError(ValueError):
    pass


def level_of(fed: GameFederationDB) -> str:
    """The named level nearest the promotion's strictness."""
    value = 50 if fed.kayfabe_strictness is None else int(fed.kayfabe_strictness)
    return min(LEVELS, key=lambda k: abs(LEVELS[k]["strictness"] - value))


def set_policy(fed: GameFederationDB, strictness: Optional[str] = None, worked_shoots: Optional[bool] = None,
               social: Optional[str] = None) -> None:
    if strictness is not None:
        if strictness not in LEVELS:
            raise KayfabeError(f"Pick one of: {', '.join(LEVELS)}.")
        fed.kayfabe_strictness = LEVELS[strictness]["strictness"]
    if social is not None:
        if social not in SOCIAL:
            raise KayfabeError(f"Pick one of: {', '.join(SOCIAL)}.")
        fed.social_media_policy = social
    if worked_shoots is not None:
        fed.allows_worked_shoots = worked_shoots


def describe(fed: GameFederationDB) -> Dict[str, Any]:
    social = fed.social_media_policy if fed.social_media_policy in SOCIAL else "guided"
    return {
        "federation_id": fed.id, "strictness": level_of(fed), "social": social,
        "worked_shoots": fed.allows_worked_shoots is not False,
        "levels": [{"key": k, "label": v["label"], "blurb": v["blurb"]} for k, v in LEVELS.items()],
        "social_options": [{"key": k, **v} for k, v in SOCIAL.items()],
    }
