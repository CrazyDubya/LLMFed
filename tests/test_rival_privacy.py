"""What one promoter in a shared world can't learn about, or do to, another's promotion."""

import re

import pytest

from game_service import sealed_bid_service, world_notes
from game_service.eras import runs as era_runs
from models.game_models import (
    BackstageIncidentDB, BackstageTalkDB, BookingVisionDB, BotSeatDB, ContractDB, ContractRenewalDB, FranchiseDecisionDB,
    FranchiseGuidanceDB, FranchiseOrderDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, LifeEventDB, MatchDB,
    OwnerTargetDB, PlayerDB, PromoterDealDB, PromotionPactDB, WorldDB, WrestlerIntentDB,
)
from tests.test_route_protection import OWNER, OWNER_ORDER, SPECTATOR_READS, _call, _request, world  # noqa: F401

# Reads that answer any player in the world: the world's own pages, or the caller's own promotion.
SHARED_PAGES = re.compile(
    r"/game/worlds/\{world_id\}(/.*)?|/game/snapshots(/tape|/compare)?"
    r"|/game/analytics/world/\{world_id\}/(head-to-head|leaderboard|match-quality|summary|wrestler/\{wrestler_id\})"
    r"|/game/championships/\{championship_id\}/history"
    r"|/game/federations/\{federation_id\}(/(championships|identity|rankings|referees|roster|shows|tag-rankings))?"
    r"|/game/matches/\{match_id\}(/(booth|my-stars|play-by-play))?"  # a match everybody saw, called or rated by the caller
    r"|/game/shows/\{show_id\}/card"
    r"|/game/wrestlers/\{wrestler_id\}(/(follow|manager|moves|page|stable))?"
    r"|/worlds/\{world_id\}/(ppv-calendar|shows)")


@pytest.fixture(scope="module")
def rival(world):  # noqa: F811
    """The bot seat the route sweep adds: a second promoter in the owner's world."""
    with world.sessions.begin() as db:
        db.get(WorldDB, world.ids["world_id"]).is_multiplayer = True
        return db.query(BotSeatDB).filter_by(world_id=world.ids["world_id"]).first().user_id


READS = [r for r in OWNER_ORDER if r[0] == "GET" and r not in SPECTATOR_READS and not SHARED_PAGES.fullmatch(r[1])]


@pytest.mark.parametrize("method,path", READS, ids=[p for _, p in READS])
def test_a_rivals_private_pages_stay_shut(world, rival, method, path):  # noqa: F811
    assert _call(world, rival, method, path).status_code in (403, 404)


# Moves on something that belongs to one promotion: another promoter's id must be refused.
OWNED = re.compile(r"/game/(federations/\{federation_id\}|shows/\{show_id\}|intents|renewals|deals|incidents|stables"
                   r"|storylines|vignettes|manager-bonds)/.*|/worlds/\{world_id\}/federations/.*"
                   r"|/game/worlds/\{world_id\}/federations/.*|/game/(stables|storylines|vignettes)/\{\w+\}"
                   r"|/game/life-events/.*|/game/wrestlers/\{wrestler_id\}/moves")
WRITES = [r for r in OWNER_ORDER if r[0] != "GET" and OWNED.fullmatch(r[1])]


@pytest.mark.parametrize("method,path", WRITES, ids=[f"{m} {p}" for m, p in WRITES])
def test_a_rival_cant_touch_what_isnt_theirs(world, rival, method, path):  # noqa: F811
    assert _call(world, rival, method, path).status_code in (403, 404)


def test_a_planned_finish_is_the_bookers_secret(world, rival):  # noqa: F811
    ids = world.ids
    a, b = ids["wrestlers"][2:4]
    show = world.ok(world.as_user(OWNER).post(f"/game/federations/{ids['federation_id']}/shows",
                                              json={"name": "Secret Finish", "game_date": ids["later"]}), 201)
    world.ok(world.as_user(OWNER).post(f"/game/shows/{show['id']}/matches", json={
        "participant_ids": [a, b], "planned_winner_id": b}), 201)
    # The card names the match to everyone; the finish stays with the booker.
    card = world.ok(world.as_user(rival).get(f"/game/shows/{show['id']}/card"))
    match_id = card["segments"][0]["match_id"]
    assert world.ok(world.as_user(OWNER).get(f"/game/matches/{match_id}"))["winner_id"] == b
    seen = world.ok(world.as_user(rival).get(f"/game/matches/{match_id}"))
    assert seen["winner_id"] is None and seen["finish_type"] is None
    with world.sessions.begin() as db:
        db.get(MatchDB, match_id).is_completed = True
    assert world.ok(world.as_user(rival).get(f"/game/matches/{match_id}"))["winner_id"] == b


