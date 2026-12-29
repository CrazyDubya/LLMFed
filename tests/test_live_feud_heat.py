"""Rivalry heat follows feuds that are running, not old news."""

import pytest
from sqlalchemy import event

from core_engine.match_aftermath import process_match_aftermath
from models.game_models import GameNarrativeLogDB, StorylineDB, StorylineParticipantDB, WrestlerRelationshipDB


def _heat_after(small, status=None):
    small.fed("home")
    small.wrestler("a", fed="home")
    small.wrestler("b", fed="home")
    small.add(GameNarrativeLogDB(world_id="w", game_date="2024-01-01", tick=0, event_type="storyline_start",
                                 description="Two years ago", involved_entities=["a", "b"], importance=5))
    if status:
        small.add(StorylineDB(id="f", world_id="w", name="Bad blood", status=status, heat=50))
        for wid in "ab":
            small.add(StorylineParticipantDB(storyline_id="f", wrestler_id=wid))
    process_match_aftermath(small.db, small.match("m", ["a"], ["b"]), "2026-03-02")
    return small.db.query(WrestlerRelationshipDB).one().rivalry_heat


@pytest.mark.parametrize("status,heat", [("active", 2), ("climax", 2), ("resolved", 0), (None, 0)])
def test_only_a_running_feud_adds_heat(small, status, heat):
    assert _heat_after(small, status) == heat


def test_the_old_story_log_is_not_searched(small):
    seen = []
    event.listen(small.db.get_bind(), "before_cursor_execute", lambda *a: seen.append(a[2]))
    _heat_after(small, "active")
    assert not [s for s in seen if s.startswith("SELECT") and "game_narrative_log" in s and "LIKE" in s]
