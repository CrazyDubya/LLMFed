"""Booker for hire: hired on day one, judged by the owner, sacked, out of work and hired again."""

from datetime import date, timedelta

import pytest

from game_service import booker_service as booker
from game_service import day_health, owner_target_service, world_notes
from game_service.world_service import create_new_game
from game_service.world_ticker import WorldTicker
from models.game_models import GameFederationDB, OwnerTargetDB, PlayerActionDB, PlayerDB, UserDB, WorldDB


@pytest.fixture
def hired(small):
    """You, hired by the smallest of three promotions."""
    for fed, prestige in (("tiny", 25), ("mid", 45), ("big", 80)):
        small.fed(fed, name=fed.title(), prestige=prestige)
    small.add(UserDB(id="you", username="you", email="you@example.test", password_hash="x"))
    small.you = small.add(PlayerDB(id="p-you", user_id="you", world_id="w", player_type="promoter", is_active=True))
    booker.first_job(small.db, small.world, small.you)
    return small


def _career(small):
    return world_notes.load(small.db, "w", booker.KEY)["you"]


def _set(small, **change):
    career = _career(small)
    job = change.pop("job", None)
    career.update(change)
    if job:
        career["job"].update(job)
    world_notes.save(small.db, "w", booker.KEY, {"you": career})


def _quarter(small, met, day="2026-04-01", total=3):
    fed_id = _career(small)["job"]["fed"]
    small.add(OwnerTargetDB(world_id="w", federation_id=fed_id, quarter=f"q{day}", starts_on="2026-01-01", ends_on=booker._after(day, -1),
                            targets={}, status="graded", graded_on=day, results={"targets": {str(n): {"met": n < met} for n in range(total)}}))
    return _day(small, day)


def _day(small, day):
    small.world.current_game_date = day
    out = booker.tick(small.db, small.world, day, small.log, small.tell)
    small.db.flush()
    return out


def test_the_smallest_promotion_hires_you(hired):
    tiny = hired.db.get(GameFederationDB, "tiny")
    assert hired.you.federation_id == "tiny" and tiny.is_npc is False
    seen = booker.view(hired.db, hired.world, "you")["career"]
    assert seen["job"] == {"federation_id": "tiny", "promotion": "Tiny", "since": "2026-03-02", "wage": 500 + 30 * 25, "confidence": 60, "owner": "happy with you"}
    assert seen["openings"] == [] and booker.view(hired.db, hired.world, "somebody")["career"] is None


def test_good_and_bad_quarters_move_the_owner(hired):
    _set(hired, job={"since": "2025-12-01"})
    _quarter(hired, 3)
    assert (_career(hired)["job"]["confidence"], _career(hired)["name"]) == (75, 28)
    _quarter(hired, 1, "2026-07-01")
    assert (_career(hired)["job"]["confidence"], _career(hired)["name"]) == (60, 25)
    hired.db.get(GameFederationDB, "tiny").budget = -5
    _quarter(hired, 2, "2026-10-01")
    assert _career(hired)["job"]["confidence"] == 50


def test_a_quarter_you_only_just_joined_does_not_count(hired):
    _quarter(hired, 0)                               # hired on March 2, 29 days before it ended
    assert _career(hired)["job"]["confidence"] == 60


def test_one_terrible_quarter_is_only_a_warning(hired):
    _set(hired, job={"since": "2025-12-01", "confidence": 40})
    hired.db.get(GameFederationDB, "tiny").budget = -5
    assert _quarter(hired, 0) == [] and _career(hired)["job"] and "losing patience" in hired.private[-1][0]


def test_warned_then_sacked_and_the_promotion_carries_on(hired):
    _set(hired, job={"since": "2025-12-01"})
    hired.add(PlayerActionDB(id="act", world_id="w", player_id="p-you", action_type="release", action_data={}))
    hired.db.get(GameFederationDB, "tiny")
    owner_target_service.current(hired.db, hired.db.get(GameFederationDB, "tiny"), "2026-03-02")
    _quarter(hired, 0)
    assert "losing patience" in hired.private[-1][0] and hired.private[-1][1] == {"player_ids": ["p-you"]}
    assert _quarter(hired, 0, "2026-07-01") == ["Tiny has sacked its booker."]
    assert hired.you.federation_id is None and hired.db.get(GameFederationDB, "tiny").is_npc is True
    assert hired.db.get(PlayerActionDB, "act").status == "failed"
    career = _career(hired)
    assert career["job"] is None and career["past"][0]["why"] == "sacked" and career["name"] == 0
    openings = {o["promotion"]: o for o in booker.view(hired.db, hired.world, "you")["career"]["openings"]}
    assert openings["Tiny"]["barred"] is True and openings["Mid"]["barred"] is False
    with pytest.raises(ValueError, match="less than a year"):
        booker.apply(hired.db, hired.world, "you", "tiny")


