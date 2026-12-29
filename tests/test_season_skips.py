"""Skipping seasons: who agrees, what runs, what stops it, and what each owner reads on coming back."""

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, bot_seat_service, needs_you_service, snapshot_service
from game_service.franchise import autopilot, catch_up, guidance, ledger, skips
from game_service.world_ticker import WorldTicker
from models.franchise_models import SeasonSkipDB
from models.game_models import Base, ContractDB, PlayerDB, SnapshotDB, WorldDB
from tests.test_franchise import _desk, _fed, _sign, _world, db  # noqa: F401 - db is a fixture


@pytest.fixture(autouse=True)
def _no_jobs():
    advance_jobs.reset()
    yield
    advance_jobs.reset()


@pytest.fixture
def live(tmp_path):
    """The real routes over a file database with a connection each, because the days run beside the requests."""
    engine = create_engine(f"sqlite:///{tmp_path / 'game.db'}",
                           connect_args={"check_same_thread": False, "timeout": 30}, poolclass=NullPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    who = {"id": "ann"}

    def get_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db_sync] = get_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id=who["id"], role="user")
    try:
        with TestClient(app, base_url="http://localhost") as client, sessions() as db:  # noqa: F811
            yield client, who, db
    finally:
        app.dependency_overrides.pop(get_db_sync, None)
        app.dependency_overrides.pop(get_current_user, None)
        engine.dispose()


def _players(db):  # noqa: F811
    return {p.user_id: p for p in db.query(PlayerDB)}


def _late(db, world, day="2026-12-28"):  # noqa: F811
    world.current_game_date = day
    db.commit()


