"""A franchise that runs itself: deciding, guidance, the queue, the autopilot, and who can see any of it."""

import random

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from game_service import bot_seat_service, league_clock, needs_you_service, rng, snapshot_service
from game_service.franchise import autopilot, desk_view, guidance, ledger, moves, orders
from game_service.franchise.deciding import FACTORS, Option, decide
from game_service.world_service import create_world, stage_player
from game_service.world_ticker import WorldTicker
from models.franchise_models import FranchiseDecisionDB, FranchiseGuidanceDB, FranchiseOrderDB
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, PlayerDB, ShowDB, UserDB,
    WorldDB,
)

EVEN = {f: 5 for f in FACTORS}


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _user(db, name):
    db.add(UserDB(id=name, username=name, email=f"{name}@x.invalid", password_hash="!"))
    db.flush()


def _world(db, seed=3, shared=True, budget=2_000_000.0, seats=("ann",)):
    """A real little world with player promotions in it."""
    world = create_world(db, "W", world_config={"seed": seed})
    world.is_multiplayer, world.max_players = shared, 5
    for name in seats:
        _user(db, name)
        with rng.seeded(seed, f"stage:{name}", world.id):  # the same ids in every run of a seed
            player = stage_player(db, name, world.id, "promoter", federation_name=f"{name.title()} Wrestling")
            db.flush()
        db.get(GameFederationDB, player.federation_id).budget = budget
    db.commit()
    return world


def _fed(db, name="Ann Wrestling"):
    return db.query(GameFederationDB).filter_by(name=name).one()


def _desk(db, world, name="Ann Wrestling"):
    return moves.desk(db, world, _fed(db, name))


def _free(db, world):
    signed = db.query(ContractDB.wrestler_id).filter(ContractDB.status == "active")
    return db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.id.notin_(signed),
                                           GameWrestlerDB.is_npc.is_(True)).order_by(GameWrestlerDB.id).all()


def _sign(d, count, gender=None):
    people = [w for w in _free(d.db, d.world) if gender is None or w.gender == gender][:count]
    for w in people:
        moves.run(d, "sign", {"wrestler_id": w.id, "salary": 1000})
    return people


# -- deciding ----------------------------------------------------------------

def test_deciding_quickly_picks_the_same():
    rng = random.Random(8)
    for turn in range(400):
        options = [Option(str(i), "x", {f: rng.uniform(-1, 1) for f in rng.sample(list(EVEN), 4)}, rng.random() * 0.5,
                          blocked="no" if rng.random() < 0.2 else None) for i in range(5)]
        weights, lean = {f: rng.uniform(0, 10) for f in EVEN}, {"money": 1.4} if turn % 2 else None
        slow = decide("signing", options, weights, 4.0, random.Random(turn), lean)
        assert decide("signing", options, weights, 4.0, random.Random(turn), lean, tell=False).chosen is slow.chosen


def test_guidance_changes_the_pick_in_the_way_it_says():
    options = [Option("cheap", "Cheap", {"money": 0.6}), Option("star", "Star", {"stars": 0.8, "money": -0.4})]
    thrifty = decide("signing", options, {**EVEN, "money": 10, "stars": 2}, 5, random.Random(1))
    flashy = decide("signing", options, {**EVEN, "money": 1, "stars": 10}, 5, random.Random(1))
    assert (thrifty.chosen.key, flashy.chosen.key) == ("cheap", "star")
    assert "money" in thrifty.reason and "star power" in flashy.reason


def test_a_bold_owner_takes_the_risk_a_careful_one_refuses():
    options = [Option("hard", "Push hard", {"money": 0.75}, risk=0.6), Option("take", "Take it", {"money": 0.5})]
    assert decide("business", options, EVEN, 0, random.Random(1)).chosen.key == "take"
    assert decide("business", options, EVEN, 10, random.Random(1)).chosen.key == "hard"


