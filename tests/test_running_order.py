"""Running order advisor."""

from game_service import running_order_service as ro


def _card(*specs):
    """specs: (id, rating or None) for matches, or (id, "promo")."""
    segments, rows = [], []
    for sid, value in specs:
        is_match = value != "promo"
        segments.append({"id": sid, "is_match": is_match})
        if is_match:
            rows.append({"segment_id": sid, "wrestlers": [sid.upper(), "X"],
                         "rating": None if value is None else {"low": value, "mid": value, "high": value}})
    return segments, rows


def test_main_event_stays_last_and_a_strong_match_opens():
    segments, rows = _card(("a", 2.0), ("b", 3.5), ("c", 2.5), ("main", 4.0))
    out = ro.advise(segments, rows)
    assert out["segment_order"][-1] == "main"
    assert out["segment_order"][0] == "b"
    assert out["flow_bonus_after"] == out["flow_bonus_now"] == 0.5  # same bonus, so the stronger opener wins
    assert out["changed"] is True and out["matches"][0] == "B vs X"


def test_the_advice_earns_the_full_flow_bonus_when_it_can():
    segments, rows = _card(("a", 2.0), ("b", 3.1), ("c", 3.6), ("d", 3.8), ("main", 4.0))
    out = ro.advise(segments, rows)
    assert (out["flow_bonus_now"], out["flow_bonus_after"]) == (0.5, 0.7)
    assert out["segment_order"][0] == "b" and out["segment_order"][-1] == "main"


def test_main_event_stays_last_even_when_it_is_not_the_best_match():
    segments, rows = _card(("a", 4.5), ("b", 3.2), ("main", 3.0))
    assert ro.advise(segments, rows)["segment_order"][-1] == "main"


def test_promos_and_unrated_matches_keep_their_slots():
    segments, rows = _card(("a", 2.0), ("p1", "promo"), ("u", None), ("b", 3.5), ("c", 2.6), ("main", 4.0))
    order = ro.advise(segments, rows)["segment_order"]
    assert order[1] == "p1" and order[2] == "u" and order[-1] == "main"
    assert sorted(order) == sorted(s["id"] for s in segments)


def test_a_good_order_is_left_alone():
    segments, rows = _card(("b", 3.2), ("a", 3.4), ("c", 3.5), ("main", 4.0))
    out = ro.advise(segments, rows)
    assert out["changed"] is False and out["segment_order"] == ["b", "a", "c", "main"]
    assert out["flow_bonus_now"] == 0.7


def test_short_cards_get_no_advice():
    segments, rows = _card(("a", 2.0), ("main", 4.0))
    assert ro.advise(segments, rows) is None


def test_big_cards_use_the_quick_rule():
    specs = [(f"m{i}", round(2.5 + i * 0.1, 1)) for i in range(9)] + [("main", 4.5)]
    segments, rows = _card(*specs)
    out = ro.advise(segments, rows)
    assert out["segment_order"][0] == "m8" and out["segment_order"][-1] == "main"
    assert out["flow_bonus_after"] >= out["flow_bonus_now"]