def test_somebody_takes_a_chance_in_the_end(hired):
    booker.resign(hired.db, hired.world, "you", hired.log)
    day = date.fromisoformat("2026-03-09")
    for _ in range(12):
        for fed in ("mid", "big"):
            booker.apply(hired.db, hired.world, "you", fed)
        with pytest.raises(ValueError, match="already applied"):
            booker.apply(hired.db, hired.world, "you", "mid")
        _day(hired, day.isoformat())
        if _career(hired)["offers"]:
            break
        assert "went another way" in hired.private[-1][0]
        day += timedelta(days=7)
    offers = booker.view(hired.db, hired.world, "you")["career"]["offers"]
    assert offers[0]["promotion"] == "Mid" and day > date.fromisoformat("2026-03-09")
    booker.accept(hired.db, hired.world, "you", "mid", hired.log)
    assert hired.you.federation_id == "mid" and hired.db.get(GameFederationDB, "mid").is_npc is False
    with pytest.raises(ValueError, match="isn't open"):
        booker.accept(hired.db, hired.world, "you", "big", hired.log)


def test_a_bigger_promotion_comes_calling(hired, monkeypatch):
    monkeypatch.setattr(booker, "POACH_ODDS", 1)
    _set(hired, name=60)
    _day(hired, "2026-03-09")
    assert [o["promotion"] for o in booker.view(hired.db, hired.world, "you")["career"]["offers"]] == ["Mid"]  # not Big: that takes 90
    assert _career(hired)["purse"] == 1250 and hired.db.get(GameFederationDB, "tiny").budget == 500_000 - 1250
    booker.accept(hired.db, hired.world, "you", "mid", hired.log)
    assert hired.db.get(GameFederationDB, "tiny").is_npc is True and _career(hired)["past"][0]["why"] == "left"
    _day(hired, "2026-03-16")
    assert _career(hired)["job"]["fed"] == "mid"


def test_coming_back_in_the_same_quarter_reopens_the_targets(hired):
    tiny = hired.db.get(GameFederationDB, "tiny")
    row = owner_target_service.current(hired.db, tiny, "2026-03-02")
    booker.resign(hired.db, hired.world, "you", hired.log)
    assert row.status == "left"
    tiny.budget = 7
    _set(hired, offers=[{"fed": "tiny", "wage": 900, "until": "2026-03-20"}])
    booker.accept(hired.db, hired.world, "you", "tiny", hired.log)
    assert row.status == "open" and row.start_budget == 7 and _career(hired)["job"]["wage"] == 900


def test_a_real_world_runs_on_while_you_look_for_work(small):
    small.add(UserDB(id="you", username="you", email="you@example.test", password_hash="x"))
    small.db.commit()
    player = create_new_game(small.db, "you", {"name": "Hired", "world_config": {"seed": 4}}, {"player_type": "promoter", "hired": True})
    world = small.db.get(WorldDB, player.world_id)
    feds = small.db.query(GameFederationDB).filter_by(world_id=world.id).all()
    mine = small.db.get(GameFederationDB, player.federation_id)
    assert mine.prestige == min(f.prestige for f in feds) and sum(not f.is_npc for f in feds) == 1
    WorldTicker(small.db, world.id).tick(3)
    booker.resign(small.db, world, "you", small.log)
    small.db.commit()
    WorldTicker(small.db, world.id).tick(8)
    small.db.refresh(world)
    assert day_health.recent(small.db, world, days=60) == [] and all(f.is_npc for f in feds)


def test_over_the_routes(small_api):
    small = small_api.small
    small.fed("tiny", prestige=20)
    small.fed("own", is_npc=False)
    you = small_api.player("you", fed=None, wrestler=None)
    you.player_type = "promoter"
    small_api.player("owner", fed="own")
    booker.first_job(small.db, small.world, you)
    small.db.commit()
    small_api.as_user("you")
    assert small_api.get("/worlds/w/booker")["career"]["job"]["promotion"] == "Tiny"
    small_api.post("/worlds/w/booker/apply", {"federation_id": "tiny"}, status=409)
    assert small_api.post("/worlds/w/booker/resign")["career"]["openings"][0]["promotion"] == "Tiny"
    assert small_api.post("/worlds/w/booker/apply", {"federation_id": "tiny"})["career"]["openings"][0]["applied"] is True
    small_api.post("/worlds/w/booker/apply", {"federation_id": "own"}, status=409)
    small_api.as_user("owner")
    assert small_api.get("/worlds/w/booker")["career"] is None
    small_api.post("/worlds/w/booker/resign", status=409)
    small_api.as_user("nobody").get("/worlds/w/booker", status=404)
