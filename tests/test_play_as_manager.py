"""A third way to play: a manager with clients, a cut and a name in the business."""

from datetime import date, timedelta

import pytest

from game_service import manager_career_service as agency, snapshot_service
from game_service.player_action_handler import PlayerActionHandler
from game_service.world_ticker import WorldTicker
from models.game_models import GameWrestlerDB, ManagerClientDB, ManagerDB, PlayerActionDB, PlayerDB, WrestlerIntentDB

WORDS = ("You all came to see Ana. Look at Bram: he took that belt by hiding behind other men, and he remembers "
         "last time. Ana Ortiz never forgot it. In this city, on this night, she takes the title he never earned, "
         "and I will hold the ropes open while she walks out with it.")


@pytest.fixture
def seat(small_api):
    s = small_api.small
    s.fed("apex")
    s.fed("ours", is_npc=False)
    s.wrestler("ana", "apex", salary=2000, popularity=20, stats={"mic_skill": 20})
    s.wrestler("bram", "apex", salary=9000, popularity=90, stats={"mic_skill": 90})
    s.wrestler("cole", "ours", popularity=25)
    s.wrestler("dee", "ours", popularity=30, is_npc=False)
    s.title("belt", "apex", holder="bram")
    s.title("gold", "ours")
    me = agency.create(s.db, s.world, name="Max", catchphrase="Money talks")
    small_api.player("max", manager=me.id)
    small_api.player("boss", fed="ours")
    small_api.player("dee-player", wrestler="dee")
    s.db.commit()
    small_api.me = me.id
    return small_api.as_user("max")


def sign(seat, wid, cut=10):
    db = seat.small.db
    me = db.get(ManagerDB, seat.me)
    c = agency._career(me)
    agency._sign(db, seat.small.world, me, c, db.get(GameWrestlerDB, wid), cut)
    me.career = c
    db.commit()


def go_to(seat, day):
    """One quiet day, only the manager step."""
    seat.small.world.current_game_date = day
    seat.small.db.commit()
    agency.tick(seat.small.db, seat.small.world, day, seat.small.tell)
    seat.small.db.commit()


def test_a_game_can_start_as_a_manager(small_api):
    player = small_api.as_user("new").post("/new-game", {
        "world": {"name": "Mine", "world_config": {"seed": 3}},  # one in thirty worlds has nobody likely
        "player": {"player_type": "manager", "manager_name": "Max Vane",
                   "manager_archetype": "corporate_suit"}}, 201)
    assert player["player_type"] == "manager" and player["manager_id"] and not player["federation_id"]
    page = small_api.get(f"/worlds/{player['world_id']}/my-manager")
    assert page["manager"]["name"] == "Max Vane" and page["clients"] == [] and page["room"] == 2
    found = small_api.get(f"/worlds/{player['world_id']}/my-manager/prospects")
    assert len(found) == 12 and "likely" in {f["odds"] for f in found}


def test_your_name_and_your_price_decide_who_signs(seat):
    odds = {p["name"]: p["odds"] for p in seat.get("/worlds/w/my-manager/prospects")}
    assert odds == {"Ana": "likely", "Cole": "likely", "Dee": "up to them", "Bram": "no chance yet"}
    me = seat.small.db.get(ManagerDB, seat.me)
    ana = seat.small.db.get(GameWrestlerDB, "ana")
    c = agency._career(me)
    assert agency.interest(me, c, ana, 20, 25) < agency.interest(me, c, ana, 20, 10)
    no = seat.post("/worlds/w/my-manager/approach", {"wrestler_id": "bram", "cut": 10})
    assert no["signed"] is False and "big enough" in no["text"]
    assert "Try again in 14 days" in seat.post("/worlds/w/my-manager/approach", {"wrestler_id": "bram", "cut": 10}, 409)["message"]
    seat.post("/worlds/w/my-manager/approach", {"wrestler_id": "ana", "cut": 40}, 422)


def test_a_played_wrestler_answers_for_themselves(seat):
    got = seat.post("/worlds/w/my-manager/approach", {"wrestler_id": "dee", "cut": 15})
    assert got["signed"] is None and got["me"]["waiting"][0]["name"] == "Dee"
    seat.get("/worlds/w/career/dee/manager-offers", 404)
    seat.as_user("dee-player")
    offer = seat.get("/worlds/w/career/dee/manager-offers")[0]
    assert offer["name"] == "Max" and offer["cut"] == 15
    seat.put(f"/worlds/w/career/dee/manager-offers/{offer['manager_id']}", {"yes": True})
    assert [c["name"] for c in seat.as_user("max").get("/worlds/w/my-manager")["clients"]] == ["Dee"]
    seat.as_user("dee-player").delete("/worlds/w/career/dee/manager")
    page = seat.as_user("max").get("/worlds/w/my-manager")
    assert page["clients"] == [] and page["standing"] == agency.START_NAME + agency.LEFT_NAME


