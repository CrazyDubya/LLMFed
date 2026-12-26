"""The booking puzzle: one a day, the same for everyone, three goes and the best counts."""

import random
import time

import pytest

from game_service import puzzle_service as puzzle
from models.game_models import PuzzleScoreDB

DAY = "2026-12-25"


def test_the_day_decides_everything():
    before = random.getstate()
    one = puzzle.puzzle(DAY)
    puzzle.puzzle.cache_clear()
    assert puzzle.puzzle(DAY) == one != puzzle.puzzle("2026-12-26")
    assert len({w["name"] for w in one["roster"]}) == puzzle.ROSTER and len(one["rules"]) == 3
    a, b = one["roster"][0]["id"], one["roster"][1]["id"]
    first = puzzle.stars(DAY, a, b)
    puzzle.stars.cache_clear()
    assert puzzle.stars(DAY, b, a) == first > 0
    assert random.getstate() == before


@pytest.mark.parametrize("day", [f"2026-{m:02d}-{d:02d}" for m in range(1, 13) for d in (1, 9, 17, 25)])
def test_every_day_can_be_solved(day):
    r = random.Random(day)
    ids = [w["id"] for w in puzzle.puzzle(day)["roster"]]
    for _ in range(20000):
        r.shuffle(ids)
        if puzzle.broken(day, puzzle._pairs(ids)) is None:
            return
    pytest.fail(f"No card fits {day}: {puzzle.puzzle(day)['rules']}")


def test_a_good_search_beats_a_random_card_and_is_quick():
    puzzle.stars.cache_clear()
    puzzle.best_found.cache_clear()
    started = time.perf_counter()
    top, card = puzzle.best_found(DAY)
    assert time.perf_counter() - started < 15
    assert puzzle.broken(DAY, list(card)) is None and puzzle.score(DAY, list(card))["score"] == top
    r, ids, scores = random.Random(1), [w["id"] for w in puzzle.puzzle(DAY)["roster"]], []
    while len(scores) < 20:
        r.shuffle(ids)
        if puzzle.broken(DAY, puzzle._pairs(ids)) is None:
            scores.append(puzzle.score(DAY, puzzle._pairs(ids))["score"])
    assert top > max(scores) and top <= 1000


def test_three_goes_and_the_best_counts(small_api, monkeypatch):
    monkeypatch.setattr(puzzle, "today", lambda: DAY)
    for user in ("ana", "bob"):
        small_api.player(user, fed=small_api.small.fed(f"f-{user}").id)
    small_api.small.db.commit()
    small_api.as_user("ana")
    seen = small_api.get("/puzzle")
    assert seen["left"] == 3 and seen["best_found"] is None and "stats" not in seen["roster"][0]
    small_api.post("/puzzle", {"card": [["p1", "p2"]]}, status=409)
    _top, card = puzzle.best_found(DAY)
    good = [list(m) for m in card]
    worse = [good[1], *good[:1], *good[2:]]
    order = [good] if puzzle.broken(DAY, [tuple(m) for m in worse]) else [worse, good]
    for c in (order * 3)[:3]:
        last = small_api.post("/puzzle", {"card": c})
    assert last["left"] == 0 and last["best_found"]["score"] == max(g["score"] for g in last["goes"])
    small_api.post("/puzzle", {"card": good}, status=409)
    assert last["streak"] == 1
    small_api.as_user("bob")
    board = small_api.get("/puzzle")["board"]
    assert board == [{"name": "ana", "you": False, "score": _top, "goes": board[0]["goes"]}]


def test_a_streak_and_strangers(small):
    from models.game_models import UserDB
    for u in ("ana", "zed"):
        small.add(UserDB(id=u, username=u, email=f"{u}@example.test", password_hash="x"))
    for day in ("2026-12-22", "2026-12-23", "2026-12-24"):
        small.add(PuzzleScoreDB(user_id="ana", day=day, attempt=1, score=500, card=[]))
    assert puzzle._streak(small.db, "ana", DAY) == 3
    assert puzzle._streak(small.db, "ana", "2026-12-26") == 0
    assert puzzle.view(small.db, "zed", "2026-12-24")["board"] == []
