"""The season engine: long runs, laws, handovers. Plain objects, no database."""

import json
import random

import pytest

from game_service.eras import engine, laws, legends, lives, season, shocks, succession, wishes
from game_service.eras.state import from_dict, to_dict
from game_service.franchise.deciding import FACTORS


def _run(state, seasons, **kw):
    return list(engine.run(state, seasons, **kw))


def _pages(pages, kind):
    return [p for p in pages if p["kind"] == kind]


@pytest.fixture(scope="module")
def long_run():
    state = engine.new_world(5)
    return state, _run(state, 700)


def test_same_world_same_history():
    a, b = engine.new_world(9), engine.new_world(9)
    assert json.dumps(_run(a, 80)) == json.dumps(_run(b, 80))
    assert to_dict(a) == to_dict(b)
    assert to_dict(engine.new_world(10)) != to_dict(engine.new_world(9))


def test_saving_halfway_changes_nothing():
    whole, first = engine.new_world(3), engine.new_world(3)
    _run(whole, 90)
    _run(first, 40)
    second = from_dict(json.loads(json.dumps(to_dict(first))))
    _run(second, 50)
    assert json.dumps(to_dict(second), sort_keys=True) == json.dumps(to_dict(whole), sort_keys=True)


def test_a_long_run_stays_alive_and_changes(long_run):
    state, pages = long_run
    seasons = _pages(pages, "season")
    assert [p["year"] for p in seasons] == list(range(1, 701))
    assert all(3 <= len(p["standings"]) <= engine.FULLEST + 3 for p in seasons)
    assert laws.health(state) is None
    for what in ("handovers", "eras", "fallen", "founded", "legends", "shocks", "contests"):
        assert state.totals.get(what), what
    # Money neither piles up without end nor disappears.
    richest = max(h["cash"] for p in seasons[-100:] for h in p["standings"])
    assert richest < 40_000
    assert len({p["standings"][0]["id"] for p in seasons}) > 5  # nobody stays on top for good


def test_every_choice_is_kept_with_its_reasons_at_the_end_of_a_run(long_run):
    _state, pages = long_run
    last = _pages(pages, "season")[-1]
    assert last["decided"] > 40
    kinds = {d["kind"] for d in last["decisions"]}
    assert {"season_plan", "tickets", "champion", "feud", "rival"} <= kinds
    assert all(d["why"] for d in last["decisions"])
    assert any(len(d["options"]) > 2 for d in last["decisions"])
    # Long ago, only what mattered is kept.
    assert all(d["weight"] >= 3 for d in _pages(pages, "season")[100]["decisions"])


def _average(guidance, what, seeds=range(4)):
    total = 0.0
    for seed in seeds:
        state = engine.new_world(seed)
        house = state.houses[0]
        house.player, house.owner.until_age = True, 200
        house.guidance["priorities"].update({f: 5.0 for f in FACTORS})
        house.guidance["priorities"].update(guidance)
        rows = [h for p in engine.run(state, 25) if p["kind"] == "season" for h in p["standings"] if h["id"] == house.id]
        total += what(state, house, rows)
    return total


def test_guidance_moves_a_house_the_way_it_was_asked():
    school = lambda s, h, rows: h.school  # noqa: E731
    assert _average({"youth": 10, "money": 2}, school) > _average({"youth": 0, "money": 9}, school)
    styles = lambda s, h, rows: len({r["style"] for r in rows})  # noqa: E731
    assert _average({"tradition": 10}, styles) <= _average({"tradition": 0, "growth": 10}, styles)


# -- laws ---------------------------------------------------------------------

def test_laws_keep_every_rule_inside_its_limits(long_run):
    state, pages = long_run
    for page in _pages(pages, "era"):
        for key, value in page["rules"].items():
            floor, ceiling, *_ = laws.RULES[key]
            assert floor <= value <= ceiling
        assert page["ended_by"]["why"] and page["ended_by"]["by"]
    assert laws.bounded(laws.first_rules(), {"danger": 50.0})["danger"] <= 0.35 + laws.MOST


