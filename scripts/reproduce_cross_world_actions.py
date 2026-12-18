"""Run with PYTHONPATH=. OTEL_SDK_DISABLED=true .venv/bin/python scripts/reproduce_cross_world_actions.py."""

import asyncio
import json

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.world_ticker import WorldTicker
from models.game_models import Base, ContractDB, GameWrestlerDB, WrestlerStatsDB, UserDB


def main():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def init():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add(UserDB(id="evidence-user", email="evidence@example.test", username="evidence", password_hash="unused"))
            await db.commit()

    asyncio.run(init())

    async def override_get_db():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id="evidence-user")
    try:
        with TestClient(app, base_url="http://localhost") as client:
            worlds = [client.post("/game/worlds", json={"name": name}).json() for name in ("A", "B")]
            a, b = [w["id"] for w in worlds]
            player_response = client.post("/game/players", json={
                "world_id": b, "player_type": "promoter", "federation_name": "Evidence B",
            })
            assert player_response.status_code == 201, player_response.text
            federation = player_response.json()["federation_id"]

            async def setup_targets():
                async with sessions() as db:
                    active_ids = select(ContractDB.wrestler_id).filter_by(status="active")
                    free_agents = list((await db.scalars(
                        select(GameWrestlerDB).where(
                            GameWrestlerDB.world_id == a,
                            ~GameWrestlerDB.id.in_(active_ids),
                        ).limit(2)
                    )).all())
                    assert len(free_agents) == 2
                    trainee, agent = free_agents
                    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=trainee.id))).one()
                    stats.power = 57
                    await db.commit()
                    return trainee.id, trainee.world_id, agent.id, agent.world_id

            trainee_id, trainee_world, agent_id, agent_world = asyncio.run(setup_targets())

            async def state():
                async with sessions() as db:
                    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=trainee_id))).one()
                    contracts = list((await db.scalars(select(ContractDB).filter_by(wrestler_id=agent_id))).all())
                    return {
                        "train": {"world": "A" if trainee_world == a else "B", "power": stats.power},
                        "sign": {"world": "A" if agent_world == a else "B", "contracts": [
                            {"world": "B" if c.world_id == b else "A", "status": c.status}
                            for c in contracts
                        ]},
                    }

            print("BEFORE", json.dumps(asyncio.run(state()), sort_keys=True))
            for kind, data in [
                ("train", {"wrestler_id": trainee_id, "stat": "power"}),
                ("sign_wrestler", {"wrestler_id": agent_id, "federation_id": federation}),
            ]:
                response = client.post(f"/game/worlds/{b}/actions", json={
                    "action_type": kind, "action_data": data,
                })
                print("QUEUE", kind, response.status_code, response.json().get("message", "accepted"))

            async def process():
                async with sessions() as db:
                    await WorldTicker(db, b)._process_player_actions()
                    await db.commit()

            asyncio.run(process())
            actions = client.get(f"/game/worlds/{b}/actions").json()
            print("PROCESSED", json.dumps([{k: item[k] for k in ("action_type", "status", "result")}
                                           for item in actions], sort_keys=True))
            print("AFTER", json.dumps(asyncio.run(state()), sort_keys=True))
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


if __name__ == "__main__":
    main()