def test_a_ruled_out_option_is_never_picked_and_says_why():
    options = [Option("a", "Ace", {"stars": 1.0}, blocked="on your never-sign list"), Option("b", "Bo", {"stars": 0.1})]
    made = decide("signing", options, EVEN, 5, random.Random(1))
    assert made.chosen.key == "b" and "Ace (on your never-sign list)" in made.reason
    assert decide("signing", options[:1], EVEN, 5, random.Random(1)).chosen is None


# -- guidance ----------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"boldness": 11}, {"priorities": {"glory": 3}}, {"limits": {"roster_min": 30, "roster_max": 10}},
    {"ask_me": ["everything"]}, {"protect": ["nobody"]}, {"answer_days": 0}, {"budget": 5}, {"boldness": True},
])
def test_bad_guidance_is_refused(db, bad):
    world = _world(db)
    with pytest.raises(guidance.GuidanceError):
        guidance.clean(db, world.id, bad)


def test_nobody_is_both_protected_and_never_signed(db):
    world = _world(db)
    who = _free(db, world)[0].id
    with pytest.raises(guidance.GuidanceError):
        guidance.clean(db, world.id, {"protect": [who], "avoid": [who]})


def test_a_change_keeps_the_rest_of_the_guidance(db):
    world = _world(db)
    fed = _fed(db)
    guidance.save(db, fed, mode="on", changes={"boldness": 8, "priorities": {"money": 9}})
    guidance.save(db, fed, changes={"limits": {"cash_floor": 5}})
    seen = guidance.view(db, fed)
    assert (seen["mode"], seen["guidance"]["boldness"], seen["guidance"]["priorities"]["money"]) == ("on", 8, 9)
    assert seen["guidance"]["priorities"]["stars"] == 5 and seen["guidance"]["limits"]["roster_max"] == 20
    assert world.id == fed.world_id


# -- the queue ---------------------------------------------------------------

def test_the_queue_runs_whatever_the_mode_and_in_its_order(db):
    world = _world(db)
    fed, (a, b) = _fed(db), _free(db, world)[:2]
    first = orders.add(db, world, fed, move="sign", params={"wrestler_id": a.id})
    second = orders.add(db, world, fed, move="sign", params={"wrestler_id": b.id}, after_order_id=first.id)
    orders.reorder(db, fed.id, [second.id, first.id])
    assert orders.run_day(db, world, lambda *a, **k: None) == 1  # b waits for a, so only a goes today
    assert (first.status, second.status) == ("done", "queued")
    orders.run_day(db, world, lambda *a, **k: None)
    assert second.status == "done"
    assert [r.source for r in ledger.recent(db, fed.id)] == ["queue", "queue"]
    assert db.query(FranchiseGuidanceDB).filter_by(federation_id=fed.id).one().mode == "cards"


def test_an_order_waits_for_its_moment(db):
    world = _world(db)
    d = _desk(db, world)
    order = orders.add(db, world, d.fed, move="set_culture", params={"culture": "family"},
                       when={"type": "cash_under", "amount": 1000})
    assert not orders.due(d, order)
    d.fed.budget = 500
    assert orders.due(d, order)
    order.due_when = {"type": "date", "date": "2099-01-01"}
    assert not orders.due(d, order)
    order.due_when = {"type": "season", "year": 2020}
    assert orders.due(d, order)
    order.due_when = {"type": "roster_under", "count": 1}
    assert orders.due(d, order)
    title = db.query(ChampionshipDB).filter_by(federation_id=d.fed.id).first()
    order.due_when = {"type": "title_vacant", "championship_id": title.id}
    assert orders.due(d, order) is (title.current_holder_id is None)


