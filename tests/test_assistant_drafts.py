"""What the assistant sets up: offers, talks and feuds that wait for a confirm."""

import pytest

from game_service import assistant_drafts, booker_assistant
from models.game_models import ContractRenewalDB, PPVEventDB
from models.social_models import StorylineDB
from models.wrestler_models import WrestlerBackstoryDB
from tests.small_world import TODAY


def _staff(small):
    small.fed("mine", is_npc=False)
    small.wrestler("ada", "mine", 2000, ends="2026-04-01", popularity=70, gender="female")
    small.wrestler("bea", "mine", popularity=68, alignment="heel", gender="female")
    small.wrestler("cal", "mine", popularity=30, morale=20, gender="male")
    small.wrestler("dov", "mine", popularity=62, alignment="heel", gender="male")
    small.add(WrestlerBackstoryDB(wrestler_id="ada", wrestling_motivation="legacy"))
    small.add(ContractRenewalDB(id="talks", world_id="w", contract_id="c-ada", wrestler_id="ada", federation_id="mine",
                                status="open", current_salary=2000, ask_salary=2500, length_weeks=52,
                                deadline="2026-04-01", opened_date=TODAY))
    small.add(PPVEventDB(world_id="w", federation_id="mine", name="Spring Clash", scheduled_date="2026-03-29"))


def _fed(small):
    from models.game_models import GameFederationDB
    return small.db.get(GameFederationDB, "mine")


def _prepare(small, question, named=()):
    return assistant_drafts.prepare(small.db, small.world, _fed(small), question, list(named))


def test_an_offer_they_would_sign(small):
    _staff(small)
    (draft,) = _prepare(small, "Whose contract should I renew?")
    assert draft["body"] == {"renewal_id": "talks", "salary_weekly": 2100, "length_weeks": 52,
                             "clauses": ["title_guarantee"]}
    assert "legacy" in draft["why"] and "2026-04-01" in draft["why"]


def test_a_talk_with_whoever_is_lowest(small):
    _staff(small)
    (draft,) = _prepare(small, "Who is unhappy?")
    assert draft["body"] == {"wrestler_id": "cal", "approach": "listen"}
    assert _prepare(small, "Talk to Bea", ["bea"])[0]["body"]["approach"] == "praise"


def test_a_feud_between_a_hero_and_a_villain_who_can_meet(small):
    _staff(small)
    (draft,) = _prepare(small, "Set up a feud")
    assert draft["body"] == {"kind": "revenge", "protagonist_id": "ada", "antagonist_id": "bea"}
    assert "Spring Clash" in draft["why"] and len(draft["steps"]) == 5
    (underdog,) = _prepare(small, "A feud for Dov and Cal", ["dov", "cal"])
    assert underdog["body"] == {"kind": "underdog", "protagonist_id": "cal", "antagonist_id": "dov"}


def test_a_plain_question_sets_nothing_up(small):
    _staff(small)
    assert _prepare(small, "Why did ratings drop?") == []


def test_asking_changes_nothing_and_old_drafts_expire(small):
    _staff(small)
    entry = booker_assistant.ask(small.db, small.world, _fed(small), "Set up a feud and an offer for Ada")
    small.db.flush()
    assert {d["kind"] for d in entry["drafts"]} == {"offer", "feud"}
    assert "Ready for you to confirm" in entry["answer"]
    assert small.db.query(StorylineDB).count() == 0
    assert small.db.get(ContractRenewalDB, "talks").offers_made in (0, None)
    assert booker_assistant.history(small.db, "w", "mine")[-1]["drafts"]
    small.world.current_game_date = "2026-03-03"
    assert booker_assistant.history(small.db, "w", "mine")[-1]["drafts"] == []


@pytest.mark.parametrize("question,kind", [("Renew Ada", "offer"), ("Who is unhappy?", "talk"), ("Set up a feud", "feud")])
def test_every_draft_goes_through_as_sent(small_api, question, kind):
    _staff(small_api.small)
    small_api.player("me", fed="mine")
    small_api.small.db.commit()
    me = small_api.as_user("me")
    (draft,) = me.post("/federations/mine/assistant", {"question": question})["drafts"]
    assert draft["kind"] == kind
    body = draft["body"]
    if kind == "offer":
        renewal = body.pop("renewal_id")
        assert me.post(f"/renewals/{renewal}/offer", body)["status"] == "signed"
    elif kind == "talk":
        assert me.post("/federations/mine/talks", body)["wrestler_id"] == "cal"
    else:
        assert me.post("/federations/mine/feud-templates", body, 201)["storyline_id"]
        me.post("/federations/mine/feud-templates", {**body, "antagonist_id": "nobody"}, 409)
