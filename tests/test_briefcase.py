"""Briefcases: won in a ladder match, cashed in on the champion whenever the holder chooses."""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.routes import briefcase_routes
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, brand_service, briefcase_service, live_show_service, show_service
from game_service import show_simulation_service as sim
from models.core_models import UserDB
from models.db_models import Base
from models.game_models import (
    BrandRosterDB, BriefcaseDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, PPVEventDB, ShowDB, ShowSegmentDB, WorldDB,
)

OWNER, RIVAL = "owner", "rival"
URL = "/game/federations/{}/briefcase"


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


def _world(as_user, user=OWNER, seed=5):
    response = as_user(user).post("/game/new-game", json={
        "world": {"name": f"{user} world", "world_config": {"seed": seed}},
        "player": {"player_type": "promoter", "federation_name": f"{user} Wrestling"},
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body["world_id"], body["federation_id"]


def _staff(db, wid, fid, n=8):
    """Move n healthy wrestlers of one division to the player's promotion, and return their ids."""
    contracts = (db.query(ContractDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                 .filter(GameWrestlerDB.world_id == wid, ContractDB.status == "active",
                         ContractDB.federation_id != fid, GameWrestlerDB.is_injured.is_not(True),
                         GameWrestlerDB.is_active.is_(True))
                 .order_by(ContractDB.id).all())
    by_gender = {}
    for c in contracts:
        by_gender.setdefault(db.get(GameWrestlerDB, c.wrestler_id).gender, []).append(c)
    picked = max(by_gender.values(), key=len)[:n]
    for c in picked:
        c.federation_id = fid
    db.flush()
    return [c.wrestler_id for c in picked]


def _title(db, wid, fid, holder_id):
    champ = ChampionshipDB(world_id=wid, federation_id=fid, name="Grand Title", prestige=90,
                           division="open", current_holder_id=holder_id, current_reign_start="2026-01-01")
    db.add(champ)
    db.flush()
    return champ


def _show(db, wid, fid, name="Monday Brawl"):
    world = db.get(WorldDB, wid)
    return show_service.create_show(db, wid, fid, name, game_date=world.current_game_date)


def _run(db, wid, show):
    world = db.get(WorldDB, wid)
    return sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))


def _give_briefcase(db, wid, fid, holder_id, expires_on="2027-06-01"):
    case = BriefcaseDB(world_id=wid, federation_id=fid, holder_id=holder_id, won_on="2026-01-01",
                       expires_on=expires_on, status="held")
    db.add(case)
    db.flush()
    return case


def test_booking_rules_for_a_briefcase_ladder_match(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        show = _show(db, wid, fid)
        champ = _title(db, wid, fid, ids[7])
        with pytest.raises(ValueError, match="ladder match"):
            show_service.book_match(db, show.id, wid, ids[:3], "triple_threat", stipulation="Briefcase")
        with pytest.raises(ValueError, match="at least 3"):
            show_service.book_match(db, show.id, wid, ids[:2], "ladder", stipulation="Briefcase")
        with pytest.raises(ValueError, match="title match"):
            show_service.book_match(db, show.id, wid, ids[:3], "ladder", stipulation="Briefcase",
                                    is_title_match=True, championship_id=champ.id)
        with pytest.raises(ValueError, match="from the briefcase itself"):
            show_service.book_match(db, show.id, wid, ids[:2], "singles", stipulation="Briefcase cash-in")
        show_service.book_match(db, show.id, wid, ids[:4], "ladder", stipulation="Briefcase")
        with pytest.raises(ValueError, match="already booked"):
            show_service.book_match(db, show.id, wid, ids[4:7], "ladder", stipulation="Briefcase")


def test_the_ladder_winner_gets_the_briefcase(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _title(db, wid, fid, ids[7])
        show = _show(db, wid, fid)
        seg = show_service.book_match(db, show.id, wid, ids[:4], "ladder", stipulation="Briefcase",
                                      planned_winner_id=ids[2])
        _run(db, wid, show)
        winner = db.get(MatchDB, seg.match_id).winner_id
        today = db.get(WorldDB, wid).current_game_date
    assert winner
    body = as_user(OWNER).get(URL.format(fid)).json()
    case = body["briefcases"][0]
    assert case["holder_id"] == winner and case["status"] == "held"
    assert case["championship_name"] == "Grand Title" and case["days_left"] == 365
    blocked = [d for d in body["divisions"] if not d["can_contest"]]
    assert [d["division"] for d in blocked] == [case["division"]] and "already out" in blocked[0]["blocked_by"]
    with sessions.begin() as db:
        assert briefcase_service.can_contest(db, fid, today, case["division"]) is not None


def test_cash_in_lands_right_after_the_champions_match(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    _world(as_user, RIVAL, seed=6)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        champ = _title(db, wid, fid, ids[0])
        _give_briefcase(db, wid, fid, ids[5])
        show = _show(db, wid, fid)
        first = show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles").id
        last = show_service.book_match(db, show.id, wid, [ids[2], ids[3]], "singles").id
        show_id, champ_id = show.id, champ.id

    assert as_user(RIVAL).post(URL.format(fid) + "/cash-in", json={"show_id": show_id}).status_code == 403
    listed = as_user(OWNER).get(URL.format(fid)).json()["briefcases"][0]["cash_in_shows"]
    assert [s["show_id"] for s in listed] == [show_id]

    body = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})
    assert body.status_code == 200, body.text
    assert body.json()["briefcases"][0]["status"] == "pending"
    again = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})
    assert again.status_code == 409

    with sessions.begin() as db:
        order = [s.id for s in sim.card_segments(db, db.get(type(show), show_id))]
        cash_seg = order[1]
        assert order[0] == first and order[2] == last
        match = db.get(MatchDB, db.get(ShowSegmentDB, cash_seg).match_id)
        assert match.is_title_match and match.championship_id == champ_id
        _run(db, wid, db.get(type(show), show_id))
        case = db.query(BriefcaseDB).filter_by(federation_id=fid).one()
        assert case.status == "cashed" and case.outcome in ("won", "lost")
        holder_now = db.get(ChampionshipDB, champ_id).current_holder_id
        assert (holder_now == ids[5]) == (case.outcome == "won")
    assert as_user(OWNER).get(URL.format(fid)).json()["briefcases"] == []


