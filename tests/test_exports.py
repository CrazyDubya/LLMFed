"""Exports: roster, results and shows as CSV, and a show's results sheet as text."""

import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import export_service as ex
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, WorldDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def _seed(db):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-03-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight Wrestling", short_name="NFW")
    other = GameFederationDB(id="g", world_id="w", name="Other")
    db.add_all([fed, other])
    db.add_all([
        GameWrestlerDB(id="a", world_id="w", name="Ace Storm", popularity=80, gender="male"),
        GameWrestlerDB(id="b", world_id="w", name="Bea Bolt", popularity=60, gender="female"),
        GameWrestlerDB(id="c", world_id="w", name="=HYPERLINK(1)", popularity=40),
        GameWrestlerDB(id="d", world_id="w", name="Gone Guy", popularity=99),
    ])
    db.add_all([
        ContractDB(world_id="w", wrestler_id="a", federation_id="f", salary_weekly=2500.4,
                   start_date="2026-01-01", end_date="2026-12-31"),
        ContractDB(world_id="w", wrestler_id="b", federation_id="f", salary_weekly=1800, start_date="2026-01-01"),
        ContractDB(world_id="w", wrestler_id="c", federation_id="f", salary_weekly=900, start_date="2026-01-01"),
        ContractDB(world_id="w", wrestler_id="d", federation_id="f", status="released", start_date="2025-01-01"),
    ])
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="NFW World Title", current_holder_id="a"))
    db.flush()
    return fed


def _show(db, i, day, completed=True, fed="f"):
    show = ShowDB(id=f"s{i}", world_id="w", federation_id=fed, name=f"Show {i}", game_date=day,
                  is_completed=completed, attendance=900, capacity=1000, overall_rating=3.25, gate_revenue=12345.6,
                  venue="Hall")
    db.add(show)
    m = MatchDB(id=f"m{i}", world_id="w", is_completed=completed, match_type="singles", match_rating=3.5,
                duration_minutes=12, finish_type="pinfall", finish_description="Storm Breaker for three",
                is_title_match=(i == 1), championship_id=("t" if i == 1 else None))
    db.add(m)
    db.flush()
    db.add(ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id="a", is_winner=True),
                MatchParticipantDB(match_id=m.id, wrestler_id="b", is_winner=False),
                MatchParticipantDB(match_id=m.id, wrestler_id="c", role="manager")])
    db.flush()
    return show


def test_roster_lists_signed_wrestlers_by_popularity_with_titles(db):
    fed = _seed(db)
    rows = _rows(ex.to_csv(ex.ROSTER_COLUMNS, ex.roster_rows(db, fed)))
    assert [r["name"] for r in rows] == ["Ace Storm", "Bea Bolt", "'=HYPERLINK(1)"]
    assert rows[0]["weekly_salary"] == "2500" and rows[0]["contract_ends"] == "2026-12-31"
    assert rows[0]["titles"] == "NFW World Title" and rows[1]["titles"] == ""
    assert rows[0]["status"] == "signed"


def test_formula_like_cells_are_written_as_text():
    text = ex.to_csv(["x"], [{"x": "=1+1"}, {"x": "+cmd"}, {"x": "-2"}, {"x": "@a"}, {"x": "plain"}, {"x": None}])
    assert [r["x"] for r in _rows(text)] == ["'=1+1", "'+cmd", "'-2", "'@a", "plain", ""]


def test_results_list_played_matches_of_this_promotion_in_order(db):
    fed = _seed(db)
    _show(db, 2, "2026-02-08")
    _show(db, 1, "2026-02-01")
    _show(db, 3, "2026-02-15", completed=False)
    _show(db, 4, "2026-02-09", fed="g")
    rows = _rows(ex.to_csv(ex.RESULTS_COLUMNS, ex.results_rows(db, fed)))
    assert [r["show"] for r in rows] == ["Show 1", "Show 2"]
    first = rows[0]
    assert first["title"] == "NFW World Title" and rows[1]["title"] == ""
    assert first["competitors"] == "Ace Storm; Bea Bolt" and first["winners"] == "Ace Storm"
    assert first["finish"] == "pinfall" and first["rating"] == "3.5" and first["minutes"] == "12"


