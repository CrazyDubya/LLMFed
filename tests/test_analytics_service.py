"""Tests for analytics service."""

from tests.conftest import make_test_async_engine
import json
import math
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import get_current_user, TokenData
from models.db_models import Base
from models.core_models import WorldDB
from models.wrestler_models import GameWrestlerDB
from models.show_models import MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from models.wrestler_models import ContractDB
from models.federation_models import GameFederationDB
from game_service.analytics_service import match_quality_distribution, world_summary
from game_service.show_service import book_match, create_show


@pytest.fixture
async def db_session():
    engine = make_test_async_engine()
    import models.core_models  # noqa
    import models.wrestler_models  # noqa
    import models.show_models  # noqa
    import models.social_models  # noqa
    import models.federation_models  # noqa
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()
    await engine.dispose()


@pytest.fixture
def analytics_client(db_session):
    overrides = app.dependency_overrides.copy()
    sessions = async_sessionmaker(bind=db_session.bind, expire_on_commit=False)

    async def _override_db():
        async with sessions() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id="analytics-user", role="admin")
    try:
        yield TestClient(app, base_url="http://localhost")
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)


@pytest.fixture
async def world_with_matches(db_session):
    world = WorldDB(name="Analytics World")
    db_session.add(world)
    await db_session.flush()
    winner = GameWrestlerDB(world_id=world.id, name="The Champion")
    loser = GameWrestlerDB(world_id=world.id, name="The Challenger")
    db_session.add_all([winner, loser])
    await db_session.flush()
    match = MatchDB(
        world_id=world.id, winner_id=winner.id, is_completed=True,
        match_rating=4.5, crowd_heat=85,
    )
    db_session.add(match)
    await db_session.flush()
    db_session.add_all([
        MatchParticipantDB(match_id=match.id, wrestler_id=winner.id, is_winner=True),
        MatchParticipantDB(match_id=match.id, wrestler_id=loser.id),
    ])
    await db_session.commit()
    return world, winner, loser, match


