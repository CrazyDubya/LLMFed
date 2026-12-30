"""Pages to share: a show page with its poster, and a title's history page."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import intent_service, show_page_service as pages, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import Base, ChampionshipDB, ChampionshipHistoryDB, GameFederationDB, MatchDB


def _quiet(*_args, **_kwargs):
    return None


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


@pytest.fixture
def world(db):
    w = create_world(db, "Pages", world_config={"seed": 31, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=w.id).order_by(GameFederationDB.id).all()
    fed = next(f for f in feds if len(intent_service.roster(db, w.id, f.id)) >= 6)
    return w, fed, intent_service.roster(db, w.id, fed.id)


def _book(db, w, fed, roster, matches=3):
    show = show_service.create_show(db, w.id, fed.id, "Fall Brawl", game_date=w.current_game_date)
    for i in range(matches):
        pair = roster[2 * i:2 * i + 2]
        show_service.book_match(db, show.id, w.id, [x.id for x in pair], planned_winner_id=pair[0].id)
    db.flush()
    return show


def test_an_upcoming_show_page_has_a_poster_and_no_finishes(db, world):
    w, fed, roster = world
    show = _book(db, w, fed, roster)
    page = pages.show_page(db, show)
    assert page["status"] == "upcoming"
    assert page["poster"]["main_event"] == [roster[4].name, roster[5].name]
    assert len(page["poster"]["undercard"]) == 2 and page["poster"]["result"] is None
    assert all("winners" not in s and "rating" not in s for s in page["segments"])
    assert page["overall_rating"] is None and page["star_of_the_night"] is None


def test_a_played_show_page_has_results_and_a_star(db, world):
    w, fed, roster = world
    show = _book(db, w, fed, roster)
    simulate_show(db, show, w, _quiet)
    db.flush()
    page = pages.show_page(db, show)
    assert page["status"] == "completed" and page["overall_rating"] is not None
    played = [s for s in page["segments"] if s["type"] == "match"]
    assert all("winners" in s and "winner_ids" in s and s["rating"] is not None for s in played)
    roster_ids = {w.id for w in roster}
    for s in played:
        assert len(s["winner_ids"]) == len(s["winners"])
        assert all(wid in roster_ids for wid in s["winner_ids"])
    if any(s["winners"] for s in played):  # a draw or no contest leaves a match with no winner
        assert page["star_of_the_night"]["rating"] is not None
        assert len(page["star_of_the_night"]["wrestler_ids"]) == len(page["star_of_the_night"]["names"])
        assert all(wid in roster_ids for wid in page["star_of_the_night"]["wrestler_ids"])
    if played[-1]["winners"]:
        assert page["poster"]["result"].endswith(" won")


def test_a_title_change_shows_on_the_show_page_and_the_title_page(db, world):
    w, fed, roster = world
    title = db.query(ChampionshipDB).filter_by(federation_id=fed.id).first()
    assert title is not None
    show = show_service.create_show(db, w.id, fed.id, "Title Night", game_date=w.current_game_date)
    seg = show_service.book_match(db, show.id, w.id, [roster[0].id, roster[1].id],
                                  planned_winner_id=roster[0].id, is_title_match=True,
                                  championship_id=title.id)
    db.flush()
    simulate_show(db, show, w, _quiet)
    db.flush()
    match = db.get(MatchDB, seg.match_id)
    page = pages.show_page(db, show)
    title_row = next(s for s in page["segments"] if s["type"] == "match")
    assert title_row["championship"] == title.name
    reigns = db.query(ChampionshipHistoryDB).filter_by(championship_id=title.id).all()
    if any(r.reign_start == show.game_date for r in reigns):
        assert page["title_changes"] and page["title_changes"][0]["championship"] == title.name
        assert page["title_changes"][0]["new_champion_id"] in {roster[0].id, roster[1].id}
    tp = pages.title_page(db, title, w.current_game_date)
    assert tp["name"] == title.name
    if tp["reigns"]:
        assert tp["reigns"][0]["current"] is True
    assert match.is_completed


def test_title_page_counts_longest_and_most_reigns(db, world):
    w, fed, roster = world
    title = db.query(ChampionshipDB).filter_by(federation_id=fed.id).first()
    db.query(ChampionshipHistoryDB).filter_by(championship_id=title.id).delete()
    a, b = roster[0], roster[1]
    for who, start, end in ((a, "2020-01-01", "2020-03-01"), (b, "2020-03-01", "2020-04-01"),
                            (a, "2020-04-01", None)):
        db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=who.id, reign_start=start, reign_end=end))
    title.current_holder_id = a.id
    db.flush()
    tp = pages.title_page(db, title, "2020-12-31")
    assert tp["current_holder"] == a.name
    assert tp["most_reigns"] == {"wrestler": a.name, "count": 2}
    assert tp["longest_reign"]["wrestler"] == a.name and tp["longest_reign"]["days"] == 274