@pytest.mark.parametrize("fallback,status", [("wait", "queued"), ("skip", "skipped"), ("ask", "skipped")])
def test_what_happens_when_an_order_cannot_be_done(db, fallback, status):
    world = _world(db)
    fed = _fed(db)
    taken = db.query(ContractDB).filter(ContractDB.federation_id != fed.id, ContractDB.status == "active").first()
    order = orders.add(db, world, fed, move="sign", params={"wrestler_id": taken.wrestler_id}, fallback=fallback)
    orders.run_day(db, world, lambda *a, **k: None)
    assert order.status == status and "under contract" in order.last_note
    assert len(ledger.waiting(db, fed.id)) == (1 if fallback == "ask" else 0)


def test_next_best_signs_someone_else(db):
    world = _world(db)
    fed = _fed(db)
    taken = db.query(ContractDB).filter(ContractDB.federation_id != fed.id, ContractDB.status == "active").first()
    order = orders.add(db, world, fed, move="sign", params={"wrestler_id": taken.wrestler_id}, fallback="next_best")
    orders.run_day(db, world, lambda *a, **k: None)
    assert order.status == "done"
    assert db.query(ContractDB).filter_by(federation_id=fed.id, status="active").count() == 1


def test_an_order_can_expire_repeat_and_be_taken_out(db):
    world = _world(db)
    fed = _fed(db)
    old = orders.add(db, world, fed, move="open_school", when={"type": "cash_over", "amount": 9e9}, expires_on="2020-01-01")
    yearly = orders.add(db, world, fed, move="set_plan", params={"plan": "build"}, repeat="season")
    orders.run_day(db, world, lambda *a, **k: None)
    assert (old.status, yearly.status) == ("expired", "done")
    again = orders.listed(db, fed.id, open_only=True)
    assert [o.due_when for o in again] == [{"type": "season", "year": int(world.current_game_date[:4]) + 1}]
    follower = orders.add(db, world, fed, move="open_school", after_order_id=again[0].id)
    orders.cancel(db, again[0], world.current_game_date)
    assert follower.status == "canceled"


@pytest.mark.parametrize("bad", [
    {"move": "rob_a_bank"}, {"move": "sign"}, {"move": "open_school", "when": {"type": "date"}},
    {"move": "open_school", "when": {"type": "date", "date": "soon"}}, {"move": "open_school", "after_order_id": "x"},
    {"move": "change_guidance", "params": {"guidance": {"boldness": 99}}},
    {"move": "open_school", "when": {"type": "title_vacant", "championship_id": "x"}},
])
def test_a_bad_order_is_refused(db, bad):
    world = _world(db)
    with pytest.raises(orders.OrderError):
        orders.add(db, world, _fed(db), **bad)


# -- the autopilot -----------------------------------------------------------

def test_signing_keeps_to_the_owners_limits(db):
    world = _world(db)
    d = _desk(db, world)
    best = autopilot.signing_options(d, short=True)[0].key
    guidance.save(db, d.fed, changes={"avoid": [best], "limits": {"roster_max": 5, "roster_min": 2}})
    for _ in range(3):
        autopilot.staffing(d)
    signed = db.query(ContractDB).filter_by(federation_id=d.fed.id, status="active").all()
    assert 2 <= len(signed) <= 5 and all(c.wrestler_id != best and c.end_date for c in signed)
    guidance.save(db, d.fed, changes={"limits": {"salary_max": 100}})
    assert all(o.blocked for o in autopilot.signing_options(d, short=True) if o.key != "nothing")


def test_a_broke_promotion_can_still_get_back_on_its_feet(db):
    world = _world(db, budget=-80_000.0)
    d = _desk(db, world)
    autopilot.staffing(d)
    here = autopilot.roster(d)
    assert len(here) >= 2
    kinds = [autopilot.divisions.gender_of(w) for w in here]
    assert max(kinds.count(k) for k in kinds) >= 2  # two who can face each other
    autopilot.schedule_week(d)
    show = db.query(ShowDB).filter_by(federation_id=d.fed.id, is_completed=False).first()
    assert show is not None and show.capacity <= 1200