class TestMatchQuality:
    @pytest.mark.parametrize("ratings", [
        [i / 2 for i in range(11)] + [
            math.nextafter(tie, direction)
            for tie in (i / 2 + 0.25 for i in range(10))
            for direction in (-math.inf, tie, math.inf)
        ],
        [0.1, 0.1, 2.1, 2.2],
    ])
    async def test_response_matches_legacy_rounding(self, analytics_client, db_session, ratings):
        world = WorldDB(name="Match Quality World")
        db_session.add(world)
        await db_session.flush()
        db_session.add_all(MatchDB(world_id=world.id, match_rating=rating) for rating in ratings)
        await db_session.commit()

        response = analytics_client.get(f"/game/analytics/world/{world.id}/match-quality")

        buckets = Counter(f"{round(rating * 2) / 2:.1f}" for rating in ratings)
        expected = {
            "total_matches": len(ratings),
            "avg_rating": round(sum(ratings) / len(ratings), 2),
            "min_rating": round(min(ratings), 2),
            "max_rating": round(max(ratings), 2),
            "distribution": dict(sorted(buckets.items())),
        }
        assert response.status_code == 200
        assert response.content == json.dumps(expected, separators=(",", ":")).encode()

    async def test_world_and_federation_filters(self, analytics_client, db_session):
        world = WorldDB(name="Match Quality World")
        other_world = WorldDB(name="Other World")
        db_session.add_all([world, other_world])
        await db_session.flush()
        federation = GameFederationDB(world_id=world.id, name="Match Quality Federation")
        other_federation = GameFederationDB(world_id=world.id, name="Other Federation")
        db_session.add_all([federation, other_federation])
        await db_session.flush()

        # Rated unfinished matches and repeated show links contribute as before.
        for rating, match_world, match_fed, links in [
            (0.0, world, federation, 2),
            (None, world, federation, 1),
            (2.5, world, other_federation, 1),
            (3.0, world, federation, 0),
            (5.0, other_world, federation, 1),
        ]:
            match = MatchDB(world_id=match_world.id, match_rating=rating)
            db_session.add(match)
            await db_session.flush()
            for _ in range(links):
                show = ShowDB(
                    world_id=match_world.id, federation_id=match_fed.id,
                    name="Show", game_date="2026-01-01",
                )
                db_session.add(show)
                await db_session.flush()
                db_session.add(ShowSegmentDB(show_id=show.id, match_id=match.id, position=0, segment_type="match"))
        await db_session.commit()

        path = f"/game/analytics/world/{world.id}/match-quality"
        response = analytics_client.get(path)
        assert response.status_code == 200
        assert response.content == (
            b'{"total_matches":3,"avg_rating":1.83,"min_rating":0.0,"max_rating":3.0,'
            b'"distribution":{"0.0":1,"2.5":1,"3.0":1}}'
        )
        response = analytics_client.get(path, params={"federation_id": federation.id})
        assert response.status_code == 200
        assert response.content == (
            b'{"total_matches":2,"avg_rating":0.0,"min_rating":0.0,"max_rating":0.0,"distribution":{"0.0":2}}'
        )
        for path, params in [
            (path, {"federation_id": "unknown"}),
            ("/game/analytics/world/empty/match-quality", {}),
        ]:
            response = analytics_client.get(path, params=params)
            assert response.status_code == 200
            assert response.content == b'{"total_matches":0,"distribution":{}}'

    @pytest.mark.parametrize("repeats", [1, 1000])
    async def test_database_returns_one_row_per_bucket(self, db_session, repeats):
        world = WorldDB(name="Match Quality World")
        db_session.add(world)
        await db_session.flush()
        world_id = world.id
        await db_session.execute(MatchDB.__table__.insert(), [
            {"world_id": world_id, "match_rating": i / 2}
            for _ in range(repeats)
            for i in range(11)
        ])
        await db_session.commit()

        selected_rows = []

        @event.listens_for(db_session.sync_session, "do_orm_execute", retval=True)
        def count_result_rows(state):
            result = state.invoke_statement().freeze()
            selected_rows.append(len(result.data))
            return result()

        result = await match_quality_distribution(db_session, world_id)

        assert result["total_matches"] == 11 * repeats
        assert selected_rows == [11]


