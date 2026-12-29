"""Following a promotion or a title: one alert a day for each, saying what happened."""

import pytest

from game_service import subject_follow_service as subjects
from models.game_models import ChampionshipDB, ContractDB, GameFederationDB, NotificationDB, UserDB
from tests.small_world import TODAY

NEXT = "2026-03-03"


@pytest.fixture
def fan(small):
    small.fed("nf", name="Night Fight")
    for wid in ("ace", "bo", "cy"):
        small.wrestler(wid, "nf")
    small.title("top", "nf", holder="ace", name="Top Title")
    small.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    return small


def _alerts(small):
    return [f"{n.title} {n.body}".strip() for n in small.db.query(NotificationDB).filter_by(user_id="u", kind="follow")
            .order_by(NotificationDB.created_at, NotificationDB.id)]


def test_a_promotions_day_comes_as_one_alert(fan):
    db = fan.db
    subjects.follow(db, "u", fan.world, "promotion", "nf")
    assert subjects.tick(db, fan.world, TODAY) == 0
    fan.show("raw", "nf", day=NEXT, name="Tuesday Fight", is_completed=True, overall_rating=3.44)
    fan.wrestler("di", "nf")
    db.get(ContractDB, "c-bo").status = "expired"
    db.get(ChampionshipDB, "top").current_holder_id = "cy"
    db.flush()
    assert subjects.tick(db, fan.world, NEXT) == 1
    assert _alerts(fan) == ["Night Fight ran Tuesday Fight: 3.4 stars. Cy won the Top Title. Night Fight signed Di. "
                            "Bo left Night Fight."]
    assert subjects.tick(db, fan.world, "2026-03-04") == 0
    db.get(GameFederationDB, "nf").is_active = False
    db.flush()
    subjects.tick(db, fan.world, "2026-03-05")
    assert _alerts(fan)[-1] == "Night Fight has closed."


def test_a_title_defended_lost_vacated_and_retired(fan):
    db = fan.db
    subjects.follow(db, "u", fan.world, "title", "top")
    title = db.get(ChampionshipDB, "top")
    fan.show("a", "nf", day=NEXT, is_completed=True)
    fan.match("m1", ["ace"], ["bo"], show="a", championship_id="top", is_title_match=True, match_rating=4.1)
    subjects.tick(db, fan.world, NEXT)
    for day, change in (("2026-03-04", {"current_holder_id": "cy"}), ("2026-03-05", {"current_holder_id": None}),
                        ("2026-03-06", {"is_active": False})):
        for key, value in change.items():
            setattr(title, key, value)
        db.flush()
        subjects.tick(db, fan.world, day)
    assert _alerts(fan) == ["Ace kept the Top Title at A (4.1 stars).", "Cy won the Top Title from Ace.",
                            "The Top Title is vacant.", "The Top Title has been retired."]


def test_a_world_that_goes_back_in_time_starts_the_check_again(fan):
    db = fan.db
    row = subjects.follow(db, "u", fan.world, "title", "top")
    row.last_state = {**row.last_state, "checked": "2026-06-01", "holder": "bo"}
    db.flush()
    assert subjects.tick(db, fan.world, NEXT) == 0 and row.last_state["checked"] == NEXT


def test_ten_at_most_and_only_from_this_world(fan):
    db = fan.db
    with pytest.raises(subjects.SubjectFollowError, match="isn't in this world"):
        subjects.follow(db, "u", fan.world, "title", "nope")
    for i in range(subjects.LIMIT):
        fan.title(f"t{i}", "nf")
        subjects.follow(db, "u", fan.world, "title", f"t{i}")
    assert subjects.follow(db, "u", fan.world, "title", "t0")  # already on the list
    with pytest.raises(subjects.SubjectFollowError, match="up to 10"):
        subjects.follow(db, "u", fan.world, "title", "top")


def test_the_list_and_its_routes(small_api):
    small = small_api.small
    small.fed("nf", name="Night Fight", is_npc=False)
    small.wrestler("ace", "nf")
    small.title("top", "nf", holder="ace", name="Top Title")
    small_api.player("owner", fed="nf")
    small.add(UserDB(id="out", username="out", email="out@example.test", password_hash="x"))
    small.db.commit()
    small_api.as_user("out").put("/worlds/w/follows/title/top", status=404)
    small_api.as_user("owner").put("/worlds/w/follows/title/top")
    small_api.put("/worlds/w/follows/stable/top", status=422)
    view = small_api.get("/worlds/w/follows")["subjects"]
    assert view["following"] == [{"kind": "title", "id": "top", "name": "Top Title", "about": "held by Ace"}]
    assert view["options"] == [{"kind": "promotion", "id": "nf", "name": "Night Fight"}]
    small_api.put("/worlds/w/follows/promotion/nope", status=409)
    assert small_api.delete("/worlds/w/follows/title/top")["following"] == []
