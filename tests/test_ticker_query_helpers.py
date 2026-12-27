"""Unit tests for shared lookup and roster query helpers in ticker_query_helpers."""

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from game_service.ticker_query_helpers import (
    get_federation_roster,
    get_federation_roster_contracts,
    get_federation_roster_ids,
    get_match_competitor_wrestlers,
    get_match_competitors,
    get_wrestler_names,
)
from models.game_models import (
    Base,
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    WorldDB,
)


def _make_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    return engine, SessionLocal()


def _seed_world_and_fed(db, world_id="w1", fed_id="f1"):
    if db.get(WorldDB, world_id) is None:
        db.add(WorldDB(id=world_id, name=f"World {world_id}", current_game_date="2026-04-01"))
    if db.get(GameFederationDB, fed_id) is None:
        db.add(GameFederationDB(id=fed_id, world_id=world_id, name=f"Fed {fed_id}"))
    db.flush()


def _add_wrestler(db, wid, name, world_id="w1", **kwargs):
    defaults = {
        "world_id": world_id,
        "name": name,
        "popularity": 50,
        "is_active": True,
        "is_npc": True,
        "is_injured": False,
    }
    defaults.update(kwargs)
    w = GameWrestlerDB(id=wid, **defaults)
    db.add(w)
    db.flush()
    return w


def _add_contract(db, cid, wrestler_id, fed_id="f1", world_id="w1", status="active", loan_deal_id=None):
    c = ContractDB(
        id=cid,
        world_id=world_id,
        federation_id=fed_id,
        wrestler_id=wrestler_id,
        status=status,
        loan_deal_id=loan_deal_id,
        salary_weekly=1000.0,
        start_date="2026-01-01",
    )
    db.add(c)
    db.flush()
    return c


class TestGetWrestlerNames:
    def test_empty_and_falsy_inputs_do_not_query(self):
        engine, db = _make_session()
        try:
            statements = []
            event.listen(engine, "before_cursor_execute", lambda conn, cur, stmt, *a: statements.append(stmt))

            assert get_wrestler_names(db, []) == {}
            assert get_wrestler_names(db, [None, "", None]) == {}
            assert statements == []
        finally:
            db.close()
            engine.dispose()

    def test_projects_only_id_and_name_and_filters_falsy_ids(self):
        engine, db = _make_session()
        try:
            _seed_world_and_fed(db)
            _add_wrestler(db, "w-a", "Alpha")
            _add_wrestler(db, "w-b", "Beta")
            _add_wrestler(db, "w-c", "Gamma")
            db.commit()

            statements = []
            event.listen(engine, "before_cursor_execute", lambda conn, cur, stmt, *a: statements.append(stmt))

            result = get_wrestler_names(db, ["w-a", None, "", "w-b", "w-a", "missing"])
            assert result == {"w-a": "Alpha", "w-b": "Beta"}
            assert len(statements) == 1
            select_clause = statements[0].split("FROM")[0].lower()
            assert "game_wrestlers.id" in select_clause
            assert "game_wrestlers.name" in select_clause
            assert "popularity" not in select_clause
            assert "gimmick" not in select_clause
        finally:
            db.close()
            engine.dispose()