class TestAnalyticsRoutes:
    async def test_federation_health_uses_world_scoped_metrics(self, analytics_client, db_session, world_with_matches):
        world, wrestler, _, _ = world_with_matches
        other_world = WorldDB(name="Other World")
        federation = GameFederationDB(world_id=world.id, name="Analytics Federation", budget=12345.67)
        db_session.add_all([other_world, federation])
        await db_session.flush()
        for data_world in (world, other_world):
            db_session.add_all([
                ContractDB(
                    world_id=data_world.id, federation_id=federation.id, wrestler_id=wrestler.id,
                    start_date="2026-01-01", status="active",
                ),
                ShowDB(
                    world_id=data_world.id, federation_id=federation.id, name="Weekly Show",
                    game_date="2026-01-01", is_completed=True, gate_revenue=1000,
                ),
            ])
        await db_session.commit()

        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/federation/{federation.id}"
        )

        assert response.status_code == 200
        assert response.json()["balance"] == 12345.67
        assert response.json()["roster_count"] == 1
        assert response.json()["shows_completed"] == 1
        assert response.json()["total_gate_revenue"] == 1000

    async def test_federation_health_counts_all_completed_shows(self, analytics_client, db_session):
        world = WorldDB(name="Long-running World")
        db_session.add(world)
        await db_session.flush()
        federation = GameFederationDB(world_id=world.id, name="Long-running Federation")
        db_session.add(federation)
        await db_session.flush()
        db_session.add_all([
            ShowDB(
                world_id=world.id, federation_id=federation.id, name="Weekly Show",
                game_date=f"2026-01-{day:02d}", is_completed=True, gate_revenue=100,
                overall_rating=5 if day == 1 else 2,
                tv_rating=3 if day == 1 else 0 if day % 2 == 0 else None,
            )
            for day in range(1, 22)
        ])
        db_session.add(ShowDB(
            world_id=world.id, federation_id=federation.id, name="Upcoming Show",
            game_date="2026-01-22", is_completed=False, gate_revenue=999,
        ))
        await db_session.commit()

        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/federation/{federation.id}"
        )

        assert response.status_code == 200
        body = response.json()
        assert (body["shows_completed"], body["total_gate_revenue"]) == (21, 2100)
        assert body["avg_gate_revenue"] == 100
        assert body["avg_show_rating"] == 2.14
        assert body["avg_tv_rating"] == 3

    @pytest.mark.parametrize(("resource", "model"), [
        ("wrestler", GameWrestlerDB),
        ("federation", GameFederationDB),
    ])
    async def test_analytics_rejects_cross_world_resource(self, analytics_client, db_session, resource, model):
        owner = WorldDB(name="Owner World")
        other = WorldDB(name="Other World")
        db_session.add_all([owner, other])
        await db_session.flush()
        entity = model(world_id=owner.id, name="Owner World Entity")
        db_session.add(entity)
        await db_session.commit()

        response = analytics_client.get(f"/game/analytics/world/{other.id}/{resource}/{entity.id}")

        assert response.status_code == 404
        assert response.json()["message"] == f"{resource.title()} not found"

    def test_leaderboard_with_matches(self, analytics_client, world_with_matches):
        world, winner, loser, _ = world_with_matches
        response = analytics_client.get(f"/game/analytics/world/{world.id}/leaderboard")
        assert response.status_code == 200
        assert response.json() == [
            {"wrestler_id": winner.id, "name": winner.name, "total_matches": 1,
             "wins": 1, "win_rate": 1.0, "avg_match_rating": 4.5},
            {"wrestler_id": loser.id, "name": loser.name, "total_matches": 1,
             "wins": 0, "win_rate": 0.0, "avg_match_rating": 4.5},
        ]

    async def test_leaderboard_aggregates_every_counted_match(self, analytics_client, db_session, world_with_matches):
        world, winner, loser, _ = world_with_matches
        other = WorldDB(name="Elsewhere")
        db_session.add(other)
        await db_session.flush()
        for world_id, winner_id, rating, completed in [
            (world.id, loser.id, 3.0, True),
            (world.id, loser.id, 0.0, True),
            (world.id, winner.id, None, True),
            (world.id, None, 1.0, True),
            (world.id, loser.id, 1.0, False),
            (other.id, loser.id, 1.0, True),
        ]:
            match = MatchDB(world_id=world_id, winner_id=winner_id, match_rating=rating, is_completed=completed)
            db_session.add(match)
            await db_session.flush()
            db_session.add_all([
                MatchParticipantDB(match_id=match.id, wrestler_id=winner.id, is_winner=winner_id == winner.id),
                MatchParticipantDB(match_id=match.id, wrestler_id=loser.id, is_winner=winner_id == loser.id),
            ])
        await db_session.commit()

        response = analytics_client.get(f"/game/analytics/world/{world.id}/leaderboard?metric=wins")

        assert response.status_code == 200
        assert response.json() == [
            {"wrestler_id": winner.id, "name": winner.name, "total_matches": 5,
             "wins": 2, "win_rate": 0.4, "avg_match_rating": 2.83},
            {"wrestler_id": loser.id, "name": loser.name, "total_matches": 5,
             "wins": 2, "win_rate": 0.4, "avg_match_rating": 2.83},
        ]

    @pytest.mark.parametrize("result", ["win", "loss"])
    def test_wrestler_with_matches(self, analytics_client, world_with_matches, result):
        world, winner, loser, match = world_with_matches
        wrestler = winner if result == "win" else loser
        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/wrestler/{wrestler.id}"
        )
        assert response.status_code == 200
        body = response.json()
        assert body["name"] == wrestler.name
        assert body["total_matches"] == 1
        assert body["wins"] == (result == "win")
        assert body["losses"] == (result == "loss")
        assert body["draws"] == 0
        assert body["avg_match_rating"] == 4.5
        assert body["recent_matches"] == [{
            "match_id": match.id, "match_type": "singles", "result": result,
            "rating": 4.5, "crowd_heat": 85,
        }]

    async def test_empty_leaderboard(self, analytics_client, db_session):
        world = WorldDB(name="No matches")
        db_session.add(world)
        await db_session.flush()
        wrestler = GameWrestlerDB(world_id=world.id, name="Debutant")
        db_session.add(wrestler)
        await db_session.commit()
        response = analytics_client.get(f"/game/analytics/world/{world.id}/leaderboard")
        assert response.status_code == 200
        assert response.json() == []
        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/wrestler/{wrestler.id}"
        )
        assert response.status_code == 200
        assert response.json()["name"] == "Debutant"
        assert response.json()["total_matches"] == 0
        assert response.json()["recent_matches"] == []

    async def test_draw_only_wrestlers_appear_on_leaderboard(self, analytics_client, db_session):
        world = WorldDB(name="Draw Only World")
        db_session.add(world)
        await db_session.flush()
        wrestlers = [GameWrestlerDB(world_id=world.id, name=name) for name in ("A", "B")]
        db_session.add_all(wrestlers)
        await db_session.flush()
        db_session.add_all([
            MatchDB(
                world_id=world.id, is_completed=completed, finish_type=finish, match_rating=rating,
                participants=[MatchParticipantDB(wrestler_id=wrestler.id) for wrestler in wrestlers],
            )
            for completed, finish, rating in [(True, "time_limit_draw", 4.0), (False, None, None)]
        ])
        await db_session.commit()

        response = analytics_client.get(f"/game/analytics/world/{world.id}/leaderboard?metric=total_matches")

        assert response.status_code == 200
        assert {row["wrestler_id"]: row for row in response.json()} == {
            wrestler.id: {
                "wrestler_id": wrestler.id, "name": wrestler.name, "total_matches": 1,
                "wins": 0, "win_rate": 0.0, "avg_match_rating": 4.0,
            }
            for wrestler in wrestlers
        }

    async def test_head_to_head_counts_time_limit_draw(self, analytics_client, db_session, world_with_matches):
        world, wrestler_a, wrestler_b, _ = world_with_matches
        for winner_id, finish_type, rating, is_completed in [
            (wrestler_a.id, "pinfall", 3.5, True),
            (wrestler_b.id, "pinfall", 0.0, True),
            (None, "time_limit_draw", 5.0, True),
            (None, None, None, False),
        ]:
            db_session.add(MatchDB(
                world_id=world.id, winner_id=winner_id, finish_type=finish_type,
                match_rating=rating, is_completed=is_completed,
                participants=[
                    MatchParticipantDB(wrestler_id=wrestler.id, is_winner=wrestler.id == winner_id)
                    for wrestler in (wrestler_a, wrestler_b)
                ],
            ))
        await db_session.commit()

        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/head-to-head",
            params={"a": wrestler_a.id, "b": wrestler_b.id},
        )

        assert response.status_code == 200
        body = response.json()
        assert (body["total_matches"], body["draws"], body["a_wins"], body["b_wins"]) == (4, 1, 2, 1)
        assert body["avg_match_rating"] == 4.33
        assert body["best_match_rating"] == 5.0

    async def test_head_to_head_returns_empty_history_for_new_pair(self, analytics_client, db_session, world_with_matches):
        world, wrestler_a, _, _ = world_with_matches
        wrestler_b = GameWrestlerDB(world_id=world.id, name="New Challenger")
        db_session.add(wrestler_b)
        await db_session.commit()

        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/head-to-head",
            params={"a": wrestler_a.id, "b": wrestler_b.id},
        )

        assert response.status_code == 200
        assert response.json() == {
            "wrestler_a_id": wrestler_a.id, "wrestler_b_id": wrestler_b.id,
            "total_matches": 0, "a_wins": 0, "b_wins": 0, "draws": 0, "other_wins": 0,
            "avg_match_rating": 0.0, "best_match_rating": 0.0,
        }

    async def test_head_to_head_credits_tag_partners(self, analytics_client, db_session, world_with_matches):
        world, finisher, opponent, _ = world_with_matches
        partner = GameWrestlerDB(world_id=world.id, name="Winning Partner")
        other_opponent = GameWrestlerDB(world_id=world.id, name="Other Opponent")
        db_session.add_all([partner, other_opponent])
        await db_session.flush()
        db_session.add(MatchDB(
            world_id=world.id, match_type="tag_team", winner_id=finisher.id, is_completed=True,
            participants=[
                MatchParticipantDB(wrestler_id=wrestler.id, team=team, is_winner=team == 0)
                for wrestler, team in [(finisher, 0), (partner, 0), (opponent, 1), (other_opponent, 1)]
            ],
        ))
        await db_session.commit()

        for second, expected in [(finisher, (1, 1)), (opponent, (1, 0))]:
            response = analytics_client.get(
                f"/game/analytics/world/{world.id}/head-to-head",
                params={"a": partner.id, "b": second.id},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["total_matches"] == 1
            assert (body["a_wins"], body["b_wins"]) == expected
            assert body["draws"] == body["other_wins"] == 0

    @pytest.mark.parametrize("compare_self", [False, True])
    async def test_head_to_head_separates_third_party_wins(
        self, analytics_client, db_session, world_with_matches, compare_self
    ):
        world, wrestler_a, wrestler_b, _ = world_with_matches
        wrestler_c = GameWrestlerDB(world_id=world.id, name="The Third Wrestler")
        db_session.add(wrestler_c)
        await db_session.flush()
        db_session.add_all([
            MatchDB(
                world_id=world.id, finish_type="time_limit_draw", is_completed=True,
                participants=[
                    MatchParticipantDB(wrestler_id=wrestler.id)
                    for wrestler in (wrestler_a, wrestler_b)
                ],
            ),
            MatchDB(
                world_id=world.id, match_type="triple_threat",
                winner_id=wrestler_c.id, finish_type="pinfall", is_completed=True,
                participants=[
                    MatchParticipantDB(wrestler_id=wrestler.id, is_winner=wrestler == wrestler_c)
                    for wrestler in (wrestler_a, wrestler_b, wrestler_c)
                ],
            ),
        ])
        await db_session.commit()

        response = analytics_client.get(
            f"/game/analytics/world/{world.id}/head-to-head",
            params={"a": wrestler_a.id, "b": (wrestler_a if compare_self else wrestler_b).id},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["draws"] == 1
        assert body["other_wins"] == 1
        assert (body["total_matches"], body["a_wins"], body["b_wins"]) == (3, 1, 0)

    @pytest.mark.parametrize("route", ["wrestler", "head-to-head", "leaderboard"])
    async def test_draw_counts_but_booked_winner_does_not(self, analytics_client, db_session, world_with_matches, route):
        world, winner, loser, played = world_with_matches
        draw = MatchDB(
            world_id=world.id, is_completed=True, finish_type="time_limit_draw", match_rating=3.5,
            participants=[MatchParticipantDB(wrestler_id=wrestler.id) for wrestler in (winner, loser)],
        )
        db_session.add(draw)
        federation = GameFederationDB(world_id=world.id, name="Analytics Federation")
        db_session.add(federation)
        await db_session.flush()
        show = await create_show(db_session, world.id, federation.id, "Upcoming Show")
        segment = await book_match(
            db_session, show.id, world.id, [winner.id, loser.id], planned_winner_id=loser.id,
        )
        await db_session.commit()
        await db_session.refresh(segment, ["match"])
        assert segment.match.winner_id == loser.id
        assert not segment.match.is_completed

        path = f"/game/analytics/world/{world.id}/{route}"
        if route == "wrestler":
            path += f"/{loser.id}"
        elif route == "head-to-head":
            path += f"?a={winner.id}&b={loser.id}"
        response = analytics_client.get(path)
        assert response.status_code == 200
        body = response.json()

        if route == "wrestler":
            assert body["total_matches"] == 2
            assert (body["wins"], body["losses"], body["draws"], body["win_rate"]) == (0, 1, 1, 0.0)
            assert (body["avg_match_rating"], body["best_match_rating"]) == (4.0, 4.5)
            assert {match["match_id"]: match["result"] for match in body["recent_matches"]} == {
                played.id: "loss", draw.id: "draw",
            }
        elif route == "head-to-head":
            assert (body["a_wins"], body["b_wins"], body["draws"], body["total_matches"]) == (1, 0, 1, 2)
            assert body["avg_match_rating"] == 4.0
        else:
            assert body == [
                {"wrestler_id": winner.id, "name": winner.name, "total_matches": 2,
                 "wins": 1, "win_rate": 0.5, "avg_match_rating": 4.0},
                {"wrestler_id": loser.id, "name": loser.name, "total_matches": 2,
                 "wins": 0, "win_rate": 0.0, "avg_match_rating": 4.0},
            ]

    @pytest.mark.parametrize("resource", ["wrestler", "federation"])
    def test_analytics_rejects_missing_resource(self, analytics_client, world_with_matches, resource):
        world, _, _, _ = world_with_matches
        response = analytics_client.get(f"/game/analytics/world/{world.id}/{resource}/missing")
        assert response.status_code == 404
        assert response.json()["message"] == f"{resource.title()} not found"

    def test_invalid_leaderboard_limit(self, analytics_client):
        response = analytics_client.get("/game/analytics/world/missing/leaderboard?limit=0")
        assert response.status_code == 422


def test_fed_roster_uses_wrestler_name(tmp_path, monkeypatch):
    import asyncio
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from typer.testing import CliRunner
    from cli.main import app as cli_app
    from models.db_models import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'roster.db'}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def _seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            world = WorldDB(name="Analytics World")
            db.add(world)
            await db.flush()
            winner = GameWrestlerDB(world_id=world.id, name="Ace")
            federation = GameFederationDB(world_id=world.id, name="Analytics Federation")
            db.add_all([winner, federation])
            await db.flush()
            db.add(ContractDB(
                world_id=world.id, federation_id=federation.id, wrestler_id=winner.id,
                start_date="2026-01-01", status="active",
            ))
            await db.commit()
            return federation.id, winner.name

    federation_id, winner_name = asyncio.run(_seed())
    monkeypatch.setattr("cli.main._get_db", sessions)
    try:
        result = CliRunner().invoke(cli_app, ["fed", "roster", federation_id])
    finally:
        asyncio.run(engine.dispose())
    assert result.exit_code == 0, result.exception
    assert winner_name in result.stdout


class TestWorldSummary:
    async def test_returns_summary(self, db_session):
        world = WorldDB(name="Analytics World")
        db_session.add(world)
        await db_session.commit()
        await db_session.refresh(world)

        result = await world_summary(db_session, world.id)
        assert result["name"] == "Analytics World"
        assert result["federations"] == 0
        assert result["wrestlers"] == 0
        assert result["total_matches"] == 0

    async def test_nonexistent_world(self, db_session):
        result = await world_summary(db_session, "fake-id")
        assert result.get("error") == "World not found"
