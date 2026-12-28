"""Re-voice an old show: better words, the same results."""

import pytest

from game_service import commentary_service, llm_policy
from models.game_models import MatchDB

REPLY = ("0 | PBP | Lariat from Ana and the building shakes!\n1 | COLOR | He never saw it coming.\n"
         "RECAP: Ana wins it with the Moonsault.\nREPORT: A short, sharp match that belonged to Ana Ortiz from the bell.")


@pytest.fixture
def show(small_api):
    s = small_api.small
    s.fed("ours", is_npc=False)
    s.fed("theirs")
    for w in ("ana", "bo", "cy", "di"):
        s.wrestler(w, "ours")
    s.show("night", "ours", is_completed=True)
    log = [{"attacker": "ana", "defender": "bo", "move": "Lariat", "move_type": "power", "highlight_tier": 2},
           {"attacker": "ana", "defender": "bo", "move": "Moonsault", "move_type": "aerial", "highlight_tier": 3, "is_finish": True}]
    s.match("m1", ["ana"], ["bo"], show="night", simulation_log=log)
    s.match("m2", ["cy"], ["di"], show="night", position=2, simulation_log=[{**log[0], "index": 7}, {**log[1], "index": 31}])
    s.match("m3", ["ana"], ["di"], show="night", position=3, simulation_log=None)
    for m in ("m1", "m2"):
        commentary_service.ensure_commentary(s.db, s.db.get(MatchDB, m), allow_llm=False)
    small_api.player("boss", fed="ours")
    small_api.player("rival", fed="theirs")
    s.db.commit()
    return small_api.as_user("boss")


def turn_on(show, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    llm_policy.set_settings(show.small.world, {"mode": "full", "daily_budget_usd": 1.0})
    show.small.db.commit()


def test_the_words_change_and_the_result_does_not(show, fake_llm, monkeypatch):
    turn_on(show, monkeypatch)
    match = show.small.db.get(MatchDB, "m1")
    before = (match.winner_id, match.match_rating, list(match.simulation_log), match.commentary["team"])
    match.commentary = {**match.commentary, "guests": [{"name": "Boss"}]}
    show.small.db.commit()
    page = show.get("/shows/night/revoice")
    assert [m["state"] for m in page["matches"]] == ["ready", "ready", "gone"] and page["ready"] == 2 and page["blocked"] is None
    fake_llm.queue(REPLY)
    page = show.post("/shows/night/revoice/m1")
    assert [m["state"] for m in page["matches"]] == ["written", "ready", "gone"]
    show.small.db.expire_all()
    match = show.small.db.get(MatchDB, "m1")
    assert match.commentary["source"] == "llm" and match.commentary["lines"][0]["line"].startswith("Lariat from Ana")
    assert match.commentary["guests"] == [{"name": "Boss"}]
    assert (match.winner_id, match.match_rating, match.simulation_log, match.commentary["team"]) == before
    assert "already" in show.post("/shows/night/revoice/m1", status=409)["message"]
    assert "wasn't kept" in show.post("/shows/night/revoice/m3", status=409)["message"]


def test_a_pruned_match_keeps_its_old_places(show, fake_llm, monkeypatch):
    turn_on(show, monkeypatch)
    fake_llm.queue(REPLY)
    show.post("/shows/night/revoice/m2")
    show.small.db.expire_all()
    assert {line["spot_index"] for line in show.small.db.get(MatchDB, "m2").commentary["lines"]} == {7, 31}


def test_a_bad_reply_changes_nothing(show, fake_llm, monkeypatch):
    turn_on(show, monkeypatch)
    fake_llm.queue("What a night!")
    assert "Nothing changed" in show.post("/shows/night/revoice/m1", status=409)["message"]
    assert show.small.db.get(MatchDB, "m1").commentary["source"] == "template"


def test_no_ai_no_button_and_only_your_own_shows(show, fake_llm, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    assert "off on this server" in show.get("/shows/night/revoice")["blocked"]
    show.post("/shows/night/revoice/m1", status=409)
    assert not fake_llm.calls
    show.as_user("rival").get("/shows/night/revoice", 403)
    show.post("/shows/night/revoice/m1", status=403)
