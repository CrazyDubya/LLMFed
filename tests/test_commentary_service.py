"""The commentary booth: announce teams, highlight spots, template and LLM lines."""

import random
import threading

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import commentary_service, intent_service, llm_policy, show_service
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import (
    Base,
    ChampionshipDB,
    GameFederationDB,
    MatchDB,
    StorylineDB,
    StorylineParticipantDB,
    WorldDB,
)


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
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


@pytest.fixture
def llm_on(monkeypatch, fake_llm):
    """The fake LLM, switched on server-wide once :func:`_played` has run the show."""
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    fake_llm.switch_on = lambda: monkeypatch.setenv("LLMFED_USE_LLM", "1")
    return fake_llm


def _setup(db):
    world = create_world(db, "Booth", world_config={"seed": 5, "intergender": True})
    db.commit()
    for fed in db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id):
        title = db.query(ChampionshipDB).filter_by(federation_id=fed.id, is_active=True, is_tag_team=False).first()
        roster = intent_service.roster(db, world.id, fed.id)
        if title and len(roster) >= 4:
            return world, fed, title, roster
    pytest.skip("generated world has no federation with a singles title and four wrestlers")


def _play(db, world, fed, pair, *, show_type="weekly", title=None, winner=None, name="Weekly TV"):
    show = show_service.create_show(db, world.id, fed.id, name, show_type=show_type,
                                    game_date=world.current_game_date)
    seg = show_service.book_match(
        db, show.id, world.id, [w.id for w in pair],
        is_title_match=title is not None, championship_id=title.id if title else None,
        planned_winner_id=(winner or pair[0]).id,
    )
    db.flush()
    simulate_show(db, show, world, _quiet)
    db.flush()
    return show, db.get(MatchDB, seg.match_id)


def _scripted(db, world, fed, pair, name="Weekly TV"):
    """A played weekly match whose spots are fixed, so every test sees the same four."""
    a, b = pair
    _show, match = _play(db, world, fed, pair, name=name)
    match.simulation_log = [
        {"tick": 1, "attacker": a.id, "defender": b.id, "move": "Lariat", "move_type": "power",
         "damage": 12, "highlight_tier": 2},
        {"tick": 2, "attacker": b.id, "defender": a.id, "move": "Small Package", "move_type": "pin",
         "is_near_fall": True, "highlight_tier": 2},
        {"tick": 3, "attacker": a.id, "defender": b.id, "move": "Moonsault", "move_type": "aerial",
         "is_finisher": True, "highlight_tier": 3},
        {"tick": 4, "attacker": a.id, "defender": b.id, "move": "Moonsault", "move_type": "aerial",
         "is_finish": True, "highlight_tier": 3},
    ]
    match.winner_id, match.finish_type, match.is_completed = a.id, "pinfall", True
    db.flush()
    return match


# -- The announce team ------------------------------------------------------------

def test_team_is_fixed_per_key_and_leaves_the_world_rng_alone():
    random.seed(11)
    expected = random.random()
    random.seed(11)
    team = commentary_service.make_team("fed-1")
    assert random.random() == expected
    assert team == commentary_service.make_team("fed-1")
    assert team["pbp"]["name"] != team["color"]["name"]
    assert team["color"]["lean"] in ("heel", "face")


def test_team_is_stored_on_the_federation_once():
    fed = GameFederationDB(id="f1", name="Test")
    assert commentary_service.team_for_federation(fed) == commentary_service.make_team("f1")
    fed.commentary_team["pbp"]["name"] = "Kept Name"
    assert commentary_service.team_for_federation(fed)["pbp"]["name"] == "Kept Name"
    fed.commentary_team = {"broken": True}
    assert commentary_service.team_for_federation(fed) == commentary_service.make_team("f1")


# -- Which spots get called --------------------------------------------------------

def test_highlights_keep_every_finish_spot_and_spread_the_rest():
    log = [{"highlight_tier": 2} for _ in range(30)] + [{"highlight_tier": 3}, {"highlight_tier": 1}]
    picked = commentary_service.highlight_indices(log)
    assert len(picked) == commentary_service.MAX_SPOTS
    assert 30 in picked and 31 not in picked
    assert picked[0] == 0 and picked == sorted(picked)


def test_the_finish_is_always_called_even_without_a_finish_spot():
    log = [{"highlight_tier": 2} for _ in range(12)] + [{"highlight_tier": 1, "move": "Count-out"}]
    assert commentary_service.finish_index(log) == 12
    picked = commentary_service.called_spots(log)
    assert len(picked) == commentary_service.MAX_SPOTS and picked[-1] == 12
    assert commentary_service.finish_index([]) is None