def test_a_world_can_invent_a_law_and_keep_its_book():
    new = laws.invent(random.Random(1), "boredom", 12)
    assert set(new["changes"]) <= set(laws.RULES)
    json.dumps(new)
    state = engine.new_world(4)
    state.era.laws.append({**new, "key": new["key"], "year": 1, "times": 1.0})
    _run(state, 40)
    assert new["name"] in state.kinds


def test_a_law_that_breaks_the_world_is_undone(monkeypatch):
    state = engine.new_world(2)
    broken = []
    real = laws.health

    def health(s):
        if s.era.laws and not s.banned:
            broken.append(s.era.laws[-1]["key"])
            return "The rosters emptied."
        return real(s)

    monkeypatch.setattr(laws, "health", health)
    pages = _run(state, 160)
    undone = _pages(pages, "undo")
    assert len(undone) == 1 and undone[0]["why"] == "The rosters emptied."
    assert broken and list(state.banned) == [broken[0]]
    assert state.totals["undone"] == 1
    assert any(w["title"].startswith("A way for") for w in state.wishes)
    # The seasons since were played again, without it.
    years = [p["year"] for p in _pages(pages, "season")]
    assert years.count(undone[0]["year"]) == 2 and years[-1] == 160
    assert not any(law["key"] == broken[0] and law["year"] == undone[0]["year"] for law in state.era.laws)


def test_trouble_that_keeps_coming_back_stops_the_run(monkeypatch):
    monkeypatch.setattr(laws, "health", lambda s: "The audience was gone.")
    state, pages = engine.new_world(2), []
    state.era.rules["danger"] = 0.9
    with pytest.raises(engine.Stuck) as stuck:
        for page in engine.run(state, 50):
            pages.append(page)
    assert stuck.value.tries == engine.GIVE_UP and stuck.value.year < 10
    # It tore up every law first, and only then gave up.
    assert [p["ended_by"]["act"] for p in _pages(pages, "era")] == ["refound"]
    assert state.era.rules == laws.first_rules() and state.totals["refounded"] == 1


# -- things that happen -------------------------------------------------------

def test_everyone_meets_a_shock_their_own_way(monkeypatch):
    monkeypatch.setattr(shocks, "ODDS", 1.1)
    state = engine.new_world(6)
    pages = _run(state, 30)
    picks = [d for p in _pages(pages, "season") for d in p["decisions"] if d["kind"] == "shock"]
    assert len({d["pick"] for d in picks}) > 8
    assert state.totals["shocks"] == 30


def test_a_players_house_falls_but_comes_back():
    state = engine.new_world(8)
    house = state.houses[0]
    house.player, house.cash, house.broke = True, -90_000.0, 2
    _run(state, 1)
    assert house.fallen == 1 and house in state.houses
    _run(state, 4)
    assert not house.fallen and house.cash > -90_000


# -- handovers ----------------------------------------------------------------

def _dying(seed=1, **over):
    state = engine.new_world(seed)
    house = state.houses[0]
    house.owner.until_age, house.owner.born = 60, state.year - 60
    for name, born, relation in (("Ada Vale", -30, "child"), ("Ben Vale", -26, "child"), ("Cy Vale", -21, "niece or nephew")):
        house.heirs.append({"name": name, "gender": "female", "born": state.year + born, "relation": relation})
    for k, v in over.items():
        setattr(house, k, v)
    return state, house


def test_a_will_is_read_in_public_and_moves_the_house():
    state, house = _dying()
    old = house.owner.name
    page = next(p for p in _run(state, 1) if p["kind"] == "season")
    done = next(h for h in page["handovers"] if h["house"] == house.id)
    assert done["from"] == old and done["to"] == house.owner.name and house.generation == 2
    assert done["will"]["heir"] in ("Ada Vale", "Ben Vale", "Cy Vale")
    assert abs(sum(done["will"]["shares"].values()) - 1) < 0.01
    assert done["steps"]
    # The public account says nothing about a note, though there was one.
    told = json.dumps({k: v for k, v in done.items() if k != "private"})
    assert house.read or done.get("disputed")
    assert "note" not in told and (not house.read or house.read["text"] not in told)