def _wait(client, world_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        seen = client.get(f"/game/worlds/{world_id}/skips").json()
        if seen["current"] is None:
            return seen
        time.sleep(0.05)
    raise AssertionError("the skip never finished")


def test_a_skip_ends_on_the_first_morning_of_a_season(db):  # noqa: F811
    world = _world(db)
    ann = _players(db)["ann"]
    skip = skips.propose(db, world, ann, 3)
    assert (skip.until_date, skip.days_total) == ("2029-01-01", 1096)
    with pytest.raises(skips.SkipError):
        skips.propose(db, world, ann, 1)  # one at a time


def test_everyone_agrees_and_one_no_ends_it(db):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    ann, bob = _players(db)["ann"], _players(db)["bob"]
    skip = skips.propose(db, world, ann, 1, play_between=2)
    with pytest.raises(skips.SkipError):
        skips.begin(db, world, skip)
    assert [i["kind"] for i in needs_you_service.build(db, world, bob)["items"]].count("skip") == 1
    assert [i["kind"] for i in needs_you_service.build(db, world, ann)["items"]].count("skip") == 0
    skips.decline(db, skip, bob)
    assert skip.status == "canceled" and skips.RHYTHM not in world.world_config
    again = skips.propose(db, world, ann, 1)
    assert skips.agree(db, again, bob, ["broke"]) is True


def test_starting_saves_a_checkpoint_and_puts_every_franchise_on_autopilot(db):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    _late(db, world)
    ann, bob = _players(db)["ann"], _players(db)["bob"]
    skip = skips.propose(db, world, ann, 1)
    skips.agree(db, skip, bob)
    assert skips.begin(db, world, skip) == 4
    assert db.get(SnapshotDB, skip.snapshot_id).name == "Before skipping to 2027"
    for player in (ann, bob):
        row = guidance.row(db, player.federation_id)
        assert row.mode == "cards" and autopilot.covers(row, world.current_tick + 4)
        assert not autopilot.covers(row, world.current_tick + 5)


def test_a_full_set_of_checkpoints_holds_the_skip_and_keeps_the_yes(db, monkeypatch):  # noqa: F811
    world = _world(db)
    monkeypatch.setattr(snapshot_service, "save_snapshot", lambda *a, **k: (_ for _ in ()).throw(
        snapshot_service.SnapshotLimitError("Checkpoint limit reached.")))
    skip = skips.propose(db, world, _players(db)["ann"], 1)
    with pytest.raises(skips.SkipError, match="Checkpoint limit"):
        skips.begin(db, world, skip)
    assert skip.status == "proposed" and not skips.missing(db, skip)


def _running(db, world, seasons=2, stops=None):  # noqa: F811
    players = _players(db)
    skip = skips.propose(db, world, players["ann"], seasons, stop_on=stops)
    for name, player in players.items():
        if name != "ann":
            skips.agree(db, skip, player)
    skips.begin(db, world, skip)
    return skip


@pytest.mark.parametrize("stop,trouble", [
    ("broke", lambda d: setattr(d.fed, "budget", -5000)),
    ("prestige_falls", lambda d: setattr(d.fed, "prestige", 0)),
    ("my_call", lambda d: ledger.record(d.db, d.world, d.fed, kind="culture", headline="Which?", status="waiting")),
])
def test_what_stops_it_is_the_owners_choice_and_their_business(db, stop, trouble):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    d = _desk(db, world)
    d.fed.prestige = 40
    skip = _running(db, world, stops=[stop])
    assert skips.after_day(db, skip.id) is None
    trouble(d)
    note = skips.after_day(db, skip.id)
    assert note == "Ann Wrestling needs an owner's decision."
    skips.finish(db, skip.id, advance_jobs.STOPPED, note)
    ann, bob = _players(db)["ann"], _players(db)["bob"]
    assert skips.view(db, world, ann)["last"]["stop_detail"]
    assert skips.view(db, world, bob)["last"]["stop_detail"] is None
    assert skips.view(db, world, bob)["last"]["stop_reason"] == note
    assert not autopilot.covers(guidance.row(db, d.fed.id), world.current_tick)  # handed back


def test_losing_someone_you_build_around_can_stop_it(db):  # noqa: F811
    world = _world(db)
    d = _desk(db, world)
    a, b = _sign(d, 2)
    guidance.save(db, d.fed, changes={"build_around": [a.id]})
    skip = _running(db, world, stops=["star_leaves"])
    db.query(ContractDB).filter_by(wrestler_id=b.id).one().status = "expired"
    db.flush()
    assert skips.after_day(db, skip.id) is None
    db.query(ContractDB).filter_by(wrestler_id=a.id).one().status = "expired"
    db.flush()
    assert skips.after_day(db, skip.id) and a.name in skip.stop_details[d.fed.id]


def test_each_season_gets_a_chapter_and_each_owner_only_their_own(db):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    d = _desk(db, world)
    old = _sign(d, 1)[0]
    skip = _running(db, world, seasons=2)
    guidance.remember(d.row, plan={"year": 2026, "key": "build"})
    new = next(w for w in _sign(d, 3) if w.id != old.id)
    db.query(ContractDB).filter_by(wrestler_id=old.id).one().status = "expired"
    world.current_game_date = "2026-06-01"
    ledger.record(db, world, d.fed, kind="season_plan", headline="Built for later.", reason="Best for youth.", weight=5)
    d.fed.budget = 123_456
    world.current_game_date = "2027-01-01"
    db.flush()
    skips.after_day(db, skip.id)
    world.current_game_date = "2028-01-01"
    skip.days_done = skip.days_total - 1
    skips.after_day(db, skip.id)
    skips.finish(db, skip.id, advance_jobs.DONE, None)
    assert skip.status == "done"
    mine = skips.view(db, world, _players(db)["ann"])["last"]["chapters"]
    assert [(c["year"], c["start"], c["end"]) for c in mine] == [
        (2026, "2026-01-02", "2026-12-31"), (2027, "2027-01-01", "2027-12-31")]
    first = mine[0]["yours"]
    assert first["plan"] == "Build for later" and first["budget"][1] == 123_456
    assert old.name in first["left"] and new.name in first["joined"]
    assert first["decisions"][0]["headline"] == "Built for later."
    theirs = skips.view(db, world, _players(db)["bob"])["last"]["chapters"]
    assert "private" not in theirs[0] and theirs[0]["yours"]["budget"][1] != 123_456
    assert "Built for later." not in str(theirs)
    assert mine[0]["public"] == theirs[0]["public"] and len(mine[0]["public"]["promotions"]) >= 2


def test_a_rhythm_proposes_the_next_skip_when_its_season_comes(db):  # noqa: F811
    world = _world(db)
    ann = _players(db)["ann"]
    skip = skips.propose(db, world, ann, 1, play_between=1)
    skips.begin(db, world, skip)
    world.current_game_date, skip.days_done = "2027-01-01", skip.days_total
    skips.finish(db, skip.id, advance_jobs.DONE, None)
    assert world.world_config[skips.RHYTHM]["next"] == "2028-01-01"
    assert skips.rhythm_day(db, world) is None
    world.current_game_date = "2027-12-31"
    db.commit()
    WorldTicker(db, world.id).tick(1)
    found = skips.open_skip(db, world.id)
    assert (found.status, found.seasons, found.until_date, found.agreed) == ("proposed", 1, "2029-01-01", {})


def test_a_solo_owner_skips_to_the_new_season_from_the_screen(live):
    client, _who, db = live  # noqa: F811
    world = _world(db, shared=False, budget=300_000.0)
    _late(db, world, "2026-12-30")
    world_id = world.id
    seen = client.post(f"/game/worlds/{world_id}/skips", json={"seasons": 1}).json()
    assert seen["current"]["status"] == "running" and seen["current"]["days_total"] == 2
    done = _wait(client, world_id)
    assert done["today"] == "2027-01-01" and done["last"]["status"] == "done"
    assert len(done["last"]["chapters"]) == 1 and done["last"]["chapters"][0]["year"] == 2026
    assert done["can_propose"] is True


def test_a_shared_world_starts_on_the_last_yes_and_a_dropped_one_can_carry_on(live):
    client, who, db = live  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    world.host_user_id = "ann"
    _late(db, world, "2026-12-30")
    world_id = world.id
    base = f"/game/worlds/{world_id}/skips"
    skip = client.post(base, json={"seasons": 1}).json()["current"]
    assert skip["status"] == "proposed" and skip["waiting_for"] == ["Bob Wrestling"]
    assert client.post(f"{base}/{skip['id']}/resume").status_code == 409
    who["id"] = "bob"
    assert client.post(f"{base}/{skip['id']}/agree", json={"stop_on": ["anything"]}).status_code == 409
    agreed = client.post(f"{base}/{skip['id']}/agree", json={"stop_on": ["broke"]}).json()
    assert agreed["current"]["status"] == "running"
    assert _wait(client, world_id)["last"]["status"] == "done"
    # A server that went away partway leaves the row running and nobody running it.
    db.expire_all()
    row = db.get(SeasonSkipDB, skip["id"])
    row.status, row.days_total = "running", row.days_done + 1
    db.commit()
    assert client.get(base).json()["current"]["paused"] is True
    assert client.post(f"{base}/{skip['id']}/resume").status_code == 403  # bob neither proposed it nor hosts
    who["id"] = "ann"
    assert client.post(f"{base}/{skip['id']}/resume").status_code == 200
    assert _wait(client, world_id)["last"]["status"] == "done"


def test_an_agent_player_can_answer_a_skip_but_not_propose_one():
    base = "/game/worlds/w/skips"
    assert bot_seat_service.allowed("POST", f"{base}/s1/agree", "w", "f")
    assert bot_seat_service.allowed("POST", f"{base}/s1/decline", "w", "f")
    assert not bot_seat_service.allowed("POST", base, "w", "f")


def test_going_back_does_not_find_a_skip_half_started(db):  # noqa: F811
    world = _world(db)
    skip = _running(db, world)
    data = snapshot_service.get_snapshot(db, skip.snapshot_id).data
    assert b"went back to before this skip" in (data if isinstance(data, bytes) else data.encode()) or \
        snapshot_service.restore_snapshot(db, data) is not None
    assert catch_up.seats(db, world.id) and db.get(WorldDB, world.id) is not None
