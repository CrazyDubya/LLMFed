"""The league's rookie draft: a class each January, picked in turn, worst record first."""

import pytest

from game_service import league_rules, rookie_draft_service as draft
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameWrestlerDB, WrestlerStatsDB

DAY, NIGHT = "2027-01-01", "2027-01-15"


@pytest.fixture
def league(small_api):
    s = small_api.small
    s.world.is_multiplayer = True
    for fid, user, name in (("red", "r", "Red"), ("blue", "b", "Blue"), ("gold", "g", "Gold")):
        s.fed(fid, name=name, is_npc=False)
        small_api.player(user, fed=fid)
    s.db.commit()
    return small_api


def on_day(league, day):
    s = league.small
    s.world.current_game_date = day
    lines = draft.tick(s.db, s.world, day, s.log, s.tell)
    s.db.commit()
    return lines


def page(league, user, fed):
    return league.as_user(user).get(f"/federations/{fed}/rookie-draft")


def test_everybody_reads_the_same_reports_and_the_truth_is_in_the_range(league):
    assert "8 rookies" in on_day(league, DAY)[0]
    mine, theirs = page(league, "r", "red"), page(league, "b", "blue")
    assert mine["class"] == theirs["class"] and mine["night"] == NIGHT and mine["in_it"]
    db = league.small.db
    for rookie in mine["class"]:
        true = draft.rating(db.query(WrestlerStatsDB).filter_by(wrestler_id=rookie["id"]).one())
        assert rookie["low"] <= true <= rookie["high"] and rookie["high"] - rookie["low"] == 12
        assert not db.get(GameWrestlerDB, rookie["id"]).is_active
    assert on_day(league, "2027-01-02") == []


def test_worst_record_picks_first_and_gets_who_they_wanted(league, monkeypatch):
    from game_service import league_season_service
    table = {"table": [{"federation_id": f, "points": p} for f, p in (("red", 4), ("gold", 2), ("blue", 0))]}
    monkeypatch.setattr(league_season_service, "standings", lambda db, world, year=None: table if year == 2026 else {"table": []})
    on_day(league, DAY)
    ids = [r["id"] for r in page(league, "b", "blue")["class"]]
    assert page(league, "b", "blue")["order"] == ["Blue", "Gold", "Red"]
    league.put("/federations/blue/rookie-draft", {"wrestler_ids": [ids[5], ids[0]]})
    league.as_user("g").put("/federations/gold/rookie-draft", {"wrestler_ids": [ids[5], ids[3]]})
    assert page(league, "b", "blue")["class"][0]["id"] == ids[5]
    assert page(league, "r", "red")["class"][0]["id"] == ids[0]  # nobody else sees your list
    on_day(league, NIGHT)
    s = league.small
    picks = page(league, "r", "red")["last"]["picks"]
    assert [p["federation"] for p in picks] == ["Blue", "Gold", "Red"] * 2
    assert [p["wrestler_id"] for p in picks] == [ids[5], ids[3], ids[0], ids[1], ids[2], ids[4]]
    deal = s.db.query(ContractDB).filter_by(wrestler_id=ids[5]).one()
    assert (deal.federation_id, deal.salary_weekly) == ("blue", 500)
    left = [s.db.get(GameWrestlerDB, i) for i in ids[6:]]
    assert all(w.is_active for w in left) and not s.db.query(ContractDB).filter(ContractDB.wrestler_id.in_(ids[6:])).count()


def test_a_full_roster_passes(league):
    s = league.small
    for i in range(4):
        s.wrestler(f"m{i}", "red")
    league_rules.configure(s.world, roster_max=4)
    s.db.commit()
    on_day(league, DAY)
    on_day(league, NIGHT)
    picks = page(league, "r", "red")["last"]["picks"]
    assert [p["name"] for p in picks if p["federation"] == "Red"] == [None, None]
    assert any("pass on pick" in text for text, _ in s.private)


def test_lists_are_checked_and_only_once_there_is_a_class(league):
    league.as_user("r").put("/federations/red/rookie-draft", {"wrestler_ids": []}, 409)
    on_day(league, DAY)
    one = page(league, "r", "red")["class"][0]["id"]
    league.put("/federations/red/rookie-draft", {"wrestler_ids": [one, one]}, 409)
    league.put("/federations/red/rookie-draft", {"wrestler_ids": ["nobody"]}, 409)
    league.get("/federations/blue/rookie-draft", 403)


def test_no_draft_alone_or_when_the_host_says_no(league, small_api):
    s = league.small
    league_rules.configure(s.world, rookie_draft=False)
    assert on_day(league, DAY) == []
    league_rules.configure(s.world, rookie_draft=True)
    s.world.is_multiplayer = False
    assert on_day(league, DAY) == []


def test_a_real_january_drafts_and_a_missed_night_still_runs(league):
    s = league.small
    s.world.current_game_date = "2026-12-31"
    s.db.commit()
    WorldTicker(s.db, "w").tick()
    assert len(page(league, "r", "red")["class"]) == 8
    assert on_day(league, "2027-02-20") and page(league, "r", "red")["class"] == []