def test_live_cash_in_runs_next_and_taking_it_off_the_card_gives_it_back(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _title(db, wid, fid, ids[0])
        case = _give_briefcase(db, wid, fid, ids[5])
        show = _show(db, wid, fid)
        show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        later = show_service.book_match(db, show.id, wid, [ids[2], ids[3]], "singles")
        world = db.get(WorldDB, wid)
        live_show_service.start(db, world, show)
        live_show_service.step(db, world, show, live_show_service.narrative_logger(db, world))
        seg = briefcase_service.cash_in(db, world, show, case)
        assert sim.next_segment(sim.card_segments(db, show), show.live_state).id == seg.id
        assert db.get(ShowSegmentDB, later.id).position > seg.position

        show_service.remove_segment(db, show.id, seg.id)
        assert case.status == "held" and case.cash_in_match_id is None


def test_an_ai_holder_cashes_in_before_the_year_runs_out(api, monkeypatch):
    from core_engine import match_db_integration

    as_user, sessions = api
    wid, _ = _world(as_user)
    with sessions.begin() as db:
        npc = db.query(GameFederationDB).filter_by(world_id=wid, is_npc=True).order_by(GameFederationDB.id).first()
        roster = [c.wrestler_id for c in db.query(ContractDB).filter_by(federation_id=npc.id, status="active")
                  .order_by(ContractDB.id)]
        people = [db.get(GameWrestlerDB, r) for r in roster]
        people = [p for p in people if p.is_active and not p.is_injured]
        a = people[0]
        same = [p for p in people[1:] if p.gender == a.gender]
        b, holder = same[0], same[1]
        champ = _title(db, wid, npc.id, a.id)
        today = db.get(WorldDB, wid).current_game_date
        case = _give_briefcase(db, wid, npc.id, holder.id, expires_on=today)  # last day: must cash in
        # A botch injury in the opener can cancel the follow-up match. Keep the
        # champion available so this exercises the last-day cash-in rule.
        monkeypatch.setattr(match_db_integration, "doctor_steps_in", lambda match, wrestler: wrestler.id == a.id)
        case.championship_id = champ.id  # isolate cash-in timing from generated title rankings
        show = _show(db, wid, npc.id, "AI Night")
        show_service.book_match(db, show.id, wid, [a.id, b.id], "singles")
        events = _run(db, wid, show)["events"]
        assert case.status == "cashed"
        assert any("cash-in" in e for e in events)
        assert db.get(ChampionshipDB, champ.id).current_holder_id in (a.id, holder.id)


def test_a_player_holder_never_cashes_in_on_its_own(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _title(db, wid, fid, ids[0])
        today = db.get(WorldDB, wid).current_game_date
        case = _give_briefcase(db, wid, fid, ids[5], expires_on=today)
        show = _show(db, wid, fid)
        show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        _run(db, wid, show)
        assert case.status == "held"


def test_briefcases_run_out_or_leave_with_the_holder(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        world = db.get(WorldDB, wid)
        old = _give_briefcase(db, wid, fid, ids[0], expires_on="2000-01-01")
        gone = _give_briefcase(db, wid, fid, ids[1])
        db.query(ContractDB).filter_by(wrestler_id=ids[1], federation_id=fid).update({"status": "expired"})
        lines = []
        briefcase_service.weekly(db, world, notify=lambda line, fids: lines.append((line, fids)))
        assert old.status == "expired" and gone.status == "vacated"
        assert len(lines) == 2 and all(f == [fid] for _, f in lines)


def test_an_ai_promotion_puts_a_briefcase_on_its_first_ordinary_ppv(api):
    as_user, sessions = api
    wid, _ = _world(as_user)
    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        rosters = {f.id: [c.wrestler_id for c in db.query(ContractDB).filter_by(federation_id=f.id, status="active")
                          .order_by(ContractDB.id)]
                   for f in db.query(GameFederationDB).filter_by(world_id=wid, is_npc=True)}
        npc = db.get(GameFederationDB, max(rosters, key=lambda k: (len(rosters[k]), k)))
        roster = rosters[npc.id]
        event = PPVEventDB(world_id=wid, federation_id=npc.id, name="Spring Rumble",
                           scheduled_date=world.current_game_date, is_crown_jewel=False,
                           planned_main_event={}, planned_matches=[{"wrestler_ids": roster[:2]}])
        db.add(event)
        db.flush()
        show = show_service.create_show(db, wid, npc.id, "Spring Rumble", show_type="ppv",
                                        game_date=world.current_game_date, ppv_event=event)
        show_service.npc_book_card(db, show, ppv_event=event)
        ladders = [m for m in (db.get(MatchDB, s.match_id) for s in sim.card_segments(db, show) if s.match_id)
                   if briefcase_service.is_briefcase_match(m)]
        assert len(ladders) == 1
        count = db.query(MatchParticipantDB).filter_by(match_id=ladders[0].id).count()
        assert briefcase_service.MIN_LADDER_SIZE <= count <= briefcase_service.NPC_LADDER_SIZE
        people = [db.get(GameWrestlerDB, wid) for wid in roster]
        first = briefcase_service.division_for([db.get(GameWrestlerDB, p.wrestler_id) for p in
                                                db.query(MatchParticipantDB).filter_by(match_id=ladders[0].id)])
        # The other division's comes next, and only once
        after = briefcase_service.npc_ladder(db, show, npc, people)
        assert after == [] or briefcase_service.division_for(after) != first
        show.show_type = "weekly"
        assert briefcase_service.npc_ladder(db, show, npc, people) == []


def _split_brands(db, wid, fid):
    world = db.get(WorldDB, wid)
    plan = [
        {"name": "Red", "show_name": "Red Monday", "show_day": 0},
        {"name": "Blue", "show_name": "Blue Friday", "show_day": 4},
    ]
    red, blue = brand_service.split(db, world, fid, plan, lambda *a, **k: None)
    rows = {r.wrestler_id: r.brand_id for r in db.query(BrandRosterDB).filter_by(federation_id=fid)}
    reds = [w for w, b in rows.items() if b == red.id]
    blues = [w for w, b in rows.items() if b == blue.id]
    return red, blue, reds, blues


def test_cash_in_rejects_while_background_advance_is_running(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _title(db, wid, fid, ids[0])
        _give_briefcase(db, wid, fid, ids[5])
        show = _show(db, wid, fid)
        show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        show_id = show.id
        today = db.get(WorldDB, wid).current_game_date

    advance_jobs.start(wid, OWNER, 2, today)
    try:
        res = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})
        assert res.status_code == 409
        assert "advancing" in res.json()["message"].lower()
    finally:
        advance_jobs.reset()

    with sessions.begin() as db:
        case = db.query(BriefcaseDB).filter_by(federation_id=fid).one()
        assert case.status == "held"
        assert len(sim.card_segments(db, db.get(ShowDB, show_id))) == 1


def test_cash_in_serializes_with_world_lock_and_tick_lock(api, monkeypatch):
    from game_service.snapshot_service import get_world_lock

    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _title(db, wid, fid, ids[0])
        _give_briefcase(db, wid, fid, ids[5])
        show = _show(db, wid, fid)
        show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        show_id = show.id

    tick_locks = []
    orig_lock = getattr(briefcase_routes, "lock_world_for_tick", None)
    assert orig_lock is not None, "briefcase_routes must import lock_world_for_tick"

    def spy_lock(db, world_id):
        tick_locks.append(world_id)
        return orig_lock(db, world_id)

    monkeypatch.setattr(briefcase_routes, "lock_world_for_tick", spy_lock)

    result = {}

    def do_cash_in():
        result["response"] = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})

    with get_world_lock(wid):
        worker = threading.Thread(target=do_cash_in)
        worker.start()
        time.sleep(0.1)
        assert worker.is_alive(), "cash-in must wait for the world lock"
        with sessions.begin() as db:
            _run(db, wid, db.get(ShowDB, show_id))

    worker.join(timeout=5)
    assert not worker.is_alive()
    assert result["response"].status_code == 409
    assert "already run" in result["response"].json()["message"].lower()
    assert tick_locks == [wid]
    with sessions.begin() as db:
        case = db.query(BriefcaseDB).filter_by(federation_id=fid).one()
        assert case.status == "held"


