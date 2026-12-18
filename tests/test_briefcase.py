"""Briefcases: won in a ladder match, cashed in on the champion whenever the holder chooses."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import briefcase_service, live_show_service, show_service
from game_service import show_simulation_service as sim
from models.core_models import UserDB
from models.db_models import Base
from models.game_models import (
    BriefcaseDB, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, PPVEventDB, ShowSegmentDB, WorldDB,
)

OWNER, RIVAL = "owner", "rival"
URL = "/game/federations/{}/briefcase"


@pytest.fixture
async def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (OWNER, RIVAL):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": OWNER}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


def _world(as_user, user=OWNER, seed=5):
    response = as_user(user).post("/game/new-game", json={
        "world": {"name": f"{user} world", "world_config": {"seed": seed}},
        "player": {"player_type": "promoter", "federation_name": f"{user} Wrestling"},
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body["world_id"], body["federation_id"]


async def _staff(db, wid, fid, n=8):
    """Move n healthy wrestlers of one division to the player's promotion, and return their ids."""
    contracts = (list((await db.scalars(select(ContractDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id).where(GameWrestlerDB.world_id == wid, ContractDB.status == "active", ContractDB.federation_id != fid, GameWrestlerDB.is_injured.is_not(True), GameWrestlerDB.is_active.is_(True)).order_by(ContractDB.id))).all()))
    by_gender = {}
    for c in contracts:
        by_gender.setdefault((await db.get(GameWrestlerDB, c.wrestler_id)).gender, []).append(c)
    picked = max(by_gender.values(), key=len)[:n]
    for c in picked:
        c.federation_id = fid
    await db.flush()
    return [c.wrestler_id for c in picked]


async def _title(db, wid, fid, holder_id):
    champ = ChampionshipDB(world_id=wid, federation_id=fid, name="Grand Title", prestige=90,
                           division="open", current_holder_id=holder_id, current_reign_start="2026-01-01")
    db.add(champ)
    await db.flush()
    return champ


async def _show(db, wid, fid, name="Monday Brawl"):
    world = await db.get(WorldDB, wid)
    return await show_service.create_show(db, wid, fid, name, game_date=world.current_game_date)


async def _run(db, wid, show):
    world = await db.get(WorldDB, wid)
    return await sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))


async def _give_briefcase(db, wid, fid, holder_id, expires_on="2027-06-01"):
    case = BriefcaseDB(world_id=wid, federation_id=fid, holder_id=holder_id, won_on="2026-01-01",
                       expires_on=expires_on, status="held")
    db.add(case)
    await db.flush()
    return case


