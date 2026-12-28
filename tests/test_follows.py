"""Follow wrestlers: the list, the daily check and its alerts, and who may follow."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import follow_service as fs
from game_service import notification_service, snapshot_service
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    NotificationDB, ShowDB, ShowSegmentDB, UserDB, WorldDB, WrestlerFollowDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed(db):
    db.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    db.add(WorldDB(id="w", name="W", current_game_date="2026-03-01"))
    db.add_all([GameFederationDB(id="f", world_id="w", name="Night Fight"),
                GameFederationDB(id="g", world_id="w", name="Day Brawl")])
    db.add(GameWrestlerDB(id="a", world_id="w", name="Ace Storm", popularity=70))
    db.add(GameWrestlerDB(id="b", world_id="w", name="Bea Bolt"))
    db.add(ContractDB(id="c1", world_id="w", wrestler_id="a", federation_id="f", start_date="2026-01-01",
                      end_date="2026-12-31"))
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="World Title"))
    db.flush()
    return db.get(WorldDB, "w")


def _alerts(db):
    return [(n.title, n.body) for n in db.query(NotificationDB).filter_by(user_id="u", kind="follow")
            .order_by(NotificationDB.created_at, NotificationDB.id)]


def test_following_records_where_the_wrestler_stands(db):
    _seed(db)
    row = fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    assert row.last_state == {"federation_id": "f", "contract_ends": "2026-12-31", "titles": [],
                              "injured": False, "active": True}
    assert fs.follow(db, "u", db.get(GameWrestlerDB, "a")).id == row.id
    assert fs.is_following(db, "u", "a") and not fs.is_following(db, "u", "b")
    assert fs.unfollow(db, "u", "a") and not fs.is_following(db, "u", "a")


def test_a_person_follows_at_most_twenty_five_per_world(db):
    _seed(db)
    for i in range(fs.LIMIT):
        db.add(GameWrestlerDB(id=f"x{i}", world_id="w", name=f"X {i}"))
    db.flush()
    for i in range(fs.LIMIT):
        fs.follow(db, "u", db.get(GameWrestlerDB, f"x{i}"))
    with pytest.raises(fs.FollowError):
        fs.follow(db, "u", db.get(GameWrestlerDB, "a"))


def test_the_daily_check_alerts_once_per_change(db):
    world = _seed(db)
    fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    assert fs.tick(db, world, "2026-03-02") == 0
    db.get(ChampionshipDB, "t").current_holder_id = "a"
    db.get(GameWrestlerDB, "a").is_injured = True
    db.flush()
    assert fs.tick(db, world, "2026-03-03") == 1
    assert _alerts(db) == [("Ace Storm won the World Title.", "Ace Storm is hurt.")]
    assert fs.tick(db, world, "2026-03-04") == 0


def test_moves_title_losses_recovery_and_retirement(db):
    world = _seed(db)
    db.get(ChampionshipDB, "t").current_holder_id = "a"
    db.get(GameWrestlerDB, "a").is_injured = True
    db.flush()
    fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    db.get(ChampionshipDB, "t").current_holder_id = None
    db.get(GameWrestlerDB, "a").is_injured = False
    db.get(ContractDB, "c1").status = "released"
    db.add(ContractDB(world_id="w", wrestler_id="a", federation_id="g", start_date="2026-03-02"))
    db.flush()
    fs.tick(db, world, "2026-03-03")
    db.get(GameWrestlerDB, "a").is_active = False
    db.flush()
    fs.tick(db, world, "2026-03-04")
    assert _alerts(db) == [
        ("Ace Storm signed with Day Brawl.", "Ace Storm lost the World Title. Ace Storm is cleared to wrestle again."),
        ("Ace Storm has retired.", ""),
    ]


def test_a_free_agent_is_named_as_one(db):
    world = _seed(db)
    fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    db.get(ContractDB, "c1").status = "expired"
    db.flush()
    fs.tick(db, world, "2026-03-02")
    assert _alerts(db) == [("Ace Storm is a free agent.", "")]


def test_switching_the_kind_off_stops_alerts_but_keeps_the_list_current(db):
    world = _seed(db)
    notification_service.set_prefs(db, "u", {"follow": False})
    row = fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    db.get(GameWrestlerDB, "a").is_injured = True
    db.flush()
    assert fs.tick(db, world, "2026-03-02") == 0
    assert row.last_state["injured"] is True


def test_the_list_shows_last_match_and_hides_books_from_outsiders(db):
    _seed(db)
    db.add(ShowDB(id="s", world_id="w", federation_id="f", name="Show 1", game_date="2026-02-01", is_completed=True))
    db.add(MatchDB(id="m", world_id="w", is_completed=True, match_rating=3.75))
    db.flush()
    db.add(ShowSegmentDB(show_id="s", match_id="m", position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id="m", wrestler_id="a", is_winner=False),
                MatchParticipantDB(match_id="m", wrestler_id="b", is_winner=True)])
    db.get(ChampionshipDB, "t").current_holder_id = "a"
    db.flush()
    fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    fs.follow(db, "u", db.get(GameWrestlerDB, "b"))
    view = fs.view(db, "u", "w")
    ace, bea = view["following"]
    assert ace["promotion"] == "Night Fight" and ace["titles"] == ["World Title"]
    assert ace["contract_ends"] is None
    assert ace["last_match"] == {"date": "2026-02-01", "show": "Show 1", "show_id": "s", "result": "lost",
                                 "rating": 3.75}
    assert bea["last_match"]["result"] == "won" and bea["promotion"] is None
    assert fs.view(db, "u", "w", lambda fid: fid == "f")["following"][0]["contract_ends"] == "2026-12-31"


def test_checkpoints_do_not_copy_follows():
    assert not {"wrestler_follows", "subject_follows"} & set(snapshot_service._model_classes_by_table())


def test_rewinding_in_place_keeps_follows_on_wrestlers_the_checkpoint_has(db):
    from sqlalchemy import text
    db.execute(text("PRAGMA foreign_keys=ON"))
    _seed(db)
    fs.follow(db, "u", db.get(GameWrestlerDB, "a"))
    fs.follow(db, "u", db.get(GameWrestlerDB, "b"))
    db.commit()
    snap = snapshot_service.create_snapshot(db, "w")
    db.add(GameWrestlerDB(id="late", world_id="w", name="Late Arrival"))
    db.flush()
    fs.follow(db, "u", db.get(GameWrestlerDB, "late"))
    db.commit()

    snapshot_service.restore_snapshot(db, snap["data"], target_world_id="w", create_new_world=False)
    db.commit()

    assert db.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    kept = db.query(WrestlerFollowDB).filter_by(user_id="u", world_id="w").all()
    assert sorted(f.wrestler_id for f in kept) == ["a", "b"]
    assert all(f.last_state is None for f in kept)


# -- routes -----------------------------------------------------------------

def test_players_follow_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user

    engine = create_engine(f"sqlite:///{tmp_path / 'fol.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        s.commit()
    who = {"user": "u-host"}

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "Fol", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    with sessions() as s:
        wrestler = s.query(GameWrestlerDB).filter_by(world_id=wid).first().id
    assert client.put(f"/game/wrestlers/{wrestler}/follow").json() == {"wrestler_id": wrestler, "following": True}
    assert client.get(f"/game/wrestlers/{wrestler}/follow").json()["following"] is True
    listing = client.get(f"/game/worlds/{wid}/follows")
    assert listing.status_code == 200 and [x["wrestler_id"] for x in listing.json()["following"]] == [wrestler]
    who["user"] = "u-out"
    assert client.put(f"/game/wrestlers/{wrestler}/follow").status_code == 404
    assert client.get(f"/game/worlds/{wid}/follows").status_code == 404
    who["user"] = "u-host"
    assert client.delete(f"/game/wrestlers/{wrestler}/follow").json()["following"] is False
    with sessions() as s:
        assert s.query(WrestlerFollowDB).count() == 0
    client.close()
    engine.dispose()