def test_highlights_cap_tier_three_from_the_end():
    log = [{"highlight_tier": 3} for _ in range(20)]
    assert commentary_service.highlight_indices(log) == list(range(8, 20))
    assert commentary_service.highlight_indices([{"highlight_tier": 1}]) == []


# -- Template commentary -------------------------------------------------------------

def test_a_title_match_is_called_as_the_show_runs(db, llm_off):
    world, fed, title, roster = _setup(db)
    challenger, champion = roster[0], roster[1]
    title.current_holder_id = champion.id
    show, match = _play(db, world, fed, [challenger, champion], title=title, winner=challenger)

    data = match.commentary
    assert data["source"] == "template"
    assert data["team"] == fed.commentary_team
    assert data["generated_date"] == show.game_date
    picked = commentary_service.called_spots(match.simulation_log)
    assert {line["spot_index"] for line in data["lines"]} == set(picked)
    assert all(line["speaker"] in ("pbp", "color") for line in data["lines"])
    assert title.name in data["intro"][0]["line"]

    end = commentary_service.finish_index(match.simulation_log)
    finish = [line["line"] for line in data["lines"] if line["spot_index"] == end]
    if match.winner_id:
        assert finish and db.get(type(challenger), match.winner_id).name in finish[0]
    else:
        assert finish[0] == commentary_service.DRAW_LINE
    held = db.get(ChampionshipDB, title.id).current_holder_id
    if held == match.winner_id and match.winner_id == challenger.id:
        assert f"NEW {title.name} champion" in finish[0]
        assert "new" in data["recap"].lower()


def test_weekly_non_title_matches_wait_until_someone_watches(db, llm_off):
    world, fed, _title, roster = _setup(db)
    match = _scripted(db, world, fed, roster[2:4])
    assert match.commentary is None

    data = commentary_service.ensure_commentary(db, match)
    assert data["source"] == "template" and data["lines"]
    assert match.commentary == data


def test_storyline_and_last_meeting_set_up_the_call(db, llm_off):
    world, fed, _title, roster = _setup(db)
    a, b = roster[2], roster[3]
    _scripted(db, world, fed, [a, b], name="Week One")
    story = StorylineDB(world_id=world.id, federation_id=fed.id, name="Bad Blood", status="active", heat=70)
    db.add(story)
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id=story.id, wrestler_id=w.id) for w in (a, b)])
    db.flush()
    match = _scripted(db, world, fed, [b, a], name="Week Two")

    intro = " ".join(line["line"] for line in commentary_service.ensure_commentary(db, match)["intro"])
    assert "Bad Blood" in intro
    assert f"Last time these two met, {a.name} beat {b.name}." in intro


def test_a_ppv_calls_every_match(db, llm_off):
    world, fed, _title, roster = _setup(db)
    _show, match = _play(db, world, fed, roster[2:4], show_type="ppv", name="Big One")
    assert match.commentary and match.commentary["lines"]


def test_unplayed_match_has_no_commentary(db, llm_off):
    world, fed, _title, roster = _setup(db)
    show = show_service.create_show(db, world.id, fed.id, "Later", game_date=world.current_game_date)
    seg = show_service.book_match(db, show.id, world.id, [w.id for w in roster[:2]])
    db.flush()
    assert commentary_service.ensure_commentary(db, db.get(MatchDB, seg.match_id)) is None


# -- The LLM path ---------------------------------------------------------------------

def test_parser_drops_unknown_spots_speakers_and_extra_lines():
    team = commentary_service.make_team("t")
    reply = "\n".join([
        "3 | PBP | Here we go!",
        "3 | COLOR | He's ready.",
        "3 | PBP | A third line is one too many.",
        "4 | PBP | Not a spot we asked about.",
        "5 | REF | Not a speaker.",
        "five | PBP | Not a number.",
        "5 | COLOR | " + "x" * 300,
        "garbage",
        "RECAP: What a night.",
    ])
    lines, recap = commentary_service.parse_llm_lines(reply, [3, 5], team)
    assert [(line["spot_index"], line["speaker"]) for line in lines] == [(3, "pbp"), (3, "color")]
    assert lines[0]["name"] == team["pbp"]["name"]
    assert recap == "What a night."