async def test_booking_rules_for_a_briefcase_ladder_match(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        show = await _show(db, wid, fid)
        champ = await _title(db, wid, fid, ids[7])
        with pytest.raises(ValueError, match="ladder match"):
            await show_service.book_match(db, show.id, wid, ids[:3], "triple_threat", stipulation="Briefcase")
        with pytest.raises(ValueError, match="at least 3"):
            await show_service.book_match(db, show.id, wid, ids[:2], "ladder", stipulation="Briefcase")
        with pytest.raises(ValueError, match="title match"):
            await show_service.book_match(db, show.id, wid, ids[:3], "ladder", stipulation="Briefcase",
                                    is_title_match=True, championship_id=champ.id)
        with pytest.raises(ValueError, match="from the briefcase itself"):
            await show_service.book_match(db, show.id, wid, ids[:2], "singles", stipulation="Briefcase cash-in")
        await show_service.book_match(db, show.id, wid, ids[:4], "ladder", stipulation="Briefcase")
        with pytest.raises(ValueError, match="already booked"):
            await show_service.book_match(db, show.id, wid, ids[4:7], "ladder", stipulation="Briefcase")


async def test_the_ladder_winner_gets_the_briefcase(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        await _title(db, wid, fid, ids[7])
        show = await _show(db, wid, fid)
        seg = await show_service.book_match(db, show.id, wid, ids[:4], "ladder", stipulation="Briefcase",
                                      planned_winner_id=ids[2])
        await _run(db, wid, show)
        winner = (await db.get(MatchDB, seg.match_id)).winner_id
        today = (await db.get(WorldDB, wid)).current_game_date
    assert winner
    body = as_user(OWNER).get(URL.format(fid)).json()
    case = body["briefcase"]
    assert case["holder_id"] == winner and case["status"] == "held"
    assert case["championship_name"] == "Grand Title" and case["days_left"] == 365
    assert body["can_contest"] is False and "already" in body["contest_blocked_by"]
    async with sessions.begin() as db:
        assert await briefcase_service.can_contest(db, fid, today) is not None


async def test_cash_in_lands_right_after_the_champions_match(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    _world(as_user, RIVAL, seed=6)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        champ = await _title(db, wid, fid, ids[0])
        await _give_briefcase(db, wid, fid, ids[5])
        show = await _show(db, wid, fid)
        first = (await show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")).id
        last = (await show_service.book_match(db, show.id, wid, [ids[2], ids[3]], "singles")).id
        show_id, champ_id = show.id, champ.id

    assert as_user(RIVAL).post(URL.format(fid) + "/cash-in", json={"show_id": show_id}).status_code == 403
    listed = as_user(OWNER).get(URL.format(fid)).json()["cash_in_shows"]
    assert [s["show_id"] for s in listed] == [show_id]

    body = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})
    assert body.status_code == 200, body.text
    assert body.json()["briefcase"]["status"] == "pending"
    again = as_user(OWNER).post(URL.format(fid) + "/cash-in", json={"show_id": show_id})
    assert again.status_code == 409

    async with sessions.begin() as db:
        order = [s.id for s in await sim.card_segments(db, await db.get(type(show), show_id))]
        cash_seg = order[1]
        assert order[0] == first and order[2] == last
        match = await db.get(MatchDB, (await db.get(ShowSegmentDB, cash_seg)).match_id)
        assert match.is_title_match and match.championship_id == champ_id
        await _run(db, wid, await db.get(type(show), show_id))
        case = (await db.scalars(select(BriefcaseDB).filter_by(federation_id=fid))).one()
        assert case.status == "cashed" and case.outcome in ("won", "lost")
        holder_now = (await db.get(ChampionshipDB, champ_id)).current_holder_id
        assert (holder_now == ids[5]) == (case.outcome == "won")
    assert as_user(OWNER).get(URL.format(fid)).json()["briefcase"] is None


async def test_live_cash_in_runs_next_and_taking_it_off_the_card_gives_it_back(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        await _title(db, wid, fid, ids[0])
        case = await _give_briefcase(db, wid, fid, ids[5])
        show = await _show(db, wid, fid)
        await show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        later = await show_service.book_match(db, show.id, wid, [ids[2], ids[3]], "singles")
        world = await db.get(WorldDB, wid)
        await live_show_service.start(db, world, show)
        await live_show_service.step(db, world, show, live_show_service.narrative_logger(db, world))
        seg = await briefcase_service.cash_in(db, world, show, case)
        assert sim.next_segment(await sim.card_segments(db, show), show.live_state).id == seg.id
        assert (await db.get(ShowSegmentDB, later.id)).position > seg.position

        await show_service.remove_segment(db, show.id, seg.id)
        assert case.status == "held" and case.cash_in_match_id is None


async def test_an_ai_holder_cashes_in_before_the_year_runs_out(api):
    as_user, sessions = api
    wid, _ = _world(as_user)
    async with sessions.begin() as db:
        npc = (await db.scalars(select(GameFederationDB).filter_by(world_id=wid, is_npc=True).order_by(GameFederationDB.id))).first()
        roster = [c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(federation_id=npc.id, status="active").order_by(ContractDB.id))]
        people = [await db.get(GameWrestlerDB, r) for r in roster]
        people = [p for p in people if p.is_active and not p.is_injured]
        a = people[0]
        same = [p for p in people[1:] if p.gender == a.gender]
        b, holder = same[0], same[1]
        champ = await _title(db, wid, npc.id, a.id)
        today = (await db.get(WorldDB, wid)).current_game_date
        case = await _give_briefcase(db, wid, npc.id, holder.id, expires_on=today)  # last day: must cash in
        show = await _show(db, wid, npc.id, "AI Night")
        await show_service.book_match(db, show.id, wid, [a.id, b.id], "singles")
        events = (await _run(db, wid, show))["events"]
        assert case.status == "cashed"
        assert any("cash-in" in e for e in events)
        assert (await db.get(ChampionshipDB, champ.id)).current_holder_id in (a.id, holder.id)


async def test_a_player_holder_never_cashes_in_on_its_own(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        await _title(db, wid, fid, ids[0])
        today = (await db.get(WorldDB, wid)).current_game_date
        case = await _give_briefcase(db, wid, fid, ids[5], expires_on=today)
        show = await _show(db, wid, fid)
        await show_service.book_match(db, show.id, wid, [ids[0], ids[1]], "singles")
        await _run(db, wid, show)
        assert case.status == "held"


async def test_briefcases_run_out_or_leave_with_the_holder(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        ids = await _staff(db, wid, fid)
        world = await db.get(WorldDB, wid)
        old = await _give_briefcase(db, wid, fid, ids[0], expires_on="2000-01-01")
        gone = await _give_briefcase(db, wid, fid, ids[1])
        (await db.execute(update(ContractDB).filter_by(wrestler_id=ids[1], federation_id=fid).values({"status": "expired"}))).rowcount
        lines = []
        await briefcase_service.weekly(db, world, notify=lambda line, fids: lines.append((line, fids)))
        assert old.status == "expired" and gone.status == "vacated"
        assert len(lines) == 2 and all(f == [fid] for _, f in lines)


async def test_an_ai_promotion_puts_a_briefcase_on_its_first_ordinary_ppv(api):
    as_user, sessions = api
    wid, _ = _world(as_user)
    async with sessions.begin() as db:
        world = await db.get(WorldDB, wid)
        rosters = {f.id: [c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(federation_id=f.id, status="active").order_by(ContractDB.id))]
                   for f in await db.scalars(select(GameFederationDB).filter_by(world_id=wid, is_npc=True))}
        npc = await db.get(GameFederationDB, max(rosters, key=lambda k: (len(rosters[k]), k)))
        roster = rosters[npc.id]
        event = PPVEventDB(world_id=wid, federation_id=npc.id, name="Spring Rumble",
                           scheduled_date=world.current_game_date, is_crown_jewel=False,
                           planned_main_event={}, planned_matches=[{"wrestler_ids": roster[:2]}])
        db.add(event)
        await db.flush()
        show = await show_service.create_show(db, wid, npc.id, "Spring Rumble", show_type="ppv",
                                        game_date=world.current_game_date, ppv_event=event)
        await show_service.npc_book_card(db, show, ppv_event=event)
        ladders = [m for m in [await db.get(MatchDB, s.match_id) for s in await sim.card_segments(db, show) if s.match_id]
                   if briefcase_service.is_briefcase_match(m)]
        assert len(ladders) == 1
        count = (await db.scalar(select(func.count()).select_from(MatchParticipantDB).filter_by(match_id=ladders[0].id)) or 0)
        assert briefcase_service.MIN_LADDER_SIZE <= count <= briefcase_service.NPC_LADDER_SIZE
        assert not await briefcase_service.npc_should_contest(db, show, npc, False)
