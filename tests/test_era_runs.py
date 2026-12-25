"""Long runs in the app: starting one from a world, whose secrets are whose, and coming back to a full world."""

import json
import time

import pytest

from api_gateway.routes import era_routes
from game_service import bot_seat_service, league_rules, snapshot_service
from game_service.eras import bridge, engine, runs, season, work
from game_service.eras.state import from_dict, to_dict
from game_service.franchise import guidance
from game_service.world_service import create_world, stage_player
from game_service.world_ticker import WorldTicker
from models.era_models import EraMomentDB, EraPageDB
from models.game_models import ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, UserDB, WorldDB
from tests.test_franchise import db  # noqa: F401 - db is a fixture
from tests.test_season_skips import live  # noqa: F401 - live is a fixture


def _world(db, seats=("ann",)):  # noqa: F811
    for name in seats:
        if db.get(UserDB, name) is None:
            db.add(UserDB(id=name, email=f"{name}@example.com", username=name, password_hash="x", display_name=f"{name.title()} Vale"))
    db.flush()
    world = create_world(db, "Runs", is_multiplayer=len(seats) > 1, max_players=6, world_config={"seed": 11}, host_user_id=seats[0])
    for name in seats:
        stage_player(db, name, world.id, "promoter", federation_name=f"{name.title()} Pro")
    db.commit()
    return world


def _play(db, run, seconds=0.3):  # noqa: F811
    """The background loop, in this process."""
    for _ in range(500):
        job = runs.job(db, run)
        if not runs.absorb(db, run, work.stretch(job["raw"], job["end"], seconds, job["stops"], json.loads(json.dumps(job["loose"])))):
            db.commit()
            return
        db.commit()
    raise AssertionError("it never ended")


def _through(db, world, user, years, **kw):  # noqa: F811
    run = runs.create(db, world, user, years, **kw)
    runs.start(db, run)
    _play(db, run)
    return run


def test_a_run_starts_from_the_world_as_it_stands_and_leaves_it_alone(db):  # noqa: F811
    world = _world(db)
    before = snapshot_service.create_snapshot(db, world.id)["size_bytes"]
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).count()
    run = _through(db, world, "ann", 30)
    assert (run.began, run.year, run.status) == (2026, 2056, "ready")
    first = from_dict(db.query(EraMomentDB).filter_by(run_id=run.id, label="Where it began").one().state)
    assert len(first.houses) == feds
    mine = next(h for h in first.houses if h.player)
    assert mine.name == "Ann Pro" and mine.owner.name == "Ann Vale" and len(mine.heirs) == 3
    signed = db.query(ContractDB).filter_by(world_id=world.id, status="active").count()
    assert sum(1 for p in first.people if p.house and p.ref) == signed
    # Nothing in the world moved, and its save points don't carry the run.
    assert db.get(WorldDB, world.id).current_game_date == "2026-01-01"
    assert abs(snapshot_service.create_snapshot(db, world.id)["size_bytes"] - before) < 200


