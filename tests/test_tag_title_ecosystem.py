"""End-to-end tests for co-champions and the tag-title ecosystem."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from core_engine import match_aftermath
from game_service import (
    backstage_talk_service,
    booker_talk_service,
    brand_service,
    intent_service,
    promo_judge,
    promoter_deal_service,
    show_service,
    stable_service,
    wrestler_lifecycle_service,
)
from models.core_models import UserDB
from models.db_models import Base
from models.game_models import (
    ChampionshipDB,
    ChampionshipHistoryDB,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    StableDB,
    StableMemberDB,
    TagTeamDB,
    WorldDB,
    WrestlerIntentDB,
)

OWNER, RIVAL = "owner", "rival"


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (OWNER, RIVAL):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": OWNER}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client

            yield as_user, sessions
    finally:
        engine.dispose()


def _world(as_user, user=OWNER, seed=11):
    response = as_user(user).post("/game/new-game", json={
        "world": {"name": f"{user} world", "world_config": {"seed": seed}},
        "player": {"player_type": "promoter", "federation_name": f"{user} Wrestling"},
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body["world_id"], body["federation_id"]


def _active_roster(db, wid, fid, count=6):
    existing = (
        db.query(GameWrestlerDB)
        .join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
        .filter(
            ContractDB.federation_id == fid,
            ContractDB.status == "active",
            GameWrestlerDB.is_active == True,  # noqa: E712
        )
        .order_by(GameWrestlerDB.popularity.desc())
        .all()
    )
    if len(existing) >= count:
        return existing
    world = db.get(WorldDB, wid)
    needed = count - len(existing)
    # Sign available world wrestlers onto this federation
    existing_ids = {w.id for w in existing}
    candidates = (
        db.query(GameWrestlerDB)
        .filter(
            GameWrestlerDB.world_id == wid,
            GameWrestlerDB.is_active == True,  # noqa: E712
        )
        .order_by(GameWrestlerDB.popularity.desc())
        .all()
    )
    added = []
    for w in candidates:
        if w.id in existing_ids:
            continue
        db.query(ContractDB).filter_by(wrestler_id=w.id, status="active").update({"status": "expired"})
        db.add(ContractDB(
            world_id=wid,
            wrestler_id=w.id,
            federation_id=fid,
            status="active",
            salary_weekly=1500,
            start_date=world.current_game_date,
            end_date="2027-01-01",
        ))
        added.append(w)
        if len(added) >= needed:
            break
    db.flush()
    return existing + added


def _create_tag_title(as_user, fed_id, name="World Tag Team Championship", division="open"):
    r = as_user(OWNER).post(f"/game/federations/{fed_id}/championships", json={
        "name": name,
        "division": division,
        "is_tag_team": True,
        "prestige": 80,
    })
    assert r.status_code == 200, r.text
    return r.json()["title"]["id"]


def test_tag_team_crud_and_award_vacate_api(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    with sessions.begin() as db:
        roster = _active_roster(db, wid, fid)
        assert len(roster) >= 4
        w1, w2, w3, w4 = roster[:4]
        w1_id, w2_id, w3_id, w4_id = w1.id, w2.id, w3.id, w4.id
        w1_name, w2_name = w1.name, w2.name

    # Create a tag team
    r = as_user(OWNER).post(f"/game/federations/{fid}/tag-teams", json={
        "name": "The Midnight Express",
        "wrestler1_id": w1_id,
        "wrestler2_id": w2_id,
        "team_finisher_name": "Double Flapjack",
    })
    assert r.status_code == 200, r.text
    team = r.json()["tag_team"]
    assert team["name"] == "The Midnight Express"
    assert team["wrestler1_id"] == w1_id and team["wrestler2_id"] == w2_id
    assert team["team_finisher_name"] == "Double Flapjack"
    team_id = team["id"]

    # List tag teams
    listed = as_user(OWNER).get(f"/game/federations/{fid}/tag-teams").json()
    teams_list = listed["teams"] if isinstance(listed, dict) else listed
    assert any(t["id"] == team_id for t in teams_list)

    # Update tag team
    upd = as_user(OWNER).patch(f"/game/federations/{fid}/tag-teams/{team_id}", json={
        "name": "The Rocket Express",
        "team_finisher_name": "Rocket Launcher",
    })
    assert upd.status_code == 200, upd.text
    assert upd.json()["tag_team"]["name"] == "The Rocket Express"

    # Create a tag team championship
    tag_title_id = _create_tag_title(as_user, fid)

    # Award tag title to registered tag team
    aw = as_user(OWNER).post(f"/game/federations/{fid}/championships/{tag_title_id}/award", json={
        "tag_team_id": team_id,
    })
    assert aw.status_code == 200, aw.text
    title_data = aw.json()["title"]
    assert title_data["current_holder_id"] == w1_id
    assert title_data["current_holder2_id"] == w2_id
    assert title_data["current_holder_team_id"] == team_id
    assert title_data["holder_team_name"] == "The Rocket Express"

    # Championship list & history expose co-champion and team info
    champs = as_user(OWNER).get(f"/game/federations/{fid}/championships").json()
    tag_champ = next(c for c in champs if c["id"] == tag_title_id)
    assert tag_champ["current_holder_id"] == w1_id
    assert tag_champ["current_holder2_id"] == w2_id
    assert tag_champ["current_holder_team_id"] == team_id
    assert tag_champ["current_holder_team_name"] == "The Rocket Express"

    hist = as_user(OWNER).get(f"/game/championships/{tag_title_id}/history").json()
    assert len(hist) == 1
    assert hist[0]["wrestler_id"] == w1_id
    assert hist[0]["wrestler_name"] == w1_name
    assert hist[0]["wrestler2_id"] == w2_id
    assert hist[0]["wrestler2_name"] == w2_name
    assert hist[0]["tag_team_name"] == "The Rocket Express"
    assert hist[0]["how_won"] == "awarded"

    # Disbanding the team preserves co-champions on the belt but clears team link
    dis = as_user(OWNER).post(f"/game/federations/{fid}/tag-teams/{team_id}/disband")
    assert dis.status_code == 200, dis.text
    assert dis.json()["tag_team"]["is_active"] is False
    with sessions() as db:
        belt = db.get(ChampionshipDB, tag_title_id)
        assert belt.current_holder_id == w1_id
        assert belt.current_holder2_id == w2_id
        assert belt.current_holder_team_id is None

    # Vacate the tag title
    vac = as_user(OWNER).post(f"/game/federations/{fid}/championships/{tag_title_id}/vacate")
    assert vac.status_code == 200, vac.text
    vac_data = vac.json()["title"]
    assert vac_data["current_holder_id"] is None
    assert vac_data["current_holder2_id"] is None

    # Reject duplicate wrestler in both slots
    dup = as_user(OWNER).post(f"/game/federations/{fid}/championships/{tag_title_id}/award", json={
        "wrestler_id": w3_id,
        "wrestler2_id": w3_id,
    })
    assert dup.status_code == 409

    # Award to makeshift co-champions (no registered TagTeamDB)
    makeshift = as_user(OWNER).post(f"/game/federations/{fid}/championships/{tag_title_id}/award", json={
        "wrestler_id": w3_id,
        "wrestler2_id": w4_id,
    })
    assert makeshift.status_code == 200, makeshift.text
    ms_title = makeshift.json()["title"]
    assert ms_title["current_holder_id"] == w3_id
    assert ms_title["current_holder2_id"] == w4_id
    assert ms_title["current_holder_team_id"] is None

    # Rival cannot vacate or award
    forbid = as_user(RIVAL).post(f"/game/federations/{fid}/championships/{tag_title_id}/vacate")
    assert forbid.status_code == 403


def test_award_division_mismatch_and_unrun_show_guards(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    with sessions.begin() as db:
        roster = _active_roster(db, wid, fid)
        w1, w2 = roster[:2]
        w1.gender = "male"
        w2.gender = "female"
        w1_id, w2_id = w1.id, w2.id

    womens_tag_id = _create_tag_title(as_user, fid, name="Women's Tag Titles", division="women")
    bad_div = as_user(OWNER).post(f"/game/federations/{fid}/championships/{womens_tag_id}/award", json={
        "wrestler_id": w1_id,
        "wrestler2_id": w2_id,
    })
    assert bad_div.status_code == 409

    # Book an unrun show with a title match on an open tag title and verify vacate/award are blocked
    open_tag_id = _create_tag_title(as_user, fid, name="Open Tag Titles", division="open")
    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        show = ShowDB(
            world_id=wid,
            federation_id=fid,
            name="Title Night",
            show_type="weekly",
            game_date=world.current_game_date,
            is_completed=False,
        )
        db.add(show)
        db.flush()
        match = MatchDB(
            world_id=wid,
            match_type="tag_team",
            is_title_match=True,
            championship_id=open_tag_id,
            is_completed=False,
        )
        db.add(match)
        db.flush()
        db.add(ShowSegmentDB(
            show_id=show.id,
            position=1,
            segment_type="match",
            match_id=match.id,
        ))

    blocked_award = as_user(OWNER).post(f"/game/federations/{fid}/championships/{open_tag_id}/award", json={
        "wrestler_id": w1_id,
        "wrestler2_id": w2_id,
    })
    assert blocked_award.status_code == 409


def test_match_aftermath_tag_title_defense_and_change(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        roster = _active_roster(db, wid, fid)
        c1, c2, ch1, ch2 = roster[:4]
        champ_team = TagTeamDB(
            world_id=wid,
            name="Defending Champs",
            wrestler1_id=c1.id,
            wrestler2_id=c2.id,
            is_active=True,
            formed_date=world.current_game_date,
        )
        challenger_team = TagTeamDB(
            world_id=wid,
            name="New Challengers",
            wrestler1_id=ch1.id,
            wrestler2_id=ch2.id,
            is_active=True,
            formed_date=world.current_game_date,
        )
        db.add_all([champ_team, challenger_team])
        db.flush()

        belt = ChampionshipDB(
            world_id=wid,
            federation_id=fid,
            name="Tag Belts",
            is_tag_team=True,
            division="open",
            current_holder_id=c1.id,
            current_holder2_id=c2.id,
            current_holder_team_id=champ_team.id,
            current_reign_start=world.current_game_date,
            defenses=0,
        )
        db.add(belt)
        db.flush()
        db.add(ChampionshipHistoryDB(
            championship_id=belt.id,
            wrestler_id=c1.id,
            wrestler2_id=c2.id,
            tag_team_id=champ_team.id,
            reign_start=world.current_game_date,
            defenses=0,
        ))

        # 1) Title defense by c1 & c2
        m_def = MatchDB(
            world_id=wid,
            match_type="tag_team",
            is_title_match=True,
            championship_id=belt.id,
            is_completed=True,
            winner_id=c1.id,
            finish_type="pinfall",
        )
        db.add(m_def)
        db.flush()
        p_def = [
            MatchParticipantDB(match_id=m_def.id, wrestler_id=c1.id, team=1, is_winner=True),
            MatchParticipantDB(match_id=m_def.id, wrestler_id=c2.id, team=1, is_winner=True),
            MatchParticipantDB(match_id=m_def.id, wrestler_id=ch1.id, team=2, is_winner=False),
            MatchParticipantDB(match_id=m_def.id, wrestler_id=ch2.id, team=2, is_winner=False),
        ]
        db.add_all(p_def)
        db.flush()

        match_aftermath._handle_title_result(db, m_def, p_def[:2], p_def[2:], world.current_game_date)
        db.flush()
        assert belt.defenses == 1
        assert belt.current_holder_id == c1.id
        assert belt.current_holder2_id == c2.id

        # 2) Title change to ch1 & ch2
        ch2_morale_before = ch2.morale
        m_chg = MatchDB(
            world_id=wid,
            match_type="tag_team",
            is_title_match=True,
            championship_id=belt.id,
            is_completed=True,
            winner_id=ch1.id,
            finish_type="submission",
        )
        db.add(m_chg)
        db.flush()
        p_chg = [
            MatchParticipantDB(match_id=m_chg.id, wrestler_id=c1.id, team=1, is_winner=False),
            MatchParticipantDB(match_id=m_chg.id, wrestler_id=c2.id, team=1, is_winner=False),
            MatchParticipantDB(match_id=m_chg.id, wrestler_id=ch1.id, team=2, is_winner=True),
            MatchParticipantDB(match_id=m_chg.id, wrestler_id=ch2.id, team=2, is_winner=True),
        ]
        db.add_all(p_chg)
        db.flush()

        match_aftermath._handle_title_result(db, m_chg, p_chg[2:], p_chg[:2], world.current_game_date)
        db.flush()

        assert belt.current_holder_id == ch1.id
        assert belt.current_holder2_id == ch2.id
        assert belt.current_holder_team_id == challenger_team.id
        assert belt.defenses == 0
        assert ch2.morale >= ch2_morale_before

        reigns = (
            db.query(ChampionshipHistoryDB)
            .filter_by(championship_id=belt.id)
            .order_by(ChampionshipHistoryDB.id.asc())
            .all()
        )
        assert len(reigns) == 2
        assert reigns[0].reign_end == world.current_game_date
        assert reigns[0].defenses == 1
        assert reigns[1].wrestler_id == ch1.id
        assert reigns[1].wrestler2_id == ch2.id
        assert reigns[1].tag_team_id == challenger_team.id
        assert reigns[1].reign_end is None


def test_lifecycle_vacate_and_holder_lookups_for_second_co_champion(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        roster = _active_roster(db, wid, fid)
        w1, w2 = roster[:2]
        belt = ChampionshipDB(
            world_id=wid,
            federation_id=fid,
            name="Co-Champ Tag Belts",
            is_tag_team=True,
            division="open",
            current_holder_id=w1.id,
            current_holder2_id=w2.id,
            current_reign_start=world.current_game_date,
        )
        db.add(belt)
        db.flush()
        db.add(ChampionshipHistoryDB(
            championship_id=belt.id,
            wrestler_id=w1.id,
            wrestler2_id=w2.id,
            reign_start=world.current_game_date,
        ))

        # Holder lookups recognize w2 (the second co-champion)
        assert w2.id in brand_service._champions(db, fid)

        stable = StableDB(world_id=wid, federation_id=fid, name="The Syndicate", is_active=True, prestige=10)
        db.add(stable)
        db.flush()
        db.add(StableMemberDB(stable_id=stable.id, wrestler_id=w2.id, role="leader", is_active=True))
        db.flush()
        stable_service.tick_stable_dynamics(db, stable, game_date=world.current_game_date)
        assert belt.is_held_by(w2.id) is True

        assert w2.id in promoter_deal_service._champions(db, wid, [w2.id])
        assert promo_judge.build_context(db, w2).holds_title is True

        # Lifecycle vacate triggered on w2 clears both slots
        vacated = wrestler_lifecycle_service.vacate_wrestler_titles(
            db, w2, world.current_game_date, reason="retired",
        )
        db.flush()
        assert belt in vacated
        assert belt.current_holder_id is None
        assert belt.current_holder2_id is None
        assert belt.current_holder_team_id is None


def test_show_auto_booking_and_agency_for_tag_titles(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        fed = db.get(GameFederationDB, fid)
        roster = _active_roster(db, wid, fid)
        assert len(roster) >= 5
        a1, a2, b1, b2, solo = roster[:5]
        for w in (a1, a2, b1, b2, solo):
            w.gender = "male"
            w.is_injured = False

        # Clear existing singles belts so auto-booking focuses on our tag title
        for c in db.query(ChampionshipDB).filter_by(federation_id=fid).all():
            c.is_active = False

        team_a = TagTeamDB(
            world_id=wid, name="Team Alpha",
            wrestler1_id=a1.id, wrestler2_id=a2.id, is_active=True,
            formed_date=world.current_game_date,
        )
        team_b = TagTeamDB(
            world_id=wid, name="Team Beta",
            wrestler1_id=b1.id, wrestler2_id=b2.id, is_active=True,
            formed_date=world.current_game_date,
        )
        db.add_all([team_a, team_b])
        db.flush()

        tag_belt = ChampionshipDB(
            world_id=wid,
            federation_id=fid,
            name="Federation Tag Championship",
            is_tag_team=True,
            division="open",
            current_holder_id=a1.id,
            current_holder2_id=a2.id,
            current_holder_team_id=team_a.id,
            current_reign_start=world.current_game_date,
            is_active=True,
        )
        db.add(tag_belt)
        db.flush()

        # Agency: b1 (in team_b) can target the tag title; solo (no team) cannot; a2 (co-champ) cannot
        assert any(t.id == tag_belt.id for t in booker_talk_service.titles_for(db, world, fid, b1))
        assert not any(t.id == tag_belt.id for t in booker_talk_service.titles_for(db, world, fid, solo))
        assert not any(t.id == tag_belt.id for t in booker_talk_service.titles_for(db, world, fid, a2))

        top_b1 = intent_service._top_title_for(db, wid, fid, b1)
        assert top_b1 is not None and top_b1.id == tag_belt.id
        assert intent_service._top_title_for(db, wid, fid, solo) is None
        assert intent_service._top_title_for(db, wid, fid, a2) is None

        assert any(t["id"] == tag_belt.id for t in backstage_talk_service.titles(db, fed))

        # Fulfill a granted tag title_shot intent on an auto-booked show
        request = WrestlerIntentDB(
            world_id=wid,
            wrestler_id=b1.id,
            federation_id=fid,
            intent_type="title_shot",
            championship_id=tag_belt.id,
            status="granted",
            created_date=world.current_game_date,
        )
        db.add(request)
        db.flush()

        show = show_service.create_show(
            db, wid, fid,
            name="Tag Showcase",
            show_type="ppv",
            game_date=world.current_game_date,
        )
        show_service.npc_book_card(db, show)
        db.flush()
        segs = db.query(ShowSegmentDB).filter_by(show_id=show.id).all()
        match_ids = [s.match_id for s in segs if s.match_id]
        matches = db.query(MatchDB).filter(MatchDB.id.in_(match_ids)).all()
        tag_title_matches = [m for m in matches if m.is_title_match and m.championship_id == tag_belt.id]
        assert len(tag_title_matches) == 1
        assert request.status == "fulfilled"
        assert request.payload["show_id"] == show.id
        assert db.get(ShowSegmentDB, request.payload["segment_id"]).match_id == tag_title_matches[0].id
        tm = tag_title_matches[0]
        assert tm.match_type == "tag_team"
        parts = db.query(MatchParticipantDB).filter_by(match_id=tm.id).all()
        assert len(parts) == 4
        part_ids = {p.wrestler_id for p in parts}
        assert part_ids == {a1.id, a2.id, b1.id, b2.id}


def test_tour_holder_cannot_be_changed_unilaterally(api, monkeypatch):
    from game_service import custom_roster_service, touring_title_service

    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        fed = db.get(GameFederationDB, fid)
        owner, replacement = _active_roster(db, wid, fid)[:2]
        belt = ChampionshipDB(world_id=wid, federation_id=fid, name="Shared", division="open",
                              current_holder_id=owner.id, is_active=True)
        db.add(belt)
        db.flush()
        monkeypatch.setattr(touring_title_service, "_load", lambda *_: {"title_id": belt.id})
        with pytest.raises(ValueError, match="whole tour"):
            custom_roster_service.vacate_title(db, world, fed, belt)
        with pytest.raises(ValueError, match="whole tour"):
            custom_roster_service.award_title(db, world, fed, belt, wrestler_id=replacement.id)
        assert belt.current_holder_id == owner.id