def test_a_players_will_and_note_are_used():
    will = succession.clean_will({"heir": "Ben Vale", "shares": {"Ada Vale": 0.25}, "cut": ["Cy Vale"], "words": "Look after the ring crew.",
                                  "terms": [{"kind": "style", "what": "sport", "say": "Stay honest."}]}, ["Ada Vale", "Ben Vale", "Cy Vale"], "Me", 1)
    assert will["shares"] == {"Ada Vale": 0.25, "Ben Vale": 0.75}
    note = succession.clean_note({"text": "The books are in the piano.", "about": ["money"]}, "Ben Vale", "Me", 1)
    seen = set()
    for seed in range(12):
        state, house = _dying(seed, will=will, note=note)
        page = _run(state, 1)[0]
        done = next(h for h in page["handovers"] if h["house"] == house.id)
        assert done["will"]["words"] == "Look after the ring crew."
        assert "piano" not in json.dumps(page)
        if done["to"] == "Ben Vale":
            assert house.read["text"] == "The books are in the piano."
            seen.add(house.read["treated"])
        else:
            assert house.read is None  # someone else won the book: the note stays shut
    assert len(seen) > 1


@pytest.mark.parametrize("raw, says", [
    ({"heir": "Nobody"}, "Pick who"), ({"heir": "A", "shares": {"B": 2}}, "part from 0 to 1"),
    ({"heir": "A", "shares": {"B": 0.7, "C": 0.7}}, "more than the whole"), ({"heir": "A", "terms": [{"kind": "spell"}]}, "isn't something"),
])
def test_a_will_that_makes_no_sense_is_refused(raw, says):
    with pytest.raises(ValueError, match=says):
        succession.clean_will(raw, ["A", "B", "C"], "Me", 1)


def test_how_a_note_is_read_depends_on_the_heir():
    note = {"by": "Old", "to": "New", "year": 1, "text": "x", "lean": {"money": 2.0}, "forgive": None}
    near = {"name": "New", "close": 0.95, "traits": {**dict.fromkeys(lives.TRAITS, 0.5), "dutiful": 0.95, "proud": 0.05}}
    far = {"name": "New", "close": 0.05, "traits": {**dict.fromkeys(lives.TRAITS, 0.5), "dutiful": 0.05, "proud": 0.95}}
    rng = random.Random(4)
    count = {n: [succession.read_note(rng, note, life)["treated"] for _ in range(300)].count("followed") for n, life in (("near", near), ("far", far))}
    assert count["near"] > 200 > 90 > count["far"]
    how = {succession.read_note(rng, note, far)["treated"]: succession.read_note(rng, note, far) for _ in range(50)}
    assert {"misread", "defied"} <= set(how)


def test_a_child_heir_gets_a_regent_until_grown():
    state, house = _dying()
    house.heirs = [{"name": "Kid Vale", "gender": "male", "born": state.year - 9, "relation": "child"}]
    _run(state, 1)
    assert house.regent and house.regent["until"] == state.year - 1 - 9 + succession.GROWN
    grown = house.regent["until"]
    pages = _run(state, grown - state.year + 1)
    assert house.regent is None
    assert any(h["why"] == "came of age" for p in _pages(pages, "season") for h in p["handovers"])


def test_no_heir_is_a_choice_of_its_own(monkeypatch):
    monkeypatch.setattr(succession, "raise_heirs", lambda x, h: None)
    state, house = _dying()
    house.heirs = []
    page = _run(state, 1)[0]
    done = next(h for h in page["handovers"] if h["house"] == house.id)
    assert "no heir" in done["steps"][0] and house.owner.name == done["to"]


def test_breaking_the_will_costs():
    state, house = _dying()
    house.bound = [{"kind": "style", "what": "sport", "say": "Stay honest."}]
    house.style, house.prestige = "comedy", 60.0
    x = season.Season(state, random.Random(1), False)
    succession.audit(x, house)
    assert house.prestige < 60 and not house.bound
    assert any("breaks the will" in n["text"] for n in x.news)