def test_llm_writes_the_call_and_template_fills_any_gap(db, llm_on):
    world, fed, _title, roster = _setup(db)
    match = _scripted(db, world, fed, roster[2:4])
    llm_on.switch_on()
    picked = commentary_service.called_spots(match.simulation_log)
    assert picked == [0, 1, 2, 3]
    llm_on.queue("\n".join([
        f"{picked[0]} | PBP | The booth is fired up for this one!",
        f"{picked[0]} | COLOR | I've seen better, frankly.",
        "9999 | PBP | Made-up spot.",
        "RECAP: A solid outing from both.",
        "REPORT: Neither gave an inch until the moonsault. It was the cleanest finish of the night.",
    ]))
    llm_policy.set_settings(world, {"mode": "key_moments"})
    with llm_policy.world_scope(db, world):
        data = commentary_service.ensure_commentary(db, match)

    assert data["source"] == "llm"
    assert data["recap"] == "A solid outing from both."
    assert data["report"].startswith("Neither gave an inch")
    first = [line["line"] for line in data["lines"] if line["spot_index"] == picked[0]]
    assert first == ["The booth is fired up for this one!", "I've seen better, frankly."]
    assert {line["spot_index"] for line in data["lines"]} == set(picked)
    assert len(llm_on.calls) == 1
    prompt = llm_on.calls[0][-1].content
    assert roster[2].name in prompt and f"{picked[-1]}:" in prompt
    assert llm_policy.usage_report(db, world)["today"]["by_feature"]["commentary"]["calls"] == 1


def test_a_key_match_costs_one_call_for_booth_and_report(db, llm_on):
    world, fed, title, roster = _setup(db)
    llm_on.switch_on()
    llm_policy.set_settings(world, {
        "mode": "key_moments", "overrides": {f: f == "commentary" for f in llm_policy.FEATURES}})
    with llm_policy.world_scope(db, world):
        _play(db, world, fed, roster[2:4])
        assert llm_on.calls == []  # an ordinary TV match costs nothing until someone watches it
        _play(db, world, fed, roster[:2], title=title, name="Title Night")
    assert len(llm_on.calls) == 1


@pytest.mark.parametrize("reply", [
    "", "RECAP: only a recap", "REPORT: short", "REPORT: " + "x" * 5000])
def test_a_missing_or_silly_report_is_left_out(reply):
    assert commentary_service.parse_report(reply) is None


def test_world_with_the_llm_off_gets_templates_and_spends_nothing(db, llm_on):
    world, fed, _title, roster = _setup(db)
    match = _scripted(db, world, fed, roster[2:4])
    llm_on.switch_on()
    llm_policy.set_settings(world, {"mode": "off"})
    with llm_policy.world_scope(db, world):
        data = commentary_service.ensure_commentary(db, match)
    assert data["source"] == "template"
    assert llm_on.calls == []


def test_unusable_reply_falls_back_to_templates(db, llm_on):
    world, fed, _title, roster = _setup(db)
    match = _scripted(db, world, fed, roster[2:4])
    llm_on.switch_on()
    llm_on.queue("I'd rather not call this one.")
    llm_policy.set_settings(world, {"mode": "key_moments"})
    with llm_policy.world_scope(db, world):
        data = commentary_service.ensure_commentary(db, match)
    assert data["source"] == "template" and data["lines"]


def test_commentary_is_written_once_and_kept(db, llm_on):
    world, fed, _title, roster = _setup(db)
    match = _scripted(db, world, fed, roster[2:4])
    llm_on.switch_on()
    llm_policy.set_settings(world, {"mode": "key_moments"})
    llm_on.queue(f"{commentary_service.called_spots(match.simulation_log)[0]} | PBP | First call.")
    with llm_policy.world_scope(db, world):
        first = commentary_service.ensure_commentary(db, match)
        second = commentary_service.ensure_commentary(db, match)
    assert first == second
    assert len(llm_on.calls) == 1


def test_simultaneous_viewers_write_one_call(tmp_path, llm_off, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'booth.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    setup = Session()
    world, fed, _title, roster = _setup(setup)
    match = _scripted(setup, world, fed, roster[2:4])
    setup.commit()
    match_id = match.id
    setup.close()

    builds = []
    real_build = commentary_service.build_commentary

    def counting_build(*args, **kwargs):
        builds.append(1)
        return real_build(*args, **kwargs)

    monkeypatch.setattr(commentary_service, "build_commentary", counting_build)
    results, errors = [], []

    def view():
        session = Session()
        try:
            results.append(commentary_service.ensure_commentary(
                session, session.get(MatchDB, match_id), commit=True))
        except Exception as exc:  # pragma: no cover - surfaced by the assert below
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=view) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    engine.dispose()

    assert errors == []
    assert len(builds) == 1
    assert all(r == results[0] for r in results)


