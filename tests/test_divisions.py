"""Men's, women's and open divisions, and the invented name pool."""

from sqlalchemy.ext.asyncio import create_async_engine
import random

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import divisions, name_pool
from game_service.divisions import DivisionError
from game_service.show_service import book_match, create_show
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    WrestlerStatsDB,
)

REAL_NAMES = {"Hart", "Austin", "Rock", "Edge", "Kane", "Mysterio", "Flair", "Orton", "Cena", "Rhodes",
              "Lynch", "Belair", "Ripley", "Hogan", "Savage", "Sting", "Angle", "Guerrero", "Bliss",
              "Stratus", "Storm", "Phoenix", "Vega", "Nakamura", "Styles", "Balor", "Jericho"}


class W:
    def __init__(self, gender, name="X"):
        self.gender = gender
        self.name = name


class T:
    def __init__(self, division, name="Belt"):
        self.division = division
        self.name = name


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    await session.close()
    await engine.dispose()


def test_who_may_share_a_match():
    m, f, nb = W("male"), W("female"), W("non_binary")
    assert divisions.can_face(m, W("male"), mixed=False)
    assert not divisions.can_face(m, f, mixed=False)
    assert divisions.can_face(m, f, mixed=True)
    assert divisions.can_face(nb, m, mixed=False) and divisions.can_face(nb, f, mixed=False)
    assert not divisions.can_share_match([m, nb, f], mixed=False)
    assert divisions.can_share_match([f, nb, W("female")], mixed=False)
    # A wrestler from before divisions has no gender and counts as a man.
    assert divisions.gender_of(W(None)) == "male"


def test_who_may_hold_a_title():
    assert divisions.fits_title(W("female"), T("open"))
    assert divisions.fits_title(W("female"), T("women"))
    assert not divisions.fits_title(W("male"), T("women"))
    assert not divisions.fits_title(W("non_binary"), T("men"))
    assert divisions.fits_title(W("non_binary"), T(None))  # old titles are open


def test_largest_group_keeps_one_division():
    people = [W("male"), W("female"), W("male"), W("non_binary"), W("female"), W("male")]
    group = divisions.largest_group(people, mixed=False)
    assert divisions.can_share_match(group, mixed=False) and len(group) == 4
    assert len(divisions.largest_group(people, mixed=True)) == 6


def test_name_pool_is_invented_and_never_repeats():
    taken = set()
    names = [name_pool.pick(g, taken) for g in ("male", "female", "non_binary") for _ in range(400)]
    assert len(names) == len(set(names))
    words = {w for n in names for w in n.split()}
    assert not (words & REAL_NAMES)
    assert not (set(name_pool.all_names()) & REAL_NAMES)
    assert name_pool.pick("female", set()).split()[0] in name_pool.FEMALE_NAMES


async def test_a_new_world_has_women_and_a_womens_title_per_promotion(db):
    world = await create_world(db, "Divisions", world_config={"seed": 7})
    wrestlers = list((await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))).all())
    women = [w for w in wrestlers if w.gender == "female"]
    assert 0.2 <= len(women) / len(wrestlers) <= 0.6
    assert len({w.name for w in wrestlers}) == len(wrestlers)
    for fed in await db.scalars(select(GameFederationDB).filter_by(world_id=world.id)):
        titles = {t.division: t for t in await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id))}
        assert set(titles) == {"men", "women"}
        assert titles["women"].name.endswith("Women's Championship")


async def test_share_and_intergender_come_from_the_world_settings(db):
    world = await create_world(db, "Mixed", world_config={"seed": 7, "intergender": True, "women_share": 0.0})
    assert not (await db.scalar(select(func.count()).select_from(GameWrestlerDB).filter_by(world_id=world.id, gender="female")) or 0)
    divisions_seen = {t.division for t in await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id))}
    assert divisions_seen == {"open", "women"}


async def _roster(db, world, fed, genders):
    out = []
    for i, g in enumerate(genders):
        w = GameWrestlerDB(world_id=world.id, name=f"{g}-{i}", gender=g)
        db.add(w)
        await db.flush()
        db.add_all([WrestlerStatsDB(wrestler_id=w.id),
                    ContractDB(wrestler_id=w.id, world_id=world.id, federation_id=fed.id,
                               start_date="2026-01-01", status="active")])
        out.append(w)
    await db.flush()
    return out


