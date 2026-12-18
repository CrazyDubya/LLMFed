from tests.conftest import make_test_async_engine
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
"""Fan voice: per-archetype show reviews, the weekly cap, fan mail and news filters."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import get_current_user
from game_service import fan_voice_service, intent_service, llm_policy, news_service, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import (
    Base,
    ChampionshipDB,
    GameFederationDB,
    MatchDB,
    WorldDB,
    WorldNewsDB,
)

IMPACT = {
    "merch_revenue": 100,
    "segments": {
        "casual": {"population_delta": 0, "satisfaction_delta": 6.0},
        "hardcore": {"population_delta": 0, "satisfaction_delta": 2.0},
        "family": {"population_delta": 0, "satisfaction_delta": 0.0},
        "smark": {"population_delta": 0, "satisfaction_delta": -2.0},
        "lapsed": {"population_delta": -15, "satisfaction_delta": -8.0},
    },
}


def _quiet(*_args, **_kwargs):
    return None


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


@pytest.fixture(autouse=True)
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


async def _world(db):
    world = await create_world(db, "Voices", world_config={"seed": 5, "intergender": True})
    await db.commit()
    for fed in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id)):
        title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True, is_tag_team=False))).first()
        roster = await intent_service.roster(db, world.id, fed.id)
        if title and len(roster) >= 4:
            return world, fed, title, roster
    pytest.skip("generated world has no federation with a singles title and four wrestlers")


async def _show(db, world, fed, name, *, show_type="weekly", game_date=None, impact=IMPACT):
    show = await show_service.create_show(db, world.id, fed.id, name, show_type=show_type,
                                    game_date=game_date or world.current_game_date)
    show.audience_impact = impact
    show.overall_rating = 3.2
    await db.flush()
    return show


async def _reviews(db, world):
    return list((await db.scalars(select(WorldNewsDB).filter_by(world_id=world.id, category="fan_review"))).all())


# -- Reviews ------------------------------------------------------------------------

def test_each_archetype_reacts_to_its_own_change():
    show = SimpleNamespace(id="s1", name="Fall Brawl")
    reviews = fan_voice_service.template_reviews(show, IMPACT["segments"])
    assert set(reviews) == set(fan_voice_service.ARCHETYPES)
    assert reviews["casual"] in [line.format(show="Fall Brawl")
                                 for line in fan_voice_service.REVIEW_LINES["casual"]["loved"]]
    assert reviews["family"] in fan_voice_service.REVIEW_LINES["family"]["meh"]
    assert reviews["lapsed"].endswith(fan_voice_service.CHURN_TAIL)
    assert reviews == fan_voice_service.template_reviews(show, IMPACT["segments"])


async def test_review_article_names_the_show_and_uses_a_fictional_outlet(db):
    world, fed, _title, _roster = await _world(db)
    show = await _show(db, world, fed, "Fall Brawl")
    article = await fan_voice_service.write_fan_reviews(db, show, fed)
    assert article.category == "fan_review"
    assert article.headline == "What the fans thought of Fall Brawl"
    assert article.related_entities == [show.id, fed.id]
    assert article.source == news_service.OUTLETS["fan_review"]
    assert article.body.startswith("Casual fans: ")
    assert "Lapsed fans: " in article.body


async def test_no_audience_numbers_means_no_review(db):
    world, fed, _title, _roster = await _world(db)
    assert await fan_voice_service.write_fan_reviews(db, await _show(db, world, fed, "Quiet", impact=None), fed) is None


async def test_npc_weekly_reviews_stop_at_the_weekly_cap_but_ppvs_and_players_always_get_one(db):
    world, fed, _title, _roster = await _world(db)
    fed.is_npc = True
    limit = fan_voice_service.MAX_FAN_REVIEWS_PER_WEEK
    for n in range(limit + 2):
        await fan_voice_service.write_fan_reviews(db, await _show(db, world, fed, f"Weekly {n}"), fed)
    await db.flush()
    assert len(await _reviews(db, world)) == limit

    assert await fan_voice_service.write_fan_reviews(db, await _show(db, world, fed, "Big PPV", show_type="ppv"), fed)
    fed.is_npc = False
    assert await fan_voice_service.write_fan_reviews(db, await _show(db, world, fed, "Player TV"), fed)


async def test_llm_writes_reviews_and_templates_cover_the_gaps(db, monkeypatch, fake_llm):
    world, fed, _title, _roster = await _world(db)
    show = await _show(db, world, fed, "Fall Brawl")
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    fake_llm.queue("CASUAL: Loved every minute!\nHARDCORE: " + "x" * 400 + "\nSMARK: Booking was off tonight.")
    async with llm_policy.world_scope(db, world):
        article = await fan_voice_service.write_fan_reviews(db, show, fed)

    lines = dict(line.split(": ", 1) for line in article.body.split("\n\n"))
    assert lines["Casual fans"] == "Loved every minute!"
    assert lines["Smart fans"] == "Booking was off tonight."
    assert lines["Hardcore fans"] in fan_voice_service.REVIEW_LINES["hardcore"]["liked"]
    assert len(fake_llm.calls) == 1
    assert "lapsed: satisfaction -8.0, fans -15" in fake_llm.calls[0][-1].content
    assert (await llm_policy.usage_report(db, world))["today"]["by_feature"]["fan_review"]["calls"] == 1


async def test_a_played_show_gets_its_review(db):
    world, fed, _title, roster = await _world(db)
    show = await show_service.create_show(db, world.id, fed.id, "Live TV", game_date=world.current_game_date)
    await show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    await db.flush()
    await simulate_show(db, show, world, _quiet)
    await db.flush()
    if not (show.audience_impact or {}).get("segments"):
        pytest.skip("federation has no fan base to react")
    assert [a.related_entities[0] for a in await _reviews(db, world)] == [show.id]


# -- Fan mail ---------------------------------------------------------------------

async def test_player_wrestler_gets_fan_mail_after_a_title_match(db):
    world, fed, title, roster = await _world(db)
    player, npc = roster[0], roster[1]
    player.is_npc = False
    player.alignment = "heel"
    title.current_holder_id = npc.id
    show = await show_service.create_show(db, world.id, fed.id, "Title Night", game_date=world.current_game_date)
    seg = await show_service.book_match(db, show.id, world.id, [player.id, npc.id],
                                  is_title_match=True, championship_id=title.id)
    await db.flush()
    await simulate_show(db, show, world, _quiet)
    await db.flush()

    mail = list((await db.scalars(select(WorldNewsDB).filter_by(world_id=world.id, category="fan_mail"))).all())
    assert len(mail) == 1
    assert mail[0].related_entities == [player.id, seg.match_id]
    assert mail[0].headline == f"Fan mail for {player.name}"
    heel_lines = {line.format(show="Title Night", opponent=npc.name)
                  for line in fan_voice_service.FAN_MAIL_LINES["heel"]}
    assert set(mail[0].body.split("\n\n")) <= heel_lines


async def test_no_fan_mail_for_npcs_or_small_matches(db):
    world, fed, _title, roster = await _world(db)
    show = await show_service.create_show(db, world.id, fed.id, "Weekly TV", game_date=world.current_game_date)
    seg = await show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    await db.flush()
    match = await db.get(MatchDB, seg.match_id)
    match.is_completed, match.match_rating = True, 2.0
    roster[0].is_npc = False
    assert await fan_voice_service.write_fan_mail(db, show) == []
    match.match_rating = 4.5
    roster[0].is_npc = True
    assert await fan_voice_service.write_fan_mail(db, show) == []


# -- Outlets --------------------------------------------------------------------------

async def test_generated_news_uses_only_fictional_outlets(db):
    world, _fed, _title, _roster = await _world(db)
    await news_service.generate_weekly_dirt_sheet(db, world.id, world.current_game_date)
    news_service.generate_signing_news(db, world.id, "Atlas Stone", "Fed", world.current_game_date)
    await db.flush()
    sources = {n.source for n in await db.scalars(select(WorldNewsDB).filter_by(world_id=world.id))}
    assert sources and sources <= set(news_service.OUTLETS.values())


# -- The news route -------------------------------------------------------------------

@pytest.fixture
async def news_client(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'news.db'}", poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def override_db():
        async with sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: "spectator")
    async with sessions() as session:
        session.add(WorldDB(id="w", name="News World", current_game_date="2026-01-01"))
        for n, (category, related) in enumerate([
            ("show_results", ["show-1"]),
            ("fan_review", ["show-1", "fed-1"]),
            ("fan_mail", ["wrestler-1", "match-1"]),
            ("fan_mail", ["wrestler-2", "match-1"]),
        ]):
            session.add(WorldNewsDB(world_id="w", headline=f"h{n}", body="b", category=category,
                                    game_date="2026-01-01", related_entities=related))
        await session.commit()
    try:
        with TestClient(app, base_url="http://localhost") as client:
            yield client
    finally:
        await engine.dispose()


def test_news_leaves_out_fan_mail_unless_asked(news_client):
    default = news_client.get("/game/worlds/w/news").json()
    assert {n["category"] for n in default} == {"show_results", "fan_review"}
    review = next(n for n in default if n["category"] == "fan_review")
    assert review["related_entities"] == ["show-1", "fed-1"]

    mine = news_client.get("/game/worlds/w/news?category=fan_mail&entity_id=wrestler-1").json()
    assert [n["related_entities"][0] for n in mine] == ["wrestler-1"]
    assert len(news_client.get("/game/worlds/w/news?category=fan_mail").json()) == 2
    assert news_client.get("/game/worlds/w/news?limit=0").status_code == 422
