"""The booker's assistant runs read-only lookups: wrestlers, matchups, titles, rivals, fans and history."""

from game_service import assistant_lookups, booker_assistant, llm_policy
from models.core_models import WorldDB
from models.game_models import ChampionshipDB, ContractDB, GameWrestlerDB, ShowDB, WorldNewsDB
from models.show_models import MatchDB, MatchParticipantDB, ShowSegmentDB
from tests.test_booker_assistant import OWNER, _ask, _staff, _world, api  # noqa: F401 (fixture)
from sqlalchemy import select


async def _own_and_rival(sessions, wid, fid):
    async with sessions() as db:
        rows = (list((await db.execute(select(GameWrestlerDB, ContractDB.federation_id).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(GameWrestlerDB.world_id == wid, ContractDB.status == "active").order_by(GameWrestlerDB.name))).all()))
        own = [w.name for w, f in rows if f == fid]
        rival = [(w.name, f) for w, f in rows if f != fid]
        return own, rival


def test_new_topics_are_picked_from_the_question():
    assert booker_assistant.topics_for("How are we doing against the rival promotions?") == ["rivals"]
    assert booker_assistant.topics_for("What do the fans think?") == ["fans"]
    assert booker_assistant.topics_for("Who had the longest reign ever?") == ["history"]
    # Booking words are not boos, and "never" is not "ever".
    assert "fans" not in booker_assistant.topics_for("Book a show for next week")
    assert "history" not in booker_assistant.topics_for("Should I never push him?")


async def test_naming_two_wrestlers_looks_up_each_and_their_history(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    a, b = own[0], own[1]

    body = _ask(as_user, fid, f"Should {a} face {b} at the PPV?").json()
    tools = [(x["tool"], x["label"]) for x in body["lookups"]]
    assert tools[0] == ("matchup", f"{a} vs {b}")
    assert ("wrestler", a) in tools and ("wrestler", b) in tools
    assert "have never been in a completed match together" in body["answer"]
    # Their own wrestlers come with the private side: morale and condition.
    mine = next(x for x in body["lookups"] if x["label"] == a)
    assert any(line.startswith("Morale ") for line in mine["lines"])


async def test_head_to_head_counts_completed_matches(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    async with sessions.begin() as db:
        a = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=wid, name=own[0]))).one()
        b = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=wid, name=own[1]))).one()
        show = ShowDB(world_id=wid, federation_id=fid, name="Old Night", show_type="weekly",
                      game_date="2000-01-01", is_completed=True)
        db.add(show)
        await db.flush()
        for i, (rating, winner) in enumerate(((3.0, a), (4.0, a), (2.0, b))):
            m = MatchDB(world_id=wid, match_type="singles", is_completed=True, match_rating=rating,
                        winner_id=winner.id)
            db.add(m)
            await db.flush()
            db.add(ShowSegmentDB(show_id=show.id, position=i + 1, segment_type="match", match_id=m.id))
            db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=w.id, is_winner=w is winner) for w in (a, b)])
    body = _ask(as_user, fid, f"{own[0]} and {own[1]}: what's their history?").json()
    matchup = body["lookups"][0]
    assert matchup["tool"] == "matchup"
    assert f"3 matches together: {own[0]} won 2, {own[1]} won 1" in matchup["lines"][0]
    assert "best 4.0" in matchup["lines"][1]


