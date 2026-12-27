"""Life after the ring: the retired come back in another job."""

import pytest

from game_service import record_book, second_career_service as second
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, ManagerDB, RefereeDB, SchoolDB

RETIRED, TODAY = "2026-02-02", "2026-03-02"


@pytest.fixture
def world(small_api, monkeypatch):
    monkeypatch.setattr(second, "MISSES_IT", 1.0)
    s = small_api.small
    s.fed("red", name="Red", is_npc=False)
    s.fed("blue", name="Blue")
    small_api.player("r", fed="red")
    small_api.as_user("r")

    def retire(wid, fed, **stats):
        w = s.wrestler(wid, fed, stats={"mic_skill": 30, "charisma": 30, "psychology": 30, **stats})
        w.is_active, w.retirement_date = False, RETIRED
        deal = s.db.query(ContractDB).filter_by(wrestler_id=wid).one()
        deal.status, deal.end_date = "terminated", RETIRED
        s.db.commit()
        return w
    small_api.retire = retire
    return small_api


def monday(world, day=TODAY):
    s = world.small
    s.world.current_game_date = day
    lines = second.tick(s.db, s.world, day, s.log, s.tell)
    s.db.commit()
    return lines


def test_ai_promotions_take_them_back_at_what_suits_them(world):
    db = world.small.db
    world.retire("talker", "blue", mic_skill=90)
    world.retire("charmer", "blue", mic_skill=50, charisma=95)
    world.retire("plain", "blue")
    world.retire("reader", "blue", psychology=90)
    world.small.add(SchoolDB(world_id="w", federation_id="blue", level=1, opened_date="2025-01-01"))
    lines = monday(world)
    assert len(lines) == 4 and "Reader is back at Blue, as head coach at the school." in lines
    blue = db.get(GameFederationDB, "blue")
    assert blue.commentary_team["color"]["name"] == "Talker" and blue.commentary_team["color"]["lean"] == "face"
    manager = db.query(ManagerDB).filter_by(name="Charmer").one()
    assert (manager.federation_id, manager.charisma, manager.mic_skill) == ("blue", 95, 50)
    assert db.query(RefereeDB).filter_by(name="Plain", federation_id="blue").count() == 1
    assert db.query(SchoolDB).one().coach_id == "reader"
    page = record_book.wrestler_page(db, db.get(GameWrestlerDB, "talker"), TODAY)
    assert page["second_career"] == {"job": "commentator", "federation": "Blue", "since": TODAY}
    assert monday(world, "2026-03-09") == []


def test_a_promoter_picks_the_job(world):
    world.retire("ana", "red", mic_skill=80, psychology=75, charisma=70)
    monday(world)
    assert "Ana misses it" in world.small.private[0][0]
    ask = world.get("/federations/red/second-careers")["asking"][0]
    assert [j["id"] for j in ask["jobs"]] == ["commentator", "manager", "road_agent"] and ask["answer_by"] == "2026-03-30"
    world.post("/federations/red/second-careers/ana", {"job": "referee"}, 409)
    page = world.post("/federations/red/second-careers/ana", {"job": "road_agent"})
    assert page["working"][0]["job"] == "road agent" and page["asking"] == []
    assert world.get("/federations/red/road-agents")["agents"][0]["name"] == "Ana"
    world.post("/federations/red/second-careers/ana", {"job": "manager"}, 409)
    world.as_user("stranger").get("/federations/red/second-careers", 403)


def test_no_answer_or_a_no_and_they_stay_home(world):
    world.retire("ana", "red")
    world.retire("bo", "red")
    monday(world)
    world.post("/federations/red/second-careers/ana", {})
    monday(world, "2026-04-06")
    assert world.get("/federations/red/second-careers") == {"asking": [], "working": []}
    assert monday(world, "2026-04-13") == []


def test_not_too_soon_not_a_player_and_not_somebody_with_a_job(world, monkeypatch):
    db = world.small.db
    world.retire("soon", "blue").retirement_date = "2026-02-20"
    world.retire("old", "blue").retirement_date = "2020-01-01"
    world.retire("played", "blue").is_npc = False
    world.retire("coach", "blue")
    world.small.add(SchoolDB(world_id="w", federation_id="blue", level=1, opened_date="2025-01-01", coach_id="coach"))
    db.commit()
    assert monday(world) == []
    monkeypatch.setattr(second, "MISSES_IT", 0.0)
    world.retire("done", "blue")
    assert monday(world) == [] and second.of(db, db.get(GameWrestlerDB, "done")) is None


def test_a_real_monday_does_it(world):
    world.retire("talker", "blue", mic_skill=90)
    s = world.small
    s.world.current_game_date = "2026-03-08"
    s.db.commit()
    WorldTicker(s.db, "w").tick()
    assert s.db.get(GameFederationDB, "blue").commentary_team["color"]["name"] == "Talker"