def test_dates_narrow_results_and_shows(db):
    fed = _seed(db)
    for i, day in enumerate(["2026-01-05", "2026-02-05", "2026-03-05"], start=1):
        _show(db, i, day)
    assert [r["date"] for r in ex.results_rows(db, fed, since="2026-02-01")] == ["2026-02-05", "2026-03-05"]
    assert [r["date"] for r in ex.shows_rows(db, fed, until="2026-02-05")] == ["2026-01-05", "2026-02-05"]


@pytest.mark.parametrize("since,until", [("2026-2-1", None), (None, "tomorrow"), ("2026-03-01", "2026-02-01")])
def test_bad_dates_are_refused(db, since, until):
    fed = _seed(db)
    with pytest.raises(ex.ExportError):
        ex.results_rows(db, fed, since, until)


def test_shows_carry_crowd_ratings_and_money(db):
    fed = _seed(db)
    _show(db, 1, "2026-02-01")
    row = _rows(ex.to_csv(ex.SHOWS_COLUMNS, ex.shows_rows(db, fed)))[0]
    assert row == {"date": "2026-02-01", "show": "Show 1", "type": "weekly", "venue": "Hall", "attendance": "900",
                   "capacity": "1000", "rating": "3.25", "tv_rating": "", "gate": "12346", "ppv_buys": ""}


def test_file_names_use_the_short_name():
    assert ex.filename(GameFederationDB(name="Night Fight", short_name="NFW"), "roster") == "nfw-roster.csv"
    assert ex.filename(GameFederationDB(name="Night  Fight!"), "shows") == "night-fight-shows.csv"


def test_results_sheet_reads_like_a_newsletter(db):
    _seed(db)
    show = _show(db, 1, "2026-02-01")
    text = ex.results_sheet(db, show)
    lines = text.splitlines()
    assert lines[0] == "Show 1"
    assert lines[1] == "Night Fight Wrestling · 2026-02-01 · Hall"
    assert lines[2] == "Attendance 900 of 1,000, show rated 3.25★"
    assert any(line.startswith("1. ") and "for the NFW World Title" in line and "(3.50★)" in line for line in lines)
    assert "   Ace Storm won: Storm Breaker for three" in lines


def test_before_the_show_the_sheet_is_the_card_alone(db):
    _seed(db)
    show = _show(db, 1, "2026-02-01", completed=False)
    lines = ex.results_sheet(db, show).splitlines()
    assert lines[2] == "Card so far. Results come once the show has been run."
    assert lines[4].startswith("1. ") and "won" not in "\n".join(lines)


# -- routes -----------------------------------------------------------------

def test_the_promoter_downloads_and_a_rival_gets_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_engine(f"sqlite:///{tmp_path / 'ex.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        s.commit()
    who = {"user": "u-host"}

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "Ex", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    fid = r.json()["federation_id"]
    for kind in ("roster", "results", "shows"):
        ok = client.get(f"/game/federations/{fid}/export/{kind}.csv")
        assert ok.status_code == 200, ok.text
        assert ok.headers["content-type"].startswith("text/csv")
        assert f"-{kind}.csv" in ok.headers["content-disposition"]
        assert ok.text.splitlines()[0] == ",".join(getattr(ex, f"{kind.upper()}_COLUMNS"))
    assert client.get(f"/game/federations/{fid}/export/results.csv", params={"since": "soon"}).status_code == 422
    who["user"] = "u-out"
    assert client.get(f"/game/federations/{fid}/export/roster.csv").status_code == 404
    client.close()
    engine.dispose()


def test_results_sheet_route(tmp_path, monkeypatch):
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user

    engine = create_engine(f"sqlite:///{tmp_path / 'sheet.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        _seed(s)
        _show(s, 1, "2026-02-01")
        _show(s, 2, "2026-02-08", completed=False)
        s.commit()

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id="u", username="u", role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    ok = client.get("/game/shows/s1/results-sheet")
    assert ok.status_code == 200 and ok.text.startswith("Show 1\n")
    upcoming = client.get("/game/shows/s2/results-sheet")
    assert upcoming.status_code == 200 and "Card so far" in upcoming.text
    assert client.get("/game/shows/nope/results-sheet").status_code == 404
    client.close()
    engine.dispose()