async def test_a_rivals_wrestler_shows_only_public_facts(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    _, rival = await _own_and_rival(sessions, wid, fid)
    name = rival[0][0]
    body = _ask(as_user, fid, f"Tell me about {name}").json()
    block = next(x for x in body["lookups"] if x["tool"] == "wrestler")
    text = " ".join(block["lines"])
    assert name in text and "popularity" in text
    assert "Morale" not in text and "Contract ends" not in text and "merch" not in text


async def test_rivals_question_reads_the_other_promotions_and_skips_the_books(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    _, rival = await _own_and_rival(sessions, wid, fid)
    body = _ask(as_user, fid, "How are we doing against the competition?").json()
    assert body["topics"] == ["rivals"]
    block = body["lookups"][0]
    assert block["tool"] == "rivals" and "market share" in block["lines"][0]
    assert body["facts"] == {}  # the question was about rivals, so no ratings or contenders dump
    async with sessions() as db:
        from models.game_models import GameFederationDB
        rival_name = (await db.get(GameFederationDB, rival[0][1])).name
    assert rival_name in body["answer"]


async def test_fans_lookup_reads_reviews_and_crowd_reactions(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions.begin() as db:
        show = ShowDB(world_id=wid, federation_id=fid, name="Loud Night", show_type="weekly",
                      game_date="2000-02-01", is_completed=True)
        db.add(show)
        await db.flush()
        m = MatchDB(world_id=wid, match_type="singles", is_completed=True,
                    notes={"crowd": {"reaction": "hot", "notes": ["hometown pop for someone"]}})
        db.add(m)
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=m.id))
        db.add(WorldNewsDB(world_id=wid, headline="What the fans thought", body="Casual fans: loved it.\n\nMore.",
                           category="fan_review", game_date="2000-02-01", is_kayfabe=False, source="fans",
                           related_entities=[show.id, fid]))
    body = _ask(as_user, fid, "What do the fans think?").json()
    lines = " ".join(body["lookups"][0]["lines"])
    assert "Casual fans: loved it." in lines
    assert "1 hot" in lines and "hometown pop for someone" in lines


async def test_the_ai_picks_from_the_menu_and_only_real_names_survive(api, monkeypatch):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    async with sessions() as db:
        title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fid))).first()
        title_name = title.name if title else None
    calls = []

    def fake_call(system, user, fallback, **kw):
        calls.append(system)
        if system == assistant_lookups.PICK_PROMPT:
            lines = [f"wrestler: {own[2].upper()}", "wrestler: Nobody Real", f"matchup: {own[0]} | {own[0]}",
                     "delete: everything", "history:"]
            if title_name:
                lines.append(f"title: {title_name}")
            return "\n".join(lines)
        return "Here is my answer."

    monkeypatch.setattr("game_service.character_agent._llm_call", fake_call)
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "booker_assistant")
    body = _ask(as_user, fid, "Who's the best worker here?").json()
    tools = [(x["tool"], x["label"]) for x in body["lookups"]]
    assert ("wrestler", own[2]) in tools  # matched regardless of case
    assert ("history", "Record book") in tools
    assert all(label != "Nobody Real" for _, label in tools)
    assert not any(t == "matchup" for t, _ in tools)  # a wrestler can't face themselves
    assert calls[0] == assistant_lookups.PICK_PROMPT and body["written_by_ai"]


async def test_parse_picks_drops_unknown_tools_and_names(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    async with sessions() as db:
        world = await db.get(WorldDB, wid)
        picks = await assistant_lookups.parse_picks(db, world, "\n".join([
            "none", "- rivals:", "fans", f"matchup: {own[0]} | {own[1]}", "wrestler:", "sql: drop table",
        ]))
        ids = {w.name: w.id for w in await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.name.in_(own[:2])))}
    assert picks == [("rivals", ()), ("fans", ()), ("matchup", (ids[own[0]], ids[own[1]]))]


async def test_lookups_stay_capped(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    body = _ask(as_user, fid, " ".join(own[:6]) + " and the fans, the rivals, the history").json()
    assert len(body["lookups"]) == assistant_lookups.MAX_LOOKUPS


async def test_a_question_only_about_a_wrestler_skips_the_books(api):  # noqa: F811
    as_user, sessions = api
    wid, fid = _world(as_user)
    await _staff(sessions, wid, fid)
    own, _ = await _own_and_rival(sessions, wid, fid)
    body = _ask(as_user, fid, f"Tell me about {own[0]}").json()
    assert [x["tool"] for x in body["lookups"]] == ["wrestler"]
    assert body["facts"] == {}
    # With no names and no topic it still reads the books as before.
    assert set(_ask(as_user, fid, "hello").json()["facts"]) == {"ratings", "contenders", "plan"}