def test_an_owners_verdict_stays_with_its_promotion(world, rival):  # noqa: F811
    ids = world.ids
    with world.sessions.begin() as db:
        name = db.get(GameFederationDB, ids["federation_id"]).name
        db.add(GameNarrativeLogDB(world_id=ids["world_id"], game_date=ids["today"], tick=1,
                                  event_type="owner_targets", description=f"{name}: The board is unhappy.",
                                  importance=7, involved_entities=[ids["federation_id"]]))
    url = f"/game/worlds/{ids['world_id']}/narrative"
    assert "The board is unhappy." in world.as_user(OWNER).get(url).text
    assert "The board is unhappy." not in world.as_user(rival).get(url).text


def test_promos_are_for_your_own_wrestlers_once_a_day(world, rival):  # noqa: F811
    ids = world.ids
    url = f"/game/worlds/{ids['world_id']}/promos"
    theirs = ids["wrestlers"][3]
    with world.sessions() as db:
        before = db.get(GameWrestlerDB, theirs).popularity
    assert world.as_user(rival).post(url, json={"wrestler_id": theirs}).status_code == 403
    with world.sessions() as db:
        assert db.get(GameWrestlerDB, theirs).popularity == before
        assert db.query(PlayerDB).filter_by(user_id=rival).one().federation_id != ids["federation_id"]
        assert db.query(ContractDB).filter_by(wrestler_id=theirs, status="active").one().federation_id \
            == ids["federation_id"]
    assert world.as_user(OWNER).post(url, json={"wrestler_id": theirs}).status_code == 201
    again = world.as_user(OWNER).post(url, json={"wrestler_id": theirs, "player_content": "One more thing."})
    assert again.status_code == 409


# ---------------------------------------------------------------------------
# A crawl: plant marked secrets in one promotion, then read every page there is as its rival
# ---------------------------------------------------------------------------

MARK = "zq-secret"
AMOUNTS = {"budget": 123454321.0, "an ask": 7531.25, "a sealed bid": 8642.75, "a pact's price": 97531, "a deal's cash": 86413,
           "the cash to keep": 753159.0}