def test_talking_for_a_client_once_a_week(seat):
    sign(seat, "ana")
    good = seat.post("/worlds/w/my-manager/talk", {"wrestler_id": "ana", "words": WORDS, "target_wrestler_id": "bram"})
    assert good["quality"] >= 3 and good["popularity"] >= 2 and good["me"]["clients"][0]["talk_in"] == 7
    assert "this week" in seat.post("/worlds/w/my-manager/talk", {"wrestler_id": "ana", "words": "Again"}, 409)["message"]
    assert "client" in seat.post("/worlds/w/my-manager/talk", {"wrestler_id": "cole", "words": "Hi"}, 409)["message"]


def test_a_title_pitch_goes_to_whoever_books(seat):
    sign(seat, "ana")
    sign(seat, "cole")
    ai = seat.post("/worlds/w/my-manager/pitch", {"wrestler_id": "ana"})
    assert ai["granted"] in (True, False) and "Belt" in ai["text"]
    person = seat.post("/worlds/w/my-manager/pitch", {"wrestler_id": "cole"})
    assert person["granted"] is None and "promoter decides" in person["text"]
    ask = seat.small.db.query(WrestlerIntentDB).filter_by(wrestler_id="cole").one()
    assert (ask.status, ask.intent_type, ask.championship_id) == ("pending", "title_shot", "gold")
    seat.post("/worlds/w/my-manager/pitch", {"wrestler_id": "cole"}, 409)


def test_monday_pays_and_a_belt_makes_your_name(seat):
    sign(seat, "ana", cut=20)
    db = seat.small.db
    go_to(seat, "2026-03-09")
    page = seat.get("/worlds/w/my-manager")
    assert page["money"] == agency.START_MONEY + 400 and page["earned"] == 400
    from models.game_models import ChampionshipDB
    db.get(ChampionshipDB, "belt").current_holder_id = "ana"
    go_to(seat, "2026-03-10")
    go_to(seat, "2026-03-11")
    page = seat.get("/worlds/w/my-manager")
    assert page["standing"] == agency.START_NAME + agency.TITLE_NAME and page["clients"][0]["titles"] == ["Belt"]
    assert seat.post("/worlds/w/my-manager/lesson", {"skill": "mic_skill"})["me"]["manager"]["mic_skill"] == 62
    seat.post("/worlds/w/my-manager/lesson", {"skill": "mic_skill"}, 409)


def test_a_miserable_client_walks_and_a_retired_one_is_done(seat, monkeypatch):
    sign(seat, "ana")
    sign(seat, "cole")
    monkeypatch.setattr(agency, "_roll", lambda *_: 1)  # a quarter chance a week, taken at once
    db = seat.small.db
    db.get(GameWrestlerDB, "cole").is_active = False
    for week in range(12):
        db.get(GameWrestlerDB, "ana").morale = 5
        go_to(seat, (date(2026, 3, 9) + timedelta(weeks=week)).isoformat())
    page = seat.get("/worlds/w/my-manager")
    assert page["clients"] == []
    assert any("miserable" in line["text"] for line in page["log"]) and any("retired" in line["text"] for line in page["log"])


def test_nobody_else_runs_your_manager(seat):
    sign(seat, "cole")
    bond = seat.small.db.query(ManagerClientDB).one()
    seat.as_user("boss")
    seat.get("/worlds/w/my-manager", 404)
    seat.delete(f"/manager-bonds/{bond.id}", 403)
    seat.post("/worlds/w/manager-bonds", {"manager_id": seat.me, "client_wrestler_id": "ana"}, 403)
    boss = seat.small.db.query(PlayerDB).filter_by(user_id="boss").one()
    act = PlayerActionDB(world_id="w", player_id=boss.id, action_type="remove_manager", action_data={"bond_id": bond.id})
    with pytest.raises(ValueError, match="Somebody plays that manager"):
        PlayerActionHandler(seat.small.db, seat.small.world, seat.small.log).validate(act)


def test_a_checkpoint_brings_the_manager_back(seat):
    sign(seat, "ana", cut=15)
    db = seat.small.db
    snap = snapshot_service.save_snapshot(db, "w", name="before")
    db.commit()
    seat.delete("/worlds/w/my-manager/clients/ana")
    data = snap.data
    snapshot_service.restore_snapshot(db, data, create_new_world=False)
    page = seat.get("/worlds/w/my-manager")
    assert [(c["name"], c["cut"]) for c in page["clients"]] == [("Ana", 15)]
    me = db.query(PlayerDB).filter_by(user_id="max").one()
    made = snapshot_service.restore_snapshot(db, data, create_new_world=True, branch_player=me)
    branch = seat.get(f"/worlds/{made['world_id']}/my-manager")
    assert [(c["name"], c["cut"]) for c in branch["clients"]] == [("Ana", 15)]
    assert branch["clients"][0]["id"] in {c["id"] for c in branch["clients"]} and branch["manager"]["name"] == "Max"


def test_a_real_day_runs_with_a_manager_in_the_world(seat):
    sign(seat, "ana")
    for _ in range(7):
        WorldTicker(seat.small.db, "w").tick()
    assert seat.get("/worlds/w/my-manager")["earned"] == 200
