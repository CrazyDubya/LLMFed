"""A promoter's answer to what happens in their wrestlers' own lives."""

import pytest

from game_service import life_event_service as life
from game_service.persona_service import LIFE_EVENT_POOL
from models.game_models import GameFederationDB, LifeEventDB, PlayerDB, UserDB, WrestlerBackstoryDB


@pytest.fixture
def home(small):
    small.fed("mine", is_npc=False, budget=20_000)
    small.fed("ai")
    small.wrestler("ace", "mine", salary=3000, morale=50)
    small.wrestler("bo", "ai", morale=50)
    small.add(WrestlerBackstoryDB(wrestler_id="ace", personal_life_stability=50, personal_struggles=["divorce"],
                                  origin_story=""))
    small.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    small.add(PlayerDB(user_id="u", world_id="w", player_type="promoter", federation_id="mine"))
    return small


def _event(small, kind="divorce", who="ace", day="2026-03-02", **kw):
    pool = LIFE_EVENT_POOL[kind]
    return small.add(LifeEventDB(
        id=kw.pop("id", kind), wrestler_id=who, world_id="w", game_date=day, event_type=kind,
        description=pool["description"].format(name=who.title()), severity=pool["severity"],
        morale_impact=pool["morale"], is_public=True, storyline_potential=pool["storyline_pot"], is_active=True, **kw))


def _who(small, wid="ace"):
    from models.game_models import GameWrestlerDB
    return small.db.get(GameWrestlerDB, wid)


def test_the_right_answer_takes_the_weight_off(home):
    event = _event(home)
    life.respond(home.db, event, "time_off", "2026-03-02")
    ace = _who(home)
    assert ace.morale == 60 and not event.is_active
    assert ace.is_injured and ace.injury["plan"] == "time_off" and ace.injury_return_date == "2026-03-16"
    story = home.db.query(WrestlerBackstoryDB).one()
    assert story.personal_life_stability == 58 and story.personal_struggles == []
    assert event.outcome == "Ace is home for two weeks, back on 2026-03-16. It was what they needed."


def test_another_kindness_counts_a_little_and_the_hard_time_goes_on(home):
    event = _event(home)
    life.respond(home.db, event, "money", "2026-03-02")
    assert _who(home).morale == 53 and event.is_active
    assert home.db.get(GameFederationDB, "mine").budget == 14_000


def test_privacy_keeps_it_out_of_the_news_and_off_tv(home):
    event = _event(home, "public_controversy")
    life.respond(home.db, event, "privacy", "2026-03-02")
    assert not event.is_public and not event.storyline_potential and not event.is_active


def test_good_news_stays_good_news(home):
    event = _event(home, "child_born")
    life.respond(home.db, event, "time_off", "2026-03-02")
    assert event.is_active and _who(home).morale == 60


@pytest.mark.parametrize("prepare,response,message", [
    (lambda h: setattr(_who(h), "is_injured", True), "time_off", "already out"),
    (lambda h: setattr(h.db.get(GameFederationDB, "mine"), "budget", 100), "help", "can't cover"),
    (lambda h: None, "flowers", "Answer with one of"),
])
def test_answers_that_cant_be_given(home, prepare, response, message):
    event = _event(home)
    prepare(home)
    with pytest.raises(life.LifeEventError, match=message):
        life.respond(home.db, event, response, "2026-03-02")
    assert event.response is None and _who(home).morale == 50


def test_you_hear_about_it_and_silence_is_noticed(home):
    _event(home)
    _event(home, "marriage", id="wed")
    _event(home, "divorce", who="bo", id="other")  # an AI promotion's business
    _event(home, "relationship_start", id="small")  # not something the boss needs to answer
    life.tick(home.db, home.world, "2026-03-02", home.tell)
    assert [text for text, _ in home.private] == [
        "[ROSTER] Ace is going through a divorce. You can answer it under Talent.",
        "[ROSTER] Ace got married in a private ceremony. You can answer it under Talent."]
    home.private.clear()
    life.tick(home.db, home.world, "2026-03-11", home.tell)
    assert home.private == [] and _who(home).morale == 50
    life.tick(home.db, home.world, "2026-03-12", home.tell)
    assert _who(home).morale == 46  # the divorce, not the wedding
    assert [text for text, _ in home.private] == ["[ROSTER] Ace never heard from you about it."]
    assert _who(home, "bo").morale == 50


def test_the_promoter_answers_over_the_api_once(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False, budget=20_000)
    small.wrestler("ace", "mine", salary=3000, morale=50)
    small_api.player("boss", fed="mine")
    _event(small)
    small.db.commit()
    small_api.as_user("stranger").get("/federations/mine/life-events", 403)
    small_api.post("/life-events/divorce/respond", {"response": "help"}, 403)
    page = small_api.as_user("boss").get("/federations/mine/life-events")
    assert page["waiting"][0]["answer_by"] == "2026-03-12" and page["waiting"][0]["money_cost"] == 6000
    after = small_api.post("/life-events/divorce/respond", {"response": "privacy"})
    assert after["waiting"] == [] and "what they needed" in after["recent"][0]["outcome"]
    small_api.post("/life-events/divorce/respond", {"response": "money"}, 409)
    small_api.post("/life-events/nope/respond", {"response": "money"}, 404)
