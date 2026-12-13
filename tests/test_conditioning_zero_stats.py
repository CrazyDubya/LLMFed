"""Weekly recovery starts from the recorded conditioning, including zero."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service.wrestler_lifecycle_service import load_conditioning_data, update_conditioning
from models.game_models import (
    Base, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)


@pytest.mark.parametrize("batched", [False, True])
@pytest.mark.parametrize("worked,rest_gain", [(False, 3), (True, 1)])
@pytest.mark.parametrize("conditioning,starting_value", [(0, 0), (70, 70), (None, 70)])
def test_conditioning_recovery_preserves_zero(conditioning, starting_value, worked, rest_gain, batched):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with sessionmaker(bind=engine)() as db:
            world = WorldDB(name="Conditioning recovery")
            db.add(world)
            db.flush()
            wrestler = GameWrestlerDB(world_id=world.id, name="Tired wrestler")
            fed = GameFederationDB(world_id=world.id, name="Training federation")
            db.add_all([wrestler, fed])
            db.flush()
            stats = WrestlerStatsDB(wrestler_id=wrestler.id)
            db.add(stats)
            db.flush()
            stats.conditioning_level = conditioning
            day = "2026-06-15"
            if worked:
                show = ShowDB(world_id=world.id, federation_id=fed.id, name="Weekly", game_date=day)
                match = MatchDB(world_id=world.id, is_completed=True)
                db.add_all([show, match])
                db.flush()
                db.add(MatchParticipantDB(match_id=match.id, wrestler_id=wrestler.id))
                db.add(ShowSegmentDB(show_id=show.id, position=0, segment_type="match", match_id=match.id))
            db.flush()
            data = load_conditioning_data(db, world.id, day) if batched else None

            update_conditioning(db, wrestler, day, conditioning_data=data)
            db.commit()
            db.refresh(stats)
            assert stats.conditioning_level == starting_value + rest_gain
    finally:
        engine.dispose()