class TestMatchCompetitorHelpers:
    def test_filters_competitors_and_orders_by_participant_id(self):
        engine, db = _make_session()
        try:
            _seed_world_and_fed(db)
            _add_wrestler(db, "w-1", "One")
            _add_wrestler(db, "w-2", "Two")
            _add_wrestler(db, "w-mgr", "Manager")
            _add_wrestler(db, "w-other", "Other")
            db.add(MatchDB(id="m1", world_id="w1", match_type="singles"))
            db.add(MatchDB(id="m2", world_id="w1", match_type="singles"))
            db.add_all([
                MatchParticipantDB(id=20, match_id="m1", wrestler_id="w-2", role="competitor"),
                MatchParticipantDB(id=10, match_id="m1", wrestler_id="w-1", role="competitor"),
                MatchParticipantDB(id=15, match_id="m1", wrestler_id="w-mgr", role="manager"),
                MatchParticipantDB(id=5, match_id="m2", wrestler_id="w-other", role="competitor"),
            ])
            db.commit()

            parts = get_match_competitors(db, "m1")
            assert [(p.id, p.wrestler_id) for p in parts] == [(10, "w-1"), (20, "w-2")]

            wrestlers = get_match_competitor_wrestlers(db, "m1")
            assert [(w.id, w.name) for w in wrestlers] == [("w-1", "One"), ("w-2", "Two")]

            assert get_match_competitors(db, "missing") == []
            assert get_match_competitor_wrestlers(db, "missing") == []
        finally:
            db.close()
            engine.dispose()