def test_with_room_for_one_raise_the_owners_favourite_gets_it(db):
    world = _world(db)
    d = _desk(db, world)
    people = _sign(d, 3)
    star = people[-1]
    guidance.save(db, d.fed, changes={"build_around": [star.id]})
    order = sorted(people, key=lambda w: -autopilot._worth(d, w))
    assert order[0].id == star.id


def test_a_new_promotion_gets_a_crew_it_can_pay(db):
    world = _world(db, budget=50_000.0)
    d = _desk(db, world)
    autopilot.staffing(d)
    count = db.query(ContractDB).filter_by(federation_id=d.fed.id, status="active").count()
    assert count >= autopilot.MIN_TO_RUN
    payroll = sum(c.salary_weekly for c in db.query(ContractDB).filter_by(federation_id=d.fed.id, status="active"))
    assert payroll <= 50_000


def test_an_owner_can_keep_a_decision(db):
    world = _world(db)
    d = _desk(db, world)
    guidance.save(db, d.fed, changes={"ask_me": ["culture"], "answer_days": 3})
    autopilot._culture(d)
    autopilot._culture(d)  # asked once, not twice
    (row,) = ledger.waiting(db, d.fed.id)
    assert "locker room" in row.headline and row.answer_by == ledger.after(world.current_game_date, 3)
    player = db.query(PlayerDB).filter_by(federation_id=d.fed.id).one()
    assert row.headline in [i["text"] for i in needs_you_service.build(db, world, player)["items"]]
    key = next(o["key"] for o in row.options if o["key"] != "nothing")
    autopilot.answer(d, row, key)
    assert row.status == "done" and row.source == "owner" and d.fed.locker_culture == key
    with pytest.raises(moves.MoveError):
        autopilot.answer(d, row, key)


@pytest.mark.parametrize("choice,status", [("decide", "done"), ("leave", "left")])
def test_a_decision_nobody_answers_settles_itself(db, choice, status):
    world = _world(db)
    d = _desk(db, world)
    guidance.save(db, d.fed, changes={"ask_me": ["season_plan"], "if_no_answer": choice, "answer_days": 2})
    autopilot.season_plan(d)
    row = next(r for r in ledger.waiting(db, d.fed.id) if "plan for" in r.headline)
    autopilot.settle_waiting(d)
    assert row.status == "waiting"
    world.current_game_date = ledger.after(world.current_game_date, 2)
    autopilot.settle_waiting(d)
    assert row.status == status and bool((d.memory.get("plan") or {}).get("key")) is (choice == "decide")


def test_protected_wrestlers_win_and_planned_title_changes_happen(db):
    world = _world(db)
    d = _desk(db, world)
    a, b = _sign(d, 2, "male")
    title = next(t for t in db.query(ChampionshipDB).filter_by(federation_id=d.fed.id) if t.division != "women")
    guidance.save(db, d.fed, changes={"protect": [b.id]})
    match = {"kind": "match", "participant_ids": [a.id, b.id], "planned_winner_id": a.id}
    segments, notes = autopilot.follow_wishes(d, ShowDB(show_type="weekly"), [dict(match)])
    assert segments[0]["planned_winner_id"] == b.id and "protected" in notes[0]
    moves.run(d, "change_title", {"championship_id": title.id, "wrestler_id": a.id})
    segments, notes = autopilot.follow_wishes(d, ShowDB(show_type="ppv"), [dict(match)])
    last = segments[-1]
    assert last["championship_id"] == title.id and last["planned_winner_id"] == a.id and "as planned" in notes[0]
    assert "title_plans" not in d.memory