async def test_booking_follows_the_worlds_rule(db):
    world = await create_world(db, "Rules", world_config={"seed": 3})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
    man, woman, other_woman = await _roster(db, world, fed, ["male", "female", "female"])
    show = await create_show(db, world.id, fed.id, "Night", game_date="2026-01-05")
    with pytest.raises(DivisionError, match="separate"):
        await book_match(db, show.id, world.id, wrestler_ids=[man.id, woman.id])
    womens = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, division="women"))).one()
    seg = await book_match(db, show.id, world.id, wrestler_ids=[woman.id, other_woman.id],
                     is_title_match=True, championship_id=womens.id)
    assert seg.match_id

    world.world_config = {**world.world_config, "intergender": True}
    await db.flush()
    assert (await book_match(db, show.id, world.id, wrestler_ids=[man.id, woman.id])).match_id
    with pytest.raises(DivisionError, match="women's title"):
        await book_match(db, show.id, world.id, wrestler_ids=[man.id, woman.id],
                   is_title_match=True, championship_id=womens.id)


async def test_four_weeks_of_npc_shows_keep_the_divisions(db, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    world = await create_world(db, "Season", world_config={"seed": 11})
    await WorldTicker(db, world.id).tick(28)
    people = {w.id: w for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))}
    titles = {t.id: t for t in await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id))}
    matches = list((await db.scalars(select(MatchDB).filter_by(world_id=world.id))).all())
    assert len(matches) > 20
    womens_matches = 0
    for match in matches:
        ids = [p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=match.id))]
        crew = [people[i] for i in ids]
        assert divisions.can_share_match(crew, mixed=False), match.id
        if match.championship_id:
            assert divisions.title_open_to(titles[match.championship_id], crew)
        womens_matches += all(w.gender == "female" for w in crew)
    assert womens_matches > 0


async def test_pronouns_reach_the_character_prompt(db):
    from game_service.character_prompts import _build_character_system_prompt
    world = await create_world(db, "Voices", world_config={"seed": 2})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
    (her,) = await _roster(db, world, fed, ["female"])
    assert "she/her" in await _build_character_system_prompt(db, her, None)


def test_mixed_tag_teams_pair_a_man_and_a_woman():
    m, f, nb = W("male"), W("female"), W("non_binary")
    divisions.check_mixed_tag([m, f, W("female"), W("male")])
    divisions.check_mixed_tag([nb, f, m, nb])
    with pytest.raises(DivisionError, match="a man and a woman"):
        divisions.check_mixed_tag([m, W("male", "Two"), f, W("female")])
    with pytest.raises(DivisionError, match="four wrestlers"):
        divisions.check_mixed_tag([m, f])


async def test_mixed_tag_books_even_when_divisions_are_separate(db):
    from core_engine.match_engine import simulate_match_from_db

    world = await create_world(db, "Gimmick", world_config={"seed": 5})
    assert not divisions.intergender(world)
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
    m1, f1, m2, f2 = await _roster(db, world, fed, ["male", "female", "male", "female"])
    show = await create_show(db, world.id, fed.id, "Night", game_date="2026-01-05")

    # A regular tag match still keeps the divisions apart.
    with pytest.raises(DivisionError, match="separate"):
        await book_match(db, show.id, world.id, wrestler_ids=[m1.id, f1.id, m2.id, f2.id], match_type="tag_team")
    # Each mixed tag team has to be a man and a woman.
    with pytest.raises(DivisionError, match="a man and a woman"):
        await book_match(db, show.id, world.id, wrestler_ids=[m1.id, m2.id, f1.id, f2.id], match_type="mixed_tag")
    # A divisional title can't ride on it.
    womens = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, division="women"))).one()
    with pytest.raises(DivisionError, match="women's title"):
        await book_match(db, show.id, world.id, wrestler_ids=[m1.id, f1.id, m2.id, f2.id], match_type="mixed_tag",
                   is_title_match=True, championship_id=womens.id)

    seg = await book_match(db, show.id, world.id, wrestler_ids=[m1.id, f1.id, m2.id, f2.id],
                     match_type="mixed_tag", planned_winner_id=f2.id)
    match = await db.get(MatchDB, seg.match_id)
    teams = {p.wrestler_id: p.team for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=match.id))}
    assert teams == {m1.id: 0, f1.id: 0, m2.id: 1, f2.id: 1}

    random.seed(7)  # a tag match can go to a draw; this one has a winner whatever ran before it
    await simulate_match_from_db(db, match)
    winners = {p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=match.id, is_winner=True))}
    winning_team = teams[match.winner_id]
    assert winners == {wid for wid, team in teams.items() if team == winning_team}
