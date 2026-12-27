"""Tests for snapshot service — world state save/load."""

import gzip
import json
import pytest
import tempfile
import os
from datetime import datetime

from game_service.snapshot_service import (
    create_snapshot,
    restore_snapshot,
    export_snapshot_to_file,
    import_snapshot_from_file,
    _serialize_row,
)

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from models.db_models import Base
from models.core_models import WorldDB


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    # Import all models to register them with Base
    import models.core_models  # noqa
    import models.wrestler_models  # noqa
    import models.show_models  # noqa
    import models.social_models  # noqa
    import models.federation_models  # noqa
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def world_with_data(db_session):
    """Create a minimal world for snapshot testing."""
    world = WorldDB(name="Test World")
    db_session.add(world)
    db_session.commit()
    db_session.refresh(world)
    return world


class TestSerializeRow:
    def test_serialize_world(self, db_session, world_with_data):
        data = _serialize_row(world_with_data)
        assert data["name"] == "Test World"
        assert "id" in data


class TestCreateSnapshot:
    def test_creates_snapshot(self, db_session, world_with_data):
        snapshot = create_snapshot(db_session, world_with_data.id, "Test snapshot")
        assert "metadata" in snapshot
        assert "data" in snapshot
        assert snapshot["size_bytes"] > 0
        meta = snapshot["metadata"]
        assert meta["world_id"] == world_with_data.id
        assert meta["description"] == "Test snapshot"
        assert meta["snapshot_type"] == "manual"

    def test_snapshot_is_valid_gzip(self, db_session, world_with_data):
        snapshot = create_snapshot(db_session, world_with_data.id)
        raw = gzip.decompress(snapshot["data"])
        state = json.loads(raw)
        assert "world" in state
        assert "tables" in state

    def test_nonexistent_world_raises(self, db_session):
        with pytest.raises(ValueError, match="not found"):
            create_snapshot(db_session, "nonexistent-id")


