"""Finish rules for the match types that change how a match can end.

Kept apart from the engine so booking, the simulator and the UI read one table.

* ``handicap``: one wrestler against two or three. The first wrestler booked
  works alone; any member of the bigger side can win it for their side.
  Every normal finish counts.
* ``i_quit``: no pinfalls, no count-outs, no disqualifications. It ends only
  when someone says "I quit".
* ``last_man_standing``: no pinfalls, no count-outs, no disqualifications. It
  ends when someone can't answer a ten count.
* ``mixed_tag``: a gimmick tag match of two teams, each a man and a woman
  (a non-binary wrestler can fill either spot). It can be booked even in a
  world that keeps men's and women's matches apart. Every normal finish counts.
* ``six_way`` / ``eight_way``: one fall to a finish among everyone in the ring,
  no eliminations and no disqualifications or count-outs (a pin or a
  submission on anyone wins it).
* ``war_games``: two teams of three, four or five in a double cage. One from
  each side starts; the rest come in one at a time, the side that won the
  advantage getting each extra body first. Nobody can win until everyone is
  in, and then a pin or a submission on anyone wins it for the whole team.
* ``elimination_chamber``: six wrestlers, two in the ring and four locked in
  pods that open one at a time. Every pin or submission eliminates someone;
  the last one left wins. No disqualifications or count-outs.
* ``gauntlet``: the first wrestler booked against everyone else, one at a
  time (two to five in a row), carrying their fatigue from fall to fall. A pin
  or a submission settles each fall; the first wrestler wins only by beating
  them all, and whoever beats them wins the match.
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
    "mixed_tag": {"sizes": (4,), "finishes": NORMAL_FINISHES, "label": "Mixed tag"},
    "war_games": {"sizes": (6, 8, 10), "finishes": CLEAN_FINISHES, "label": "War Games"},
    "elimination_chamber": {"sizes": (6,), "finishes": CLEAN_FINISHES, "label": "Elimination Chamber"},
    "gauntlet": {"sizes": (3, 4, 5, 6), "finishes": CLEAN_FINISHES, "label": "Gauntlet"},
}

# Match types fought between two teams of two: the first two wrestlers booked
# against the last two, and a win counts for both partners.
TEAM_MATCHES = ("tag_team", "mixed_tag")
# Match types fought between two sides where a win counts for the whole side.
SIDE_MATCHES = TEAM_MATCHES + ("war_games", "handicap")
# Match types no title can ride on.
NO_TITLES = ("war_games",)
# Ticks between entrants in War Games, and between pods opening in the Chamber.
ENTRY_INTERVAL = 3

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
    if match_type == "war_games":
        raise ValueError("War Games takes two teams of three, four or five: six, eight or ten wrestlers")
    if match_type == "gauntlet":
        raise ValueError("A gauntlet takes three to six wrestlers: the first one booked against two to five in a row")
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


def is_team_match(match_type: Optional[str]) -> bool:
    return match_type in TEAM_MATCHES


def wins_as_side(match_type: Optional[str]) -> bool:
    """Whether a win counts for everyone on the winner's side."""
    return match_type in SIDE_MATCHES


def team_numbers(match_type: Optional[str], count: int) -> list:
    """The team each booked wrestler is on, in booking order (None for every-man-for-himself matches)."""
    if match_type == "handicap":
        return handicap_teams(count)
    if match_type == "war_games":
        return [0 if i < count // 2 else 1 for i in range(count)]
    if is_team_match(match_type):
        return [i // 2 for i in range(count)]
    return [None] * count


def handicap_teams(count: int) -> list:
    """Team numbers for a handicap booking: the first wrestler alone, the rest together."""
    return [0] + [1] * (count - 1)

# No disqualifications with more than two sides: who would win?
EVERY_MAN_FOR_HIMSELF = ("triple_threat", "fatal_four_way", "six_way", "eight_way")

# Handicap matches: the bigger side keeps control more often, sneaks in
# double-teams behind the referee's back, and tags out a worn partner.
HANDICAP_HOLD_BONUS = 0.35
HANDICAP_DOUBLE_TEAM_CHANCE = 0.12
HANDICAP_DOUBLE_TEAM_DAMAGE = 6
HANDICAP_TAG_CHANCE = 0.3
# A celebrity teaming with the wrestler who'd otherwise be alone (game_service.celebrity_service).
GUEST_SPOT_CHANCE = 0.18
GUEST_GOOD = (
    "{p} tags in {g}, who cracks {o} with a right hand! The place goes wild!",
    "{g} comes off the ropes and takes {o} down! They've been training for this!",
    "{g} and {p} hit {o} from both sides! That's teamwork!",
)
GUEST_BAD = (
    "{p} tags in {g}, who trips over the bottom rope. {o} can't believe it.",
    "{g} swings at {o}, misses badly, and {p} has to come and get them.",
    "{o} chases {g} right back to the apron, and {p} pays for it.",
)