def test_briefcase_targets_only_holders_brand_or_shared_titles(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        _staff(db, wid, fid, n=10)
        red, blue, reds, blues = _split_brands(db, wid, fid)
        for t in db.query(ChampionshipDB).filter_by(federation_id=fid):
            t.is_active = False
        blue_title = ChampionshipDB(
            world_id=wid, federation_id=fid, name="Blue World Title", prestige=95,
            division="open", current_holder_id=blues[0], current_reign_start="2026-01-01", brand_id=blue.id,
        )
        red_title = ChampionshipDB(
            world_id=wid, federation_id=fid, name="Red World Title", prestige=80,
            division="open", current_holder_id=reds[0], current_reign_start="2026-01-01", brand_id=red.id,
        )
        db.add_all([blue_title, red_title])
        db.flush()

        # Holder on Red must not target higher-prestige Blue title.
        case = _give_briefcase(db, wid, fid, reds[1])
        assert briefcase_service._target_title(db, case).id == red_title.id

        # Even if case.championship_id points to another brand's title (e.g. after a draft/trade), re-target.
        case.championship_id = blue_title.id
        db.flush()
        assert briefcase_service._target_title(db, case).id == red_title.id

        # If no title is available on the holder's brand or promotion-wide, target is None.
        red_title.is_active = False
        db.flush()
        assert briefcase_service._target_title(db, case) is None


def test_cash_in_enforces_brand_booking_and_title_checks(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        _staff(db, wid, fid, n=10)
        red, blue, reds, blues = _split_brands(db, wid, fid)
        for t in db.query(ChampionshipDB).filter_by(federation_id=fid):
            t.is_active = False
        world_title = _title(db, wid, fid, reds[0])  # promotion-wide title held by Red wrestler
        _give_briefcase(db, wid, fid, blues[0])  # holder is on Blue

        world = db.get(WorldDB, wid)
        red_show = show_service.create_show(
            db, wid, fid, "Red Monday", game_date=world.current_game_date, brand_id=red.id,
        )
        show_service.book_match(db, red_show.id, wid, [reds[0], reds[1]], "singles")
        for idx in range(10):
            extra = show_service.create_show(
                db, wid, fid, f"Red Extra {idx}", game_date=world.current_game_date, brand_id=red.id,
            )
            show_service.book_match(db, extra.id, wid, [reds[0], reds[1]], "singles")
        shared_ppv = show_service.create_show(
            db, wid, fid, "Shared PPV", show_type="ppv", game_date="2026-12-20",
        )
        show_service.book_match(db, shared_ppv.id, wid, [reds[0], reds[2]], "singles")
        red_show_id, shared_ppv_id = red_show.id, shared_ppv.id
        blue_id = blue.id
        world_title_id = world_title.id

    # Red's brand show must not be listed as a valid cash-in show for a Blue holder.
    listed = as_user(OWNER).get(URL.format(fid)).json()["briefcases"][0]["cash_in_shows"]
    assert [s["show_id"] for s in listed] == [shared_ppv_id]

    # Direct cash-in on Red's brand show must fail with brand booking check.
    blocked = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": red_show_id})
    assert blocked.status_code == 409
    assert "works for Blue" in blocked.json()["message"]

    # Brand title check: Blue brand title held by an unassigned wrestler booked on Red's show cannot be cashed in there.
    with sessions.begin() as db:
        unassigned = _staff(db, wid, fid, n=3)
        champ_u, holder_u, opp_u = unassigned[0], unassigned[1], unassigned[2]
        blue_title = ChampionshipDB(
            world_id=wid, federation_id=fid, name="Blue TV Title", prestige=70,
            division="open", current_holder_id=champ_u, current_reign_start="2026-01-01", brand_id=blue_id,
        )
        db.add(blue_title)
        db.flush()
        red_show = db.get(ShowDB, red_show_id)
        show_service.book_match(db, red_show.id, wid, [champ_u, opp_u], "singles")
        temp_case = BriefcaseDB(
            world_id=wid, federation_id=fid, holder_id=holder_u, championship_id=blue_title.id,
            won_on="2026-01-01", expires_on="2027-06-01", status="held",
        )
        db.add(temp_case)
        db.flush()
        with pytest.raises(briefcase_service.BriefcaseError, match="belongs to Blue"):
            briefcase_service.cash_in(db, db.get(WorldDB, wid), red_show, temp_case)
        db.delete(temp_case)
        blue_title.is_active = False

    # Cash-in on the shared PPV (no brand) succeeds for the Blue holder against the Red champion.
    ok = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": shared_ppv_id})
    assert ok.status_code == 200, ok.text
    assert ok.json()["briefcases"][0]["status"] == "pending"
    assert ok.json()["briefcases"][0]["championship_id"] == world_title_id


def test_ai_holder_does_not_cash_in_across_brands(api):
    as_user, sessions = api
    wid, _ = _world(as_user)
    with sessions.begin() as db:
        npc = db.query(GameFederationDB).filter_by(world_id=wid, is_npc=True).order_by(GameFederationDB.id).first()
        _staff(db, wid, npc.id, n=10)
        red, blue, reds, blues = _split_brands(db, wid, npc.id)
        for t in db.query(ChampionshipDB).filter_by(federation_id=npc.id):
            t.is_active = False
        _title(db, wid, npc.id, reds[0])  # promotion-wide title held by Red wrestler
        today = db.get(WorldDB, wid).current_game_date
        case = _give_briefcase(db, wid, npc.id, blues[0], expires_on=today)  # last day, Blue holder
        red_show = show_service.create_show(db, wid, npc.id, "NPC Red", game_date=today, brand_id=red.id)
        show_service.book_match(db, red_show.id, wid, [reds[0], reds[1]], "singles")
        _run(db, wid, red_show)
        assert case.status == "held"
