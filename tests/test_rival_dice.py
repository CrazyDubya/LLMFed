"""Rival promoters roll their own dice: a world's promoters differ, and a replay gives the same ones."""

from game_service import rival_service
from models.game_models import RivalPromoterDB

from tests.small_world import small_world


def _promoters(seed):
    with small_world(config={"seed": seed}) as small:
        for n in range(6):
            small.fed(f"fed{n}")
        rival_service.ensure_rivals(small.db, small.world)
        return [(p.federation_id, p.style, p.name) for p in small.db.query(RivalPromoterDB).order_by(RivalPromoterDB.federation_id)]


def test_a_worlds_promoters_are_not_all_the_same():
    worlds = [_promoters(seed) for seed in range(1, 6)]
    assert all(len({style for _f, style, _n in people}) > 1 for people in worlds)
    assert all(len({name for _f, _s, name in people}) == 6 for people in worlds)
    assert _promoters(3) == worlds[2]
