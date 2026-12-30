"""Pick'em: calling match winners on upcoming shows, scoring them once the show runs, and the leaderboard."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import intent_service, pickem_service as pickem, promoter_deal_service, show_service
from game_service.inter_federation_service import advance_game_date
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import (
    Base, GameFederationDB, MatchDB, MatchParticipantDB, PickemPickDB, PlayerDB, PromoterDealDB, ShowDB, UserDB,
    WorldSpectatorDB,
)


def _quiet(*_args, **_kwargs):
    return None


def _seed(db):
    world = create_world(db, "Picks", world_config={"seed": 11, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    home = next(f for f in feds if len(intent_service.roster(db, world.id, f.id)) >= 6)
    away = next(f for f in feds if f.id != home.id)
    for uid in ("u-booker", "u-rival", "u-fan", "u-out", "u-other"):
        db.add(UserDB(id=uid, username=uid, display_name=uid.removeprefix("u-").title(),
                      email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-booker", world_id=world.id, player_type="promoter", federation_id=home.id))
    db.add(PlayerDB(user_id="u-rival", world_id=world.id, player_type="promoter", federation_id=away.id))
    db.add(PlayerDB(user_id="u-other", world_id=world.id, player_type="promoter", federation_id=feds[-1].id))
    db.add(WorldSpectatorDB(world_id=world.id, user_id="u-fan"))
    db.flush()
    roster = intent_service.roster(db, world.id, home.id)
    return world, home, roster


def _show(db, world, fed, roster, *, matches=1, tag=False, name="Weekly TV"):
    show = show_service.create_show(db, world.id, fed.id, name, game_date=world.current_game_date)
    segs = []
    for i in range(matches):
        if tag:
            ids = [w.id for w in roster[:4]]
            segs.append(show_service.book_match(db, show.id, world.id, ids, match_type="tag_team",
                                                planned_winner_id=ids[0]))
        else:
            pair = roster[2 * i:2 * i + 2]
            segs.append(show_service.book_match(db, show.id, world.id, [w.id for w in pair],
                                                planned_winner_id=pair[0].id))
    db.flush()
    return show, [db.get(MatchDB, s.match_id) for s in segs]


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


def test_pick_and_change_before_the_show(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    a, b = roster[0], roster[1]
    pick = pickem.make_pick(db, w.id, "u-rival", show.id, match.id, a.id)
    assert pick.result is None
    pickem.make_pick(db, w.id, "u-rival", show.id, match.id, b.id)
    picks = db.query(PickemPickDB).filter_by(user_id="u-rival").all()
    assert len(picks) == 1 and picks[0].wrestler_id == b.id


def test_card_hides_the_planned_finish_and_others_calls(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    assert match.winner_id  # the booker's planned finish is stored on the match
    pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    fan_card = pickem.card(db, w.id, show.id, "u-fan")
    row = fan_card["matches"][0]
    assert row["open"] is True and row["your_pick"] is None
    flat = [x for side in row["sides"] for x in side]
    assert all(x["won"] is None and x["picks"] is None for x in flat)
    assert "winner_id" not in str(fan_card)
    rival_row = pickem.card(db, w.id, show.id, "u-rival")["matches"][0]
    assert sum(x["picks"] for side in rival_row["sides"] for x in side) == 1


def test_booker_cannot_pick_their_own_show(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    with pytest.raises(pickem.PickemError, match="You book this show"):
        pickem.make_pick(db, w.id, "u-booker", show.id, match.id, roster[0].id)
    assert pickem.card(db, w.id, show.id, "u-booker")["you_book_it"] is True


def test_pick_must_be_someone_in_the_match(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    with pytest.raises(pickem.PickemError, match="isn't in this match"):
        pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[5].id)
    with pytest.raises(pickem.PickemError, match="not found"):
        pickem.make_pick(db, w.id, "u-rival", "nope", match.id, roster[0].id)


def test_underdog_is_marked_by_popularity(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    roster[0].popularity, roster[1].popularity = 80, 40
    db.flush()
    assert pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[1].id).underdog is True
    assert pickem.make_pick(db, w.id, "u-fan", show.id, match.id, roster[0].id).underdog is False


def test_tag_match_has_two_sides(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster, tag=True)
    row = pickem.card(db, w.id, show.id, "u-rival")["matches"][0]
    assert [len(side) for side in row["sides"]] == [2, 2]


def test_handicap_pick_scores_for_the_finishers_teammate(db, world):
    w, fed, roster = world
    solo, finisher, teammate = roster[:3]
    solo.popularity = finisher.popularity = teammate.popularity = 50
    show = show_service.create_show(db, w.id, fed.id, "Handicap TV", game_date=w.current_game_date)
    segment = show_service.book_match(
        db, show.id, w.id, [solo.id, finisher.id, teammate.id],
        match_type="handicap", planned_winner_id=finisher.id,
    )
    match = db.get(MatchDB, segment.match_id)
    team_pick = pickem.make_pick(db, w.id, "u-fan", show.id, match.id, teammate.id)
    solo_pick = pickem.make_pick(db, w.id, "u-rival", show.id, match.id, solo.id)
    show.is_completed = match.is_completed = True
    for participant in match.participants:
        participant.is_winner = participant.wrestler_id == finisher.id
    db.flush()

    assert pickem.settle_show(db, show) == 2
    assert (team_pick.result, team_pick.points) == ("right", 1)
    assert (solo_pick.result, solo_pick.points) == ("wrong", 0)
    assert {p.wrestler_id for p in match.participants if p.is_winner} == {finisher.id}


def test_show_scores_picks_when_it_runs(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    match.match_type = "last_man_standing"  # no time-limit draws so a winner is guaranteed
    a, b = roster[0], roster[1]
    a.popularity, b.popularity = 30, 70
    db.flush()
    pickem.make_pick(db, w.id, "u-rival", show.id, match.id, a.id)
    pickem.make_pick(db, w.id, "u-fan", show.id, match.id, b.id)
    simulate_show(db, show, w, _quiet)
    db.flush()
    winners = {p.wrestler_id for p in match.participants if p.is_winner}
    rival = db.query(PickemPickDB).filter_by(user_id="u-rival").one()
    fan = db.query(PickemPickDB).filter_by(user_id="u-fan").one()
    if not winners:
        # About one match in ten goes to a time limit draw, and nobody's call counts.
        assert match.finish_type == "time_limit_draw"
        assert (rival.result, rival.points, fan.result, fan.points) == ("void", 0, "void", 0)
    elif a.id in winners:
        assert (rival.result, rival.points, fan.result, fan.points) == ("right", 2, "wrong", 0)
    else:
        assert (rival.result, rival.points, fan.result, fan.points) == ("wrong", 0, "right", 1)
    with pytest.raises(pickem.PickemError, match="closed"):
        pickem.make_pick(db, w.id, "u-other", show.id, match.id, a.id)
    row = pickem.card(db, w.id, show.id, "u-fan")["matches"][0]
    assert {x["wrestler_id"] for side in row["sides"] for x in side if x["won"]} == winners


def test_called_off_show_voids_picks(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    show.is_canceled = True
    db.flush()
    board = pickem.leaderboard(db, w.id, "u-rival")
    assert board["players"] == 0 and board["you"] is None
    assert db.query(PickemPickDB).one().result == "void"


def test_settle_is_idempotent_and_skips_open_shows(db, world):
    w, fed, roster = world
    show, (match,) = _show(db, w, fed, roster)
    pickem.make_pick(db, w.id, "u-rival", show.id, match.id, roster[0].id)
    assert pickem.settle_show(db, show) == 0
    simulate_show(db, show, w, _quiet)
    db.flush()
    assert pickem.settle_show(db, show) == 0  # already scored when the show ran


def test_leaderboard_orders_by_points_then_right_calls(db, world):
    w, fed, roster = world
    show, matches = _show(db, w, fed, roster, matches=3)
    for m in matches:
        winner = m.winner_id
        loser = next(p.wrestler_id for p in m.participants if p.wrestler_id != winner)
        pickem.make_pick(db, w.id, "u-rival", show.id, m.id, winner)
        pickem.make_pick(db, w.id, "u-fan", show.id, m.id, loser)
    show.is_completed = True
    for m in matches:
        m.is_completed = True
        for p in m.participants:
            p.is_winner = p.wrestler_id == m.winner_id
    db.flush()
    board = pickem.leaderboard(db, w.id, "u-fan")
    names = [r["name"] for r in board["leaders"]]
    assert names == ["Rival", "Fan"]
    assert board["leaders"][0]["right"] == 3 and board["leaders"][0]["accuracy"] == 1.0
    assert board["you"]["rank"] == 2 and board["you"]["is_you"] is True


def test_clear_pick_and_upcoming(db, world):
    w, fed, roster = world
    show, matches = _show(db, w, fed, roster, matches=2)
    pickem.make_pick(db, w.id, "u-rival", show.id, matches[0].id, roster[0].id)
    up = pickem.upcoming(db, w.id, "u-rival")
    entry = next(u for u in up if u["show_id"] == show.id)
    assert entry["matches"] == 2 and entry["picked"] == 1 and entry["you_book_it"] is False
    assert pickem.clear_pick(db, w.id, "u-rival", show.id, matches[0].id) is True
    assert pickem.clear_pick(db, w.id, "u-rival", show.id, matches[0].id) is False


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "pickem.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        w, fed, roster = _seed(db)
        show, (match,) = _show(db, w, fed, roster)
        ids = {"world": w.id, "show": show.id, "match": match.id, "a": roster[0].id, "b": roster[1].id}
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("booker", "rival", "fan", "out")}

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


def test_routes_handicap_groups_sides_and_uses_team_popularity(api):
    client, tokens, ids, sessions = api
    with sessions() as db:
        show = db.get(ShowDB, ids["show"])
        roster = intent_service.roster(db, show.world_id, show.federation_id)
        solo, partner, underdog = roster[2:5]
        solo.popularity, partner.popularity, underdog.popularity = 60, 90, 30
        wrestler_ids = [w.id for w in (solo, partner, underdog)]
        segment = show_service.book_match(db, show.id, show.world_id, wrestler_ids, match_type="handicap")
        match_id = segment.match_id
        db.commit()

    path = f"/game/worlds/{ids['world']}/pickem/shows/{ids['show']}/matches/{match_id}"
    response = client.put(path, headers=tokens["fan"], json={"wrestler_id": wrestler_ids[2]})
    assert response.status_code == 200, response.text
    row = next(match for match in response.json()["matches"] if match["match_id"] == match_id)
    sides = {frozenset(w["wrestler_id"] for w in side) for side in row["sides"]}
    assert (sorted(map(len, sides)), row["your_pick"]["underdog"]) == ([1, 2], False)
    assert sides == {frozenset(wrestler_ids[:1]), frozenset(wrestler_ids[1:])}


def test_routes_joint_supershow_blocks_guest_promoter(api):
    client, tokens, ids, sessions = api
    with sessions() as db:
        show = db.get(ShowDB, ids["show"])
        guest_id = db.query(PlayerDB.federation_id).filter_by(user_id="u-rival", world_id=show.world_id).scalar()
        for federation_id in (show.federation_id, guest_id):
            db.get(GameFederationDB, federation_id).is_npc = False
        show.game_date = advance_game_date(show.world.current_game_date, 7)
        db.flush()
        deal = promoter_deal_service.propose_supershow(db, show.world, show.federation_id, guest_id, show.id)
        deal_id = deal.id
        db.commit()

    base = f"/game/worlds/{ids['world']}/pickem"
    card_path = f"{base}/shows/{ids['show']}"
    path = f"{card_path}/matches/{ids['match']}"
    guest = tokens["rival"]
    assert client.get(card_path, headers=guest).json()["you_book_it"] is False
    with sessions() as db:
        show = db.get(ShowDB, ids["show"])
        promoter_deal_service.accept(db, db.get(PromoterDealDB, deal_id), show.world, _quiet)
        db.commit()

    response = client.put(path, headers=guest, json={"wrestler_id": ids["a"]})
    assert response.status_code == 409, response.text
    assert response.json()["message"] == "You book this show, so you can't pick its matches"
    assert client.get(card_path, headers=guest).json()["you_book_it"] is True
    upcoming = client.get(base, headers=guest).json()["upcoming"]
    assert next(entry for entry in upcoming if entry["show_id"] == ids["show"])["you_book_it"] is True
    assert client.put(path, headers=tokens["fan"], json={"wrestler_id": ids["a"]}).status_code == 200


def test_routes_round_trip(api):
    client, tokens, ids, sessions = api
    base = f"/game/worlds/{ids['world']}/pickem"
    path = f"{base}/shows/{ids['show']}/matches/{ids['match']}"

    home = client.get(base, headers=tokens["fan"])
    assert home.status_code == 200, home.text
    assert any(u["show_id"] == ids["show"] for u in home.json()["upcoming"])

    r = client.put(path, headers=tokens["fan"], json={"wrestler_id": ids["a"]})
    assert r.status_code == 200, r.text
    assert r.json()["matches"][0]["your_pick"]["wrestler_id"] == ids["a"]
    r = client.put(path, headers=tokens["rival"], json={"wrestler_id": ids["b"]})
    assert r.status_code == 200

    assert client.put(path, headers=tokens["booker"], json={"wrestler_id": ids["a"]}).status_code == 409
    assert client.put(path, headers=tokens["out"], json={"wrestler_id": ids["a"]}).status_code == 404
    assert client.get(base, headers=tokens["out"]).status_code == 404
    assert client.get(f"{base}/shows/nope", headers=tokens["fan"]).status_code == 404

    assert client.delete(path, headers=tokens["fan"]).status_code == 204
    assert client.delete(path, headers=tokens["fan"]).status_code == 204

    with sessions() as db:
        show = db.get(ShowDB, ids["show"])
        simulate_show(db, show, show.world, _quiet)
        db.commit()
        decided = db.query(MatchParticipantDB).filter_by(match_id=ids["match"], is_winner=True).count() > 0
    board = client.get(base, headers=tokens["rival"]).json()
    if not decided:  # a draw or no contest voids every pick on the match
        assert board["players"] == 0
        return
    assert board["players"] == 1 and board["leaders"][0]["name"] == "Rival"
    assert board["leaders"][0]["right"] + board["leaders"][0]["wrong"] == 1

