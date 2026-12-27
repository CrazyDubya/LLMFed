"""Weight classes follow from what someone weighs, and a title's class is its limit."""

import pytest

from game_service import divisions, show_service, weights
from game_service.world_service import create_world
from models.game_models import ChampionshipDB, GameWrestlerDB


@pytest.fixture
def cruisers(small):
    small.fed("mine")
    small.show("raw", "mine")
    for wid, kg in (("light", 78), ("cruiser", 93), ("mid", 94), ("big", 120)):
        small.wrestler(wid, "mine", weight_kg=kg)
    small.title("cw", "mine", weight_class="cruiserweight", name="Cruiserweight Title")
    return small


def _w(small, *ids):
    return [small.db.get(GameWrestlerDB, i) for i in ids]


def test_a_class_follows_from_the_weight():
    assert [weights.class_of(kg) for kg in (82, 83, 93, 94, 102, 103, 112, 113)] == [
        "lightweight", "cruiserweight", "cruiserweight", "middleweight", "middleweight", "heavyweight", "heavyweight",
        "super_heavyweight"]
    assert all(weights.class_of(kg) == name for name, kg in weights.TYPICAL.items())
    assert [weights.limit_text(c) for c in ("cruiserweight", "heavyweight", "super_heavyweight", "open", None)] == [
        "up to 205 lbs", None, "250 lbs or more", None, None]


def test_booking_a_cruiserweight_title_refuses_a_heavyweight(cruisers):
    db = cruisers.db
    with pytest.raises(divisions.DivisionError, match=r"up to 205 lbs, so Big \(265 lbs\) cannot"):
        show_service.book_match(db, "raw", "w", ["light", "big"], "singles", is_title_match=True, championship_id="cw")
    show_service.book_match(db, "raw", "w", ["light", "cruiser"], "singles", is_title_match=True, championship_id="cw")


def test_who_fits_each_kind_of_title(cruisers):
    people = _w(cruisers, "light", "cruiser", "mid", "big")

    def fit(weight_class):
        title = ChampionshipDB(weight_class=weight_class)
        return [w.id for w in people if divisions.fits_title(w, title)]

    assert fit("lightweight") == ["light"] and fit("cruiserweight") == ["light", "cruiser"]
    assert fit("middleweight") == ["light", "cruiser", "mid"] and fit("super_heavyweight") == ["big"]
    assert fit("heavyweight") == fit("open") == fit(None) == ["light", "cruiser", "mid", "big"]


def test_a_champion_over_the_limit_keeps_defending(cruisers):
    title = cruisers.title("old", "mine", holder="big", weight_class="lightweight")
    big, light = _w(cruisers, "big", "light")
    assert divisions.fits_title(big, title)
    show_service.book_match(cruisers.db, "raw", "w", ["big", "light"], "singles", is_title_match=True,
                            championship_id="old")


def test_someone_with_no_weight_on_file_goes_by_their_class(cruisers):
    cruisers.wrestler("made", "mine", weight_class="super_heavyweight")
    cruisers.wrestler("plain", "mine", weight_class=None)
    made, plain = _w(cruisers, "made", "plain")
    title = ChampionshipDB(weight_class="cruiserweight")
    assert not divisions.fits_title(made, title) and weights.weight_of(plain) == weights.TYPICAL["heavyweight"]


def test_new_worlds_name_the_class_from_the_scales(small):
    world = create_world(small.db, "Scales", world_config={"seed": 3})
    small.db.flush()
    people = small.db.query(GameWrestlerDB).filter_by(world_id=world.id).all()
    assert len(people) > 20 and all(w.weight_class == weights.class_of(w.weight_kg) for w in people)
