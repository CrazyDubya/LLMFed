"""Seasons: award nominees and votes, the year-end announcement, challenges and trophies."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, season_service as season, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, ChampionshipDB, ChampionshipHistoryDB, GameFederationDB, GameNarrativeLogDB,
    GameWrestlerDB, HallOfFameDB, MatchDB, MatchParticipantDB, PlayerDB, SeasonAwardDB,
    SeasonChallengeDB, ShowDB, ShowSegmentDB, StorylineDB, StorylineParticipantDB,
    UserDB, WorldSpectatorDB,
)


def _quiet(*_args, **_kwargs):
    return None


def _seed(db):
    world = create_world(db, "Seasons", world_config={"seed": 21, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    home = next(f for f in feds if len(intent_service.roster(db, world.id, f.id)) >= 6)
    for uid in ("u-booker", "u-fan", "u-friend", "u-out"):
        db.add(UserDB(id=uid, username=uid, display_name=uid.removeprefix("u-").title(),
                      email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-booker", world_id=world.id, player_type="promoter", federation_id=home.id))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-fan"))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-friend"))
    db.flush()
    return world, home, intent_service.roster(db, world.id, home.id)


def _run_show(db, world, fed, roster, *, matches=3, name="Weekly TV"):
    show = show_service.create_show(db, world.id, fed.id, name, game_date=world.current_game_date)
    for i in range(matches):
        pair = roster[2 * i:2 * i + 2]
        show_service.book_match(db, show.id, world.id, [w.id for w in pair], planned_winner_id=pair[0].id)
    db.flush()
    simulate_show(db, show, world, _quiet)
    db.flush()
    return show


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
    return _seed(db)


def test_nominees_come_from_the_years_work_and_naming_is_idempotent(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    made = season.nominate(db, w, w.current_game_date)
    cats = {a.category for a in made}
    assert {"match", "show", "promotion"} <= cats and cats & {"wrestler_men", "wrestler_women"}
    match_award = next(a for a in made if a.category == "match")
    assert 1 <= len(match_award.nominees) <= season.NOMINEES
    assert all(" vs " in n["label"] for n in match_award.nominees)
    assert season.nominate(db, w, w.current_game_date) == []


def test_writers_and_fans_decide_when_nobody_votes(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    season.nominate(db, w, w.current_game_date)
    done = season.announce(db, w, w.current_game_date)
    assert done and all(a.status == "awarded" and a.winner_label for a in done)
    for a in done:
        assert all(row["people"] == 0 for row in a.tally.values())
    lines = season.award_lines(done)
    assert lines[0].split(": ")[0] in ("Men's Wrestler of the Year", "Women's Wrestler of the Year")


def test_the_people_can_swing_an_award(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    (award,) = [a for a in season.nominate(db, w, w.current_game_date) if a.category == "match"]
    assert len(award.nominees) >= 2
    underdog = award.nominees[-1]["id"]
    for uid in ("u-booker", "u-fan", "u-friend"):
        season.vote(db, w, uid, award.id, underdog)
    season.vote(db, w, "u-fan", award.id, underdog)  # changing or repeating a vote doesn't count twice
    t = season.tally(db, w, award)
    assert t[underdog]["votes"] == 3 and t[underdog]["people"] == 15
    season.announce(db, w, w.current_game_date)
    assert award.winner_id == underdog
    with pytest.raises(season.SeasonError, match="closed"):
        season.vote(db, w, "u-fan", award.id, underdog)


def test_a_vote_must_name_a_nominee(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    award = season.nominate(db, w, w.current_game_date)[0]
    with pytest.raises(season.SeasonError, match="Nominee not found"):
        season.vote(db, w, "u-fan", award.id, "someone-else")
    with pytest.raises(season.SeasonError, match="Award not found"):
        season.vote(db, w, "u-fan", "nope", "x")


def test_challenges_count_from_the_day_they_are_picked(db, world):
    w, fed, roster = world
    old = _run_show(db, w, fed, roster, name="Before")
    old.overall_rating = 4.5
    year = season.year_of(w.current_game_date)
    old.game_date = f"{year}-01-02"
    w.current_game_date = f"{year}-01-05"
    ch = season.pick_challenge(db, w, fed.id, "four_star_show")
    assert season.check_challenges(db, w, w.current_game_date) == []  # a great show before the pick doesn't count
    new = _run_show(db, w, fed, roster, name="After")
    new.overall_rating = 4.2
    logged = []
    met = season.check_challenges(db, w, w.current_game_date, lambda *a: logged.append(a))
    assert met == [ch] and ch.status == "completed" and ch.progress == 1
    assert logged and logged[0][0] == "season_trophy"


def test_three_challenges_a_year_and_no_repeats(db, world):
    w, fed, _roster = world
    season.pick_challenge(db, w, fed.id, "ten_shows")
    with pytest.raises(season.SeasonError, match="already"):
        season.pick_challenge(db, w, fed.id, "ten_shows")
    season.pick_challenge(db, w, fed.id, "sellout")
    season.pick_challenge(db, w, fed.id, "grow_budget")
    with pytest.raises(season.SeasonError, match="3 challenges a year"):
        season.pick_challenge(db, w, fed.id, "hot_feud")
    with pytest.raises(season.SeasonError, match="Challenge not found"):
        season.pick_challenge(db, w, fed.id, "win_everything")


def test_budget_growth_and_open_challenges_are_missed_on_dec_31(db, world):
    w, fed, _roster = world
    grow = season.pick_challenge(db, w, fed.id, "grow_budget")
    shows = season.pick_challenge(db, w, fed.id, "ten_shows")
    fed.budget = (fed.budget or 0) + 60000
    met = season.check_challenges(db, w, w.current_game_date)
    assert met == [grow] and grow.progress >= 50000
    year = season.year_of(w.current_game_date)
    season.check_challenges(db, w, f"{year}-12-31")
    assert shows.status == "missed"
    with pytest.raises(season.SeasonError, match="open challenge"):
        season.drop_challenge(db, w, fed.id, shows.id)


def test_view_shows_calendar_tally_only_after_and_trophies(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    season.nominate(db, w, w.current_game_date)
    v = season.view(db, w, "u-fan", None)
    assert any(r["label"] == "Hall of Fame induction" for r in v["calendar"])
    assert v["awards"] and all(a["tally"] is None and a["voting_open"] for a in v["awards"])
    assert v["challenges"] is None
    season.announce(db, w, w.current_game_date)
    season.pick_challenge(db, w, fed.id, "grow_budget")
    fed.budget = (fed.budget or 0) + 99999
    season.check_challenges(db, w, w.current_game_date)
    mine = season.view(db, w, "u-booker", fed.id)
    assert all(a["tally"] for a in mine["awards"])
    assert any(t["title"] == "Grow the budget by $50,000" for t in mine["trophies"])
    assert mine["challenges"]["picks_left"] == 2
    assert mine["past_years"] and mine["past_years"][0]["winners"]


def test_ticker_names_nominees_on_dec_1_and_announces_on_dec_31(db, world):
    w, fed, roster = world
    _run_show(db, w, fed, roster)
    year = season.year_of(w.current_game_date)
    w.current_game_date = f"{year}-11-30"
    db.commit()
    WorldTicker(db, w.id).tick(1)
    assert db.query(SeasonAwardDB).filter_by(world_id=w.id, year=year, status="nominated").count() > 0
    assert db.query(GameNarrativeLogDB).filter_by(world_id=w.id, event_type="award_nominees").count() == 1
    w.current_game_date = f"{year}-12-30"
    db.commit()
    result = WorldTicker(db, w.id).tick(1)
    events = [e for day in result["day_results"] for e in day["events"]]
    assert any(e.startswith("AWARD: ") and "s Wrestler of the Year: " in e for e in events)
    assert any(e.startswith("AWARD: Match of the Year: ") for e in events)
    assert db.query(SeasonAwardDB).filter_by(world_id=w.id, year=year, status="nominated").count() == 0


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "seasons.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        w, fed, roster = _seed(db)
        _run_show(db, w, fed, roster)
        season.nominate(db, w, w.current_game_date)
        ids = {"world": w.id, "fed": fed.id}
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("booker", "fan", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_routes_round_trip(api):
    client, tokens, ids, sessions = api
    base = f"/game/worlds/{ids['world']}/season"

    r = client.get(base, headers=tokens["fan"])
    assert r.status_code == 200, r.text
    award = r.json()["awards"][0]
    assert client.get(base, headers=tokens["out"]).status_code == 404

    nominee = award["nominees"][0]["id"]
    r = client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["fan"], json={"nominee_id": nominee})
    assert r.status_code == 200, r.text
    assert r.json()["awards"][0]["your_vote"] == nominee
    assert client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["fan"],
                      json={"nominee_id": "nobody"}).status_code == 404
    assert client.put(f"{base}/awards/{award['award_id']}/vote", headers=tokens["out"],
                      json={"nominee_id": nominee}).status_code == 404

    assert client.post(f"{base}/challenges", headers=tokens["fan"], json={"key": "sellout"}).status_code == 403
    r = client.post(f"{base}/challenges", headers=tokens["booker"], json={"key": "sellout"})
    assert r.status_code == 200, r.text
    mine = r.json()["challenges"]["mine"]
    assert [c["key"] for c in mine] == ["sellout"]
    assert client.post(f"{base}/challenges", headers=tokens["booker"], json={"key": "sellout"}).status_code == 409
    assert client.delete(f"{base}/challenges/{mine[0]['challenge_id']}", headers=tokens["booker"]).status_code == 204
    with sessions() as db:
        assert db.query(SeasonChallengeDB).count() == 0
        assert db.query(ShowDB).count() >= 1


# -- SQL query-count & batching regression tests ----------------------------

def _count_sql(db, fn):
    engine = db.get_bind()
    statements = []

    def _before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _before_cursor_execute)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _before_cursor_execute)
    return result, len(statements)


def _seed_rated_matches(db, world, num_matches, *, num_stories=6):
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    wrestlers = (
        db.query(GameWrestlerDB)
        .filter_by(world_id=world.id, is_active=True)
        .order_by(GameWrestlerDB.id)
        .all()
    )
    year = season.year_of(world.current_game_date)
    # Exercise age=None guard for rising_star filtering
    wrestlers[-1].age = None

    shows = []
    for i in range(max(1, num_matches // 6)):
        fed = feds[i % len(feds)]
        day = (i % 28) + 1
        month = ((i // 28) % 11) + 1
        show = ShowDB(
            world_id=world.id, federation_id=fed.id, name=f"Card {i}",
            game_date=f"{year}-{month:02d}-{day:02d}", is_completed=True,
            overall_rating=3.0 + (i % 20) * 0.1, attendance=1200 + i * 25, capacity=5000,
        )
        db.add(show)
        shows.append(show)
    db.flush()

    for idx in range(num_matches):
        show = shows[idx % len(shows)]
        m = MatchDB(
            id=f"m-{idx:04d}", world_id=world.id, match_type="singles",
            is_completed=True, match_rating=2.5 + (idx % 25) * 0.1,
        )
        db.add(m)
        db.flush()
        db.add(ShowSegmentDB(show_id=show.id, position=idx, segment_type="match", match_id=m.id))
        w1 = wrestlers[(idx * 2) % len(wrestlers)]
        w2 = wrestlers[(idx * 2 + 1) % len(wrestlers)]
        db.add(MatchParticipantDB(match_id=m.id, wrestler_id=w1.id, is_winner=True))
        db.add(MatchParticipantDB(match_id=m.id, wrestler_id=w2.id, is_winner=False))

    for idx in range(num_stories):
        fed = feds[idx % len(feds)]
        st = StorylineDB(
            id=f"st-{idx:04d}", world_id=world.id, federation_id=fed.id,
            name=f"Rivalry {idx}", status="active", heat=60 + idx,
            start_date=f"{year}-02-01", end_date=f"{year}-10-01" if idx % 2 == 0 else None,
        )
        db.add(st)
        db.flush()
        w1 = wrestlers[(idx * 2) % len(wrestlers)]
        w2 = wrestlers[(idx * 2 + 1) % len(wrestlers)]
        db.add(StorylineParticipantDB(storyline_id=st.id, wrestler_id=w1.id))
        db.add(StorylineParticipantDB(storyline_id=st.id, wrestler_id=w2.id))
        # Duplicate participant row to verify deduplication before names[:4]
        db.add(StorylineParticipantDB(storyline_id=st.id, wrestler_id=w1.id))

    db.flush()
    return f"{year}-12-01"


def test_nominate_query_count_scales_o1_with_matches():
    counts = {}
    for num_matches in (30, 120):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            w, _fed, _roster = _seed(session)
            game_date = _seed_rated_matches(session, w, num_matches)
            made, qcount = _count_sql(session, lambda: season.nominate(session, w, game_date))
            counts[num_matches] = qcount
            assert qcount < 20, f"nominate({num_matches}) ran {qcount} SQL statements"
            assert {a.category for a in made} == {c for c, _ in season.CATEGORIES}

            # Verify nominees match standalone candidate builders
            year = season.year_of(game_date)
            start, end = season._bounds(year, game_date)
            people = season._wrestler_candidates(session, w, start, end)
            named = {}
            for award in made:
                shared = season.SPLIT_FROM.get(award.category)
                if shared:
                    taken = named.setdefault(shared, set())
                    expected = [
                        c for c in people
                        if c["id"] not in taken and season._on_list(award.category, c)
                    ]
                else:
                    expected = season._candidates(session, w, award.category, start, end)
                expected.sort(key=lambda c: (-c["writers"], season.stable_key(c["id"])))
                top = expected[:season.NOMINEES]
                if shared:
                    named[shared].update(c["id"] for c in top)
                expected_noms = [
                    {"id": c["id"], "label": c["label"], "detail": c["detail"],
                     "writers": round(c["writers"], 3), "fans": round(c["fans"], 3)}
                    for c in top
                ]
                assert award.nominees == expected_noms
        finally:
            session.close()
            engine.dispose()

    assert counts[30] == counts[120]


def test_view_query_count_scales_o1_with_historical_years():
    counts = {}
    for num_years in (1, 6):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine)()
        try:
            w, fed, roster = _seed(session)
            all_wrestlers = (
                session.query(GameWrestlerDB)
                .filter_by(world_id=w.id)
                .order_by(GameWrestlerDB.id)
                .all()
            )
            champ = session.query(ChampionshipDB).filter_by(world_id=w.id, federation_id=fed.id).first()
            base_year = season.year_of(w.current_game_date)

            for y_off in range(num_years):
                y = base_year + y_off
                w.current_game_date = f"{y}-12-31"
                show = ShowDB(
                    world_id=w.id, federation_id=fed.id, name=f"Finale {y}",
                    game_date=f"{y}-06-15", is_completed=True, overall_rating=4.3,
                    attendance=6000, capacity=8000,
                )
                session.add(show)
                session.flush()
                m = MatchDB(world_id=w.id, match_type="singles", is_completed=True, match_rating=4.4)
                session.add(m)
                session.flush()
                session.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=m.id))
                session.add(MatchParticipantDB(match_id=m.id, wrestler_id=roster[0].id, is_winner=True))
                session.add(MatchParticipantDB(match_id=m.id, wrestler_id=roster[1].id, is_winner=False))
                if champ is not None:
                    session.add(ChampionshipHistoryDB(
                        championship_id=champ.id, wrestler_id=all_wrestlers[y_off].id,
                        reign_start=f"{y}-06-15",
                    ))
                session.add(HallOfFameDB(
                    world_id=w.id, wrestler_id=all_wrestlers[y_off].id,
                    inducted_date=f"{y}-04-01", legacy_score=85 + y_off,
                ))
                session.flush()
                made = season.nominate(session, w, f"{y}-12-01")
                for a in made:
                    season.vote(session, w, "u-booker", a.id, a.nominees[0]["id"])
                season.announce(session, w, f"{y}-12-31")
            session.flush()

            payload, qcount = _count_sql(session, lambda: season.view(session, w, "u-booker", fed.id))
            counts[num_years] = qcount
            assert qcount < 20, f"view({num_years} years) ran {qcount} SQL statements"
            assert len(payload["past_years"]) == num_years
            assert all(a["your_vote"] == a["nominees"][0]["id"] for a in payload["awards"])
            assert any(t["title"].startswith("Show of the Year:") for t in payload["trophies"])

            # Verify batched recaps match standalone _recap() for every historical year
            for recap in payload["past_years"]:
                assert recap == season._recap(session, w, recap["year"])
        finally:
            session.close()
            engine.dispose()

    assert counts[1] == counts[6]


def test_nominate_idempotent_rerun_uses_at_most_two_queries(db, world):
    w, _fed, _roster = world
    game_date = _seed_rated_matches(db, w, 18, num_stories=4)
    made = season.nominate(db, w, game_date)
    assert len(made) == len(season.CATEGORIES)

    again, qcount = _count_sql(db, lambda: season.nominate(db, w, game_date))
    assert again == []
    assert qcount <= 2, f"idempotent nominate() re-run executed {qcount} SQL statements"

    # Verify tally() and award_lines() remain exact after idempotent re-run
    tallies_before = {a.category: season.tally(db, w, a) for a in made}
    done = season.announce(db, w, f"{season.year_of(game_date)}-12-31")
    lines = season.award_lines(done)
    assert len(lines) == len(season.CATEGORIES)
    assert lines[0].split(": ")[0] in ("Men's Wrestler of the Year", "Women's Wrestler of the Year")
    for a in done:
        assert a.tally == tallies_before[a.category]
