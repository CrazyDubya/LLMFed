from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Stats, records and wrestler pages."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import record_book
from models.game_models import (
    Base, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB,
    MatchParticipantDB, ShowDB, ShowSegmentDB, StorylineDB, StorylineParticipantDB, UserDB, WorldDB,
    WrestlerRelationshipDB,
)


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _seed(db):
    """Ace beats Brute three times, then loses to Cole; Brute and Cole wrestle once more."""
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed", short_name="F", is_npc=True))
    people = {n: GameWrestlerDB(id=n.lower(), world_id="w", name=n, popularity=60, hometown="Reno")
              for n in ("Ace", "Brute", "Cole", "Manager")}
    db.add_all(people.values())
    db.add(ContractDB(world_id="w", federation_id="f", wrestler_id="ace", start_date="2026-01-01"))
    await db.flush()
    bouts = [  # date, winner, loser, rating
        ("2026-02-01", "ace", "brute", 3.0),
        ("2026-02-08", "ace", "brute", 4.5),
        ("2026-02-15", "ace", "brute", 3.5),
        ("2026-02-22", "cole", "ace", 2.0),
        ("2026-03-01", "brute", "cole", 4.75),
    ]
    for i, (day, winner, loser, rating) in enumerate(bouts):
        show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Show {i}", game_date=day,
                      is_completed=True)
        match = MatchDB(id=f"m{i}", world_id="w", winner_id=winner, match_rating=rating, is_completed=True)
        db.add_all([show, match])
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, match_id=match.id, position=1, segment_type="match"))
        db.add_all([MatchParticipantDB(match_id=match.id, wrestler_id=winner, role="competitor", is_winner=True),
                    MatchParticipantDB(match_id=match.id, wrestler_id=loser, role="competitor", is_winner=False)])
        if i == 1:
            db.add(MatchParticipantDB(match_id=match.id, wrestler_id="manager", role="manager", is_winner=False))
    title = ChampionshipDB(id="t", world_id="w", federation_id="f", name="World Title", current_holder_id="cole")
    db.add(title)
    await db.flush()
    db.add_all([
        ChampionshipHistoryDB(championship_id="t", wrestler_id="ace", reign_start="2026-01-01",
                              reign_end="2026-02-22", defenses=3),
        ChampionshipHistoryDB(championship_id="t", wrestler_id="cole", reign_start="2026-02-22", defenses=0),
    ])
    db.add_all([
        WrestlerRelationshipDB(world_id="w", wrestler1_id="ace", wrestler2_id="brute", rivalry_heat=70,
                               matches_together=3, chemistry_score=3.67, real_relationship="enemies"),
        WrestlerRelationshipDB(world_id="w", wrestler1_id="cole", wrestler2_id="ace", rivalry_heat=20,
                               matches_together=1),
        WrestlerRelationshipDB(world_id="w", wrestler1_id="ace", wrestler2_id="manager", rivalry_heat=0,
                               kayfabe_alignment="allies", real_relationship="romantic"),
    ])
    feud = StorylineDB(id="sl", world_id="w", federation_id="f", name="Bad Blood", storyline_type="feud",
                       status="resolved", heat=40)
    db.add(feud)
    await db.flush()
    db.add_all([StorylineParticipantDB(storyline_id="sl", wrestler_id="ace", role="protagonist"),
                StorylineParticipantDB(storyline_id="sl", wrestler_id="brute", role="antagonist")])
    await db.flush()
    return people


async def test_a_wrestler_page_has_their_record_and_streaks(db):
    people = await _seed(db)
    page = await record_book.wrestler_page(db, people["Ace"], "2026-06-01")
    assert page["federation"] == "Fed" and page["hometown"] == "Reno"
    rec = page["record"]
    assert (rec["matches"], rec["wins"], rec["losses"], rec["draws"]) == (4, 3, 1, 0)
    assert rec["win_rate"] == 0.75 and rec["avg_rating"] == 3.25
    assert rec["current_streak"] == {"kind": "loss", "count": 1}
    assert rec["longest_win_streak"] == 3