def test_a_franchise_left_alone_books_shows_and_tells_only_its_owner(db):
    world = _world(db, budget=300_000.0, seats=("ann", "bob"))
    ann, bob = _fed(db), _fed(db, "Bob Wrestling")
    guidance.save(db, ann, mode="on")
    db.commit()
    for _ in range(2):
        WorldTicker(db, world.id).tick(7)
        db.commit()
    db.expire_all()
    assert db.query(ShowDB).filter_by(federation_id=ann.id, is_completed=True).count() >= 1
    kinds = {r.kind for r in ledger.recent(db, ann.id, limit=200)}
    assert {"season_plan", "signing", "business", "card"} <= kinds
    assert all(r.reason for r in ledger.recent(db, ann.id, limit=200, min_weight=2))
    # Bob didn't ask for it, so nothing was decided for him.
    assert not ledger.recent(db, bob.id) and not db.query(ContractDB).filter_by(federation_id=bob.id).count()
    for line in db.query(GameNarrativeLogDB).filter(GameNarrativeLogDB.description.like("%[AUTOPILOT]%")):
        assert bob.id not in (line.involved_entities or [])


def test_the_same_seed_makes_the_same_decisions(db):
    def run(seed):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        s = sessionmaker(bind=engine, autoflush=False)()
        world = _world(s, seed=seed, budget=300_000.0)
        guidance.save(s, _fed(s), mode="on")
        s.commit()
        WorldTicker(s, world.id).tick(7)
        rows = s.query(FranchiseDecisionDB).order_by(FranchiseDecisionDB.tick, FranchiseDecisionDB.seq).all()
        out = [(r.tick, r.headline, r.reason) for r in rows]
        s.close()
        engine.dispose()
        return out

    first = run(11)
    assert first and first == run(11)


def test_a_world_nobody_put_on_autopilot_is_untouched(db):
    def names(autopilot_row):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        s = sessionmaker(bind=engine, autoflush=False)()
        world = _world(s, seed=5)
        if autopilot_row:
            guidance.get_or_create(s, _fed(s))  # the default mode: only the league clock uses it
            s.commit()
        WorldTicker(s, world.id).tick(7)
        out = [(e.game_date, e.description) for e in s.query(GameNarrativeLogDB).order_by(GameNarrativeLogDB.id)]
        budgets = sorted(round(f.budget, 2) for f in s.query(GameFederationDB))
        s.close()
        engine.dispose()
        return sorted(out), budgets

    assert names(True) == names(False)


def test_outcomes_say_what_came_of_it(db):
    world = _world(db)
    d = _desk(db, world)
    who = _sign(d, 1)[0]
    ledger.record(db, world, d.fed, kind="signing", headline="Signed.", weight=2, subject_id=who.id)
    assert ledger.settle_outcomes(db, world, d.fed) == 0
    who.popularity = 99
    world.current_game_date = ledger.after(world.current_game_date, ledger.OUTCOME_DAYS)
    assert ledger.settle_outcomes(db, world, d.fed) == 1
    outcome = ledger.recent(db, d.fed.id)[0].outcome
    assert f"{who.name} didn't wrestle" in outcome and "to 99" in outcome


def test_the_league_clock_hands_an_absent_owner_to_their_franchise(db):
    world = _world(db, budget=300_000.0, seats=("ann", "bob"))
    ann, bob = _fed(db), _fed(db, "Bob Wrestling")
    guidance.save(db, ann, mode="away")
    league_clock.autopilot(db, world, 7)
    row = guidance.row(db, ann.id)
    assert autopilot.covers(row, world.current_tick + 7) and not autopilot.covers(row, world.current_tick + 8)
    assert guidance.row(db, bob.id) is None


def test_it_survives_a_checkpoint(db):
    world = _world(db)
    d = _desk(db, world)
    guidance.save(db, d.fed, mode="on", changes={"boldness": 9})
    orders.add(db, world, d.fed, move="open_school", when={"type": "season", "year": 2030})
    ledger.record(db, world, d.fed, kind="culture", headline="Kept it.")
    db.commit()
    tables = snapshot_service._model_classes_by_table()
    assert {"franchise_guidance", "franchise_orders", "franchise_decisions"} <= set(tables)
    for model in (FranchiseGuidanceDB, FranchiseOrderDB, FranchiseDecisionDB):
        kept = snapshot_service._serialize_row(db.query(model).first())
        assert {c.key for c in model.__mapper__.columns} == set(kept)


