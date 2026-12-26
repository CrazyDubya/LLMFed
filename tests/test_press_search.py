"""Press archive search: the world's news stories show up in world search, letters to one wrestler don't."""

from game_service import search_service
from models.game_models import WorldNewsDB
from tests.test_search import _seed, db  # noqa: F401  (db is a pytest fixture)


def _story(db, nid, headline, body="", day="2026-06-01", category="match", world="w"):  # noqa: F811
    db.add(WorldNewsDB(id=nid, world_id=world, headline=headline, body=body, category=category, game_date=day,
                       source="Ringside", is_kayfabe=True))
    db.flush()


def test_press_stories_are_searched_by_headline_and_text(db):  # noqa: F811
    _seed(db)
    _story(db, "old", "Storm retains in a classic", day="2026-05-01")
    _story(db, "new", "Champion keeps the gold", body="Ace Storm survived a late scare.", day="2026-06-10")
    _story(db, "newer", "Storm warning issued for Friday", day="2026-06-20")
    _story(db, "letter", "A letter for Ace Storm", category="fan_mail")
    _story(db, "elsewhere", "Storm hits the other world", world="other")
    press = [r for r in search_service.search(db, "w", "storm")["results"] if r["kind"] == "press"]
    # Headline matches first, newest first; then text matches.
    assert [r["id"] for r in press] == ["newer", "old", "new"]
    assert press[0] == {"kind": "press", "id": "newer", "label": "Storm warning issued for Friday",
                        "detail": "2026-06-20 · Ringside", "path": None}
    assert "press" in search_service.search(db, "w", "storm")["kinds"]


def test_at_most_eight_press_stories(db):  # noqa: F811
    _seed(db)
    for i in range(12):
        _story(db, f"n{i}", f"Storm report {i}", day=f"2026-06-{i + 1:02d}")
    press = [r for r in search_service.search(db, "w", "storm report")["results"] if r["kind"] == "press"]
    assert len(press) == 8 and press[0]["id"] == "n11"
