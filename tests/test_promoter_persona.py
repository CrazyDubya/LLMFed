"""Your own promoter persona: how rivals, wrestlers and the press take what you say."""

import pytest

from game_service import ai_deal_service, backstage_talk_service, press_service, rival_service
from game_service import promoter_persona_service as personas
from models.game_models import GameFederationDB, ReporterDB, RivalPromoterDB, RivalStandingDB


@pytest.fixture
def fed(small):
    small.fed("nxt")
    return small.fed("raw", is_npc=False, momentum=50)


def _decide(small, fed, style, approach, regard=0, persona=None):
    fed.ai_personality = {}
    if persona:
        personas.set_persona(fed, "2026-03-02", persona)
    person = RivalPromoterDB(style=style, name="Rex")
    standing = RivalStandingDB(regard=regard, grudges=[{"date": "2025-01-01", "reason": "x", "weight": 1}])
    return rival_service._decide(small.db, small.world, person, standing, approach, "2026-03-02", fed)[:2]


def test_no_persona_changes_nothing(small, fed):
    for style in rival_service.STYLES:
        assert _decide(small, fed, style, "respect")[1] == rival_service.REGARD["respect"][style]
    ace = small.wrestler("ace", "raw", age=40)
    assert personas.talk_shift(fed, ace, "praise") == 0 == personas.press_shift(fed, "deny")
    assert personas.deal_margin(fed) == 0


@pytest.mark.parametrize("persona,style,approach,change", [
    ("old_school", "old_school", "respect", 4), ("upstart", "old_school", "respect", -3),
    ("upstart", "upstart", "respect", 3), ("showman", "shark", "trash_talk", 3), ("old_school", "shark", "trash_talk", -4),
    ("shark", "showman", "truce", -4), ("showman", "upstart", "apologize", -3), ("shark", "shark", "respect", 2),
])
def test_rivals_weigh_who_is_talking(small, fed, persona, style, approach, change):
    before, after = _decide(small, fed, style, approach), _decide(small, fed, style, approach, persona=persona)
    assert after[1] - before[1] == change and after[0] == before[0]


def test_an_upstart_can_dare_old_school_and_trash_talk_never_helps(small, fed):
    assert _decide(small, fed, "old_school", "challenge")[0] == "challenge_refused"
    assert _decide(small, fed, "old_school", "challenge", persona="upstart")[0] == "challenge_taken"
    assert _decide(small, fed, "showman", "trash_talk", persona="showman") == ("fired_back", -1)


def test_talks_backstage_land_differently(small, fed):
    kid, vet = small.wrestler("kid", "raw", age=22), small.wrestler("vet", "raw", age=39)
    personas.set_persona(fed, "2026-03-02", "upstart")
    first = backstage_talk_service.talk(small.db, fed, kid, "praise", "2026-03-02")
    second = backstage_talk_service.talk(small.db, fed, vet, "praise", "2026-03-02")
    assert (first.morale_change, second.morale_change) == (backstage_talk_service.MORALE["pleased"] + 2,
                                                           backstage_talk_service.MORALE["pleased"] - 1)


def test_the_press_treats_each_kind_its_own_way(small, fed):
    writer = small.add(ReporterDB(id="r", key="pat", world_id="w", name="Pat", style="insider", outlet="x"))
    heckle = {"id": "heckle", "reporter_id": "r"}
    press_service._apply(small.db, small.world, fed, heckle, "fire_back")
    assert (fed.momentum, writer.attitude["raw"]) == (52, -15)
    personas.set_persona(fed, "2026-03-02", "showman", "  Big   Al ")
    assert "Momentum +4" in press_service._apply(small.db, small.world, fed, heckle, "fire_back")
    assert press_service._boss(small.db, fed) == "Big Al, the RAW boss,"


def test_sharks_get_a_better_price(small, fed):
    before = ai_deal_service._want("old_school", 0, fed)
    personas.set_persona(fed, "2026-03-02", "shark")
    assert ai_deal_service._want("old_school", 0, fed) == pytest.approx(before - 0.03)
    assert ai_deal_service._want("old_school", 100, fed) == 0   # never below an even deal


def test_a_reputation_lasts_a_season_but_the_name_can_change(small_api):
    small = small_api.small
    small.fed("raw", is_npc=False, ai_personality={"booking_style": "hardcore"})
    small.fed("nxt")
    small.add(RivalPromoterDB(world_id="w", federation_id="nxt", name="Rex Gold", style="shark", catchphrase="x",
                              respects="x", despises="x"))
    small_api.player("me", fed="raw")
    small.db.commit()
    url = "/federations/raw/persona"
    assert small_api.as_user("me").get(url)["style"] is None
    view = small_api.put(url, {"style": "shark", "name": "Al"})
    assert view["can_change_from"] == "2026-05-31" and view["like_minded"] == ["Rex Gold"]
    small_api.put(url, {"style": "showman"}, 409)
    assert small_api.put(url, {"style": "shark", "name": "Big Al"})["name"] == "Big Al"
    small_api.put(url, {"style": "wizard"}, 422)
    small.world.current_game_date = "2026-05-31"
    small.db.commit()
    assert small_api.put(url, {"style": "showman"})["name"] == "Big Al"
    small.db.expire_all()
    assert small.db.get(GameFederationDB, "raw").ai_personality["booking_style"] == "hardcore"