# -- who can see it ----------------------------------------------------------

@pytest.fixture
def api(db):
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user

    who = {"id": "ann"}
    app.dependency_overrides[get_db_sync] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id=who["id"], role="user")
    try:
        yield TestClient(app, base_url="http://localhost"), who
    finally:
        app.dependency_overrides.pop(get_db_sync, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_the_owner_can_run_it_all_from_the_screen(db, api):
    client, _who = api
    world = _world(db)
    fed = _fed(db)
    base = f"/game/federations/{fed.id}/franchise"
    seen = client.get(base).json()
    assert seen["mode"] == "cards" and seen["choices"]["free_agents"] and seen["queue"] == []
    seen = client.put(f"{base}/guidance", json={"mode": "on", "guidance": {"boldness": 7}}).json()
    assert (seen["mode"], seen["guidance"]["boldness"]) == ("on", 7)
    assert client.put(f"{base}/guidance", json={"guidance": {"boldness": 70}}).status_code == 409
    who = seen["choices"]["free_agents"][0]
    client.post(f"{base}/orders", json={"move": "sign", "params": {"wrestler_id": who["id"]}})
    seen = client.post(f"{base}/orders", json={"move": "open_school", "when": {"type": "cash_over", "amount": 5e6}}).json()
    assert [q["what"] for q in seen["queue"]] == [f"Sign a wrestler: {who['name']}", "Open a school"]
    assert seen["queue"][1]["when_text"] == "When we have at least $5,000,000"
    ids = [q["id"] for q in seen["queue"]]
    seen = client.put(f"{base}/orders", json={"order_ids": ids[::-1]}).json()
    assert [q["id"] for q in seen["queue"]] == ids[::-1]
    seen = client.delete(f"{base}/orders/{ids[0]}").json()
    assert len(seen["queue"]) == 1 and seen["queue_done"][0]["status"] == "canceled"
    d = _desk(db, world)
    guidance.save(db, d.fed, changes={"ask_me": ["culture"]})
    autopilot._culture(d)
    row = ledger.waiting(db, fed.id)[0]
    seen = client.post(f"{base}/decisions/{row.id}/answer", json={"key": None}).json()
    assert seen["waiting"] == [] and client.get(f"{base}/decisions").json()["decisions"][0]["status"] == "left"


@pytest.mark.parametrize("method,path,body", [
    ("get", "", None), ("get", "/decisions", None), ("put", "/guidance", {"mode": "on"}),
    ("post", "/orders", {"move": "open_school"}), ("put", "/orders", {"order_ids": []}),
])
def test_a_rival_sees_none_of_it(db, api, method, path, body):
    client, who = api
    _world(db, seats=("ann", "bob"))
    who["id"] = "bob"
    kwargs = {} if body is None else {"json": body}
    response = getattr(client, method)(f"/game/federations/{_fed(db).id}/franchise{path}", **kwargs)
    assert response.status_code in (403, 404)


def test_an_agent_player_can_use_it_for_its_own_seat_only():
    ok = lambda m, p: bot_seat_service.allowed(m, p, "w", "f")  # noqa: E731
    assert ok("PUT", "/game/federations/f/franchise/guidance") and ok("POST", "/game/federations/f/franchise/orders")
    assert ok("PUT", "/game/federations/f/franchise/orders") and ok("DELETE", "/game/federations/f/franchise/orders/o1")
    assert ok("POST", "/game/federations/f/franchise/decisions/d1/answer")
    assert not ok("PUT", "/game/federations/g/franchise/guidance")


def test_the_view_names_everything_the_forms_need(db):
    world = _world(db)
    seen = desk_view.view(db, world, _fed(db))
    assert {m["key"] for m in seen["moves"]} == set(moves.QUEUE_MOVES) <= set(moves.MOVES)
    assert {w["key"] for w in seen["whens"]} == set(orders.WHENS)
    assert db.get(WorldDB, world.id) is not None
