"""Matches that tell a story.

A singles match used to be a loop of random spots with a finish attempt near
the end, and its rating counted spot variety and near falls but not whether
the match made sense. Now it has a shape:

- shine: the face (or the booked winner) starts hot;
- control: the heel (or the booked loser) cuts them off and works them over;
- hope: the face fights back, gets cut off, and the crowd gets behind them;
- comeback: the winner rallies;
- finish.

Who has control is steered toward that shape (never forced), every spot is
tagged with its part of the match so the play-by-play reads in order, and
the rating rewards the beats the match actually hit and a finish that fits
the story: a clean win to end a feud, a cheap one to keep it going.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

PHASES = ("shine", "control", "hope", "comeback", "finish")
PHASE_LABEL = {"shine": "Shine", "control": "Heat", "hope": "Hope spots",
               "comeback": "Comeback", "finish": "Finish"}
BEAT_BONUS = 0.08
SIZE_BEAT = "size"
STEER_KEEP = 0.5     # chance the story leader keeps control when a switch was coming
STEER_TAKE = 0.35    # chance the story leader takes control from the other side

CLEAN_FINISHES = {"pinfall", "submission", "knockout", "ko", "tko", "last_man_standing", "i_quit",
                  "ladder_retrieval", "escape"}
SCREWY_FINISHES = {"disqualification", "dq", "count_out", "countout", "double_count_out", "no_contest"}

# Stakes: what a match is for, as far as its finish is concerned.
BLOWOFF, FEUD = "blowoff", "feud"


def phase_of(tick: int, target_length: int) -> str:
    share = tick / max(1, target_length)
    if share <= 0.2:
        return "shine"
    if share <= 0.55:
        return "control"
    if share <= 0.7:
        return "hope"
    if share < 0.95:
        return "comeback"
    return "finish"


@dataclass
class Sides:
    """Who the story is about: the face/winner side and the heel/loser side."""
    hero: str
    villain: str


def sides(participants, planned_winner_id: str | None) -> Sides:
    a, b = participants[0], participants[1]
    if a.alignment != b.alignment and "heel" in (a.alignment, b.alignment):
        hero, villain = (a, b) if a.alignment != "heel" else (b, a)
        return Sides(hero.wrestler_id, villain.wrestler_id)
    if planned_winner_id in (a.wrestler_id, b.wrestler_id):
        loser = b if planned_winner_id == a.wrestler_id else a
        return Sides(planned_winner_id, loser.wrestler_id)
    return Sides(a.wrestler_id, b.wrestler_id)


def leader(phase: str, cast: Sides, planned_winner_id: str | None) -> str | None:
    if phase == "shine":
        return cast.hero
    if phase == "control":
        return cast.villain
    if phase == "comeback":
        return planned_winner_id or cast.hero
    return None


def steer(switch: bool, attacker_id: str, defender_id: str, lead: str | None) -> bool:
    """Lean a control switch toward the side the story wants on offense."""
    if lead is None:
        return switch
    if attacker_id == lead and switch:
        return random.random() >= STEER_KEEP
    if defender_id == lead and not switch:
        return random.random() < STEER_TAKE
    return switch


@dataclass
class StoryRead:
    beats: list[str] = field(default_factory=list)
    finish_fit: str = "neutral"
    rating_change: float = 0.0

    def as_dict(self) -> dict:
        return {"beats": self.beats, "finish_fit": self.finish_fit, "rating_change": self.rating_change}


def _offense_share(spots, phase: str, wrestler_id: str) -> float | None:
    acts = [s for s in spots if s.phase == phase and not s.is_finish]
    if not acts:
        return None
    return sum(1 for s in acts if s.attacker_id == wrestler_id) / len(acts)


def read(spots, cast: Sides, *, winner_id: str | None, finish_type: str | None,
         interference: bool, stakes: str | None, big_lift: bool = False) -> StoryRead:
    story = StoryRead()
    shine = _offense_share(spots, "shine", cast.hero)
    if shine is not None and shine >= 0.5:
        story.beats.append("shine")
    control = _offense_share(spots, "control", cast.villain)
    if control is not None and control >= 0.5:
        story.beats.append("heat")
    if any(s.attacker_id == cast.hero and (s.is_near_fall or s.was_reversed)
           for s in spots if s.phase in ("control", "hope")):
        story.beats.append("hope")
    comeback = _offense_share(spots, "comeback", winner_id) if winner_id else None
    if comeback is not None and comeback >= 0.5:
        story.beats.append("comeback")

    if big_lift:  # the smaller one finally got the giant up (core_engine.size)
        story.beats.append(SIZE_BEAT)

    finish = (finish_type or "").lower()
    screwy = interference or finish in SCREWY_FINISHES
    clean = not screwy and (finish in CLEAN_FINISHES or bool(winner_id))
    fit = 0.0
    if stakes == BLOWOFF:
        story.finish_fit, fit = ("clean blowoff", 0.25) if clean else ("screwy blowoff", -0.3)
    elif stakes == FEUD:
        if screwy:
            story.finish_fit, fit = "keeps the feud going", 0.1
    elif screwy:
        story.finish_fit, fit = "cheap finish", -0.1
    change = len(story.beats) * BEAT_BONUS + fit
    story.rating_change = round(max(-0.4, min(0.5, change)), 2)
    return story