class TestRestoreSnapshot:
    def test_branch_remaps_a_booked_tournament_bout(self, db_session, world_with_data):
        from game_service.promoter_tournament_service import book_bout, create_promoter_tournament, tournament_view
        from game_service.show_service import get_show_card
        from game_service.tournament_service import TournamentFormat
        from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, ShowDB
        from models.tournament_models import PromoterTournamentDB

        world_id = world_with_data.id
        fed = GameFederationDB(world_id=world_id, name="Cup Fed")
        wrestlers = [GameWrestlerDB(world_id=world_id, name=name) for name in ("A", "B")]
        db_session.add_all([fed, *wrestlers])
        db_session.flush()
        db_session.add_all([
            ContractDB(world_id=world_id, federation_id=fed.id, wrestler_id=w.id, start_date="2026-01-01")
            for w in wrestlers
        ])
        show = ShowDB(world_id=world_id, federation_id=fed.id, name="Opening", game_date="2026-01-02")
        db_session.add(show)
        db_session.flush()
        cup = create_promoter_tournament(
            db_session, world_id, fed.id, "Cup", TournamentFormat.DOUBLE_ELIMINATION, [w.id for w in wrestlers],
        )
        first_bout = tournament_view(db_session, cup)["bouts"][0]["match_id"]
        book_bout(db_session, world_id, fed.id, cup.id, first_bout, show.id)
        original = tournament_view(db_session, cup)["bouts"][0]

        branch = restore_snapshot(db_session, create_snapshot(db_session, world_id)["data"], create_new_world=True)
        restored = db_session.query(PromoterTournamentDB).filter_by(world_id=branch["world_id"]).one()
        assert restored.id != cup.id
        view = tournament_view(db_session, restored)
        booked = view["bouts"][0]
        assert booked["status"] == "booked"
        assert booked["show_id"] != original["show_id"]
        assert booked["match_result_id"] != original["match_result_id"]
        assert booked["match_result_id"] == get_show_card(db_session, booked["show_id"])[0].match_id
        assert booked["participant_a_id"] == view["participants"][0]["wrestler_id"]
        assert booked["participant_a_id"] != original["participant_a_id"]

    @pytest.mark.parametrize("via_http", [False, True], ids=["service", "http"])
    def test_branch_remaps_world_config(self, db_session, world_with_data, via_http):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from agent_service.database import get_db_sync
        from api_gateway.routes.snapshot_routes import router
        from api_gateway.security import get_current_user, TokenData
        from models.game_models import GameFederationDB, GameWrestlerDB, PlayerDB, UserDB

        fed = GameFederationDB(world_id=world_with_data.id, name="Request Fed")
        wrestlers = [GameWrestlerDB(world_id=world_with_data.id, name=name) for name in ["A", "B"]]
        db_session.add_all([fed, *wrestlers])
        db_session.flush()
        config = {
            "pending_match_requests": [{
                "wrestler_id": wrestlers[0].id, "opponent_id": wrestlers[1].id,
                "federation_id": fed.id, "type": "open_challenge",
            }],
            "last_match_request_dates": {wrestlers[0].id: "2026-01-01"},
            "nested": {"world_id": world_with_data.id, "empty": [[], {}], "optional": None},
            "difficulty": "normal",
        }
        world_with_data.world_config = config
        db_session.commit()
        if via_http:
            user = UserDB(username="branch-owner", email="branch@example.test", password_hash="unused")
            db_session.add(user)
            db_session.flush()
            db_session.add(PlayerDB(user_id=user.id, world_id=world_with_data.id, player_type="promoter"))
            db_session.commit()
            app = FastAPI()
            app.include_router(router)
            app.dependency_overrides[get_db_sync] = lambda: db_session
            app.dependency_overrides[get_current_user] = lambda: TokenData(user_id=user.id)
            with TestClient(app, base_url="http://localhost") as client:
                response = client.post("/game/snapshots", json={"world_id": world_with_data.id})
                assert response.status_code == 201, response.text
                snapshot_id = response.json()["snapshot_id"]
                response = client.post("/game/snapshots/restore", json={
                    "snapshot_id": snapshot_id, "create_new_world": True,
                })
                assert response.status_code == 200, response.text
                result = response.json()
        else:
            snapshot_id = None
            snapshot = create_snapshot(db_session, world_with_data.id)
            result = restore_snapshot(db_session, snapshot["data"])
        db_session.expire_all()
        branch_id = result["world_id"]
        branch = db_session.get(WorldDB, branch_id)
        branch_config = dict(branch.world_config)
        lineage = branch_config.pop("lineage")
        assert lineage["origin_world_id"] == world_with_data.id
        assert lineage["snapshot_id"] == snapshot_id
        new_ids = {w.name: w.id for w in db_session.query(GameWrestlerDB).filter_by(world_id=branch_id)}
        new_fed = db_session.query(GameFederationDB).filter_by(world_id=branch_id).one()
        assert set(new_ids.values()).isdisjoint(w.id for w in wrestlers)
        assert branch_config == {
            **config,
            "pending_match_requests": [{**config["pending_match_requests"][0],
                                        "wrestler_id": new_ids["A"], "opponent_id": new_ids["B"],
                                        "federation_id": new_fed.id}],
            "last_match_request_dates": {new_ids["A"]: "2026-01-01"},
            "nested": {**config["nested"], "world_id": branch_id},
        }
        assert db_session.get(WorldDB, world_with_data.id).world_config == config

    def test_branch_remaps_booking_vision_json(self, db_session, world_with_data):
        from models.game_models import BookingVisionDB, GameFederationDB, GameWrestlerDB

        fed = GameFederationDB(world_id=world_with_data.id, name="Vision Fed", short_name="VF")
        wrestler = GameWrestlerDB(world_id=world_with_data.id, name="Action Wrestler")
        db_session.add_all([fed, wrestler])
        db_session.flush()
        payload = {
            "wrestler_id": wrestler.id,
            "nested": [{"target": wrestler.id}, [], {}],
            "amount": 3, "enabled": True, "optional": None, "label": "unchanged",
        }
        vision = BookingVisionDB(
            world_id=world_with_data.id, federation_id=fed.id,
            crown_jewel_vision=payload, trajectories={wrestler.id: {"direction": "rising"}},
        )
        db_session.add(vision)
        db_session.commit()
        snapshot = create_snapshot(db_session, world_with_data.id)
        result = restore_snapshot(db_session, snapshot["data"])
        restored_wrestler = db_session.query(GameWrestlerDB).filter_by(world_id=result["world_id"]).one()
        restored_vision = db_session.query(BookingVisionDB).filter_by(world_id=result["world_id"]).one()
        assert restored_wrestler.id != wrestler.id
        assert restored_vision.crown_jewel_vision == {
            **payload, "wrestler_id": restored_wrestler.id,
            "nested": [{"target": restored_wrestler.id}, [], {}],
        }
        assert restored_vision.trajectories == {restored_wrestler.id: {"direction": "rising"}}
        assert vision.crown_jewel_vision == payload

    @pytest.mark.parametrize("branch", [True, False])
    def test_snapshot_excludes_account_bound_rows(self, db_session, world_with_data, branch):
        from models.game_models import UserDB, PlayerDB, PlayerActionDB

        db_session.execute(text("PRAGMA foreign_keys=ON"))
        user = UserDB(email="portable@example.com", username="portable", password_hash="unused")
        db_session.add(user)
        db_session.flush()
        player = PlayerDB(user_id=user.id, world_id=world_with_data.id, player_type="promoter")
        db_session.add(player)
        db_session.flush()
        action = PlayerActionDB(
            world_id=world_with_data.id, player_id=player.id, action_type="train", action_data={},
        )
        db_session.add(action)
        db_session.commit()
        snapshot = create_snapshot(db_session, world_with_data.id)
        tables = json.loads(gzip.decompress(snapshot["data"]))["tables"]
        assert "players" not in tables
        assert "player_actions" not in tables
        if branch:
            db_session.delete(action)
            db_session.delete(player)
            db_session.flush()
            db_session.delete(user)
            db_session.commit()
            assert db_session.query(UserDB).count() == 0
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=branch)
        assert db_session.query(WorldDB).filter_by(id=result["world_id"]).one()
        assert db_session.query(PlayerDB).count() == (0 if branch else 1)
        assert db_session.query(PlayerActionDB).count() == (0 if branch else 1)

    def test_overwrite_remaps_player_links_with_foreign_keys_on(self, db_session, world_with_data):
        from models.game_models import UserDB, PlayerDB, GameFederationDB, GameWrestlerDB

        db_session.execute(text("PRAGMA foreign_keys=ON"))
        db_session.autoflush = False
        world_id = world_with_data.id
        other_world = WorldDB(name="Other World")
        db_session.add(other_world)
        db_session.flush()

        fed = GameFederationDB(world_id=world_id, name="Apex Fed", short_name="AF")
        wrestler = GameWrestlerDB(world_id=world_id, name="Ace")
        other_fed = GameFederationDB(world_id=other_world.id, name="Other Fed", short_name="OF")
        u1 = UserDB(email="promoter@example.com", username="promoter", password_hash="unused")
        u2 = UserDB(email="wrestler@example.com", username="wrestler", password_hash="unused")
        u3 = UserDB(email="late@example.com", username="late", password_hash="unused")
        db_session.add_all([fed, wrestler, other_fed, u1, u2, u3])
        db_session.flush()

        promoter = PlayerDB(user_id=u1.id, world_id=world_id, player_type="promoter", federation_id=fed.id)
        wrestler_player = PlayerDB(user_id=u2.id, world_id=world_id, player_type="wrestler", wrestler_id=wrestler.id)
        other_player = PlayerDB(user_id=u1.id, world_id=other_world.id, player_type="promoter", federation_id=other_fed.id)
        db_session.add_all([promoter, wrestler_player, other_player])
        db_session.commit()
        old_fed_id, old_wrestler_id, other_fed_id = fed.id, wrestler.id, other_fed.id
        promoter_id, wrestler_player_id, other_player_id = promoter.id, wrestler_player.id, other_player.id

        snapshot = create_snapshot(db_session, world_id)

        # Add a federation and player after the snapshot so it does not exist in the backup.
        post_snap_fed = GameFederationDB(world_id=world_id, name="Late Fed", short_name="LF")
        db_session.add(post_snap_fed)
        db_session.flush()
        late_player = PlayerDB(user_id=u3.id, world_id=world_id, player_type="promoter", federation_id=post_snap_fed.id)
        db_session.add(late_player)
        db_session.commit()
        late_player_id = late_player.id

        result = restore_snapshot(db_session, snapshot["data"], target_world_id=world_id, create_new_world=False)
        assert result["world_id"] == world_id
        assert db_session.execute(text("PRAGMA foreign_key_check")).fetchall() == []

        restored_fed = db_session.query(GameFederationDB).filter_by(world_id=world_id).one()
        restored_wrestler = db_session.query(GameWrestlerDB).filter_by(world_id=world_id).one()
        assert restored_fed.id == old_fed_id
        assert restored_wrestler.id == old_wrestler_id

        db_session.expire_all()
        assert db_session.get(PlayerDB, promoter_id).federation_id == restored_fed.id
        assert db_session.get(PlayerDB, promoter_id).wrestler_id is None
        assert db_session.get(PlayerDB, wrestler_player_id).wrestler_id == restored_wrestler.id
        assert db_session.get(PlayerDB, wrestler_player_id).federation_id is None
        assert db_session.get(PlayerDB, late_player_id).federation_id is None
        assert db_session.get(PlayerDB, other_player_id).federation_id == other_fed_id

        # Restoring the same backup a second time must keep the same player links intact.
        result_repeat = restore_snapshot(
            db_session, snapshot["data"], target_world_id=world_id, create_new_world=False,
        )
        assert result_repeat["world_id"] == world_id
        assert db_session.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        db_session.expire_all()
        assert db_session.get(PlayerDB, promoter_id).federation_id == old_fed_id
        assert db_session.get(PlayerDB, wrestler_player_id).wrestler_id == old_wrestler_id
        assert db_session.get(PlayerDB, late_player_id).federation_id is None
        assert db_session.get(PlayerDB, other_player_id).federation_id == other_fed_id

    def test_overwrite_other_world_clears_stale_player_links(self, db_session, world_with_data):
        from models.game_models import UserDB, PlayerDB, GameFederationDB

        db_session.execute(text("PRAGMA foreign_keys=ON"))
        source_fed = GameFederationDB(world_id=world_with_data.id, name="Source Fed", short_name="SF")
        target_world = WorldDB(name="Target World")
        db_session.add_all([source_fed, target_world])
        db_session.flush()

        target_fed = GameFederationDB(world_id=target_world.id, name="Target Fed", short_name="TF")
        user = UserDB(email="target@example.com", username="target", password_hash="unused")
        db_session.add_all([target_fed, user])
        db_session.flush()
        target_player = PlayerDB(
            user_id=user.id, world_id=target_world.id, player_type="promoter", federation_id=target_fed.id,
        )
        db_session.add(target_player)
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id)
        result = restore_snapshot(
            db_session, snapshot["data"], target_world_id=target_world.id, create_new_world=False,
        )
        assert result["world_id"] == target_world.id
        assert db_session.execute(text("PRAGMA foreign_key_check")).fetchall() == []
        assert db_session.get(PlayerDB, target_player.id).federation_id is None
        assert db_session.query(GameFederationDB).filter_by(world_id=target_world.id).one().name == "Source Fed"

    @pytest.mark.parametrize("branch", [True, False])
    def test_restores_stats_segments_and_participants(self, db_session, world_with_data, branch):
        from models.game_models import (
            GameFederationDB, GameWrestlerDB, WrestlerStatsDB,
            ShowDB, ShowSegmentDB, MatchDB, MatchParticipantDB,
        )

        world_id = world_with_data.id
        fed = GameFederationDB(world_id=world_id, name="Fed", short_name="F")
        wrestler = GameWrestlerDB(world_id=world_id, name="Wrestler")
        match = MatchDB(world_id=world_id)
        db_session.add_all([fed, wrestler, match])
        db_session.flush()
        show = ShowDB(world_id=world_id, federation_id=fed.id, name="Show", game_date="2026-01-01")
        db_session.add(show)
        db_session.flush()
        db_session.add_all([
            WrestlerStatsDB(wrestler_id=wrestler.id, power=87),
            ShowSegmentDB(show_id=show.id, match_id=match.id, position=1, segment_type="match"),
            MatchParticipantDB(match_id=match.id, wrestler_id=wrestler.id),
        ])
        db_session.commit()

        snapshot = create_snapshot(db_session, world_id)
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=branch)
        restored_id = result["world_id"]
        stats = db_session.query(WrestlerStatsDB).join(GameWrestlerDB).filter(
            GameWrestlerDB.world_id == restored_id).all()
        segments = db_session.query(ShowSegmentDB).join(ShowDB).filter(ShowDB.world_id == restored_id).all()
        participants = db_session.query(MatchParticipantDB).join(MatchDB).filter(
            MatchDB.world_id == restored_id).all()
        assert (len(stats), len(segments), len(participants)) == (1, 1, 1)
        assert stats[0].power == 87
        assert participants[0].wrestler_id == stats[0].wrestler_id
        assert participants[0].match_id == segments[0].match_id
        if branch:
            assert stats[0].wrestler_id != wrestler.id

    def test_serialization_errors_propagate(self, db_session, world_with_data, monkeypatch):
        from game_service import snapshot_service

        def broken_scope(*args):
            raise RuntimeError("broken scope")

        monkeypatch.setattr(snapshot_service, "_world_scope", broken_scope)
        with pytest.raises(RuntimeError, match="broken scope"):
            create_snapshot(db_session, world_with_data.id)

    def test_unconfigured_child_scope_names_table(self):
        from sqlalchemy import Column, Integer, MetaData, Table
        from game_service.snapshot_service import _world_scope

        table = Table("unconfigured_child", MetaData(), Column("id", Integer, primary_key=True))
        with pytest.raises(ValueError, match="No world-scoping parent configured for table 'unconfigured_child'"):
            _world_scope(table, "world-id")

    @pytest.mark.parametrize("branch", [True, False])
    def test_all_world_owned_tables_round_trip(self, db_session, world_with_data, branch):
        from sqlalchemy import Integer, Float, Boolean, String, DateTime
        from game_service.snapshot_service import _model_classes_by_table, _world_scope
        from models.game_models import UserDB

        db_session.execute(text("PRAGMA foreign_keys=ON"))
        user = UserDB(email="test@example.com", username="test", password_hash="unused")
        db_session.add(user)
        db_session.flush()
        models = _model_classes_by_table()
        ids = {"worlds": world_with_data.id, "users": user.id}
        for name, model in models.items():
            if name == "worlds":
                continue
            values = {}
            for col in model.__table__.columns:
                if col.foreign_keys:
                    parent = next(iter(col.foreign_keys)).column.table.name
                    values[col.name] = ids[parent]
                elif col.name == "world_id":
                    values[col.name] = world_with_data.id
                elif col.primary_key or col.nullable or col.default is not None:
                    continue
                elif isinstance(col.type, (Integer, Float, Boolean)):
                    values[col.name] = 1
                elif isinstance(col.type, String):
                    values[col.name] = "test"
                elif isinstance(col.type, DateTime):
                    values[col.name] = datetime(2026, 1, 1)
                else:
                    values[col.name] = {}
            row = model(**values)
            db_session.add(row)
            db_session.flush()
            ids[name] = row.id
        db_session.commit()
        snapshot = create_snapshot(db_session, world_with_data.id)
        assert all(count == 1 for count in snapshot["metadata"]["table_counts"].values())
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=branch)
        for name, model in models.items():
            if name != "worlds":
                assert db_session.query(model).filter(
                    _world_scope(model.__table__, result["world_id"])).count() == 1, name
        assert db_session.query(UserDB).count() == 1

    def test_restore_creates_branch(self, db_session, world_with_data):
        snapshot = create_snapshot(db_session, world_with_data.id)
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        assert result["is_branch"] is True
        assert result["world_id"] != world_with_data.id
        assert result["original_world_id"] == world_with_data.id

    def test_restore_actually_writes_data_with_valid_foreign_keys(self, db_session):
        """restore_snapshot must persist real rows, not just return metadata."""
        from models.wrestler_models import GameWrestlerDB, ContractDB
        from models.federation_models import GameFederationDB

        fed = GameFederationDB(world_id="w-src", name="Test Fed", short_name="TF")
        db_session.add(fed)
        db_session.flush()
        wrestler = GameWrestlerDB(world_id="w-src", name="Test Wrestler")
        db_session.add(wrestler)
        db_session.flush()
        contract = ContractDB(
            world_id="w-src", wrestler_id=wrestler.id, federation_id=fed.id,
            status="active", salary_weekly=1000.0, start_date="2026-01-01",
        )
        db_session.add(contract)
        world = WorldDB(id="w-src", name="Source World")
        db_session.add(world)
        db_session.commit()

        snapshot = create_snapshot(db_session, "w-src")
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        db_session.commit()
        new_world_id = result["world_id"]

        restored_world = db_session.query(WorldDB).filter_by(id=new_world_id).first()
        assert restored_world is not None
        restored_fed = db_session.query(GameFederationDB).filter_by(world_id=new_world_id).first()
        restored_wrestler = db_session.query(GameWrestlerDB).filter_by(world_id=new_world_id).first()
        restored_contract = db_session.query(ContractDB).filter_by(world_id=new_world_id).first()
        assert restored_fed is not None
        assert restored_wrestler is not None
        assert restored_contract is not None
        # Foreign keys must point at the *restored* rows, not the originals
        assert restored_contract.federation_id == restored_fed.id
        assert restored_contract.wrestler_id == restored_wrestler.id
        assert restored_contract.federation_id != fed.id
        assert restored_contract.wrestler_id != wrestler.id