def _plant(world, rival):  # noqa: F811
    """One of everything a promoter keeps to themselves, each findable in a page's text."""
    ids = world.ids
    wid, fid = ids["world_id"], ids["federation_id"]
    with world.sessions.begin() as db:
        third = db.query(GameFederationDB).filter(
            GameFederationDB.world_id == wid, GameFederationDB.is_npc.is_(True), GameFederationDB.id != fid).first().id
        db.get(GameFederationDB, fid).budget = AMOUNTS["budget"]
        renewal = db.get(ContractRenewalDB, ids["renewal_id"])
        renewal.ask_salary, renewal.agent_line = AMOUNTS["an ask"], f"{MARK} agent"
        db.query(PromoterDealDB).filter_by(world_id=wid, proposer_federation_id=fid).update({"terms": {
            "give_wrestler_ids": [], "get_wrestler_ids": [], "cash": AMOUNTS["a deal's cash"], "salaries": {}}})
        db.query(PromotionPactDB).filter_by(world_id=wid, proposer_federation_id=fid).delete()
        db.add(PromotionPactDB(world_id=wid, kind="no_poach", status="active", proposer_federation_id=fid,
                               partner_federation_id=third, terms={"price": AMOUNTS["a pact's price"]},
                               proposed_on=ids["today"], respond_by=ids["today"], starts_on=ids["today"],
                               ends_on=ids["later"]))
        db.query(BookingVisionDB).filter_by(federation_id=fid).delete()
        db.add(BookingVisionDB(world_id=wid, federation_id=fid, push_tiers={"main_event": [ids["wrestlers"][0]]}, title_pipelines={}, planned_storylines=[],
                               trajectories={ids["wrestlers"][0]: {"direction": "up", "notes": f"{MARK} plan"}}))
        db.query(FranchiseGuidanceDB).filter_by(federation_id=fid).delete()
        db.add_all([
            FranchiseGuidanceDB(world_id=wid, federation_id=fid, mode="on", guidance={"limits": {"cash_floor": AMOUNTS["the cash to keep"]}}),
            FranchiseOrderDB(world_id=wid, federation_id=fid, position=2, move="open_school", params={},
                             due_when={"type": "cash_over", "amount": 9e9}, last_note=f"{MARK} order", created_on=ids["today"]),
            FranchiseDecisionDB(world_id=wid, federation_id=fid, tick=2, game_date=ids["today"], kind="culture",
                                status="done", headline=f"{MARK} decision", weight=5),
            BackstageIncidentDB(world_id=wid, federation_id=fid, kind="fight", wrestler_id=ids["wrestlers"][0],
                                other_id=ids["wrestlers"][1], occurred_on=ids["today"], summary=f"{MARK} trouble"),
            LifeEventDB(world_id=wid, wrestler_id=ids["wrestlers"][0], game_date=ids["today"], event_type="divorce",
                        description=f"{MARK} life", severity=8, is_public=False),
            WrestlerIntentDB(world_id=wid, federation_id=fid, wrestler_id=ids["wrestlers"][1], intent_type="raise",
                             payload={"note": f"{MARK} request"}, created_date=ids["today"],
                             resolution_note=f"{MARK} request"),
            BackstageTalkDB(world_id=wid, federation_id=fid, wrestler_id=ids["wrestlers"][1], talk_date=ids["today"],
                            approach="promise_match", words=f"{MARK} promise", reply=f"{MARK} reply", outcome="warm",
                            promise_kind="match", promise_deadline=ids["later"], promise_status="open"),
            OwnerTargetDB(world_id=wid, federation_id=fid, quarter="1999-Q1", starts_on="1999-01-01", ends_on="1999-03-31",
                          targets={}, status="graded", verdict=f"{MARK} verdict", graded_on="1999-03-31"),
        ])
        star = db.get(GameWrestlerDB, ids["wrestlers"][7])
        world_notes.save(db, wid, sealed_bid_service.KEY, {"past": [], "open": {star.id: {
            "name": star.name, "opened": ids["today"], "night": ids["later"], "from": fid, "worth": 9000,
            "bids": {fid: {"salary": AMOUNTS["a sealed bid"], "weeks": 52}}}}})
        run = era_runs.create(db, db.get(WorldDB, wid), OWNER, 1)
        heir = era_runs.view(db, run, OWNER)["mine"]["heirs"][0]["name"]
        era_runs.write_estate(db, run, OWNER, {"heir": heir, "words": f"{MARK} will"},
                              {"text": f"{MARK} note"})
        ids["run_id"] = run.id
        return db.query(PlayerDB).filter_by(user_id=rival).one().federation_id


def test_no_page_anywhere_shows_a_rivals_secrets(world, rival):  # noqa: F811
    own = _plant(world, rival)
    words = ("agent plan order decision trouble life request promise reply verdict will note").split()
    marks = {**{f"{MARK} {w}": f"the {w}" for w in words}, **{str(v).removesuffix(".0"): k for k, v in AMOUNTS.items()},
             **{f"{v:,.0f}": k for k, v in AMOUNTS.items()}}

    def crawl(user, ids):
        found = {}
        for method, path in OWNER_ORDER:
            if method == "GET":
                url, params, _ = _request(method, path, ids)
                text = world.as_user(user).get(url, params=params).text
                for mark, what in marks.items():
                    if mark in text:
                        found.setdefault(what, set()).add(path)
        return found

    # The owner finds them all, so the marks are where a page would show them.
    assert set(marks.values()) - set(crawl(OWNER, world.ids)) == set()
    assert crawl(rival, world.ids) == {}
    assert crawl(rival, {**world.ids, "federation_id": own}) == {}
