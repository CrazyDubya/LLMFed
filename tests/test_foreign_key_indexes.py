"""EXPLAIN QUERY PLAN regression tests for the eight foreign key indexes."""
import re

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import aliased, sessionmaker

import models.game_models  # noqa: F401
from models.core_models import PlayerDB
from models.db_models import Base
from models.federation_models import ContractRenewalDB, GameFederationDB
from models.show_models import MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB
from models.social_models import ChampionshipDB, StorylineDB
from models.wrestler_models import GameWrestlerDB

TARGET_TABLES = ("show_segments", "matches", "championships", "storylines", "players")


@pytest.fixture()
def seeded_session(tmp_path):
    db_path = tmp_path / "query_plan.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)

    n_feds = 10
    n_wrestlers = 40
    n_champs = 20
    n_matches = 200
    n_promos = 100
    n_storylines = 100
    n_players = 80

    with engine.begin() as conn:
        conn.execute(text("INSERT INTO worlds (id, name) VALUES ('w1', 'World 1')"))
        conn.execute(
            text("INSERT INTO game_federations (id, world_id, name, is_active, is_npc) "
                 "VALUES (:id, 'w1', :name, 1, 0)"),
            [{"id": f"fed-{i}", "name": f"Fed {i}"} for i in range(n_feds)],
        )
        conn.execute(
            text("INSERT INTO game_wrestlers (id, world_id, name) VALUES (:id, 'w1', :name)"),
            [{"id": f"wr-{i}", "name": f"Wrestler {i}"} for i in range(n_wrestlers)],
        )
        conn.execute(
            text(
                "INSERT INTO users (id, email, username, password_hash, role) "
                "VALUES (:id, :email, :username, 'hash', 'player')"
            ),
            [
                {"id": f"u-{i}", "email": f"u{i}@test.local", "username": f"u{i}"}
                for i in range(n_players)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO shows (id, world_id, federation_id, name, game_date) "
                "VALUES ('show-1', 'w1', 'fed-0', 'Weekly', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO championships (id, world_id, federation_id, name, current_holder_id) "
                "VALUES (:id, 'w1', :fed_id, :name, :holder_id)"
            ),
            [
                {
                    "id": f"ch-{i}",
                    "fed_id": f"fed-{i % n_feds}",
                    "name": f"Title {i}",
                    "holder_id": f"wr-{i % n_wrestlers}",
                }
                for i in range(n_champs)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO matches (id, world_id, championship_id, winner_id) "
                "VALUES (:id, 'w1', :ch_id, :win_id)"
            ),
            [
                {
                    "id": f"m-{i}",
                    "ch_id": f"ch-{i % n_champs}",
                    "win_id": f"wr-{i % n_wrestlers}",
                }
                for i in range(n_matches)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO match_participants (match_id, wrestler_id, is_winner) "
                "VALUES (:m_id, :wr_id, :is_winner)"
            ),
            [
                {"m_id": f"m-{i}", "wr_id": f"wr-{i % n_wrestlers}", "is_winner": 1}
                for i in range(n_matches)
            ]
            + [
                {"m_id": f"m-{i}", "wr_id": f"wr-{(i + 1) % n_wrestlers}", "is_winner": 0}
                for i in range(n_matches)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO promos (id, world_id, wrestler_id, content) "
                "VALUES (:id, 'w1', :wr_id, 'Promo')"
            ),
            [{"id": f"p-{i}", "wr_id": f"wr-{i % n_wrestlers}"} for i in range(n_promos)],
        )
        conn.execute(
            text(
                "INSERT INTO show_segments (id, show_id, position, segment_type, match_id, promo_id) "
                "VALUES (:id, 'show-1', :pos, :seg_type, :m_id, :p_id)"
            ),
            [
                {"id": f"sm-{i}", "pos": i, "seg_type": "match", "m_id": f"m-{i}", "p_id": None}
                for i in range(n_matches)
            ]
            + [
                {
                    "id": f"sp-{i}",
                    "pos": n_matches + i,
                    "seg_type": "promo",
                    "m_id": None,
                    "p_id": f"p-{i}",
                }
                for i in range(n_promos)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO storylines (id, world_id, federation_id, name, heat) "
                "VALUES (:id, 'w1', :fed_id, :name, :heat)"
            ),
            [
                {
                    "id": f"sl-{i}",
                    "fed_id": f"fed-{i % n_feds}",
                    "name": f"Storyline {i}",
                    "heat": i % 100,
                }
                for i in range(n_storylines)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO players (id, user_id, world_id, player_type, federation_id, wrestler_id, is_active) "
                "VALUES (:id, :uid, 'w1', :ptype, :fed_id, :wr_id, 1)"
            ),
            [
                {
                    "id": f"pl-{i}",
                    "uid": f"u-{i}",
                    "ptype": "promoter" if i % 2 == 0 else "wrestler",
                    "fed_id": f"fed-{i % n_feds}" if i % 2 == 0 else None,
                    "wr_id": f"wr-{i % n_wrestlers}" if i % 2 == 1 else None,
                }
                for i in range(n_players)
            ],
        )
        conn.execute(
            text(
                "INSERT INTO contract_renewals "
                "(id, world_id, federation_id, wrestler_id, contract_id, status, "
                "current_salary, ask_salary, length_weeks, offers_made, deadline, opened_date) "
                "VALUES (:id, 'w1', :fed_id, :wr_id, :cid, 'open', 1000, 1200, 52, 0, '2026-06-01', '2026-01-01')"
            ),
            [
                {
                    "id": f"cr-{i}",
                    "fed_id": f"fed-{i % n_feds}",
                    "wr_id": f"wr-{i % n_wrestlers}",
                    "cid": f"c-{i}",
                }
                for i in range(20)
            ],
        )
        conn.execute(text("ANALYZE"))

    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _explain(session, orm_query) -> list[str]:
    compiled = orm_query.statement.compile(
        dialect=session.bind.dialect,
        compile_kwargs={"literal_binds": True},
    )
    rows = session.execute(text(f"EXPLAIN QUERY PLAN {compiled}")).fetchall()
    return [str(row[-1]) for row in rows]


