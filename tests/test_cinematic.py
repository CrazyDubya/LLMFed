"""Matches filmed off site: rated on the story, with no crowd and nobody hurt."""

import random

import pytest

from game_service import cinematic_service as cinema
from game_service.show_simulation_service import simulate_show
from models.game_models import GameFederationDB, GameWrestlerDB, MatchDB, ShowDB, WrestlerRelationshipDB


@pytest.fixture
def studio(small_api):
    s = small_api.small
    s.fed("red", is_npc=False, budget=100_000)
    small_api.player("r", fed="red")
    for wid, side, kilos in (("ana", "face", 60), ("bo", "heel", 130), ("cy", "face", 100), ("di", "face", 100)):
        s.wrestler(wid, "red", alignment=side, weight_kg=kilos, stats={"charisma": 80, "mic_skill": 80, "psychology": 80},
                   experience_years=3)
    s.db.add(WrestlerRelationshipDB(world_id="w", wrestler1_id="ana", wrestler2_id="bo", rivalry_heat=80, matches_together=1))
    s.show("tv", "red", "2026-03-06")
    s.db.commit()
    return small_api.as_user("r")


def book(api, people, status=201, show="tv", story="score", place="scrapyard", **kw):
    return api.post(f"/shows/{show}/matches", {"participant_ids": people, "planned_winner_id": people[0],
                                               "cinematic": {"story": story, "place": place}, **kw}, status)


def play(api, show="tv"):
    s = api.small
    random.seed(4)
    row = s.db.get(ShowDB, show)
    s.world.current_game_date = row.game_date
    simulate_show(s.db, row, s.world, s.log)
    s.db.commit()


def test_the_hints_know_who_these_people_are(studio):
    hints = {s["id"]: s["fit"] for s in studio.get("/shows/tv/cinematic?wrestler_ids=ana,bo")["stories"]}
    assert hints == {"score": "a great fit", "nightmare": "a great fit", "chase": "a great fit", "memories": "a stretch",
                     "hunt": "a great fit"}
    assert {s["id"]: s["fit"] for s in studio.get("/shows/tv/cinematic?wrestler_ids=cy,di")["stories"]}["score"] == "a stretch"
    studio.as_user("stranger").get("/shows/tv/cinematic", 403)


def test_the_story_settles_it_and_nobody_is_hurt(studio):
    seg = book(studio, ["ana", "bo"])
    play(studio)
    db = studio.small.db
    match = db.get(MatchDB, seg["match_id"])
    assert match.winner_id == "ana" and match.stipulation == "Filmed off site" and match.crowd_heat == 50
    assert 4.0 <= match.match_rating <= 5.0 and match.notes["cinematic"]["fit"] == 1.0 and "crowd" not in match.notes
    assert [s["move_type"] for s in match.simulation_log] == ["scene"] * 5
    assert "a scrapyard at night" in match.simulation_log[0]["description"] and "Ana stands over Bo" in match.finish_description
    assert all(not db.get(GameWrestlerDB, w).is_injured and db.get(GameWrestlerDB, w).condition == 100 for w in ("ana", "bo"))
    assert db.get(GameWrestlerDB, "ana").win_streak == 1  # it still counts


def test_a_poor_fit_is_a_poor_match_and_each_one_wears_it_out(studio, monkeypatch):
    monkeypatch.setattr(cinema.random, "uniform", lambda low, high: (low + high) / 2)  # luck moves a film 0.4 either way
    s = studio.small
    stats = []
    for i, (people, story) in enumerate(((["cy", "di"], "score"), (["ana", "bo"], "score"), (["ana", "bo"], "score"))):
        s.show(f"n{i}", "red", f"2026-03-{10 + i}")
        s.db.commit()
        seg = book(studio, people, show=f"n{i}", story=story)
        play(studio, f"n{i}")
        stats.append(s.db.get(MatchDB, seg["match_id"]))
    assert stats[0].match_rating < 3.6 and [m.notes["cinematic"]["seen_lately"] for m in stats] == [0, 1, 2]
    assert stats[2].match_rating < 4.5


def test_it_costs_what_the_place_costs(studio):
    db = studio.small.db
    before = db.get(GameFederationDB, "red").budget
    seg = book(studio, ["ana", "bo"], place="harbor")
    match, show = db.get(MatchDB, seg["match_id"]), db.get(ShowDB, "tv")
    from models.game_models import MatchParticipantDB
    cinema.film(db, match, db.query(MatchParticipantDB).filter_by(match_id=match.id).all(), show)
    assert db.get(GameFederationDB, "red").budget == before - 25_000


def test_what_cannot_be_filmed(studio):
    s = studio.small
    book(studio, ["ana", "bo", "cy"], 400, match_type="triple_threat")
    assert "run-in" in book(studio, ["ana", "bo"], 400, interference={"helper_id": "cy", "helps_id": "ana"})["message"]
    s.db.get(GameWrestlerDB, "di").is_npc = False
    s.db.commit()
    assert "calls their own" in book(studio, ["cy", "di"], 400)["message"]
    book(studio, ["ana", "bo"])
    s.db.get(GameWrestlerDB, "di").is_npc = True
    s.db.commit()
    assert "plenty" in book(studio, ["cy", "di"], 400)["message"]
    s.db.get(GameFederationDB, "red").budget = 100
    s.show("poor", "red", "2026-03-20")
    s.db.commit()
    assert "more than you have" in book(studio, ["ana", "bo"], 400, show="poor")["message"]
    book(studio, ["ana", "bo"], 422, show="poor", story="musical")


def test_tag_teams_share_the_win(studio):
    from models.game_models import MatchParticipantDB
    seg = book(studio, ["ana", "cy", "bo", "di"], match_type="tag_team", story="nightmare", place="house")
    play(studio)
    rows = studio.small.db.query(MatchParticipantDB).filter_by(match_id=seg["match_id"], role="competitor")
    assert {p.wrestler_id for p in rows if p.is_winner} == {"ana", "cy"}
