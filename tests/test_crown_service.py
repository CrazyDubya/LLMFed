"""King and Queen of the Ring: seeded brackets fought out on real cards."""

import pytest

from game_service import crown_service as crown
from game_service import promoter_tournament_service as tournaments
from game_service import show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, PPVEventDB, ShowSegmentDB
from tests.small_world import small_world


@pytest.fixture
def june():
    with small_world(today="2026-06-01") as small:
        small.fed("ai")
        for n in range(9):
            small.wrestler(f"m{n}", "ai", popularity=90 - 5 * n, gender="male")
        for n in range(5):
            small.wrestler(f"f{n}", "ai", popularity=80 - 5 * n, gender="female")
        yield small


def _open(small):
    return crown.open_season(small.db, small.world, small.log)


def _night(small, sid, day, **kw):
    small.world.current_game_date = day
    show = small.show(sid, "ai", day, is_completed=False, is_canceled=False, **kw)
    segments = show_service.npc_book_card(small.db, show)
    small.db.flush()
    simulate_show(small.db, show, small.world, small.log)
    small.db.flush()
    return show, segments


def _bracket(small, gender):
    return crown.find(small.db, "ai", gender, "2026-06-01").bracket


def test_each_division_gets_its_own_seeded_bracket(june):
    lines = _open(june)
    men, women = _bracket(june, "male"), _bracket(june, "female")
    assert men["name"] == "King of the Ring 2026" and women["name"] == "Queen of the Ring 2026"
    assert [p["wrestler_id"] for p in men["participants"]] == [f"m{n}" for n in range(8)]
    assert [p["wrestler_id"] for p in women["participants"]] == [f"f{n}" for n in range(4)]
    assert len(lines) == 2 and "M0 the top seed" in lines[0]


def test_the_bouts_are_real_matches_and_someone_is_crowned(june):
    _open(june)
    before = {w.id: w.popularity for w in june.db.query(GameWrestlerDB)}
    for week in range(9):
        day = crown.advance_game_date("2026-06-05", 7 * week)
        show, segments = _night(june, f"tv{week}", day)
        june.db.query(GameWrestlerDB).update({"is_injured": False, "condition": 100})
        positions = [s.position for s in june.db.query(ShowSegmentDB).filter_by(show_id=show.id)]
        assert len(positions) == len(set(positions))
    for gender in ("male", "female"):
        bracket = _bracket(june, gender)
        assert bracket["is_complete"], gender
        view = tournaments.tournament_view(june.db, crown.find(june.db, "ai", gender, "2026-06-01"))
        fought = [b for b in view["bouts"] if b.get("last_outcome") == "decisive"]
        assert fought and all(june.db.get(MatchDB, b["match_result_id"]).is_completed for b in fought)
        assert bracket["winner_id"] in before
    crowned = [text for text in _logs(june) if "is crowned" in text]
    assert len(crowned) == 2


def _logs(small):
    from models.game_models import GameNarrativeLogDB
    return [row.description for row in small.db.query(GameNarrativeLogDB)]


def test_no_more_than_two_bouts_a_night_and_nobody_wrestles_twice(june):
    _open(june)
    show = june.show("tv", "ai", "2026-06-05", is_completed=False, is_canceled=False)
    show_service.npc_book_card(june.db, show)
    assert len(tournaments.bookings_for_show(june.db, show)) == crown.BOUTS_PER_SHOW
    people = [row[0] for row in june.db.query(MatchParticipantDB.wrestler_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).filter(ShowSegmentDB.show_id == "tv")]
    assert len(people) == len(set(people))


def test_the_final_waits_for_a_pay_per_view_and_sits_under_the_main_event(june):
    june.db.query(GameWrestlerDB).filter(GameWrestlerDB.id.like("m%")).update({"is_injured": True})
    _open(june)  # women only
    june.db.query(GameWrestlerDB).update({"is_injured": False})
    _night(june, "tv1", "2026-06-05")  # both semi-finals
    ppv = june.add(PPVEventDB(world_id="w", federation_id="ai", name="Big One", scheduled_date="2026-06-28",
                              planned_main_event={"participants": ["m0", "m1"]}, planned_matches=[]))
    pending = [m for m in _bracket(june, "female")["matches"] if m["status"] == "pending"]
    assert len(pending) == 1
    tv = june.show("tv2", "ai", "2026-06-12", is_completed=False, is_canceled=False)
    assert crown.book_bouts(june.db, tv) == []
    june.world.current_game_date = "2026-06-28"
    show = june.show("ppv", "ai", "2026-06-28", show_type="ppv", is_completed=False, is_canceled=False)
    segments = show_service.npc_book_card(june.db, show, ppv_event=ppv)
    final = next(iter(tournaments.bookings_for_show(june.db, show)))
    assert [s.position for s in segments] == list(range(1, len(segments) + 1))
    assert segments[-2].match_id == final


def test_someone_who_left_is_out_and_the_bracket_moves_on(june):
    _open(june)
    june.db.query(ContractDB).filter(ContractDB.wrestler_id.in_(["f0", "f1", "f2"])).update(
        {"status": "terminated"}, synchronize_session=False)
    june.db.expire_all()
    tv = june.show("tv", "ai", "2026-06-05", is_completed=False, is_canceled=False)
    crown.book_bouts(june.db, tv)
    assert _bracket(june, "female")["winner_id"] == "f3"
    assert june.db.get(GameWrestlerDB, "f3").popularity == 65 + crown.CROWN_POPULARITY


def test_a_player_starts_their_own_once_in_season(june):
    june.fed("mine", is_npc=False)
    for n in range(4):
        june.wrestler(f"p{n}", "mine", gender="male")
    assert _open(june) and crown.find(june.db, "mine", "male", "2026-06-01") is None
    page = crown.view(june.db, june.world, "mine")
    assert [(c["gender"], len(c["entrants"])) for c in page["crowns"]] == [("male", 4), ("female", 0)]
    started = crown.start(june.db, june.world, "mine", "male")
    assert crown.view(june.db, june.world, "mine")["crowns"][0]["tournament_id"] == started.id
    with pytest.raises(ValueError, match="already started"):
        crown.start(june.db, june.world, "mine", "male")
    with pytest.raises(ValueError, match="at least 4"):
        crown.start(june.db, june.world, "mine", "female")
    june.world.current_game_date = "2026-08-01"
    with pytest.raises(ValueError, match="June and July"):
        crown.start(june.db, june.world, "mine", "male")


def test_june_first_opens_the_season(june):
    ticker = WorldTicker(june.db, "w")
    june.world.current_game_date = "2026-06-01"
    ticker._lifecycle_seasonal("2026-06-01")
    assert any("King of the Ring 2026" in e for e in ticker.events)


def test_starting_a_crown_over_the_api(small_api):
    small = small_api.small
    small.world.current_game_date = "2026-06-10"
    small.fed("mine", is_npc=False)
    for n in range(4):
        small.wrestler(f"p{n}", "mine", gender="male")
    small_api.player("boss", fed="mine")
    small.db.commit()
    base = "/worlds/w/federations/mine/tournaments/crowns"
    small_api.as_user("stranger").post(base, {"gender": "male"}, 403)
    bracket = small_api.as_user("boss").post(base, {"gender": "male"}, 201)
    assert bracket["participant_count"] == 4 and bracket["name"] == "King of the Ring 2026"
    small_api.post(base, {"gender": "male"}, 409)
    page = small_api.get(base)
    assert page["open"] and page["crowns"][0]["tournament_id"] == bracket["tournament_id"]