def test_match_off_any_card_still_gets_a_booth(db, llm_off):
    world = WorldDB(id="w-loose", name="Loose")
    db.add(world)
    match = MatchDB(world_id=world.id, is_completed=True, simulation_log=[
        {"highlight_tier": 3, "is_finish": True, "move": "Piledriver", "move_type": "power"},
    ])
    db.add(match)
    db.flush()
    data = commentary_service.ensure_commentary(db, match)
    assert data["team"] == commentary_service.make_team(world.id)
    assert data["lines"][0]["line"] == commentary_service.DRAW_LINE


def test_colliding_match_ids_run_in_parallel_and_same_match_deduplicates(tmp_path, monkeypatch):
    import time
    from sqlalchemy import event
    from agent_service.database import _configure_sqlite_connection
    from game_service import character_agent

    engine = create_engine(f"sqlite:///{tmp_path / 'parallel_booth.db'}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _configure_sqlite_connection)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)

    # Pick two distinct match IDs that would have collided on a 64-stripe lock table.
    id_a = "match-stripe-a"
    id_b = next(f"match-stripe-b-{i}" for i in range(1000) if hash(f"match-stripe-b-{i}") % 64 == hash(id_a) % 64)

    with Session() as setup:
        world = WorldDB(id="w-par", name="Parallel")
        setup.add(world)
        spot_log = [{"highlight_tier": 3, "is_finish": True, "move": "Lariat", "move_type": "power"}]
        setup.add(MatchDB(id=id_a, world_id=world.id, is_completed=True, simulation_log=spot_log))
        setup.add(MatchDB(id=id_b, world_id=world.id, is_completed=True, simulation_log=spot_log))
        setup.commit()

    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setattr(llm_policy, "allowed", lambda _feature: True)

    entered_both = threading.Barrier(2, timeout=2.0)
    call_times = {}
    calls_lock = threading.Lock()
    call_count = {"total": 0}

    def slow_llm_call(system_msg, user_msg, fallback="", **_kwargs):
        with calls_lock:
            call_count["total"] += 1
            idx = call_count["total"]
        call_times[idx] = time.monotonic()
        entered_both.wait()
        return "0 | PBP | What a lariat!"

    monkeypatch.setattr(character_agent, "_llm_call", slow_llm_call)

    results = {}
    errors = []

    def run_match(mid, key):
        s = Session()
        try:
            m = s.get(MatchDB, mid)
            results[key] = commentary_service.ensure_commentary(s, m, commit=True)
        except Exception as exc:
            errors.append(exc)
        finally:
            s.close()

    t1 = threading.Thread(target=run_match, args=(id_a, "a"))
    t2 = threading.Thread(target=run_match, args=(id_b, "b"))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert errors == []
    assert call_count["total"] == 2
    assert abs(call_times[2] - call_times[1]) < 0.2
    assert results["a"]["source"] == "llm"
    assert results["b"]["source"] == "llm"

    # Now verify single-flight deduplication for the SAME match ID.
    id_c = "match-single-flight"
    with Session() as setup:
        setup.add(MatchDB(
            id=id_c, world_id="w-par", is_completed=True,
            simulation_log=[{"highlight_tier": 3, "is_finish": True, "move": "Suplex", "move_type": "power"}],
        ))
        setup.commit()

    sf_calls = []
    started = threading.Event()
    release = threading.Event()

    def single_flight_llm(system_msg, user_msg, fallback="", **_kwargs):
        sf_calls.append(1)
        started.set()
        release.wait(timeout=2.0)
        return "0 | PBP | Huge suplex!"

    monkeypatch.setattr(character_agent, "_llm_call", single_flight_llm)
    sf_results = []
    sf_errors = []

    def run_same():
        s = Session()
        try:
            sf_results.append(commentary_service.ensure_commentary(s, s.get(MatchDB, id_c), commit=True))
        except Exception as exc:
            sf_errors.append(exc)
        finally:
            s.close()

    u1 = threading.Thread(target=run_same)
    u2 = threading.Thread(target=run_same)
    u1.start()
    assert started.wait(timeout=2.0)
    u2.start()
    time.sleep(0.05)
    release.set()
    u1.join(timeout=5)
    u2.join(timeout=5)
    engine.dispose()

    assert sf_errors == []
    assert len(sf_calls) == 1
    assert len(sf_results) == 2
    assert sf_results[0] == sf_results[1]
    assert sf_results[0]["source"] == "llm"
