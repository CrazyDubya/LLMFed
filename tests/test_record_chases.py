"""Record chases: news and an alert when someone is within 10% of a record."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import record_chase_service as rc
from models.game_models import (
    Base, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, PlayerDB, ShowDB, ShowSegmentDB, WorldDB, WorldNewsDB,
)
from models.notification_models import NotificationDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


_n = {"i": 0}


def _bout(db, day, winner, loser):
    _n["i"] += 1
    i = _n["i"]
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date=day, is_completed=True)
    m = MatchDB(id=f"m{i}", world_id="w", is_completed=True, winner_id=winner)
    db.add_all([show, m])
    db.flush()
    seg = ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match")
    db.add(seg)
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=winner, role="competitor", is_winner=True),
                MatchParticipantDB(match_id=m.id, wrestler_id=loser, role="competitor", is_winner=False)])
    db.flush()
    return show, [seg]


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F", is_npc=False))
    for wid, name in (("leg", "Legend"), ("chaser", "Chaser"), ("jobber", "Jobber"), ("champ", "Champ")):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=name))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2025-01-01"))
    db.add(PlayerDB(id="p", user_id="u", world_id="w", player_type="promoter", federation_id="f"))
    db.flush()


def _day(i):
    return f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}"


def test_threshold_is_ten_percent():
    assert rc._threshold(20) == 18 and rc._threshold(10) == 9 and rc._threshold(100) == 90


def test_a_wrestler_near_the_wins_record_makes_news_once_and_alerts_their_promoter(db):
    _seed(db)
    i = 0
    for _ in range(20):
        _bout(db, _day(i), "leg", "jobber")
        i += 1
    for _ in range(17):
        _bout(db, _day(i), "chaser", "jobber")
        i += 1
    show, segs = _bout(db, _day(i), "jobber", "chaser")   # 17 wins: under 18, no chase yet
    fed = db.get(GameFederationDB, "f")
    assert rc.on_show(db, show, fed, segs) == []
    show, segs = _bout(db, _day(i + 1), "chaser", "jobber")   # 18 of 20
    lines = rc.on_show(db, show, fed, segs)
    assert lines == ["Chaser closes in on the wins record (20)."]
    news = db.query(WorldNewsDB).filter_by(category="record").all()
    assert len(news) == 1 and news[0].body == "Chaser has 18 wins. Legend holds the record with 20."
    assert db.query(NotificationDB).filter_by(user_id="u", kind="record").count() == 1
    show, segs = _bout(db, _day(i + 2), "chaser", "jobber")   # 19: same chase, no repeat
    assert rc.on_show(db, show, fed, segs) == []
    assert db.query(WorldNewsDB).filter_by(category="record").count() == 1


def test_the_record_holder_is_not_chasing_themselves(db):
    _seed(db)
    for i in range(12):
        _bout(db, _day(i), "leg", "jobber")
    found = rc.chases(db, "w", ["leg", "jobber"], "2026-06-01")
    assert all(c["wrestler_id"] != "leg" for c in found)


def test_active_win_streak_near_the_record(db):
    _seed(db)
    i = 0
    for _ in range(10):
        _bout(db, _day(i), "leg", "jobber")
        i += 1
    _bout(db, _day(i), "jobber", "leg")
    i += 1
    for _ in range(9):
        _bout(db, _day(i), "chaser", "jobber")
        i += 1
    found = [c for c in rc.chases(db, "w", ["chaser"], "2026-06-01") if c["kind"] == "streak"]
    assert found == [{"kind": "streak", "wrestler_id": "chaser", "value": 9, "record": 10, "holder_id": "leg"}]


def test_a_current_reign_near_the_longest(db):
    _seed(db)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="World Title"))
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="leg", reign_start="2025-01-01",
                                 reign_end="2025-07-20"))   # 200 days
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="champ", reign_start="2026-01-01"))
    db.flush()
    assert rc.chases(db, "w", ["champ"], "2026-06-25") == []           # 175 days: under 90% of 200
    found = rc.chases(db, "w", ["champ"], "2026-07-05")                # 185 days
    assert [(c["kind"], c["value"], c["record"], c["title"]) for c in found] == [("reign", 185, 200, "World Title")]


def test_small_records_and_ai_promotions_are_ignored(db):
    _seed(db)
    for i in range(5):
        _bout(db, _day(i), "leg", "jobber")
    for i in range(5, 10):
        _bout(db, _day(i), "chaser", "jobber")
    assert [c for c in rc.chases(db, "w", ["chaser"], "2026-06-01") if c["kind"] == "wins"] == []
    db.get(GameFederationDB, "f").is_npc = True
    show, segs = _bout(db, _day(11), "chaser", "jobber")
    assert rc.on_show(db, show, db.get(GameFederationDB, "f"), segs) == []
