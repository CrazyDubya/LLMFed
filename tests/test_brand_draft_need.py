"""Brand draft by need: snake order, each brand picks what it lacks, every wrestler picked once; a preview."""

from collections import Counter
from types import SimpleNamespace

from game_service import brand_service as brands
from models.game_models import BrandDraftDB
from tests.test_brands import PLAN, _log, _rows, _seed
from tests.test_brands import db  # noqa: F401  (pytest fixture)


def _w(wid, gender="male", pop=50):
    return SimpleNamespace(id=wid, gender=gender, popularity=pop, draw_rating=0)


def test_need_bonus_wants_the_missing_division_a_champion_and_a_team():
    fair = {"male": 3.0, "female": 2.0}
    men = [[_w(f"m{i}")] for i in range(3)]
    woman = [_w("f1", "female")]
    assert brands._need_bonus(woman, men, fair, set()) == 2 * brands.NEED_PER_GENDER_GAP
    assert brands._need_bonus([_w("m9")], men, fair, set()) == 0.0
    assert brands._need_bonus([_w("champ")], men, fair, {"champ"}) == brands.NEED_CHAMPION
    team = [_w("t1"), _w("t2")]
    assert brands._need_bonus(team, [], fair, set()) == brands.NEED_TAG_TEAM + 3 * brands.NEED_PER_GENDER_GAP


def test_draft_picks_everyone_once_in_snake_order(db):  # noqa: F811
    world, fed = _seed(db, roster=14)
    brands.split(db, world, fed.id, PLAN, _log)
    pool = brands._signed(db, fed.id)
    picks = brands.plan_draft(db, world, fed, "test-draft", pool, {})
    assert Counter(p["wrestler_id"] for p in picks) == Counter(w.id for w in pool)
    first_round = [p for p in picks if p["round"] == 1]
    second_round = [p for p in picks if p["round"] == 2]
    assert first_round[0]["brand_id"] == second_round[-1]["brand_id"]          # the order snakes back
    sizes = Counter(p["brand_id"] for p in picks)
    assert max(sizes.values()) - min(sizes.values()) <= 2


def test_draft_balances_the_divisions(db):  # noqa: F811
    world, fed = _seed(db, roster=16)
    brands.split(db, world, fed.id, PLAN, _log)
    pool = brands._signed(db, fed.id)
    women = {w.id for w in pool if (w.gender or "male") == "female"}
    picks = brands.plan_draft(db, world, fed, "test-draft", pool, {})
    per_brand = Counter(p["brand_id"] for p in picks if p["wrestler_id"] in women)
    if len(women) >= 2:
        assert max(per_brand.values(), default=0) - min(per_brand.values(), default=0) <= 2


def test_same_label_same_plan(db):  # noqa: F811
    world, fed = _seed(db)
    brands.split(db, world, fed.id, PLAN, _log)
    pool = brands._signed(db, fed.id)
    assert brands.plan_draft(db, world, fed, "x", pool, {}) == brands.plan_draft(db, world, fed, "x", pool, {})


def test_preview_matches_the_real_draft(db):  # noqa: F811
    world, fed = _seed(db)
    world.current_game_date = "2026-02-01"
    brands.split(db, world, fed.id, PLAN, _log)
    for day in ("2026-04-07", "2026-04-08"):
        brands.tick(db, world, day, _log)
    draft = brands.open_draft(db, fed.id)
    preview = brands.draft_preview(db, world, fed, draft)
    assert brands.view(db, world, fed.id)["draft_week"]["preview"][0]["round"] == 1
    brands.tick(db, world, "2026-04-15", _log)
    done = db.query(BrandDraftDB).filter_by(federation_id=fed.id, year=2026).one()
    assert done.picks == preview
    assert set(_rows(db, fed)) == {w.id for w in brands._signed(db, fed.id)}