class TestExportImport:
    def test_round_trip(self, db_session, world_with_data):
        snapshot = create_snapshot(db_session, world_with_data.id, "export test")

        with tempfile.NamedTemporaryFile(suffix=".llmfed.gz", delete=False) as f:
            filepath = f.name

        try:
            export_snapshot_to_file(snapshot, filepath)
            assert os.path.exists(filepath)
            assert os.path.getsize(filepath) > 0

            data = import_snapshot_from_file(filepath)
            result = restore_snapshot(db_session, data, create_new_world=True)
            assert result["is_branch"] is True
        finally:
            os.unlink(filepath)


class TestDatabaseCheckpoints:
    def test_save_list_get_delete_snapshot_persists_in_db(self, db_session, world_with_data):
        from game_service.snapshot_service import (
            _model_classes_by_table,
            delete_snapshot,
            get_snapshot,
            list_snapshots,
            save_snapshot,
        )
        from models.core_models import SnapshotDB

        assert "world_snapshots" not in _model_classes_by_table()

        saved = save_snapshot(
            db_session,
            world_id=world_with_data.id,
            name="Before SummerSlam",
            description="Pre-PPV backup",
        )
        assert isinstance(saved, SnapshotDB)
        assert saved.name == "Before SummerSlam"
        assert saved.description == "Pre-PPV backup"
        assert saved.world_id == world_with_data.id
        assert saved.size_bytes > 0

        listed = list_snapshots(db_session, [world_with_data.id])
        assert [row.id for row in listed] == [saved.id]
        assert listed[0].name == "Before SummerSlam"

        fetched = get_snapshot(db_session, saved.id)
        assert fetched is not None
        assert fetched.data == saved.data

        saved_id = saved.id
        assert delete_snapshot(db_session, saved_id) is True
        assert get_snapshot(db_session, saved_id) is None
        assert list_snapshots(db_session, [world_with_data.id]) == []

    def test_branch_restore_stages_player_and_reverts_unclaimed_entities_to_npc(self, db_session, world_with_data):
        from models.game_models import GameFederationDB, GameWrestlerDB, PlayerDB, UserDB

        db_session.execute(text("PRAGMA foreign_keys=ON"))
        world_id = world_with_data.id
        fed_a = GameFederationDB(world_id=world_id, name="Player Fed", short_name="PF", is_npc=False)
        fed_npc = GameFederationDB(world_id=world_id, name="NPC Fed", short_name="NF", is_npc=True)
        wrestler_b = GameWrestlerDB(
            world_id=world_id,
            name="Player Wrestler",
            is_npc=False,
            personality_traits={"player_controlled": True, "style_preference": "technical"},
        )
        wrestler_npc = GameWrestlerDB(world_id=world_id, name="NPC Wrestler", is_npc=True)
        u1 = UserDB(email="p1@example.com", username="p1", password_hash="unused")
        u2 = UserDB(email="p2@example.com", username="p2", password_hash="unused")
        db_session.add_all([fed_a, fed_npc, wrestler_b, wrestler_npc, u1, u2])
        db_session.flush()
        promoter = PlayerDB(user_id=u1.id, world_id=world_id, player_type="promoter", federation_id=fed_a.id)
        wrestler_player = PlayerDB(user_id=u2.id, world_id=world_id, player_type="wrestler", wrestler_id=wrestler_b.id)
        db_session.add_all([promoter, wrestler_player])
        db_session.commit()

        snapshot = create_snapshot(db_session, world_id, name="Before Title Switch")

        # Promoter branches: keeps their remapped federation; other player's wrestler reverts to NPC.
        promoter_branch = restore_snapshot(
            db_session,
            snapshot["data"],
            create_new_world=True,
            branch_player=promoter,
            branch_name="What-if Promoter",
        )
        branch_id = promoter_branch["world_id"]
        assert db_session.get(WorldDB, branch_id).name == "What-if Promoter"
        assert promoter_branch["player"] is not None
        assert promoter_branch["player"]["user_id"] == u1.id
        assert promoter_branch["player"]["player_type"] == "promoter"
        assert promoter_branch["player"]["federation_id"] != fed_a.id

        branch_feds = {f.name: f for f in db_session.query(GameFederationDB).filter_by(world_id=branch_id)}
        branch_wrestlers = {w.name: w for w in db_session.query(GameWrestlerDB).filter_by(world_id=branch_id)}
        assert branch_feds["Player Fed"].id == promoter_branch["player"]["federation_id"]
        assert branch_feds["Player Fed"].is_npc is False
        assert branch_feds["NPC Fed"].is_npc is True
        assert branch_wrestlers["Player Wrestler"].is_npc is True
        assert branch_wrestlers["Player Wrestler"].personality_traits.get("player_controlled") is False

        # Wrestler player branches: keeps their remapped wrestler; promoter's federation reverts to NPC.
        wrestler_branch = restore_snapshot(
            db_session,
            snapshot["data"],
            create_new_world=True,
            branch_player=wrestler_player,
        )
        w_branch_id = wrestler_branch["world_id"]
        assert wrestler_branch["player"] is not None
        assert wrestler_branch["player"]["user_id"] == u2.id
        assert wrestler_branch["player"]["wrestler_id"] != wrestler_b.id
        w_branch_feds = {f.name: f for f in db_session.query(GameFederationDB).filter_by(world_id=w_branch_id)}
        w_branch_wrestlers = {w.name: w for w in db_session.query(GameWrestlerDB).filter_by(world_id=w_branch_id)}
        assert w_branch_wrestlers["Player Wrestler"].id == wrestler_branch["player"]["wrestler_id"]
        assert w_branch_wrestlers["Player Wrestler"].is_npc is False
        assert w_branch_feds["Player Fed"].is_npc is True

        # Original world & players are completely untouched.
        db_session.expire_all()
        assert db_session.get(GameFederationDB, fed_a.id).is_npc is False
        assert db_session.get(GameWrestlerDB, wrestler_b.id).is_npc is False
        assert db_session.get(PlayerDB, promoter.id).federation_id == fed_a.id
        assert db_session.get(PlayerDB, wrestler_player.id).wrestler_id == wrestler_b.id

    def test_save_snapshot_enforces_per_world_quota(self, db_session, world_with_data):
        from game_service.snapshot_service import (
            SnapshotLimitError,
            delete_snapshot,
            save_snapshot,
        )

        s1 = save_snapshot(db_session, world_with_data.id, name="Save 1", max_per_world=2)
        save_snapshot(db_session, world_with_data.id, name="Save 2", max_per_world=2)

        with pytest.raises(SnapshotLimitError):
            save_snapshot(db_session, world_with_data.id, name="Save 3", max_per_world=2)

        assert delete_snapshot(db_session, s1.id) is True
        s3 = save_snapshot(db_session, world_with_data.id, name="Save 3", max_per_world=2)
        assert s3.name == "Save 3"

    def test_late_joiner_cannot_branch_checkpoint_predating_their_entity(self, db_session, world_with_data):
        from game_service.snapshot_service import BranchPlayerMissingError
        from models.core_models import PlayerDB, UserDB, WorldDB
        from models.federation_models import GameFederationDB

        # Take checkpoint before the late joiner exists
        snapshot = create_snapshot(db_session, world_with_data.id, name="Early Save")
        worlds_before = db_session.query(WorldDB).count()

        late_user = UserDB(
            email="late@test.com", username="late_joiner", password_hash="x",
        )
        db_session.add(late_user)
        db_session.flush()
        late_fed = GameFederationDB(
            world_id=world_with_data.id, name="Late Fed", is_npc=False,
        )
        db_session.add(late_fed)
        db_session.flush()
        late_player = PlayerDB(
            user_id=late_user.id,
            world_id=world_with_data.id,
            player_type="promoter",
            federation_id=late_fed.id,
        )
        db_session.add(late_player)
        db_session.commit()

        with pytest.raises(BranchPlayerMissingError):
            restore_snapshot(
                db_session,
                snapshot["data"],
                create_new_world=True,
                branch_player=late_player,
            )

        assert db_session.query(WorldDB).count() == worlds_before

    def test_branch_canonicalizes_remapped_wrestler_relationship_pair_order(
        self, db_session, world_with_data, monkeypatch
    ):
        from models.social_models import WrestlerRelationshipDB
        from models.wrestler_models import GameWrestlerDB
        import game_service.snapshot_service as snap_mod

        w_a = GameWrestlerDB(world_id=world_with_data.id, name="Rival Alpha", is_npc=True)
        w_b = GameWrestlerDB(world_id=world_with_data.id, name="Rival Beta", is_npc=True)
        db_session.add_all([w_a, w_b])
        db_session.flush()
        w1, w2 = sorted([w_a.id, w_b.id])
        rel = WrestlerRelationshipDB(
            world_id=world_with_data.id,
            wrestler1_id=w1,
            wrestler2_id=w2,
            matches_together=5,
            rivalry_heat=70,
        )
        db_session.add(rel)
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id, name="Rivalry Save")

        # Force remapped UUIDs to reverse the sort order (first gets z-..., second gets a-...)
        counter = iter(f"{chr(ord('z') - i)}-branch-{i}" for i in range(20))
        monkeypatch.setattr(snap_mod.uuid, "uuid4", lambda: next(counter))

        result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        branch_rels = (
            db_session.query(WrestlerRelationshipDB)
            .filter_by(world_id=result["world_id"])
            .all()
        )
        assert len(branch_rels) == 1
        assert branch_rels[0].wrestler1_id < branch_rels[0].wrestler2_id
        assert branch_rels[0].matches_together == 5

    def test_branch_preserves_npc_promotion_weekly_show_days(
        self, db_session, world_with_data
    ):
        import zlib
        from models.federation_models import GameFederationDB

        feds = [
            GameFederationDB(world_id=world_with_data.id, name=f"NPC Fed {i}", is_npc=True)
            for i in range(10)
        ]
        db_session.add_all(feds)
        db_session.commit()

        orig_ids = {f.name: f.id for f in feds}
        orig_days = {f.name: zlib.crc32(f.id.encode()) % 7 for f in feds}

        snapshot = create_snapshot(db_session, world_with_data.id, name="Schedule Save")
        result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        branch_feds = (
            db_session.query(GameFederationDB)
            .filter_by(world_id=result["world_id"], is_npc=True)
            .all()
        )
        branch_by_name = {f.name: f for f in branch_feds if f.name in orig_ids}
        assert set(branch_by_name.keys()) == set(orig_ids.keys())

        for name, orig_id in orig_ids.items():
            branch_id = branch_by_name[name].id
            assert branch_id != orig_id
            assert zlib.crc32(branch_id.encode()) % 7 == orig_days[name]

    def test_branch_does_not_leak_unmapped_foreign_keys_to_original_world(
        self, db_session, world_with_data
    ):
        import gzip
        import json
        from models.federation_models import GameFederationDB, PPVEventDB
        from models.show_models import MatchDB, ShowDB, ShowSegmentDB

        fed = GameFederationDB(world_id=world_with_data.id, name="Origin Fed", is_npc=False)
        db_session.add(fed)
        db_session.flush()

        # Original world has a show, a PPV linked to that show, and a match + segment.
        orig_show = ShowDB(
            world_id=world_with_data.id,
            federation_id=fed.id,
            name="Origin PPV Show",
            show_type="ppv",
            game_date="2026-02-01",
        )
        orig_match = MatchDB(
            world_id=world_with_data.id,
            match_type="singles",
        )
        db_session.add_all([orig_show, orig_match])
        db_session.flush()

        ppv = PPVEventDB(
            world_id=world_with_data.id,
            federation_id=fed.id,
            name="Summer Bash",
            scheduled_date="2026-02-01",
            show_id=orig_show.id,
        )
        card_show = ShowDB(
            world_id=world_with_data.id,
            federation_id=fed.id,
            name="Weekly TV",
            show_type="weekly",
            game_date="2026-01-05",
        )
        db_session.add_all([ppv, card_show])
        db_session.flush()

        seg = ShowSegmentDB(
            show_id=card_show.id,
            position=1,
            segment_type="match",
            match_id=orig_match.id,
        )
        db_session.add(seg)
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id, name="Before Tear")
        # Simulate a torn READ COMMITTED snapshot where parent orig_show & orig_match
        # were missed while child ppv_events & show_segments were captured.
        state = json.loads(gzip.decompress(snapshot["data"]).decode("utf-8"))
        state["tables"]["shows"] = [
            s for s in state["tables"]["shows"] if s["id"] != orig_show.id
        ]
        state["tables"]["matches"] = [
            m for m in state["tables"]["matches"] if m["id"] != orig_match.id
        ]
        torn_blob = gzip.compress(json.dumps(state).encode("utf-8"))

        result = restore_snapshot(db_session, torn_blob, create_new_world=True)
        branch_id = result["world_id"]

        branch_ppvs = db_session.query(PPVEventDB).filter_by(world_id=branch_id).all()
        assert len(branch_ppvs) == 1
        assert branch_ppvs[0].show_id is None

        branch_segs = (
            db_session.query(ShowSegmentDB)
            .join(ShowDB, ShowSegmentDB.show_id == ShowDB.id)
            .filter(ShowDB.world_id == branch_id)
            .all()
        )
        assert all(s.match_id != orig_match.id for s in branch_segs)

    def test_skipped_parent_does_not_leave_dangling_child_fk(
        self, db_session, world_with_data
    ):
        import gzip
        import json
        from models.federation_models import GameFederationDB
        from models.show_models import PromoDB, ShowDB, ShowSegmentDB
        from models.wrestler_models import GameWrestlerDB

        fed = GameFederationDB(world_id=world_with_data.id, name="Promo Fed", is_npc=False)
        wrestler = GameWrestlerDB(world_id=world_with_data.id, name="Mic Worker")
        db_session.add_all([fed, wrestler])
        db_session.flush()

        show = ShowDB(
            world_id=world_with_data.id,
            federation_id=fed.id,
            name="Weekly Promo Show",
            show_type="weekly",
            game_date="2026-01-06",
        )
        promo = PromoDB(
            world_id=world_with_data.id,
            wrestler_id=wrestler.id,
            content="Torn promo",
        )
        db_session.add_all([show, promo])
        db_session.flush()

        seg = ShowSegmentDB(
            show_id=show.id,
            position=1,
            segment_type="promo",
            promo_id=promo.id,
        )
        db_session.add(seg)
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id, name="Before Promo Tear")
        # Remove the wrestler so the promo is orphaned and skipped during restore;
        # the show segment referencing that skipped promo must also be skipped,
        # not inserted with a dangling remapped promo_id.
        state = json.loads(gzip.decompress(snapshot["data"]).decode("utf-8"))
        state["tables"]["game_wrestlers"] = [
            w for w in state["tables"]["game_wrestlers"] if w["id"] != wrestler.id
        ]
        torn_blob = gzip.compress(json.dumps(state).encode("utf-8"))

        result = restore_snapshot(db_session, torn_blob, create_new_world=True)
        branch_id = result["world_id"]

        branch_promos = db_session.query(PromoDB).filter_by(world_id=branch_id).all()
        assert branch_promos == []
        branch_segs = (
            db_session.query(ShowSegmentDB)
            .join(ShowDB, ShowSegmentDB.show_id == ShowDB.id)
            .filter(ShowDB.world_id == branch_id, ShowSegmentDB.segment_type == "promo")
            .all()
        )
        assert branch_segs == []


