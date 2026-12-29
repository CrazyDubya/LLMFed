"""Highlight packages: Sunday's five best spots of the week, posted as clips, with alerts for followers."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import highlight_service as highlights
from models.game_models import (
    Base, GameFederationDB, GameWrestlerDB, MatchDB, NotificationDB, ShowDB, ShowSegmentDB, SocialMediaPostDB,
    UserDB, WorldDB, WrestlerFollowDB,
)

SUNDAY = "2026-06-07"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="W", current_game_date=SUNDAY, world_config={}))
    session.add(GameFederationDB(id="f", world_id="w", name="Summit"))
    for i in range(8):
        session.add(GameWrestlerDB(id=f"w{i}", world_id="w", name=f"Wrestler {i}", popularity=50))
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _spot(attacker, tier, damage=5, tick=3, desc=None, **extra):
    return {"tick": tick, "attacker": attacker, "defender": "x", "move": "Move", "move_type": "strike",
            "damage": damage, "highlight_tier": tier, "description": desc or f"{attacker} tier {tier}", **extra}


def _match(db, mid, log, rating=3.0, heat=50, day="2026-06-05", show_id=None):
    sid = show_id or f"s-{mid}"
    if db.get(ShowDB, sid) is None:
        db.add(ShowDB(id=sid, world_id="w", federation_id="f", name=f"Show {mid}", game_date=day,
                      is_completed=True))
        db.flush()
    db.add(MatchDB(id=mid, world_id="w", match_type="singles", is_completed=True, match_rating=rating,
                   crowd_heat=heat, simulation_log=log))
    db.flush()
    db.add(ShowSegmentDB(show_id=sid, match_id=mid, position=1, segment_type="match"))
    db.flush()


def test_best_spot_per_match_skips_botches_and_shoots():
    log = [_spot("w0", 2, damage=9), _spot("w0", 3, desc="botched", is_botch=True),
           _spot("w0", 3, desc="shoot", is_shoot=True), _spot("w0", 2, damage=12, desc="big hit")]
    assert highlights._best_spot(log)["description"] == "big hit"
    assert highlights._best_spot([]) is None


def test_the_week_picks_five_by_moment_rating_and_heat(db):
    for i in range(6):
        _match(db, f"m{i}", [_spot(f"w{i}", 3 if i < 3 else 2)], rating=2.0 + i * 0.3)
    _match(db, "old", [_spot("w6", 3)], rating=5.0, day="2026-05-31")    # last week
    clips = highlights.package(db, db.get(WorldDB, "w"), SUNDAY)
    assert [c["match_id"] for c in clips] == ["m2", "m1", "m0", "m5", "m4"]


def test_sunday_posts_once_lifts_and_alerts_followers(db):
    _match(db, "m1", [_spot("w1", 3, desc="Wrestler 1 hits the finisher off the top")], rating=4.5)
    db.add(UserDB(id="fan", username="fan", email="fan@example.test", password_hash="x"))
    db.flush()
    db.add(WrestlerFollowDB(user_id="fan", world_id="w", wrestler_id="w1"))
    db.flush()
    world = db.get(WorldDB, "w")
    assert highlights.tick(db, world, "2026-06-06") == []   # a Saturday
    clips = highlights.tick(db, world, SUNDAY)
    assert len(clips) == 1
    post = db.query(SocialMediaPostDB).one()
    assert post.wrestler_id == "w1" and post.platform == "youtube" and post.is_viral
    assert post.content == "Highlight of the week #1: Wrestler 1 hits the finisher off the top (Show m1, 2026-06-05)"
    assert db.get(GameWrestlerDB, "w1").popularity == 51
    alert = db.query(NotificationDB).one()
    assert alert.kind == "follow" and alert.title == "Wrestler 1 made this week's highlight package"
    assert highlights.tick(db, world, SUNDAY) == []
    assert db.query(SocialMediaPostDB).count() == 1


def test_a_quiet_week_posts_nothing(db):
    assert highlights.tick(db, db.get(WorldDB, "w"), SUNDAY) == []
    assert db.query(SocialMediaPostDB).count() == 0
