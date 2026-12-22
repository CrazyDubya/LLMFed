"""Controversy memory: a referee's bad call gets one press follow-up and, one-on-one, a rematch feud."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import controversy_service as controversy
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, StorylineDB,
    StorylineParticipantDB, WorldDB, WorldNewsDB,
)

CALL = {"kind": "fast_count", "referee": "Earl Davis", "winner_id": "ace",
        "text": "Replays show Earl Davis's count on Blaze was fast. Ace keeps the win, but nobody is happy."}


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="W", current_game_date="2026-05-04"))
    session.add_all([GameFederationDB(id="f", world_id="w", name="Home"),
                     GameFederationDB(id="g", world_id="w", name="Away")])
    session.flush()
    for wid, name, fed in (("ace", "Ace", "f"), ("blaze", "Blaze", "f"), ("cole", "Cole", "f"),
                           ("drifter", "Drifter", "g")):
        session.add(GameWrestlerDB(id=wid, world_id="w", name=name))
        session.flush()
        session.add(ContractDB(world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                               start_date="2026-01-01"))
    session.add(ShowDB(id="s", world_id="w", federation_id="f", name="Spring Slam", game_date="2026-05-04"))
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _match(db, people, notes=None, mid="m"):
    db.add(MatchDB(id=mid, world_id="w", match_type="singles" if len(people) == 2 else "triple_threat",
                   is_completed=True, notes=notes))
    db.flush()
    for wid in people:
        db.add(MatchParticipantDB(match_id=mid, wrestler_id=wid, role="competitor"))
    db.flush()
    return [SimpleNamespace(segment_type="match", match_id=mid)]


def _run(db, segments):
    return controversy.on_show(db, db.get(ShowDB, "s"), db.get(GameFederationDB, "f"), segments)


def test_a_bad_call_starts_a_rematch_feud_and_one_press_item(db):
    segments = _match(db, ["ace", "blaze"], {"controversy": dict(CALL)})
    lines = _run(db, segments)
    assert lines == ["Questions over the finish of singles at Spring Slam; Blaze wants a rematch."]
    feud = db.query(StorylineDB).one()
    assert feud.name == "Unfinished business: Blaze vs Ace" and feud.status == "brewing" and feud.heat == 45
    roles = {p.wrestler_id: p.role for p in db.query(StorylineParticipantDB)}
    assert roles == {"blaze": "protagonist", "ace": "antagonist"}
    news = db.query(WorldNewsDB).filter_by(category="controversy").one()
    assert news.headline == "CONTROVERSY: Was Blaze robbed at Spring Slam?"
    assert news.body.endswith("Blaze is demanding a rematch.")
    note = db.get(MatchDB, "m").notes["controversy"]
    assert note["followed_up"] == "2026-05-04" and note["rematch_storyline_id"] == feud.id
    assert _run(db, segments) == []  # once only
    assert db.query(WorldNewsDB).count() == 1 and db.query(StorylineDB).count() == 1


def test_no_second_feud_when_they_are_already_feuding(db):
    db.add(StorylineDB(id="old", world_id="w", federation_id="f", name="Old", storyline_type="feud",
                       status="active", heat=60))
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id="old", wrestler_id="ace", role="protagonist"),
                StorylineParticipantDB(storyline_id="old", wrestler_id="blaze", role="antagonist")])
    db.flush()
    _run(db, _match(db, ["ace", "blaze"], {"controversy": dict(CALL)}))
    assert db.query(StorylineDB).count() == 1
    assert db.query(WorldNewsDB).count() == 1


def test_press_only_for_a_crowded_match_or_a_visitor(db):
    _run(db, _match(db, ["ace", "blaze", "cole"], {"controversy": dict(CALL)}))
    assert db.query(StorylineDB).count() == 0
    assert db.query(WorldNewsDB).one().headline == "CONTROVERSY: Was the losing side robbed at Spring Slam?"
    _run(db, _match(db, ["ace", "drifter"], {"controversy": dict(CALL)}, mid="m2"))
    assert db.query(StorylineDB).count() == 0 and db.query(WorldNewsDB).count() == 2


def test_clean_matches_are_left_alone(db):
    assert _run(db, _match(db, ["ace", "blaze"], {"kickoff": True})) == []
    assert db.query(WorldNewsDB).count() == 0