class TestSnapshotRestoreOptimizations:
    def test_inspect_cached_at_most_once_per_model_class(
        self, db_session, world_with_data, monkeypatch
    ):
        from models.federation_models import GameFederationDB
        from models.wrestler_models import GameWrestlerDB
        from game_service import snapshot_service

        feds = [
            GameFederationDB(world_id=world_with_data.id, name=f"Fed {i}")
            for i in range(4)
        ]
        wrestlers = [
            GameWrestlerDB(world_id=world_with_data.id, name=f"Wrestler {i}")
            for i in range(8)
        ]
        db_session.add_all([*feds, *wrestlers])
        db_session.commit()

        snapshot_service._model_column_metadata.cache_clear()
        orig_inspect = snapshot_service.inspect
        inspected_classes = []

        def spy_inspect(subject, *args, **kwargs):
            if isinstance(subject, type):
                inspected_classes.append(subject)
            return orig_inspect(subject, *args, **kwargs)

        monkeypatch.setattr(snapshot_service, "inspect", spy_inspect)

        snapshot = create_snapshot(db_session, world_with_data.id)
        restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        restore_snapshot(
            db_session,
            snapshot["data"],
            target_world_id=world_with_data.id,
            create_new_world=False,
        )

        # Each model class should be inspected at most once across serialize + restores.
        assert len(inspected_classes) == len(set(inspected_classes))
        assert inspected_classes.count(GameWrestlerDB) == 1
        assert inspected_classes.count(GameFederationDB) == 1
        assert inspected_classes.count(WorldDB) == 1

    def test_bulk_insert_reduces_child_table_insert_statements(
        self, db_session, world_with_data
    ):
        from sqlalchemy import event
        from models.federation_models import GameFederationDB
        from models.show_models import MatchDB, MatchParticipantDB
        from models.wrestler_models import ContractDB, GameWrestlerDB

        fed = GameFederationDB(world_id=world_with_data.id, name="Bulk Fed")
        wrestlers = [
            GameWrestlerDB(world_id=world_with_data.id, name=f"Bulk Wrestler {i}")
            for i in range(10)
        ]
        matches = [
            MatchDB(world_id=world_with_data.id, match_type="singles")
            for _ in range(5)
        ]
        db_session.add_all([fed, *wrestlers, *matches])
        db_session.flush()
        db_session.add_all([
            ContractDB(
                world_id=world_with_data.id,
                federation_id=fed.id,
                wrestler_id=w.id,
                start_date="2026-01-01",
            )
            for w in wrestlers
        ])
        db_session.add_all([
            MatchParticipantDB(match_id=matches[i // 2].id, wrestler_id=w.id)
            for i, w in enumerate(wrestlers)
        ])
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id)

        insert_statements = []

        def count_inserts(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("INSERT"):
                insert_statements.append(statement)

        engine = db_session.get_bind()
        event.listen(engine, "before_cursor_execute", count_inserts)
        try:
            result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        finally:
            event.remove(engine, "before_cursor_execute", count_inserts)

        branch_id = result["world_id"]
        assert db_session.query(GameWrestlerDB).filter_by(world_id=branch_id).count() == 10
        assert db_session.query(ContractDB).filter_by(world_id=branch_id).count() == 10
        assert db_session.query(MatchDB).filter_by(world_id=branch_id).count() == 5
        assert (
            db_session.query(MatchParticipantDB)
            .join(MatchDB)
            .filter(MatchDB.world_id == branch_id)
            .count()
            == 10
        )

        # 1 INSERT for worlds + 1 bulk INSERT per populated child table (5 child tables = 6 total),
        # far fewer than the 36 individual rows restored.
        assert len(insert_statements) == 6

    def test_preserve_ids_overwrite_skips_remap(
        self, db_session, world_with_data, monkeypatch
    ):
        from models.show_models import MatchDB
        from models.wrestler_models import GameWrestlerDB
        from game_service import snapshot_service

        wrestler = GameWrestlerDB(world_id=world_with_data.id, name="Original Ace")
        db_session.add(wrestler)
        db_session.flush()
        match = MatchDB(
            world_id=world_with_data.id,
            winner_id=wrestler.id,
            simulation_log=[{"actor_id": wrestler.id, "move": "Suplex"}],
            commentary={"source": "template", "lines": [{"spot_index": 0, "line": "What a throw!"}]},
        )
        db_session.add(match)
        db_session.flush()
        wrestler_id = wrestler.id
        match_id = match.id
        world_with_data.world_config = {"featured_wrestler": wrestler_id}
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id)

        remap_calls = []

        def spy_remap(value, id_map):
            remap_calls.append(value)
            raise AssertionError("_remap_value should not be called when preserve_ids is True")

        monkeypatch.setattr(snapshot_service, "_remap_value", spy_remap)

        result = restore_snapshot(
            db_session,
            snapshot["data"],
            target_world_id=world_with_data.id,
            create_new_world=False,
        )
        assert result["world_id"] == world_with_data.id
        assert remap_calls == []

        db_session.expire_all()
        restored_match = db_session.query(MatchDB).filter_by(world_id=world_with_data.id).one()
        assert restored_match.id == match_id
        assert restored_match.winner_id == wrestler_id
        assert restored_match.simulation_log == [{"actor_id": wrestler_id, "move": "Suplex"}]
        assert restored_match.commentary == {
            "source": "template",
            "lines": [{"spot_index": 0, "line": "What a throw!"}],
        }

    def test_branch_skips_commentary_remap_but_remaps_simulation_log(
        self, db_session, world_with_data, monkeypatch
    ):
        from models.show_models import MatchDB
        from models.wrestler_models import GameWrestlerDB
        from game_service import snapshot_service

        w1 = GameWrestlerDB(world_id=world_with_data.id, name="Hero")
        w2 = GameWrestlerDB(world_id=world_with_data.id, name="Villain")
        db_session.add_all([w1, w2])
        db_session.flush()

        commentary_payload = {
            "source": "template",
            "team": {"pbp": {"name": "Dale"}, "color": {"name": "Rhonda"}},
            "intro": [{"speaker": "pbp", "name": "Dale", "line": "Welcome ringside!"}],
            # Include an old ID sentinel to prove commentary is never traversed by _remap_value.
            "lines": [{"spot_index": 0, "speaker": "color", "name": "Rhonda", "line": w1.id}],
            "recap": "A classic bout.",
            "generated_date": "2026-01-02",
        }
        sim_log = [
            {"tick": 1, "attacker_id": w1.id, "defender_id": w2.id, "move": "Dropkick"},
            {"tick": 2, "winner_id": w1.id, "finish": "pinfall"},
        ]
        match = MatchDB(
            world_id=world_with_data.id,
            winner_id=w1.id,
            simulation_log=sim_log,
            commentary=commentary_payload,
        )
        db_session.add(match)
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id)

        orig_remap = snapshot_service._remap_value
        remapped_top_level = []

        def spy_remap(value, id_map):
            remapped_top_level.append(value)
            return orig_remap(value, id_map)

        monkeypatch.setattr(snapshot_service, "_remap_value", spy_remap)

        result = restore_snapshot(db_session, snapshot["data"], create_new_world=True)
        branch_id = result["world_id"]

        branch_wrestlers = {
            w.name: w.id
            for w in db_session.query(GameWrestlerDB).filter_by(world_id=branch_id)
        }
        branch_match = db_session.query(MatchDB).filter_by(world_id=branch_id).one()

        assert branch_wrestlers["Hero"] != w1.id
        assert branch_wrestlers["Villain"] != w2.id
        assert branch_match.winner_id == branch_wrestlers["Hero"]
        assert branch_match.simulation_log == [
            {
                "tick": 1,
                "attacker_id": branch_wrestlers["Hero"],
                "defender_id": branch_wrestlers["Villain"],
                "move": "Dropkick",
            },
            {"tick": 2, "winner_id": branch_wrestlers["Hero"], "finish": "pinfall"},
        ]
        assert branch_match.commentary == commentary_payload
        assert commentary_payload not in remapped_top_level

    def test_legacy_snapshot_with_heterogeneous_row_keys_uses_column_defaults(
        self, db_session, world_with_data
    ):
        from models.show_models import MatchDB

        m1 = MatchDB(world_id=world_with_data.id, match_type="singles", crowd_heat=80)
        m2 = MatchDB(world_id=world_with_data.id, match_type="tag_team", crowd_heat=90)
        db_session.add_all([m1, m2])
        db_session.commit()

        snapshot = create_snapshot(db_session, world_with_data.id)
        state = json.loads(gzip.decompress(snapshot["data"]).decode("utf-8"))
        # Simulate a legacy row missing a newer column that has a SQLAlchemy default.
        for row in state["tables"]["matches"]:
            if row["match_type"] == "tag_team":
                row.pop("crowd_heat", None)
        legacy_blob = gzip.compress(json.dumps(state).encode("utf-8"))

        result = restore_snapshot(db_session, legacy_blob, create_new_world=True)
        restored = {
            m.match_type: m
            for m in db_session.query(MatchDB).filter_by(world_id=result["world_id"]).all()
        }
        assert restored["singles"].crowd_heat == 80
        assert restored["tag_team"].crowd_heat == 50


def test_a_checkpoint_holds_the_same_json_whatever_the_batch(db_session, world_with_data):
    from game_service import snapshot_service
    from models.game_models import GameWrestlerDB

    world_id = world_with_data.id
    db_session.add_all([GameWrestlerDB(world_id=world_id, name=f"Extra {i} \u00e9") for i in range(5)])
    db_session.flush()  # rows still unsaved are part of the checkpoint too
    state = json.loads(gzip.decompress(create_snapshot(db_session, world_id)["data"]))
    for model in snapshot_service._model_classes_by_table().values():
        if model.__tablename__ == "worlds":
            continue
        rows = db_session.query(model).filter(snapshot_service._world_scope(model.__table__, world_id)).all()
        plain = json.loads(json.dumps([snapshot_service._serialize_row(row) for row in rows], default=str))
        assert state["tables"][model.__tablename__] == plain, model.__tablename__