def test_what_others_see_of_a_house_hides_the_will_and_the_note():
    _state, house = _dying(will={"heir": "Ada Vale"}, note={"text": "secret"}, read={"text": "older secret"})
    from dataclasses import asdict
    told = json.dumps(succession.public(asdict(house)))
    assert "secret" not in told and "will" not in succession.public(asdict(house)) and "guidance" not in succession.public(asdict(house))


# -- lives --------------------------------------------------------------------

def test_a_life_comes_from_what_the_house_went_through():
    lean = [{"year": y, "marks": [{"kind": "debt"}]} for y in range(1, 20)]
    good = [{"year": y, "marks": [{"kind": "school"}]} for y in range(1, 20)]

    def money(past):
        return sum(lives.sketch(random.Random(i), "A B", "female", 0, 25, "child", past, "Old")["values"]["money"] for i in range(20))

    assert money(lean) > money(good) + 40


def test_filling_in_a_life_never_contradicts_it():
    life = lives.sketch(random.Random(2), "Ada Vale", "female", 0, 25, "child", [{"year": 9, "marks": [{"kind": "fell"}]}], "Old")
    full = lives.fill_in(life, 7, ["Una Reed", "Tom Hale", "Kit Moss"])
    assert all(e in full["events"] for e in life["events"])
    assert full["people"] and full == lives.fill_in(life, 7, ["Una Reed", "Tom Hale", "Kit Moss"])
    assert lives.fill_in(full, 8, []) is full


def test_a_life_written_elsewhere_can_be_brought_in():
    sheet = {"version": 1, "name": "Rosa Vale", "born": 1990, "relation": "child", "values": {"youth": 99, "money": "lots"},
             "events": [{"year": 2001, "what": "Moved to the coast."}, {"year": 1, "what": "no"}], "extra": {"ignored": True}}
    life = lives.from_sheet(sheet, 2026)
    assert life["values"]["youth"] == 10 and life["values"]["money"] == 5
    assert [e["what"] for e in life["events"]] == ["Moved to the coast."] and "extra" not in life
    with pytest.raises(ValueError, match="version"):
        lives.from_sheet({"name": "X"}, 2026)


# -- legends ------------------------------------------------------------------

def test_a_legend_drifts_but_the_truth_is_kept(long_run):
    state, _pages_ = long_run
    before = {row["id"]: json.dumps(row["true"]) for row in state.legends}
    rng = random.Random(1)
    for _ in range(200):
        state.year += 25
        legends.drift(state, rng)
    assert {row["id"]: json.dumps(row["true"]) for row in state.legends} == before
    assert any(row["told"]["reigns"] > row["true"]["reigns"] for row in state.legends)
    assert any(row["told"]["house"] != row["true"]["house"] for row in state.legends)
    assert len({legends.tell(row, state.year) for row in state.legends}) > 3


# -- wishes -------------------------------------------------------------------

def test_trouble_that_laws_do_not_cure_becomes_a_wish(long_run):
    state, _ = long_run
    assert state.wishes
    wish = state.wishes[0]
    assert len(wish["tried"]) == wishes.ENOUGH and wish["title"] in {t for t, _could in wishes.MISSING.values()}
    text = wishes.request(wish, "Ours")
    assert wish["title"] in text and "draft for a person to read" in text and "{" not in text


def test_the_same_wish_grows_instead_of_repeating():
    state = engine.new_world(1)
    for year in range(1, 2 * wishes.ENOUGH + 1):
        wishes.note(state, "boredom", year, None)
    assert len(state.wishes) == 1 and state.wishes[0]["times"] == 2 and state.wishes[0]["year"] == 2 * wishes.ENOUGH
    assert state.tried["boredom"] == []
    wishes.stuck(state, 99, "The audience was gone.")
    assert [w["title"] for w in state.wishes][-1] == "This world can't go on"
