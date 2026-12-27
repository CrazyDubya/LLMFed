"""Athletic commissions: rules by region, a warning, fines, and a licence you can lose."""

import pytest

from game_service import commission_service as commission
from game_service import show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import REGIONS
from models.game_models import GameFederationDB


@pytest.fixture
def road(small):
    small.fed("war", budget=100_000, is_npc=False, home_region="Midwest")
    small.fed("ai", budget=100_000, home_region="Northeast")
    for n in range(4):
        small.wrestler(f"w{n}", fed="war")
    small.war = small.db.get(GameFederationDB, "war")
    return small


def _card(small, sid, region, fed="war", day="2026-03-02", matches=(("w0", "w1"),), **kw):
    show = small.show(sid, fed, day=day, region=region)
    for i, (a, b) in enumerate(matches):
        small.match(f"{sid}-{i}", [], [a, b], show=sid, position=i + 1, is_completed=False, **kw)
    small.db.flush()
    return show


def _over(small, show, fed=None):
    before = (fed or small.war).budget
    lines = commission.on_show(small.db, show, fed or small.war, small.log)
    return lines, before - (fed or small.war).budget


def test_every_region_has_its_rules_written_down():
    assert set(commission.BY_REGION) == set(REGIONS)
    assert {k for rules in commission.BY_REGION.values() for k in rules} == set(commission.RULES)


def test_each_rule(road):
    small = road
    hard = _card(small, "hard", "Northeast", stipulation="Street Fight")
    assert set(commission.broken(small.db, hard, "Northeast", False)) == {"doctor", "hardcore"}
    assert set(commission.broken(small.db, hard, "Northeast", True)) == {"hardcore"}
    assert commission.broken(small.db, hard, "Southeast", False) == {}
    long = _card(small, "long", "Southwest", day="2026-03-05", matches=[("w0", "w1")] * 8)
    assert "8" in commission.broken(small.db, long, "Southwest", False)["limit"]
    soon = _card(small, "soon", "Midwest", day="2026-03-06", matches=(("w1", "w2"),))
    assert commission.broken(small.db, soon, "Midwest", False)["rest"] == "Working too soon: W1."
    later = _card(small, "later", "Midwest", day="2026-03-08", matches=(("w1", "w2"),))
    assert commission.broken(small.db, later, "Midwest", False) == {}


def test_a_warning_then_fines_then_no_licence(road):
    shows = [_card(road, f"s{n}", "Northeast", day=f"2026-03-{10 + 3 * n}", stipulation="No DQ") for n in range(3)]
    lines, paid = _over(road, shows[0])
    assert "warned" in lines[0] and paid == 0
    lines, paid = _over(road, shows[1])
    assert "fined War $10,000" in lines[0] and paid == 10_000 and len(lines) == 1
    lines, paid = _over(road, shows[2])
    assert "lost its licence in the Northeast until 2026-05-15" in lines[1]
    road.world.current_game_date = "2026-03-20"
    with pytest.raises(ValueError, match="lost your licence in the Northeast"):
        show_service.create_show(road.db, "w", "war", "Nope", region="Northeast", game_date="2026-03-25")
    show_service.create_show(road.db, "w", "war", "Fine", region="Southeast", game_date="2026-03-25")
    show_service.create_show(road.db, "w", "war", "Big One", show_type="ppv", region="Northeast", game_date="2026-03-28")
    with pytest.raises(ValueError, match="won't hear from you until 2026-04-15"):
        commission.buy_back(road.db, road.world, road.war, "Northeast")
    road.world.current_game_date = "2026-04-15"
    before = road.war.budget
    commission.buy_back(road.db, road.world, road.war, "Northeast")
    assert before - road.war.budget == commission.BUY_BACK
    show_service.create_show(road.db, "w", "war", "Back", region="Northeast", game_date="2026-04-20")


def test_a_ban_runs_out_and_old_strikes_are_forgotten(road):
    note = commission._note(road.db, "w")
    commission._put(note, "war", "Northeast", {"warned": True, "strikes": ["2025-01-01", "2026-02-01"], "banned_on": "2025-12-01"})
    commission.world_notes.save(road.db, "w", commission.KEY, note)
    commission.check_booking(road.db, "war", "Northeast", "weekly", "2026-03-02")
    _over(road, _card(road, "one", "Northeast"))
    assert commission._file(commission._note(road.db, "w"), "war", "Northeast")["strikes"] == ["2026-02-01", "2026-03-02"]


