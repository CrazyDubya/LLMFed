"""Several promoters playing at the same moment: writes to a SQLite world wait their turn."""

import threading
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import SQLITE_CONNECT_ARGS, queue_sqlite_writers
from game_service import card_draft_service, incident_service
from models.db_models import Base
from models.game_models import BackstageIncidentDB, ShowDB, WorldDB
from tests.test_card_draft import TODAY, _seed


@pytest.fixture
def sessions(tmp_path):
    """A world in a file, opened the way the server opens one."""
    engine = create_engine(f"sqlite:///{tmp_path / 'busy.db'}",
                           connect_args={"check_same_thread": False, **SQLITE_CONNECT_ARGS})
    queue_sqlite_writers(engine)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False)
    with maker.begin() as db:
        _seed(db)
    yield maker
    engine.dispose()


def test_cards_can_be_drafted_while_someone_else_saves(sessions):
    """A draft reads, then writes inside a savepoint it throws away; that used to fail with a locked database."""
    failed, drafted = [], []
    start = threading.Barrier(5)

    def draft():
        start.wait()
        for _ in range(3):
            try:
                with sessions() as db:
                    drafted.append(len(card_draft_service.draft(db, db.get(ShowDB, "show"))["segments"]))
            except Exception as e:  # noqa: BLE001 - reported below, from the main thread
                failed.append(repr(e)[:200])

    def save():
        start.wait()
        for i in range(6):
            with sessions.begin() as db:
                db.get(WorldDB, "w").name = f"Draft World {i}"
                db.flush()
                time.sleep(0.02)

    threads = [threading.Thread(target=t) for t in (draft, draft, draft, draft, save)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not failed
    assert len(drafted) == 12 and all(drafted)


def _refusal(db, a, b):
    db.add(BackstageIncidentDB(id=f"{a}-{b}", world_id="w", federation_id="home", kind="refusal", wrestler_id=a,
                               other_id=b, occurred_on=TODAY, summary="They won't.", status="open"))
    db.flush()


def test_a_draft_leaves_out_one_of_two_who_refuse_to_work_together(sessions):
    """The drafter used to pair them, and the whole draft failed."""
    with sessions() as db:
        _refusal(db, "blaze", "cobra")  # they also have a feud, which the drafter books first
        _refusal(db, "echo", "dash")
        booked = {p["id"] for seg in card_draft_service.draft(db, db.get(ShowDB, "show"))["segments"]
                  for p in seg.get("participants") or []}
    assert booked and "cobra" not in booked and "echo" not in booked


def test_only_open_refusals_keep_people_apart(sessions):
    with sessions() as db:
        _refusal(db, "blaze", "cobra")
        db.get(BackstageIncidentDB, "blaze-cobra").status = "handled"
        db.flush()
        from models.game_models import GameWrestlerDB
        everyone = db.query(GameWrestlerDB).all()
        assert incident_service.keep_apart(db, "home", everyone) == everyone
