"""Finish rules for the match types that change how a match can end.

Kept apart from the engine so booking, the simulator and the UI read one table.

* ``handicap``: one wrestler against two or three. The first wrestler booked
  works alone; any member of the bigger side can win it for their side.
  Every normal finish counts.
* ``i_quit``: no pinfalls, no count-outs, no disqualifications. It ends only
  when someone says "I quit".
* ``last_man_standing``: no pinfalls, no count-outs, no disqualifications. It
  ends when someone can't answer a ten count.
* ``six_way`` / ``eight_way``: one fall to a finish among everyone in the ring,
  no eliminations and no disqualifications or count-outs (a pin or a
  submission on anyone wins it).
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

NORMAL_FINISHES = ("pinfall", "submission", "count_out", "disqualification")
CLEAN_FINISHES = ("pinfall", "submission")

RULES: Dict[str, dict] = {
    "handicap": {"sizes": (3, 4), "finishes": NORMAL_FINISHES, "label": "Handicap"},
    "i_quit": {"sizes": (2,), "finishes": ("i_quit",), "label": "I Quit"},
    "last_man_standing": {"sizes": (2,), "finishes": ("ten_count",), "label": "Last Man Standing"},
    "six_way": {"sizes": (6,), "finishes": CLEAN_FINISHES, "label": "Six-way"},
    "eight_way": {"sizes": (8,), "finishes": CLEAN_FINISHES, "label": "Eight-way"},
}

# A wrestler must be this worn down before they quit or stay down for ten.
BREAKING_POINT = 35
# Brutal matches go a little longer than a regular singles match.
EXTRA_LENGTH = (4, 8)


def rules(match_type: Optional[str]) -> Optional[dict]:
    return RULES.get(match_type or "")


def sizes(match_type: str) -> Optional[Tuple[int, ...]]:
    rule = rules(match_type)
    return rule["sizes"] if rule else None


def check_size(match_type: str, count: int) -> None:
    rule = rules(match_type)
    if rule is None or count in rule["sizes"]:
        return
    allowed = rule["sizes"]
    if match_type == "handicap":
        raise ValueError("Handicap matches take three or four wrestlers: one alone against two or three")
    raise ValueError(f"{rule['label']} matches take exactly {allowed[0]} wrestlers")


def finish_for(match_type: Optional[str], planned: Optional[str]) -> str:
    """The planned finish, or the closest finish this match type allows."""
    rule = rules(match_type)
    planned = planned or "pinfall"
    if rule is None or planned in rule["finishes"]:
        return planned
    if planned == "submission" and "i_quit" in rule["finishes"]:
        return "i_quit"
    return rule["finishes"][0]


def allows(match_type: Optional[str], finish: str) -> bool:
    rule = rules(match_type)
    return rule is None or finish in rule["finishes"]


def handicap_teams(count: int) -> list:
    """Team numbers for a handicap booking: the first wrestler alone, the rest together."""
    return [0] + [1] * (count - 1)

# Handicap matches: the bigger side keeps control more often, sneaks in
# double-teams behind the referee's back, and tags out a worn partner.
HANDICAP_HOLD_BONUS = 0.35
HANDICAP_DOUBLE_TEAM_CHANCE = 0.12
HANDICAP_DOUBLE_TEAM_DAMAGE = 6
HANDICAP_TAG_CHANCE = 0.3