async def test_a_wrestler_page_has_titles_best_matches_rivals_and_allies(db):
    people = await _seed(db)
    page = await record_book.wrestler_page(db, people["Ace"], "2026-06-01")
    assert page["titles"] == [{"championship_id": "t", "title": "World Title", "reign_start": "2026-01-01",
                               "reign_end": "2026-02-22", "days": 52, "defenses": 3, "current": False}]
    best = page["best_matches"]
    assert [m["rating"] for m in best] == [4.5, 3.5, 3.0, 2.0]
    assert best[0]["opponents"] == ["Brute"]   # the manager at ringside isn't an opponent
    assert best[0]["show"] == "Show 1" and best[0]["date"] == "2026-02-08"
    assert [r["wrestler"] for r in page["rivals"]] == ["Brute", "Cole"]
    assert page["rivals"][0]["record"] == {"wins": 3, "losses": 0, "draws": 0}
    assert page["rivals"][1]["record"] == {"wins": 0, "losses": 1, "draws": 0}
    assert page["allies"] == [{"wrestler_id": "manager", "wrestler": "Manager", "kind": "allies", "matches": 0}]
    assert page["storylines"][0]["against"] == ["Brute"]


async def test_a_wrestler_page_leaves_out_anything_backstage(db):
    people = await _seed(db)
    text = repr(await record_book.wrestler_page(db, people["Ace"], "2026-06-01"))
    for word in ("enemies", "romantic", "salary", "morale", "merchandise"):
        assert word not in text


async def test_a_new_wrestler_has_an_empty_page(db):
    people = await _seed(db)
    db.add(GameWrestlerDB(id="new", world_id="w", name="Rookie"))
    await db.flush()
    page = await record_book.wrestler_page(db, await db.get(GameWrestlerDB, "new"), "2026-06-01")
    assert page["record"]["matches"] == 0 and page["record"]["avg_rating"] is None
    assert page["record"]["current_streak"] == {"kind": None, "count": 0}
    assert page["titles"] == page["best_matches"] == page["rivals"] == []
    assert people  # seeded world untouched


async def test_the_record_book(db):
    await _seed(db)
    book = await record_book.record_book(db, "w", "2026-06-01")
    assert [(r["wrestler"], r["days"], r["current"]) for r in book["longest_reigns"]] == [
        ("Cole", 99, True), ("Ace", 52, False)]
    assert [m["rating"] for m in book["best_matches"]] == [4.75, 4.5, 3.5, 3.0, 2.0]
    assert [w["name"] for w in book["best_matches"][0]["wrestlers"]] == ["Brute", "Cole"]
    assert book["win_streaks"][0] == {"wrestler_id": "ace", "wrestler": "Ace", "streak": 3, "active": False}
    assert {(s["wrestler"], s["active"]) for s in book["win_streaks"][1:]} == {("Cole", False), ("Brute", True)}
    assert book["most_wins"][0] == {"wrestler_id": "ace", "wrestler": "Ace", "wins": 3, "matches": 4}


async def test_an_empty_world_has_an_empty_record_book(db):
    db.add(WorldDB(id="e", name="Empty"))
    await db.flush()
    book = await record_book.record_book(db, "e", None)
    assert book == {"world_id": "e", "longest_reigns": [], "best_matches": [], "win_streaks": [], "most_wins": []}


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "records.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        for uid in ("u-host", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_players_read_pages_and_outsiders_get_nothing(api):
    client, tokens, sessions = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Records", "world_config": {"seed": 4}, "history_years": 10},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    async with sessions() as db:
        wrestler_id = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=wid))).first().id

    book = client.get(f"/game/worlds/{wid}/records", headers=tokens["host"])
    assert book.status_code == 200 and book.json()["longest_reigns"]
    page = client.get(f"/game/wrestlers/{wrestler_id}/page", headers=tokens["host"])
    assert page.status_code == 200 and page.json()["wrestler_id"] == wrestler_id

    assert client.get(f"/game/worlds/{wid}/records", headers=tokens["out"]).status_code == 404
    assert client.get(f"/game/wrestlers/{wrestler_id}/page", headers=tokens["out"]).status_code == 404
    assert client.get("/game/wrestlers/nope/page", headers=tokens["host"]).status_code == 404
