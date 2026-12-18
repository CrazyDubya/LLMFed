"""Tests for the SQLAlchemy 2.0 AST guard script."""

from scripts.check_sqlalchemy_queries import load_production_packages, scan_source


def test_load_production_packages_reads_pyproject():
    packages = load_production_packages()
    assert packages == [
        "api_gateway",
        "agent_service",
        "cli",
        "core_engine",
        "game_service",
        "llm_abstraction",
        "models",
    ]


def test_load_production_packages_fallback_without_tomllib(monkeypatch):
    import scripts.check_sqlalchemy_queries as guard

    monkeypatch.setattr(guard, "tomllib", None)
    packages = guard.load_production_packages()
    assert packages == [
        "api_gateway",
        "agent_service",
        "cli",
        "core_engine",
        "game_service",
        "llm_abstraction",
        "models",
    ]


def test_scan_source_flags_legacy_query_and_future_import():
    code = (
        "from sqlalchemy.future import select\n"
        "def fetch(db, Model):\n"
        "    return db.query(Model).filter(Model.id == 1).first()\n"
    )
    violations = scan_source(code, filename="example.py")
    assert len(violations) == 2
    kinds = {v.kind for v in violations}
    assert kinds == {"legacy_query", "sqlalchemy_future_import"}


def test_scan_source_allows_sqlalchemy_2_patterns():
    code = (
        "from sqlalchemy import select, update, delete\n"
        "async def fetch(db, Model, pk):\n"
        "    row = await db.get(Model, pk)\n"
        "    res = await db.execute(select(Model).where(Model.id == pk))\n"
        "    return row, res.scalars().all()\n"
    )
    assert scan_source(code, filename="clean.py") == []