def test_far_back_is_kept_as_generations_and_eras(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(work, "SEASONS", 60)
    monkeypatch.setattr(work, "GENERATIONS", 200)
    world = _world(db)
    run = _through(db, world, "ann", 400)

    def years(kind):
        return [(p.year, p.to_year) for p in db.query(EraPageDB).filter_by(run_id=run.id, kind=kind).order_by(EraPageDB.year)]

    seasons, generations = years("season"), years("generation")
    assert seasons[-1] == (2425, 2425) and len(seasons) in range(60, 87)
    assert generations[-1][1] == seasons[0][0] - 1  # no gap between them
    assert all(b[0] == a[1] + 1 for a, b in zip(generations, generations[1:]))
    assert len(db.query(EraPageDB).filter_by(run_id=run.id, kind="era").all()) >= 3
    # Going further binds the old seasons up, still without a gap.
    runs.start(db, run, 100)
    _play(db, run)
    seasons, generations = years("season"), years("generation")
    assert len(seasons) in range(60, 87) and generations[-1][1] == seasons[0][0] - 1
    assert all(b[0] == a[1] + 1 for a, b in zip(generations, generations[1:]))


def test_cutting_a_run_up_gives_the_same_history():
    whole = to_dict(engine.new_world(12))
    a = work.stretch(whole, 201, 1000)
    raw, loose = whole, []
    for _ in range(300):
        b = work.stretch(raw, 201, 0.0, None, loose)
        raw, loose = json.loads(json.dumps(b["state"])), b["loose"]
        if raw["year"] >= 201:
            break
    assert raw == json.loads(json.dumps(a["state"]))


def test_it_stops_when_my_house_changes_hands(db):  # noqa: F811
    world = _world(db)
    run = _through(db, world, "ann", 300, stop_on=["handover"])
    assert run.status == "stopped" and run.note.startswith("Ann Pro passes from Ann Vale to")
    seen = runs.view(db, run, "ann")
    assert seen["mine"]["owner"]["name"] != "Ann Vale"
    last = runs.pages(db, run, "ann", "season", limit=1)[0]
    mine = [h for h in last["handovers"] if h["house"] == seen["mine"]["id"]]  # other houses can change hands that year too
    assert mine[-1]["private"]["values"]


def test_secrets_stay_with_their_owner(db):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    run = runs.create(db, world, "ann", 200, stop_on=["handover"])
    heirs = [h["name"] for h in runs.view(db, run, "ann")["mine"]["heirs"]]
    runs.write_estate(db, run, "ann", {"heir": heirs[0], "cut": [heirs[1]], "words": "Keep the lights on."},
                      {"text": "The deed is behind the clock.", "about": ["loyalty"]})
    for who in ("bob", "cat"):
        told = json.dumps(runs.view(db, run, who))
        assert "clock" not in told and "Keep the lights on" not in told
    assert runs.view(db, run, "ann")["mine"]["note"]["text"] == "The deed is behind the clock."
    runs.start(db, run)
    _play(db, run)
    while runs.view(db, run, "ann")["mine"]["owner"]["name"] == "Ann Vale":
        runs.start(db, run, 200)
        _play(db, run)
    # Everyone hears the will. Only Ann ever sees the note, and what the heir made of it.
    for who, own in (("ann", True), ("bob", False)):
        told = json.dumps([runs.view(db, run, who), runs.pages(db, run, who, "season", limit=100)])
        assert "Keep the lights on." in told
        mine = runs.view(db, run, who)["mine"]
        assert all(d["house"] == mine["id"] for p in runs.pages(db, run, who, "season", limit=100) for d in p["decisions"])
        if not own:
            assert "clock" not in told and '"private"' not in json.dumps(
                [h for p in runs.pages(db, run, who, "season", limit=100) for h in p["handovers"] if h["house"] != mine["id"]])
    assert not any("clock" in json.dumps(p.data) for p in db.query(EraPageDB).filter_by(run_id=run.id))
    assert not any("cash" in h for p in runs.pages(db, run, "bob", "season") for h in p["standings"] if h["name"] == "Ann Pro")


def test_coming_back_to_a_full_world_that_plays(db):  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    _seat, _token = bot_seat_service.create_seat(db, world, "ann", "Robo")
    db.commit()
    run = _through(db, world, "ann", 120)
    moment = db.query(EraMomentDB).filter_by(run_id=run.id, is_now=1).one()
    made = bridge.to_world(db, run, moment, world, "ann", "Back again")
    db.commit()
    back = made["world"]
    assert back.current_game_date == "2146-01-01" and back.id != world.id and back.host_user_id == "ann"
    assert [a["name"] for a in made["agents"]] == ["Robo"] and made["agents"][0]["token"]
    seats = {p.user_id: p for p in db.query(PlayerDB).filter_by(world_id=back.id)}
    assert {"ann", "bob"} < set(seats) and len(seats) == 3
    fed = db.get(GameFederationDB, seats["ann"].federation_id)
    assert fed.name == "Ann Pro" and not fed.is_npc
    estate = guidance.row(db, fed.id).memory["estate"]
    assert estate["generation"] > 1 and estate["life"]["people"] and estate["note"] is not None or estate["generation"] > 1
    assert "Ann Vale" not in back.description
    names = [w.name for w in db.query(GameWrestlerDB).filter_by(world_id=back.id)]
    assert len(names) == len(set(names)) and len(names) > 30
    assert db.query(ChampionshipDB).filter(ChampionshipDB.world_id == back.id, ChampionshipDB.current_holder_id.isnot(None)).count() > 2
    assert league_rules.rules(back)["roster_max"] == int(from_dict(moment.state).era.rules["roster"]) + 3
    WorldTicker(db, back.id).tick(20)
    db.commit()

    # And on from there: the same history carries on, with what was played folded in.
    fed.name, fed.prestige = "Ann Pro Reborn", 88
    star = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active").first()
    if star is not None:
        star.popularity = 99
    db.commit()
    after = bridge.from_world(db, back)
    before = from_dict(moment.state)
    assert after.year == 2146 and after.records == before.records and len(after.legends) == len(before.legends)
    house = next(h for h in after.houses if h.name == "Ann Pro Reborn")
    old = before.house(house.id)
    assert old.name == "Ann Pro" and house.generation == old.generation and house.prestige == 88 and house.owner.name == old.owner.name
    if star is not None:
        person = next(p for p in after.people if p.name == star.name)
        assert person.star == 99 and before.person(person.id) is not None and person.wins >= before.person(person.id).wins
    longer = _through(db, back, "ann", 40)
    assert longer.began == 2146 and longer.year == 2186


def test_a_real_world_does_not_fall_apart_on_the_way_in(db):  # noqa: F811
    """The game writes one-year deals at a pay no long run could carry. Neither may empty or bankrupt a house on arrival."""
    world = _world(db)
    state = bridge.from_world(db, world)
    came = {h.id for h in state.houses}
    for h in state.houses:
        paid = sum(p.pay for p in state.people if p.house == h.id)
        assert paid <= (h.fans * season.SPEND + h.tv) * bridge.PAY_SHARE * 1.5
        assert sum(p.house == h.id for p in state.people) >= bridge.LEAST
    assert len({p.until for p in state.people if p.house in came}) > 1
    kinds = [p["kind"] for p in engine.run(state, 4)]
    assert "mended" not in kinds
    assert len(came & {h.id for h in state.houses}) >= len(came) - 1  # a bad start can sink one, never the world


def test_an_open_belt_goes_where_its_champion_is(db):  # noqa: F811
    world = _world(db)
    run = runs.create(db, world, "ann", 5)
    moment = db.query(EraMomentDB).filter_by(run_id=run.id, is_now=1).one()
    state = from_dict(moment.state)
    for t in state.titles:
        t.division = "open"
        t.holder = next((p.id for p in state.people if p.house == t.house and p.gender == "female"), None)
    moment.state = to_dict(state)
    db.commit()
    back = bridge.to_world(db, run, moment, world, "ann", "Belts")["world"]
    db.commit()
    people = {w.id: w.gender for w in db.query(GameWrestlerDB).filter_by(world_id=back.id)}
    held = [(c.division, people[c.current_holder_id]) for c in db.query(ChampionshipDB).filter_by(world_id=back.id) if c.current_holder_id]
    assert held and set(held) == {("women", "female")}
    for fed in db.query(GameFederationDB).filter_by(world_id=back.id):
        assert {"men", "women"} <= {c.division for c in db.query(ChampionshipDB).filter_by(federation_id=fed.id)}
    WorldTicker(db, back.id).tick(10)


def test_a_far_off_year_gets_a_calendar_the_game_can_keep(db):  # noqa: F811
    world = _world(db)
    run = runs.create(db, world, "ann", 5)
    moment = db.query(EraMomentDB).filter_by(run_id=run.id, is_now=1).one()
    state = from_dict(moment.state)
    state.year = 1_000_026
    for p in state.people:
        p.born += 998_000
    moment.state = to_dict(state)
    db.commit()
    back = bridge.to_world(db, run, moment, world, "ann", "Year one million")["world"]
    db.commit()
    assert back.current_game_date == "2026-01-01" and bridge.world_year(back) == 1_000_026
    assert "1,000,026" in back.description
    WorldTicker(db, back.id).tick(8)
    assert bridge.from_world(db, back).year == 1_000_026


def test_the_law_reaches_the_ring():
    from game_service import injuries
    mild, wild = (WorldDB(name="x", world_config={"eras": {"rules": {"danger": d}}}) for d in (0.0, 1.0))
    assert injuries.law_risk(mild) < 0.5 < 1.0 == injuries.law_risk(WorldDB(name="x", world_config={})) < 2 < injuries.law_risk(wild)
    assert injuries.law_risk(None) == 1.0


def test_a_world_that_cannot_mend_itself_says_so(db, monkeypatch):  # noqa: F811
    from game_service.eras import laws
    monkeypatch.setattr(laws, "health", lambda s: "The audience was gone.")
    run = _through(db, _world(db), "ann", 50)
    assert run.status == "stuck" and "The audience was gone." in run.note and run.year < 2040


def _wait(client, url):
    end = time.time() + 60
    while time.time() < end:
        seen = client.get(url).json()
        if seen["status"] != "running":
            return seen
        time.sleep(0.1)
    raise AssertionError("it never finished")


def test_through_the_app(live, monkeypatch):  # noqa: F811
    client, who, db = live  # noqa: F811
    world = _world(db, seats=("ann", "bob"))
    base = f"/game/worlds/{world.id}/eras"
    who["id"] = "bob"
    assert client.post(base, json={"years": 50}).status_code == 403  # the host's to start
    who["id"] = "ann"
    listed = client.get(base).json()
    assert listed["host"] and listed["from_year"] == 2026 and listed["runs"] == [] and listed["estate"] is None
    run = client.post(base, json={"years": 60, "name": "Ours"}).json()
    url = f"{base}/{run['id']}"
    assert run["status"] == "ready" and run["mine"]["name"] == "Ann Pro"

    # Bob writes his will before it starts. Nonsense is refused in plain words.
    who["id"] = "bob"
    bobs = client.get(url).json()["mine"]["heirs"]
    assert client.put(f"{url}/estate", json={"will": {"heir": "Nobody"}}).status_code == 409
    sheet = {"version": 1, "name": "Rosa Vale", "born": 2010, "relation": "child", "events": [{"year": 2020, "what": "Learned to fall."}]}
    seen = client.put(f"{url}/heir", json={"heir": bobs[0]["name"], "sheet": sheet}).json()
    assert seen["mine"]["heirs"][0]["life"]["events"][0]["what"] == "Learned to fall."
    ok = client.put(f"{url}/estate", json={"will": {"heir": "Rosa Vale"}, "note": {"text": "Trust the piano tuner."}})
    assert ok.status_code == 200 and ok.json()["mine"]["note"]["to"] == "Rosa Vale"

    who["id"] = "ann"
    assert "piano" not in client.get(url).text
    assert client.post(f"{url}/go", json={}).json()["status"] == "running"
    assert client.put(f"{url}/estate", json={}).status_code in (200, 409)
    done = _wait(client, url)
    assert done["status"] == "ready" and done["year"] == 2086
    pages = client.get(f"{url}/pages", params={"kind": "season", "limit": 10}).json()
    assert len(pages["pages"]) == 10 and pages["before"] == 2076
    older = client.get(f"{url}/pages", params={"kind": "season", "limit": 10, "before": pages["before"]}).json()
    assert older["pages"][0]["year"] == 2075

    moment = done["moments"][-1]["id"]
    who["id"] = "bob"
    assert client.post(f"{url}/return", json={"moment_id": moment, "name": "Later"}).status_code == 403
    who["id"] = "ann"
    back = client.post(f"{url}/return", json={"moment_id": moment, "name": "Later"})
    assert back.status_code == 201, back.text
    there = client.get(f"/game/worlds/{back.json()['world_id']}/eras").json()
    # Everyone with a seat in it can find their way there, not only the host.
    for name in ("ann", "bob"):
        who["id"] = name
        assert client.get(f"/game/worlds/{world.id}/eras").json()["worlds"] == [{"id": back.json()["world_id"], "name": "Later"}]
    who["id"] = "ann"
    assert there["came_from"]["year"] == 2086 and there["estate"]["generation"] >= 1
    assert client.delete(url).status_code == 204 and client.get(url).status_code == 404
    # The world that came out of it is still whole, even with its beginnings gone.
    assert client.post(f"/game/worlds/{back.json()['world_id']}/eras", json={"years": 5}).status_code == 201


def test_a_run_the_server_dropped_can_carry_on(live):  # noqa: F811
    client, who, db = live  # noqa: F811
    world = _world(db)
    run = runs.create(db, world, "ann", 20)
    runs.start(db, run)
    db.commit()
    url = f"/game/worlds/{world.id}/eras/{run.id}"
    assert run.id not in era_routes._playing
    assert client.post(f"{url}/go", json={}).status_code == 200
    assert _wait(client, url)["year"] == 2046


@pytest.mark.parametrize("path, ok", [("estate", True), ("heir", True), ("go", False), ("return", False)])
def test_what_an_agent_may_do_in_a_run(path, ok):
    assert bot_seat_service.allowed("PUT" if ok else "POST", f"/game/worlds/w/eras/r/{path}", "w", "f") is ok
    assert not bot_seat_service.allowed("PUT", f"/game/worlds/other/eras/r/{path}", "w", "f")