def test_a_doctor_is_paid_on_the_night_and_the_ai_is_left_alone(road):
    show = _card(road, "doc", "Northeast")
    commission.hire_doctor(road.db, show, True)
    lines, paid = _over(road, show)
    assert lines == [] and paid == commission.DOCTOR_COST
    ai = _card(road, "ai1", "Northeast", fed="ai", stipulation="No DQ")
    assert _over(road, ai, road.db.get(GameFederationDB, "ai")) == ([], 0)


def test_the_inspector_comes_with_the_show(road):
    show = _card(road, "live", "Northeast")
    said = simulate_show(road.db, show, road.world, road.log)["events"]
    assert any("commission has warned War" in line for line in said)


def test_the_routes(small_api):
    small = small_api.small
    small.fed("war", budget=100_000, is_npc=False, home_region="Northeast")
    small.fed("rival", is_npc=False)
    small.wrestler("a", fed="war")
    small.wrestler("b", fed="war")
    show = _card(small, "tv", None, matches=(("a", "b"),))
    small_api.player("boss", fed="war")
    small_api.player("other", fed="rival")
    small.db.commit()
    small_api.as_user("other")
    small_api.get(f"/shows/{show.id}/commission", status=403)
    small_api.as_user("boss")
    seen = small_api.get("/shows/tv/commission")
    assert seen["region"] == "Northeast" and seen["wants_doctor"] and seen["rules"][0]["broken"] and not seen["warned"]
    assert small_api.put("/shows/tv/commission", {"doctor": True})["rules"][0]["broken"] is None
    small_api.post("/shows/tv/commission/licence", status=409)
    small_api.get("/shows/none/commission", status=404)


def _entry(*people, match_type="singles", stipulation=None, title=False, request=None):
    return {"kind": "match", "participants": [{"id": p, "name": p} for p in people], "match_type": match_type,
            "stipulation": stipulation, "is_title_match": title, "planned_finish": "pinfall", "request_id": request}


def test_a_suggested_card_keeps_the_rules(road):
    show = road.show("tv", "war", day="2026-03-02", region="Northeast")
    rough = _entry("w0", "w1", stipulation="Street Fight")
    ladder = _entry("w0", "w1", "w2", match_type="ladder")
    promised = _entry("w2", "w3", stipulation="No DQ", request="r1")
    said = commission.suit(road.db, show, card := [rough, ladder, promised])
    assert len(card) == 3 and rough["stipulation"] is None and ladder["match_type"] == "triple_threat"
    assert promised["stipulation"] == "No DQ"
    assert ["No hardcore" in said[0], "that's a fine" in said[1], "$1,500" in said[2]] == [True] * 3
    commission.hire_if_asked(road.db, show)
    assert commission.has_doctor(road.db, show) and len(commission.suit(road.db, show, [_entry("w0", "w1")])) == 0

    road.match("y", [], ["w0", "w1"], show=_card(road, "yesterday", "Midwest", matches=()).id, position=1, is_completed=False)
    soon = road.show("soon", "war", day="2026-03-03", region="Midwest")
    commission.suit(road.db, soon, card := [_entry("w0", "w2"), _entry("w2", "w3"), _entry("w1", "w3", title=True)])
    assert [e["participants"][0]["id"] for e in card] == ["w2", "w1"]
    long = road.show("long", "war", day="2026-03-20", region="Southwest")
    commission.suit(road.db, long, card := [_entry("w0", "w1", title=n == 0) for n in range(9)])
    assert len(card) == commission.MOST_MATCHES and card[0]["is_title_match"]
    ai = road.show("npc", "ai", day="2026-03-20", region="Northeast")
    assert commission.suit(road.db, ai, [_entry("w0", "w1", stipulation="No DQ")]) == []


def test_somewhere_else_to_run_while_the_licence_is_gone(road):
    assert commission.licensed_region(road.db, road.war, "Northeast", "2026-03-20") == "Northeast"
    note = commission._note(road.db, "w")
    commission._put(note, "war", "Northeast", {"warned": True, "strikes": [], "banned_on": "2026-03-10"})
    commission.world_notes.save(road.db, "w", commission.KEY, note)
    assert commission.licensed_region(road.db, road.war, "Northeast", "2026-03-20") == "Southeast"
    assert commission.licensed_region(road.db, road.war, "Northeast", "2026-05-10") == "Northeast"
