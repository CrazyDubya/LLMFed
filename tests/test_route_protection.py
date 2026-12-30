"""Every world-scoped route turns away a player who isn't in that world.

This walks the app's own route table, so a new route is covered as soon as it
exists: it must refuse an outsider (401, 403 or 404), or be listed below with
the reason it is open. Each route is also called by the world's own promoter
with the same ids and body; that call must not come back "not found" or
"invalid", which shows the outsider's refusal is about access and not about a
bad id or a malformed request.

The outsider is a real logged-in player with a world of their own. Worlds are
seeded once per module; the promoter's destructive calls run last.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs
from game_service.eras import runs as era_runs
from game_service.intent_service import create_intent
from models.federation_models import ContractRenewalDB
from models.core_models import UserDB, WorldSpectatorDB
from models.db_models import Base
from models.franchise_models import FranchiseDecisionDB, FranchiseOrderDB, SeasonSkipDB
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, PlayerActionDB, PromoterDealDB,
    PromotionPactDB,
    MentorshipDB, TagTeamDB, WorldDB,
)

OWNER, OUTSIDER = "owner-user", "outsider-user"
REFUSED = {401, 403, 404}

# Routes an outsider may use on purpose, with why. (Joining a world needs the
# host's invite code, so POST /game/players refuses an outsider like any other.)
OPEN_ON_PURPOSE: Dict[Tuple[str, str], str] = {}

# Reads any signed-in player may watch, like a spectator, whatever world they're in.
# Older tests rely on this (test_world_write_access.py::test_outsider_can_read_world).
# A world's private reads (federation money and health, AI settings and spend, the
# scouting shortlist, audience) are for its own players and are not listed here.
SPECTATOR_READS = {
    ("GET", "/game/worlds/{world_id}/promotion-war"),
    ("GET", "/game/worlds/{world_id}/monthly-summary"),  # public results, title changes and signings
    ("GET", "/game/analytics/world/{world_id}/head-to-head"),
    ("GET", "/game/analytics/world/{world_id}/leaderboard"),
    ("GET", "/game/analytics/world/{world_id}/match-quality"),
    ("GET", "/game/analytics/world/{world_id}/summary"),
    ("GET", "/game/analytics/world/{world_id}/wrestler/{wrestler_id}"),
    ("GET", "/game/championships/{championship_id}/history"),
    ("GET", "/game/championships/{championship_id}/lineage"),  # history across unifications
    ("GET", "/game/championships/{championship_id}/page"),
    ("GET", "/game/federations/{federation_id}"),
    ("GET", "/game/federations/{federation_id}/championships"),
    ("GET", "/game/federations/{federation_id}/championships/retired"),  # retired titles, like title histories
    ("GET", "/game/federations/{federation_id}/roster"),
    ("GET", "/game/federations/{federation_id}/form"),  # public results beside the roster
    ("GET", "/game/federations/{federation_id}/shows"),
    ("GET", "/game/matches/{match_id}"),
    ("GET", "/game/matches/{match_id}/play-by-play"),
    ("GET", "/game/shows/{show_id}/card"),
    ("GET", "/game/shows/{show_id}/results"),  # the matches above, all of a show at once
    ("GET", "/game/shows/{show_id}/page"),
    ("GET", "/game/shows/{show_id}/results-sheet"),  # the show page written out as text
    ("GET", "/game/stables/{stable_id}"),
    ("GET", "/game/storylines/{storyline_id}/story"),
    ("GET", "/game/worlds/{world_id}"),
    ("GET", "/game/worlds/{world_id}/federations"),
    ("GET", "/game/worlds/{world_id}/federations/{federation_id}/tournaments"),
    ("GET", "/game/worlds/{world_id}/federations/{federation_id}/tournaments/crowns"),
    ("GET", "/game/worlds/{world_id}/federations/{federation_id}/tournaments/{tournament_id}"),
    ("GET", "/game/worlds/{world_id}/free-agents"),
    ("GET", "/game/worlds/{world_id}/manager-bonds"),
    ("GET", "/game/worlds/{world_id}/managers"),
    ("GET", "/game/worlds/{world_id}/narrative"),
    ("GET", "/game/worlds/{world_id}/news"),
    ("GET", "/game/worlds/{world_id}/social"),
    ("GET", "/game/worlds/{world_id}/stables"),
    ("GET", "/game/worlds/{world_id}/storylines"),
    ("GET", "/game/worlds/{world_id}/wrestlers"),
    ("GET", "/game/wrestlers/{wrestler_id}"),
    ("GET", "/game/wrestlers/{wrestler_id}/manager"),
    ("GET", "/game/wrestlers/{wrestler_id}/stable"),
    ("GET", "/worlds/{world_id}/ppv-calendar"),
    ("GET", "/worlds/{world_id}/shows"),
}

# Spectator reads that show a federation, with its money left out for outsiders.
FEDERATION_MONEY = ("budget", "weekly_revenue", "weekly_expenses", "tv_deal_value")
SHOWS_FEDERATIONS = {
    ("GET", "/game/federations/{federation_id}"),
    ("GET", "/game/worlds/{world_id}/federations"),
}

# Routes that belong to a wrestler player, so the promoter seeded here is rightly refused too.
NOT_FOR_A_PROMOTER: Dict[Tuple[str, str], str] = {
    ("GET", "/game/wrestlers/{wrestler_id}/goals"): "A wrestler player's own career goals.",
    ("GET", "/game/worlds/{world_id}/wrestlers/{wrestler_id}/hub"): "Only the player who is this wrestler; tests/test_wrestler_hub_routes.py covers it.",
    ("GET", "/game/bot/me"): "A bot seat's own view; tests/test_bot_seats.py covers it.",
    ("GET", "/game/worlds/{world_id}/my-manager"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("GET", "/game/worlds/{world_id}/my-manager/prospects"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("POST", "/game/worlds/{world_id}/my-manager/approach"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("POST", "/game/worlds/{world_id}/my-manager/talk"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("POST", "/game/worlds/{world_id}/my-manager/pitch"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("POST", "/game/worlds/{world_id}/my-manager/lesson"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("DELETE", "/game/worlds/{world_id}/my-manager/clients/{wrestler_id}"): "Only a player who is a manager; tests/test_play_as_manager.py covers it.",
    ("GET", "/game/worlds/{world_id}/career/{wrestler_id}/manager-offers"): "Only the player who is this wrestler; tests/test_play_as_manager.py covers it.",
    ("PUT", "/game/worlds/{world_id}/career/{wrestler_id}/manager-offers/{manager_id}"): "Only the player who is this wrestler; tests/test_play_as_manager.py covers it.",
    ("DELETE", "/game/worlds/{world_id}/career/{wrestler_id}/manager"): "Only the player who is this wrestler; tests/test_play_as_manager.py covers it.",
    ("GET", "/game/worlds/{world_id}/career/{wrestler_id}"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/pitch"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("PUT", "/game/worlds/{world_id}/career/{wrestler_id}/agent"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/work-hurt"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("DELETE", "/game/worlds/{world_id}/career/{wrestler_id}/work-hurt"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/gigs"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/posts"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/farewell"): "Only the player who is this wrestler; tests/test_career.py covers it.",
    ("GET", "/game/worlds/{world_id}/career/{wrestler_id}/booker"): "Only the player who is this wrestler; tests/test_booker_talks.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/booker"): "Only the player who is this wrestler; tests/test_booker_talks.py covers it.",
    ("GET", "/game/worlds/{world_id}/career/{wrestler_id}/match"): "Only the player who is this wrestler; tests/test_play_match.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/match"): "Only the player who is this wrestler; tests/test_play_match.py covers it.",
    ("GET", "/game/worlds/{world_id}/career/{wrestler_id}/team"): "Only the player who is this wrestler; tests/test_player_team.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/team"): "Only the player who is this wrestler; tests/test_player_team.py covers it.",
    ("DELETE", "/game/worlds/{world_id}/career/{wrestler_id}/team"): "Only the player who is this wrestler; tests/test_player_team.py covers it.",
    ("POST", "/game/worlds/{world_id}/career/{wrestler_id}/team/train"): "Only the player who is this wrestler; tests/test_player_team.py covers it.",
    ("PUT", "/game/worlds/{world_id}/career/{wrestler_id}/team/offers/{team_offer_id}"): "Only the player who is this wrestler; tests/test_player_team.py covers it.",
}

# Routes that take no world, federation or game entity, so "outsider" means
# nothing for them. Legacy agent-simulator routes outside /game are here too.
# /game/invites/{code} is reached by an invite code, which is the secret itself:
# anyone holding a host's link may see which world it opens (test_world_invites.py).
# /game/notifications/* is each signed-in person's own alerts inbox, never another
# world's or person's; tests/test_notifications.py checks one person can't read another's.
# /game/puzzle is each signed-in person's own daily puzzle; its board lists only people who share a
# world with them (tests/test_puzzle.py::test_a_streak_and_strangers).
NOT_WORLD_SCOPED = re.compile(
    r"^(/$|/health|/metrics|/match-profiles|/api/tags|/agents|/engine|/federations|/prompter"
    r"|/scheduler/(start|stop|status|interval)$"
    r"|/game/auth/|/game/analytics/llm-usage$|/game/new-game$|/game/worlds$|/game/watching$|/game/invites/"
    r"|/game/scenarios$|/game/notifications|/game/puzzle$)"
)


def _routes() -> List[Tuple[str, str]]:
    spec = app.openapi()
    out = []
    for path, ops in spec["paths"].items():
        if NOT_WORLD_SCOPED.match(path):
            continue
        for method in ops:
            out.append((method.upper(), path))
    return sorted(out)


ROUTES = _routes()
# The promoter's calls that destroy or replace what later calls use run last
# (retiring a title would leave later title routes with nothing to find).
OWNER_ORDER = sorted(ROUTES, key=lambda r: (r[0] == "DELETE", r[1].endswith(("/restore", "/retire", "/disband")), r))


# ---------------------------------------------------------------------------
# One seeded world, its promoter, and an outsider with a world of their own
# ---------------------------------------------------------------------------

class World:
    def __init__(self, client: TestClient, sessions, who: Dict[str, str]):
        self.client, self.sessions, self.who = client, sessions, who
        self.ids: Dict[str, str] = {}

    def as_user(self, user_id: str):
        self.who["id"] = user_id
        return self.client

    def ok(self, response, *codes):
        assert response.status_code in (codes or (200, 201)), response.text
        return response.json() if response.content else None


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    # A file, so each session has its own connection as in the real app. In memory they'd share one,
    # and a request closing its session would undo half of a day that's advancing in the background.
    path = tmp_path_factory.mktemp("routes") / "worlds.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 60})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (OWNER, OUTSIDER):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": OWNER}
    app.dependency_overrides[get_db_sync] = get_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id=who["id"])
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            w = World(client, sessions, who)
            _seed(w)
            yield w
    finally:
        app.dependency_overrides.pop(get_db_sync, None)
        app.dependency_overrides.pop(get_current_user, None)
        engine.dispose()


def _hand_over_talent(w: World, wid: str, fid: str) -> None:
    """A new promotion starts empty: give it eight wrestlers and a title from an NPC one."""
    with w.sessions.begin() as db:
        contracts = (db.query(ContractDB)
                     .join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                     .filter(GameWrestlerDB.world_id == wid, ContractDB.status == "active",
                             ContractDB.federation_id != fid)
                     .order_by(ContractDB.federation_id, ContractDB.id).limit(10).all())
        donor = contracts[0].federation_id
        for contract in contracts:
            contract.federation_id = fid
        if not db.query(ChampionshipDB).filter_by(federation_id=fid).count():
            title = db.query(ChampionshipDB).filter_by(world_id=wid, federation_id=donor).first()
            title.federation_id = fid
            title.current_holder_id = None


def _seed(w: World) -> None:
    ids = w.ids
    c = w.as_user(OUTSIDER)
    w.ok(c.post("/game/new-game", json={
        "world": {"name": "Outsider World", "world_config": {"seed": 3}},
        "player": {"player_type": "promoter", "federation_name": "Outsider Fed"}}), 201)

    c = w.as_user(OWNER)
    player = w.ok(c.post("/game/new-game", json={
        "world": {"name": "Owner World", "world_config": {"seed": 11}},
        "player": {"player_type": "promoter", "federation_name": "Owner Fed"}}), 201)
    wid, fid = player["world_id"], player["federation_id"]
    ids.update(world_id=wid, federation_id=fid)
    w.ok(c.post(f"/game/worlds/{wid}/tick", params={"days": 8}))
    _hand_over_talent(w, wid, fid)

    roster = w.ok(c.get(f"/game/federations/{fid}/roster"))
    wrestlers = [r["id"] for r in roster]
    assert len(wrestlers) >= 8
    ids["wrestler_id"] = wrestlers[0]
    ids["wrestlers"] = wrestlers
    titles = w.ok(c.get(f"/game/federations/{fid}/championships"))
    ids["championship_id"] = titles[0]["id"]

    with w.sessions.begin() as db:
        action = PlayerActionDB(
            world_id=wid, player_id=player["id"], action_type="train", action_data={}, status="completed",
        )
        db.add(action)
        db.flush()
        ids["action_id"] = action.id

    with w.sessions() as db:
        today = db.get(WorldDB, wid).current_game_date
        match = (db.query(MatchDB).filter(MatchDB.world_id == wid, MatchDB.is_completed).first())
        ids["match_id"] = match.id
        intent = create_intent(db, wid, wrestlers[0], "title_shot", today,
                               federation_id=fid, source="player", enforce_caps=False)
        contract = db.query(ContractDB).filter_by(world_id=wid, wrestler_id=wrestlers[0]).first()
        renewal = ContractRenewalDB(
            world_id=wid, contract_id=contract.id, wrestler_id=wrestlers[0], federation_id=fid,
            status="open", current_salary=contract.salary_weekly or 1000.0,
            ask_salary=contract.salary_weekly or 1000.0, deadline=today, opened_date=today)
        db.add(renewal)
        db.commit()
        other = db.query(GameFederationDB).filter(
            GameFederationDB.world_id == wid, GameFederationDB.id != fid).first()
        deal = PromoterDealDB(
            world_id=wid, kind="trade", proposer_federation_id=fid, partner_federation_id=other.id,
            terms={"give_wrestler_ids": [], "get_wrestler_ids": [], "cash": 0, "salaries": {}},
            proposed_on=today, respond_by=today)
        pact = PromotionPactDB(
            world_id=wid, kind="bet", status="proposed", proposer_federation_id=fid, partner_federation_id=other.id,
            terms={"stake": "dark"}, proposed_on=today, respond_by=today)
        db.add_all([deal, pact])
        team = TagTeamDB(world_id=wid, name="Protection Test Team", wrestler1_id=wrestlers[1],
                         wrestler2_id=wrestlers[2], is_active=True)
        db.add(team)
        mentorship = MentorshipDB(world_id=wid, federation_id=fid, mentor_id=wrestlers[1],
                                  protege_id=wrestlers[2], started_date=today, is_active=True)
        db.add(mentorship)
        order = FranchiseOrderDB(world_id=wid, federation_id=fid, position=1, move="open_school",
                                 due_when={"type": "cash_over", "amount": 9e9}, created_on=today)
        decision = FranchiseDecisionDB(world_id=wid, federation_id=fid, tick=1, game_date=today, kind="culture",
                                       status="waiting", headline="How should the locker room be run?")
        # Already past its season, so agreeing is answered without playing a year.
        skip = SeasonSkipDB(world_id=wid, proposed_by=player["id"], seasons=1, from_date="2025-01-01",
                            until_date="2026-01-01", days_total=365)
        db.add_all([order, decision, skip])
        db.commit()
        run = era_runs.create(db, db.get(WorldDB, wid), player["user_id"], 1)
        db.commit()
        ids["run_id"], ids["moment_id"] = run.id, era_runs.now(db, run).id
        ids["order_id"], ids["decision_id"], ids["skip_id"] = order.id, decision.id, skip.id
        ids["team_id"] = team.id
        ids["mentorship_id"] = mentorship.id
        ids["intent_id"] = intent.id
        ids["renewal_id"] = renewal.id
        ids["deal_id"] = deal.id
        ids["pact_id"] = pact.id
    ids["today"] = today
    year, month, day = (int(x) for x in today.split("-"))
    ids["later"] = f"{year + 1}-{month:02d}-{min(day, 28):02d}"

    show = w.ok(c.post(f"/game/federations/{fid}/shows",
                       json={"name": "Protection Test Show", "game_date": ids["later"]}), 201)
    ids["show_id"] = show["id"]
    w.ok(c.post(f"/game/shows/{show['id']}/matches",
                json={"participant_ids": wrestlers[:2]}), 201)
    card = w.ok(c.get(f"/game/shows/{show['id']}/card"))
    ids["segment_id"] = card[0]["id"] if isinstance(card, list) else card["segments"][0]["id"]
    preset = w.ok(c.post(f"/game/shows/{show['id']}/preset"), 200, 201)
    ids["preset_id"] = preset["id"]

    storyline = w.ok(c.post(f"/game/worlds/{wid}/storylines",
                            json={"wrestler_ids": wrestlers[2:4], "federation_id": fid}), 201)
    ids["storyline_id"] = storyline["id"]
    stable = w.ok(c.post(f"/game/worlds/{wid}/stables", json={
        "name": "Test Stable", "founding_member_ids": [wrestlers[4], wrestlers[0]], "leader_id": wrestlers[4]}), 201)
    ids["stable_id"] = stable["id"]
    existing_resp = w.ok(c.get(f"/game/federations/{fid}/tag-teams"))
    existing_teams = existing_resp["teams"] if isinstance(existing_resp, dict) else existing_resp
    if existing_teams:
        ids["team_id"] = existing_teams[0].get("id") or existing_teams[0]["team_id"]
    else:
        team = w.ok(c.post(f"/game/federations/{fid}/tag-teams", json={
            "name": "Test Tag Team", "wrestler1_id": wrestlers[2], "wrestler2_id": wrestlers[3]}), 200, 201)
        ids["team_id"] = team["tag_team"]["id"]
    manager = w.ok(c.post(f"/game/worlds/{wid}/managers", params={"federation_id": fid},
                          json={"name": "Test Manager"}), 201)
    ids["manager_id"] = manager["id"]
    bond = w.ok(c.post(f"/game/worlds/{wid}/manager-bonds", json={
        "manager_id": manager["id"], "client_wrestler_id": wrestlers[6]}), 201)
    ids["bond_id"] = bond["id"]
    cup = w.ok(c.post(f"/game/worlds/{wid}/federations/{fid}/tournaments", json={
        "name": "Test Cup", "format": "single_elimination", "wrestler_ids": wrestlers[:4]}), 201)
    ids["tournament_id"] = cup["tournament_id"]
    view = w.ok(c.get(f"/game/worlds/{wid}/federations/{fid}/tournaments/{ids['tournament_id']}"))
    ids["bout_id"] = view["bouts"][0]["match_id"]
    ppv = w.ok(c.post(f"/worlds/{wid}/federations/{fid}/ppv-calendar", json={
        "name": "Test PPV", "scheduled_date": ids["later"]}), 200, 201)
    ids["ppv_id"] = ppv["id"]

    with w.sessions() as db:
        rival = db.query(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == wid, GameWrestlerDB.id.notin_(wrestlers)).first()
        ids["rival_wrestler_id"] = rival.id
    battle = w.ok(c.post(f"/game/worlds/{wid}/promo-battles", json={
        "challenger_wrestler_id": wrestlers[5], "opponent_wrestler_id": ids["rival_wrestler_id"],
        "content": "Route test promo for the record."}), 201)
    ids["battle_id"] = battle["id"]

    with w.sessions() as db:
        from game_service import season_service
        world_row = db.get(WorldDB, wid)
        award = season_service.nominate(db, world_row, world_row.current_game_date)[0]
        ids["award_id"], ids["nominee_id"] = award.id, award.nominees[0]["id"]
        db.commit()
    season = w.ok(c.post(f"/game/worlds/{wid}/season/challenges", json={"key": "ten_shows"}))
    ids["challenge_id"] = season["challenges"]["mine"][0]["challenge_id"]
    with w.sessions.begin() as db:
        from models.game_models import CareerMoveDB
        pitch = CareerMoveDB(world_id=wid, wrestler_id=wrestlers[7], federation_id=fid, kind="pitch",
                             status="pending", move_date=today,
                             detail={"gimmick_name": "Route Test", "archetype": "legacy",
                                     "alignment": "face", "pitch": "A route test character."})
        db.add(pitch)
        db.flush()
        ids["move_id"] = pitch.id

    bot = w.ok(c.post(f"/game/worlds/{wid}/bots", json={"name": "Route Bot"}), 201)
    ids["bot_id"] = bot["bot"]["id"]
    w.ok(c.post(f"/game/worlds/{wid}/school"))
    scouted = w.ok(c.post(f"/game/worlds/{wid}/school/scouting", json={"region": "japan", "depth": "quick"}))
    ids["trainee_id"] = scouted["scouted"][0]["id"]
    split = w.ok(c.post(f"/game/worlds/{wid}/brands", json={"brands": [
        {"name": "Red", "show_name": "Route Monday", "show_day": 0},
        {"name": "Blue", "show_name": "Route Friday", "show_day": 4}]}))
    ids["brand_id"] = split["brands"][0]["id"]
    with w.sessions.begin() as db:
        from game_service import press_service
        from models.game_models import PressConferenceDB, ShowDB
        world_row = db.get(WorldDB, wid)
        press_service.ensure_reporters(db, world_row)
        ids["reporter_id"] = press_service.reporters(db, wid)[0].id
        show = ShowDB(world_id=wid, federation_id=fid, name="Route PPV", show_type="ppv", game_date=today,
                      is_completed=True)
        db.add(show)
        db.flush()
        conf = PressConferenceDB(world_id=wid, federation_id=fid, show_id=show.id, game_date=today,
                                 expires_date=today, status="open", answers={}, effects=[], questions=[
                                     {"id": "heckle", "reporter_id": ids["reporter_id"], "text": "Route?",
                                      "subject": {}, "choices": [press_service.NO_COMMENT]}])
        db.add(conf)
        db.flush()
        ids["conference_id"] = conf.id
    with w.sessions.begin() as db:
        from game_service import rival_service
        from models.game_models import InvasionDB
        world_row = db.get(WorldDB, wid)
        rival_service.ensure_rivals(db, world_row)
        rival_fed = rival_service._ai_feds(db, wid)[0]
        ids["rival_id"] = rival_fed.id
        invasion = InvasionDB(world_id=wid, invader_federation_id=rival_fed.id, target_federation_id=fid,
                              show_id=ids["show_id"], wrestler_ids=[], planned_date=today,
                              show_date=ids["later"], reason="grudge", status="planned")
        db.add(invasion)
        db.flush()
        ids["invasion_id"] = invasion.id
        from models.game_models import RivalCallDB
        call = RivalCallDB(world_id=wid, rival_federation_id=rival_fed.id, player_federation_id=fid, game_date=today,
                           answer_by=ids["later"], kind="dare", topic={"stake": 10}, line="Route test?")
        db.add(call)
        db.flush()
        ids["call_id"] = call.id
        from models.game_models import BackstageIncidentDB
        incident = BackstageIncidentDB(world_id=wid, federation_id=fid, kind="fight", wrestler_id=ids["wrestlers"][0],
                                       other_id=ids["wrestlers"][1], occurred_on=today, summary="Route test.",
                                       status="open")
        db.add(incident)
        db.flush()
        ids["incident_id"] = incident.id
        from models.game_models import LifeEventDB
        life = LifeEventDB(world_id=wid, wrestler_id=ids["wrestlers"][0], game_date=today, event_type="divorce",
                           description="Route test.", severity=7, morale_impact=-5)
        db.add(life)
        db.flush()
        ids["event_id"] = life.id
        ids["team_offer_id"] = "no-such-offer"
        from models.game_models import DreamMatchDB
        dream = DreamMatchDB(world_id=wid, user_id=OWNER, match_type="singles", entrants=[], winner_keys=[], spots=[])
        db.add(dream)
        db.flush()
        ids["dream_id"] = dream.id
        from models.game_models import DebutVignetteDB
        vignette = DebutVignetteDB(world_id=wid, federation_id=fid, wrestler_id=ids["wrestlers"][2],
                                   started_on=today, weeks=2)
        db.add(vignette)
        db.flush()
        ids["vignette_id"] = vignette.id
    ids["bot_token"] = bot["token"]

    invite = w.ok(c.post(f"/game/worlds/{wid}/invites", json={}), 201)
    ids["invite_id"] = invite["id"]
    with w.sessions.begin() as db:
        db.add(UserDB(id="watcher-user", username="watcher", email="watcher@example.test", password_hash="unused"))
        db.flush()
        db.add(WorldSpectatorDB(world_id=wid, user_id="watcher-user"))
    ids["spectator_user_id"] = "watcher-user"

    snaps = [w.ok(c.post("/game/snapshots", json={"world_id": wid, "name": f"cp{i}"}), 201)
             for i in (1, 2)]
    ids["snapshot_id"], ids["snapshot_b"] = snaps[0]["snapshot_id"], snaps[1]["snapshot_id"]
    branch = w.ok(c.post("/game/snapshots/restore", json={
        "snapshot_id": snaps[0]["snapshot_id"], "create_new_world": True}))
    ids["other_world_id"] = branch["world_id"]


# ---------------------------------------------------------------------------
# Building a request for a route
# ---------------------------------------------------------------------------

def _value(name: str, ids: Dict[str, Any]) -> Any:
    w = ids["wrestlers"]
    by_name = {
        "client_wrestler_id": w[6], "target_wrestler_id": w[1], "leader_id": w[7],
        "a": w[0], "b": w[1], "snapshot_a": ids["snapshot_id"], "snapshot_b": ids["snapshot_b"],
        "participant_ids": w[:2], "wrestler_ids": w[:4], "founding_member_ids": [w[7], w[0]],
        "game_date": ids["later"], "scheduled_date": ids["later"],
        "name": "Route Test", "days": 1, "n_ticks": 1, "decision": "defer",
        "writer_id": "route-test", "pitch_id": "route-test",
        "subject_kind": "title", "subject_id": ids.get("championship_id"),
        "challenger_wrestler_id": w[0], "opponent_wrestler_id": ids.get("rival_wrestler_id"),
    }
    if name in by_name:
        return by_name[name]
    if name in ids:
        return ids[name]
    return None


def _sample(schema: Dict[str, Any], comps: Dict[str, Any], ids: Dict[str, Any], name: str = "") -> Any:
    if "$ref" in schema:
        return _sample(comps[schema["$ref"].split("/")[-1]], comps, ids, name)
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            options = [s for s in schema[key] if s.get("type") != "null"]
            return _sample(options[0], comps, ids, name) if options else None
    known = _value(name, ids)
    if known is not None:
        return known
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    choices = re.fullmatch(r"\^\(([\w|]+)\)\$", schema.get("pattern", ""))
    if choices:
        return choices.group(1).split("|")[-1]
    if "default" in schema:
        return schema["default"]
    kind = schema.get("type")
    if kind == "object":
        props = schema.get("properties", {})
        return {k: _sample(v, comps, ids, k) for k, v in props.items() if k in schema.get("required", [])}
    if kind == "array":
        return []
    if kind == "integer":
        return max(1, int(schema.get("minimum", 1)))
    if kind == "number":
        return float(schema.get("minimum", 1))
    if kind == "boolean":
        return False
    return "Route Test"


# Bodies the schema alone can't get right.
BODY_OVERRIDES: Dict[Tuple[str, str], Any] = {
    ("POST", "/game/worlds/{world_id}/eras/{run_id}/return"): lambda ids: {"moment_id": ids["moment_id"], "name": "Back"},
    ("POST", "/game/worlds/{world_id}/season/challenges"): lambda ids: {"key": "sellout"},
    ("POST", "/game/worlds/{world_id}/brands"): lambda ids: {"brands": [
        {"name": "Gold", "show_name": "Route Sunday", "show_day": 6},
        {"name": "Green", "show_name": "Route Tuesday", "show_day": 1}]},
    ("POST", "/game/shows/{show_id}/interviews"): lambda ids: {
        "match_id": "route-test", "wrestler_id": "route-test",
        "content": "Route test words long enough for the judge to read."},
}


def _request(method: str, path: str, ids: Dict[str, Any]) -> Tuple[str, Dict, Any]:
    spec = app.openapi()
    op = spec["paths"][path][method.lower()]
    comps = spec["components"]["schemas"]

    def fill(match):
        key = match.group(1)
        value = _value(key, ids)
        assert value is not None, f"No id for {{{key}}} in {path}"
        return value

    url = re.sub(r"\{(\w+)\}", fill, path)
    params = {}
    for param in op.get("parameters", []):
        if param["in"] == "query" and param.get("required"):
            params[param["name"]] = _value(param["name"], ids) or _sample(param["schema"], comps, ids)
    body = None
    if (method, path) in BODY_OVERRIDES:
        body = BODY_OVERRIDES[(method, path)](ids)
    elif op.get("requestBody"):
        schema = op["requestBody"]["content"]["application/json"]["schema"]
        body = _sample(schema, comps, ids)
    if path in ("/game/snapshots",) and method == "GET":
        params["world_id"] = ids["world_id"]
    return url, params, body


def _call(w: World, user: str, method: str, path: str):
    url, params, body = _request(method, path, w.ids)
    client = w.as_user(user)
    return client.request(method, url, params=params, json=body)


# ---------------------------------------------------------------------------
# The checks
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,path", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_an_outsider_is_turned_away(world, method, path):
    if (method, path) in OPEN_ON_PURPOSE:
        pytest.skip(OPEN_ON_PURPOSE[(method, path)])
    response = _call(world, OUTSIDER, method, path)
    if (method, path) in SPECTATOR_READS:
        assert response.status_code == 200, (
            f"{method} {path} should be watchable, gave {response.status_code}: {response.text[:300]}")
        return
    assert response.status_code in REFUSED, (
        f"{method} {path} gave an outsider {response.status_code}: {response.text[:300]}")


@pytest.mark.parametrize("method,path", OWNER_ORDER, ids=[f"{m} {p}" for m, p in OWNER_ORDER])
def test_the_worlds_own_promoter_gets_past_the_door(world, method, path):
    if (method, path) in NOT_FOR_A_PROMOTER:
        pytest.skip(NOT_FOR_A_PROMOTER[(method, path)])
    response = _call(world, OWNER, method, path)
    # A day advance runs in the background; let it finish before the next call uses the world.
    job = advance_jobs.current(world.ids["world_id"])
    if job is not None:
        assert job.finished.wait(60)
    assert response.status_code < 500, f"{method} {path}: {response.status_code} {response.text[:300]}"
    assert response.status_code not in (401, 404, 422), (
        f"{method} {path} gave the promoter {response.status_code}: {response.text[:300]}")


def test_every_open_route_is_still_a_route():
    known = set(_routes())
    for listed in (OPEN_ON_PURPOSE, NOT_FOR_A_PROMOTER, SPECTATOR_READS, SHOWS_FEDERATIONS):
        assert set(listed) <= known, set(listed) - known


@pytest.mark.parametrize("method,path", sorted(SHOWS_FEDERATIONS), ids=[f"{m} {p}" for m, p in sorted(SHOWS_FEDERATIONS)])
def test_an_outsider_never_sees_a_federations_money(world, method, path):
    outsider = _call(world, OUTSIDER, method, path).json()
    owner = _call(world, OWNER, method, path).json()
    for fed in outsider if isinstance(outsider, list) else [outsider]:
        assert all(fed[field] is None for field in FEDERATION_MONEY), fed
    for fed in owner if isinstance(owner, list) else [owner]:
        # A federation another player (or a bot seat) runs is a rival's, hidden from the owner too.
        if not fed.get("is_npc") and fed["id"] != world.ids["federation_id"]:
            assert all(fed[field] is None for field in FEDERATION_MONEY), fed
            continue
        assert all(fed[field] is not None for field in FEDERATION_MONEY), fed