def _assert_uses_index(plan_lines: list[str], expected_index: str) -> None:
    joined = "\n".join(plan_lines)
    assert any(
        f"USING INDEX {expected_index}" in line or f"USING COVERING INDEX {expected_index}" in line
        for line in plan_lines
    ), f"Expected index {expected_index} in plan:\n{joined}"
    for table in TARGET_TABLES:
        assert not any(
            re.search(rf"\bSCAN\s+{table}\b", line) for line in plan_lines
        ), f"Unexpected full table SCAN on {table} in plan:\n{joined}"


def test_explain_query_plan_uses_all_eight_foreign_key_indexes(seeded_session):
    db = seeded_session

    # 1. core_engine/match_db_integration.py: ShowSegmentDB.match_id
    plan = _explain(db, db.query(ShowSegmentDB).filter(ShowSegmentDB.match_id == "m-10"))
    _assert_uses_index(plan, "ix_show_segments_match_id")

    # 2. game_service/commentary_service.py: ShowDB join ShowSegmentDB on match_id
    plan = _explain(
        db,
        db.query(ShowDB)
        .join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id)
        .filter(ShowSegmentDB.match_id == "m-10"),
    )
    _assert_uses_index(plan, "ix_show_segments_match_id")

    # 3. models/show_models.py (PromoDB.segment): ShowSegmentDB.promo_id
    plan = _explain(db, db.query(ShowSegmentDB).filter(ShowSegmentDB.promo_id == "p-10"))
    _assert_uses_index(plan, "ix_show_segments_promo_id")

    # 4. game_service/brand_service.py: MatchDB.championship_id
    plan = _explain(db, db.query(MatchDB.id).filter(MatchDB.championship_id == "ch-5"))
    _assert_uses_index(plan, "ix_matches_championship_id")

    # 5. game_service/goal_service.py: MatchDB.winner_id
    plan = _explain(db, db.query(MatchDB.id).filter(MatchDB.winner_id == "wr-5"))
    _assert_uses_index(plan, "ix_matches_winner_id")

    rival_in_match = aliased(MatchParticipantDB)
    plan = _explain(
        db,
        db.query(MatchParticipantDB)
        .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
        .join(rival_in_match, rival_in_match.match_id == MatchDB.id)
        .filter(
            MatchParticipantDB.wrestler_id == "wr-5",
            MatchParticipantDB.is_winner,
            MatchDB.winner_id == "wr-5",
            rival_in_match.wrestler_id == "wr-6",
        ),
    )
    for table in TARGET_TABLES:
        assert not any(
            re.search(rf"\bSCAN\s+{table}\b", line) for line in plan
        ), f"Unexpected SCAN on {table} in goal_service plan:\n{plan}"

    # 6. api_gateway/routes/wrestler_routes.py: ChampionshipDB.current_holder_id
    plan = _explain(
        db,
        db.query(ChampionshipDB).filter(ChampionshipDB.current_holder_id == "wr-5"),
    )
    _assert_uses_index(plan, "ix_championships_current_holder_id")

    # 7. api_gateway/routes/storyline_routes.py: StorylineDB.federation_id
    plan = _explain(
        db,
        db.query(StorylineDB).filter(
            StorylineDB.world_id == "w1",
            StorylineDB.federation_id == "fed-3",
        ),
    )
    _assert_uses_index(plan, "ix_storylines_federation_id")

    # 8. api_gateway/dependencies.py: PlayerDB.federation_id
    plan = _explain(
        db,
        db.query(PlayerDB.user_id).filter(
            PlayerDB.world_id == "w1",
            PlayerDB.federation_id == "fed-2",
            PlayerDB.player_type == "promoter",
            PlayerDB.is_active.is_(True),
        ),
    )
    _assert_uses_index(plan, "ix_players_federation_id")

    # 9. game_service/promoter_deal_service.py: GameFederationDB join PlayerDB.federation_id
    plan = _explain(
        db,
        db.query(GameFederationDB)
        .join(PlayerDB, PlayerDB.federation_id == GameFederationDB.id)
        .filter(
            GameFederationDB.world_id == "w1",
            GameFederationDB.id != "fed-0",
            GameFederationDB.is_active.is_(True),
            GameFederationDB.is_npc.is_(False),
            PlayerDB.world_id == "w1",
            PlayerDB.player_type == "promoter",
            PlayerDB.is_active.is_(True),
        ),
    )
    _assert_uses_index(plan, "ix_players_federation_id")

    # 10. game_service/contract_renewal_service.py: ContractRenewalDB join PlayerDB.wrestler_id
    plan = _explain(
        db,
        db.query(ContractRenewalDB, GameWrestlerDB, GameFederationDB)
        .join(GameWrestlerDB, GameWrestlerDB.id == ContractRenewalDB.wrestler_id)
        .join(GameFederationDB, GameFederationDB.id == ContractRenewalDB.federation_id)
        .join(PlayerDB, PlayerDB.wrestler_id == ContractRenewalDB.wrestler_id)
        .filter(
            ContractRenewalDB.world_id == "w1",
            ContractRenewalDB.status == "open",
            ContractRenewalDB.deadline > "2026-02-01",
            PlayerDB.world_id == "w1",
            PlayerDB.player_type == "wrestler",
            PlayerDB.is_active.is_(True),
        ),
    )
    _assert_uses_index(plan, "ix_players_wrestler_id")