class TestFederationRosterHelpers:
    def test_empty_federation_returns_empty_lists(self):
        engine, db = _make_session()
        try:
            _seed_world_and_fed(db)
            db.commit()

            assert get_federation_roster(db, "f1") == []
            assert get_federation_roster_ids(db, "f1") == []
            assert get_federation_roster_contracts(db, "f1") == []
        finally:
            db.close()
            engine.dispose()

    def test_filter_combinations_deduplication_and_ordering(self):
        engine, db = _make_session()
        try:
            _seed_world_and_fed(db, world_id="w1", fed_id="f1")
            _seed_world_and_fed(db, world_id="w2", fed_id="f2")

            _add_wrestler(db, "w1-active", "Charlie", popularity=80, is_active=True, is_npc=True, is_injured=False)
            _add_wrestler(db, "w2-loan", "Bravo", popularity=90, is_active=True, is_npc=True, is_injured=False)
            _add_wrestler(db, "w3-inactive", "Delta", popularity=70, is_active=False, is_npc=True, is_injured=False)
            _add_wrestler(db, "w4-null-active", "Echo", popularity=60, is_active=True, is_npc=True, is_injured=False)
            db.execute(text("UPDATE game_wrestlers SET is_active = NULL WHERE id = 'w4-null-active'"))
            db.expire_all()
            _add_wrestler(db, "w5-player", "Alpha", popularity=85, is_active=True, is_npc=False, is_injured=False)
            _add_wrestler(db, "w6-injured", "Foxtrot", popularity=75, is_active=True, is_npc=True, is_injured=True)
            _add_wrestler(db, "w7-expired", "Golf", popularity=95, is_active=True, is_npc=True, is_injured=False)

            # w1-active has two active contracts in f1 to test deduplication
            _add_contract(db, "c1", "w1-active", fed_id="f1", world_id="w1")
            _add_contract(db, "c1-dup", "w1-active", fed_id="f1", world_id="w1")
            _add_contract(db, "c2", "w2-loan", fed_id="f1", world_id="w1", loan_deal_id="loan-1")
            _add_contract(db, "c3", "w3-inactive", fed_id="f1", world_id="w1")
            _add_contract(db, "c4", "w4-null-active", fed_id="f1", world_id="w1")
            _add_contract(db, "c5", "w5-player", fed_id="f1", world_id="w1")
            _add_contract(db, "c6", "w6-injured", fed_id="f1", world_id="w1")
            _add_contract(db, "c7", "w7-expired", fed_id="f1", world_id="w1", status="expired")
            _add_contract(db, "c8", "w1-active", fed_id="f1", world_id="w2")
            db.commit()

            # Unfiltered roster includes duplicates, inactive, null-active, loans, player, injured, other worlds
            all_ids = get_federation_roster_ids(db, "f1")
            assert len(all_ids) == 8
            assert all_ids.count("w1-active") == 3

            # world_id filter excludes w2 contract (ORM entity queries deduplicate by primary key)
            w1_ordered = get_federation_roster(
                db, "f1", world_id="w1", order_by=(GameWrestlerDB.name, GameWrestlerDB.id),
            )
            assert [w.id for w in w1_ordered] == [
                "w5-player", "w2-loan", "w1-active", "w3-inactive", "w4-null-active", "w6-injured",
            ]

            # exclude_inactive keeps is_active=True and is_active=None, drops is_active=False
            booker_roster = get_federation_roster(
                db, "f1", exclude_inactive=True, distinct=True, order_by=(GameWrestlerDB.id,),
            )
            assert [w.id for w in booker_roster] == [
                "w1-active", "w2-loan", "w4-null-active", "w5-player", "w6-injured",
            ]

            # active_only + exclude_loans + popularity desc ordering (rival_service semantics)
            rival_roster = get_federation_roster(
                db, "f1", world_id="w1", active_only=True, exclude_loans=True,
                order_by=(GameWrestlerDB.popularity.desc(), GameWrestlerDB.id),
            )
            assert [w.id for w in rival_roster] == [
                "w5-player", "w1-active", "w6-injured",
            ]

            # incident_service semantics: active_only + exclude_loans + npc_only + exclude_injured + distinct
            incident_roster = get_federation_roster(
                db, "f1", active_only=True, exclude_loans=True, npc_only=True,
                exclude_injured=True, distinct=True, order_by=(GameWrestlerDB.id,),
            )
            assert [w.id for w in incident_roster] == ["w1-active"]

            # get_federation_roster_ids with filters + distinct
            filtered_ids = get_federation_roster_ids(
                db, "f1", world_id="w1", active_only=True, exclude_loans=True,
                distinct=True, order_by=(GameWrestlerDB.id,),
            )
            assert filtered_ids == ["w1-active", "w5-player", "w6-injured"]

            # get_federation_roster_contracts with and without distinct deduplication (merch_service semantics)
            raw_contracts = get_federation_roster_contracts(
                db, "f1", world_id="w1", active_only=True, distinct=False, order_by=(GameWrestlerDB.id,),
            )
            assert [w.id for _, w in raw_contracts] == [
                "w1-active", "w1-active", "w2-loan", "w5-player", "w6-injured",
            ]
            deduped_contracts = get_federation_roster_contracts(
                db, "f1", world_id="w1", active_only=True, distinct=True, order_by=(GameWrestlerDB.id,),
            )
            assert [w.id for _, w in deduped_contracts] == [
                "w1-active", "w2-loan", "w5-player", "w6-injured",
            ]
            assert all(isinstance(c, ContractDB) and isinstance(w, GameWrestlerDB) for c, w in deduped_contracts)
        finally:
            db.close()
            engine.dispose()

    def test_distinct_avoids_sql_distinct_for_postgres_compatibility(self):
        engine, db = _make_session()
        try:
            _seed_world_and_fed(db, world_id="w1", fed_id="f1")
            _add_wrestler(db, "w-a", "Alpha")
            _add_wrestler(db, "w-b", "Beta")
            _add_contract(db, "c1", "w-a", fed_id="f1", world_id="w1")
            _add_contract(db, "c1-dup", "w-a", fed_id="f1", world_id="w1")
            _add_contract(db, "c2", "w-b", fed_id="f1", world_id="w1")
            db.commit()

            statements = []
            event.listen(engine, "before_cursor_execute", lambda conn, cur, stmt, *a: statements.append(stmt))

            roster = get_federation_roster(db, "f1", distinct=True, order_by=(GameWrestlerDB.id,))
            assert [w.id for w in roster] == ["w-a", "w-b"]

            roster_ids = get_federation_roster_ids(db, "f1", distinct=True, order_by=(GameWrestlerDB.id,))
            assert roster_ids == ["w-a", "w-b"]

            assert len(statements) == 2
            assert all("select distinct" not in stmt.lower() for stmt in statements)
        finally:
            db.close()
            engine.dispose()
