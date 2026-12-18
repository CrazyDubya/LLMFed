"""Tests for the CLI management tool."""

import asyncio
import os

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Typer's rich-based --help renderer force-enables terminal colors whenever
# GITHUB_ACTIONS is set (true on every GitHub Actions runner), regardless of
# whether stdout is a real TTY. With color on, its option-name highlighter
# wraps each hyphen-separated segment of an option in its own ANSI escape
# span (e.g. "--narrative-retention" becomes several separately-colored
# pieces), which breaks a plain substring check for the option name even
# though nothing wrapped or changed visually. `_TYPER_FORCE_DISABLE_TERMINAL`
# is Typer's own documented escape hatch for exactly this. It's read once at
# import time by typer.rich_utils, so it must be set before typer (and
# anything importing it, like cli.main) is first imported.
os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"

from typer.testing import CliRunner  # noqa: E402
from cli.main import app  # noqa: E402

runner = CliRunner()


def _make_cli_engine(db_path):
    return create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)


def test_init_upgrades_existing_local_show_table(monkeypatch, tmp_path):
    from agent_service import database
    from cli import main as cli_main
    from models.db_models import Base
    from models.game_models import GameFederationDB, ShowDB, WorldDB

    engine = _make_cli_engine(tmp_path / "old.db")
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(cli_main, "_get_db", sessions)

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions.begin() as db:
            db.add(WorldDB(id="world", name="Existing World", current_game_date="2026-01-01"))
            db.add(GameFederationDB(id="fed", world_id="world", name="Existing Fed", is_npc=False))
            db.add(ShowDB(id="blank", world_id="world", federation_id="fed",
                          name="Blank Card", game_date="2026-01-02"))
        async with engine.begin() as conn:
            await conn.exec_driver_sql("ALTER TABLE shows DROP COLUMN is_canceled")

    async def _verify():
        async with sessions() as db:
            show = await db.get(ShowDB, "blank")
            assert show.is_canceled
            assert show.gate_revenue == 0
        await engine.dispose()

    asyncio.run(_setup())
    for _ in range(2):
        result = runner.invoke(app, ["init"])
        assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["world", "advance", "world"])
    assert result.exit_code == 0, result.output
    asyncio.run(_verify())


@pytest.fixture
def user_db(monkeypatch, tmp_path):
    from models.db_models import Base
    from models.game_models import UserDB
    import cli.main as cli_main

    engine = _make_cli_engine(tmp_path / "users.db")
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with session_factory.begin() as db:
            for username in ("operator", "player"):
                db.add(UserDB(username=username, email=f"{username}@example.test", password_hash="unused"))

    asyncio.run(_setup())
    monkeypatch.setattr(cli_main, "_get_db", session_factory)
    yield session_factory
    asyncio.run(engine.dispose())


def test_promote_user_grants_admin_only_to_named_account(user_db):
    from models.game_models import UserDB

    result = runner.invoke(app, ["promote-user", "operator"])

    assert result.exit_code == 0, result.output
    assert "operator is now an admin." in result.stdout

    async def _check():
        async with user_db() as db:
            return dict(list((await db.execute(select(UserDB.username, UserDB.role))).all()))

    assert asyncio.run(_check()) == {
        "operator": "admin",
        "player": "player",
    }


def test_promote_user_rejects_unknown_account(user_db):
    from models.game_models import UserDB

    result = runner.invoke(app, ["promote-user", "unknown"])

    assert result.exit_code == 1, result.output
    assert "User not found" in result.stderr

    async def _check():
        async with user_db() as db:
            return (await db.scalar(select(func.count()).select_from(UserDB).where(UserDB.role == "admin")) or 0)

    assert asyncio.run(_check()) == 0


@pytest.fixture
def replay_db(monkeypatch, tmp_path):
    from models.db_models import Base
    from models.game_models import WorldDB
    from models.show_models import MatchDB
    import cli.main as cli_main

    engine = _make_cli_engine(tmp_path / "replay.db")
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with session_factory() as db:
            db.add(WorldDB(id="replay-world", name="Replay World"))
            db.add(MatchDB(id="replay-match", world_id="replay-world"))
            await db.commit()

    asyncio.run(_setup())
    monkeypatch.setattr(cli_main, "_get_db", session_factory)
    yield session_factory
    asyncio.run(engine.dispose())


class TestMatchReplay:
    def test_events_in_tick_and_id_order(self, replay_db):
        from models.show_models import MatchEventDB

        async def _seed():
            async with replay_db() as db:
                db.add_all([
                    MatchEventDB(id=3, match_id="replay-match", tick=8,
                                 event_type="finish", description="Winning pinfall."),
                    MatchEventDB(id=2, match_id="replay-match", tick=2,
                                 event_type="move", description="Follow-up suplex."),
                    MatchEventDB(id=1, match_id="replay-match", tick=2,
                                 event_type="move", description="Opening lockup."),
                ])
                await db.commit()

        asyncio.run(_seed())
        result = runner.invoke(app, ["match", "replay-match"])

        assert result.exit_code == 0
        assert "Play-by-Play:" in result.stdout
        assert "[  2] Opening lockup." in result.stdout
        assert "[  2] Follow-up suplex." in result.stdout
        assert "[  8] Winning pinfall." in result.stdout
        assert result.stdout.index("Opening lockup.") < result.stdout.index("Follow-up suplex.")
        assert result.stdout.index("Follow-up suplex.") < result.stdout.index("Winning pinfall.")

    def test_no_events(self, replay_db):
        result = runner.invoke(app, ["match", "replay-match"])

        assert result.exit_code == 0
        assert "Match Details" in result.stdout
        assert "Play-by-Play:" not in result.stdout

    def test_missing_match(self, replay_db):
        result = runner.invoke(app, ["match", "missing-match"])

        assert result.exit_code == 1, result.output
        assert "Match 'missing-match' not found." in result.stderr
        assert not result.stdout

    def test_query_error_is_not_hidden(self, replay_db, monkeypatch):
        from sqlalchemy.exc import OperationalError

        async def fail_query(self, *args, **kwargs):
            raise OperationalError("SELECT match_events", {}, RuntimeError("query failed"))

        monkeypatch.setattr(AsyncSession, "scalars", fail_query)

        result = runner.invoke(app, ["match", "replay-match"])

        assert result.exit_code != 0
        assert isinstance(result.exception, OperationalError)
        assert "No detailed play-by-play available." not in result.stdout


class TestFedRoster:
    def test_shows_wrestler_popularity(self, monkeypatch, tmp_path):
        from models.db_models import Base
        from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB
        import cli.main as cli_main

        engine = _make_cli_engine(tmp_path / "roster.db")
        session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

        async def _seed():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with session_factory() as db:
                world = WorldDB(name="Test World")
                federation = GameFederationDB(id="fed-1", world=world, name="Apex Wrestling")
                wrestler = GameWrestlerDB(
                    world=world, name="Rook", real_name="Casey Vale", alignment="face", popularity=73,
                )
                db.add_all([federation, wrestler])
                await db.flush()
                db.add(ContractDB(
                    world_id=world.id, federation=federation, wrestler=wrestler, start_date="2026-01-01",
                ))
                await db.commit()

        asyncio.run(_seed())
        monkeypatch.setattr(cli_main, "_get_db", session_factory)

        result = runner.invoke(app, ["fed", "roster", "fed-1"], env={"COLUMNS": "100"})
        asyncio.run(engine.dispose())

        assert result.exit_code == 0
        assert "Popularity" in result.stdout
        assert "Overall" not in result.stdout
        row = next(line for line in result.stdout.splitlines() if "Rook" in line)
        assert [cell.strip() for cell in row.split("│")[1:-1]] == ["Casey Vale", "Rook", "face", "73"]


class TestCLIExitCodes:
    def test_create_world_before_init(self, monkeypatch, tmp_path):
        import cli.main as cli_main

        engine = _make_cli_engine(tmp_path / "empty.db")
        monkeypatch.setattr(cli_main, "_get_db", async_sessionmaker(bind=engine, expire_on_commit=False))
        try:
            result = runner.invoke(app, ["world", "create", "Test World"])
        finally:
            asyncio.run(engine.dispose())

        assert result.exit_code == 1, result.output
        assert "Error: (sqlite3.OperationalError) no such table: worlds" in result.stderr
        assert not result.stdout

    def test_create_world_prints_name_literally(self, replay_db):
        name = "Bad [/red] name"
        result = runner.invoke(app, ["world", "create", name])

        assert result.exit_code == 0, result.output
        assert f"Name: {name}" in result.stdout
        assert not result.stderr

    @pytest.mark.parametrize("name", ["ScoutEvidence\\", "ScoutEvidence [/bold]\\"], ids=["plain", "markup"])
    def test_create_world_prints_trailing_backslash_literally(self, replay_db, name):
        result = runner.invoke(app, ["world", "create", name], env={"COLUMNS": "80"})

        assert result.exit_code == 0, result.output
        assert result.stdout.count(f"Name: {name} ") == 1, result.stdout
        assert not result.stderr

    @pytest.mark.parametrize("args", [["list"], ["status", "markup-world"]], ids=["list", "status"])
    @pytest.mark.parametrize("name", ["API name [/house]", "API name [/house] \\"], ids=["markup", "backslash"])
    def test_world_reads_print_name_literally(self, replay_db, monkeypatch, args, name):
        from models.game_models import WorldDB

        async def _seed():
            async with replay_db() as db:
                db.add(WorldDB(id="markup-world", name=name))
                await db.commit()

        asyncio.run(_seed())
        monkeypatch.setenv("COLUMNS", "100")

        result = runner.invoke(app, ["world", *args])

        assert result.exit_code == 0, result.exception
        if args[0] == "status":
            assert result.stdout.count(f"World: {name} ") == 1
            assert result.stdout.count(f"Name: {name} ") == 1
        else:
            assert result.stdout.count(f"{name} ") == 1
        assert not result.stderr

    @pytest.mark.parametrize("group", ["world", "sim"])
    def test_status_missing_world(self, replay_db, group):
        result = runner.invoke(app, [group, "status", "missing-world"])

        assert result.exit_code == 1, result.output
        assert "World 'missing-world' not found." in result.stderr
        assert not result.stdout

    def test_advance_missing_world(self, replay_db):
        result = runner.invoke(app, ["world", "advance", "missing-world"])

        assert result.exit_code == 1
        assert "not found" in result.stderr

    def test_import_missing_file(self, replay_db, tmp_path):
        result = runner.invoke(app, ["snapshot", "import", str(tmp_path / "missing.json")])

        assert result.exit_code == 1
        assert "No such file" in result.stderr

    @pytest.mark.parametrize("damage", ["truncated", "empty", "header", "checksum", "deflate"])
    def test_import_invalid_snapshot(self, replay_db, tmp_path, monkeypatch, damage):
        from unittest.mock import Mock
        import cli.main as cli_main
        from game_service.snapshot_service import create_snapshot
        from models.game_models import WorldDB

        async def _snap():
            async with replay_db() as db:
                return (await create_snapshot(db, world_id="replay-world"))["data"]

        data = asyncio.run(_snap())
        damaged = {
            "truncated": data[:20],
            "empty": b"",
            "header": b"not gzip",
            "checksum": data[:-8] + bytes([data[-8] ^ 255]) + data[-7:],
            "deflate": data[:10] + b"\x07" + data[11:],
        }
        path = tmp_path / "bad.gz"
        path.write_bytes(damaged[damage])
        db = replay_db()
        rollback = Mock(wraps=db.rollback)
        monkeypatch.setattr(db, "rollback", rollback)
        monkeypatch.setattr(cli_main, "_get_db", lambda: db)

        result = runner.invoke(app, ["snapshot", "import", str(path)], env={"COLUMNS": "240"})

        assert result.exit_code == 1
        assert f"Invalid or truncated snapshot: {path}" in result.stderr
        assert result.stdout == ""
        rollback.assert_called_once_with()

        async def _count():
            async with replay_db() as check:
                return (await check.scalar(select(func.count()).select_from(WorldDB)) or 0)

        assert asyncio.run(_count()) == 1

    def test_import_valid_snapshot(self, replay_db, tmp_path):
        from game_service.snapshot_service import create_snapshot
        from models.game_models import WorldDB

        async def _snap():
            async with replay_db() as db:
                return (await create_snapshot(db, world_id="replay-world"))["data"]

        data = asyncio.run(_snap())
        path = tmp_path / "valid.gz"
        path.write_bytes(data)

        result = runner.invoke(app, ["snapshot", "import", str(path)])

        assert result.exit_code == 0
        assert "Restored:" in result.stdout

        async def _count():
            async with replay_db() as db:
                return (await db.scalar(select(func.count()).select_from(WorldDB)) or 0)

        assert asyncio.run(_count()) == 2

    def test_import_overwrite_preserves_player_links(self, replay_db, tmp_path):
        from sqlalchemy import text
        from game_service.snapshot_service import create_snapshot
        from models.game_models import UserDB, PlayerDB, GameFederationDB

        async def _seed_and_snap():
            async with replay_db() as db:
                fed = GameFederationDB(world_id="replay-world", name="CLI Fed", short_name="CF")
                user = UserDB(email="cli@example.com", username="cli_promoter", password_hash="unused")
                db.add_all([fed, user])
                await db.flush()
                player = PlayerDB(
                    user_id=user.id, world_id="replay-world", player_type="promoter", federation_id=fed.id,
                )
                db.add(player)
                await db.commit()
                data = (await create_snapshot(db, world_id="replay-world"))["data"]
                return fed.id, player.id, data

        old_fed_id, player_id, data = asyncio.run(_seed_and_snap())
        path = tmp_path / "backup.gz"
        path.write_bytes(data)

        async def _verify():
            async with replay_db() as db:
                assert (await db.execute(text("PRAGMA foreign_key_check"))).fetchall() == []
                restored_fed = (await db.scalars(select(GameFederationDB).filter_by(world_id="replay-world"))).one()
                restored_player = await db.get(PlayerDB, player_id)
                assert restored_fed.id == old_fed_id
                assert restored_player.federation_id == restored_fed.id

        for _ in range(2):
            result = runner.invoke(app, ["snapshot", "import", str(path), "--target", "replay-world"])
            assert result.exit_code == 0
            assert "Restored:" in result.stdout
            asyncio.run(_verify())

    def test_export_missing_world(self, replay_db, tmp_path):
        result = runner.invoke(app, [
            "snapshot", "export", "missing-world", str(tmp_path / "snapshot.json"),
        ])

        assert result.exit_code == 1
        assert "not found" in result.stderr

    @pytest.mark.parametrize("command", [["world", "advance"], ["sim", "run"]])
    @pytest.mark.parametrize("days", ["0", "-3"])
    def test_nonpositive_days_rejected(self, replay_db, monkeypatch, command, days):
        from unittest.mock import Mock
        from game_service.world_ticker import WorldTicker

        tick = Mock(return_value={})
        monkeypatch.setattr(WorldTicker, "tick", tick)

        result = runner.invoke(app, [*command, "replay-world", "--days", days])

        assert result.exit_code == 2
        assert "Invalid value" in result.stderr
        tick.assert_not_called()

    @pytest.mark.parametrize("command", [["world", "advance"], ["sim", "run"]])
    def test_positive_days_advance(self, replay_db, command):
        from models.game_models import WorldDB

        async def _get_tick():
            async with replay_db() as db:
                return (await db.get(WorldDB, "replay-world")).current_tick

        previous_tick = asyncio.run(_get_tick())

        result = runner.invoke(app, [*command, "replay-world", "--days", "2"])

        assert result.exit_code == 0
        assert "Advanced 2 day(s)" in result.stdout
        assert asyncio.run(_get_tick()) == previous_tick + 2


class TestCLIBasics:
    def test_help(self):
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "LLMFed" in result.stdout or "llmfed" in result.stdout

    def test_world_help(self):
        result = runner.invoke(app, ["world", "--help"])
        assert result.exit_code == 0
        assert "create" in result.stdout
        assert "list" in result.stdout

    def test_fed_help(self):
        result = runner.invoke(app, ["fed", "--help"])
        assert result.exit_code == 0
        assert "list" in result.stdout
        assert "roster" in result.stdout

    def test_sim_help(self):
        result = runner.invoke(app, ["sim", "--help"])
        assert result.exit_code == 0
        assert "run" in result.stdout
        assert "status" in result.stdout

    def test_init_command_exists(self):
        # Just verify the command is registered (don't actually run it)
        result = runner.invoke(app, ["init", "--help"])
        assert result.exit_code == 0

    def test_stats_command_exists(self):
        result = runner.invoke(app, ["stats", "--help"])
        assert result.exit_code == 0

    def test_maintenance_command_exists(self):
        result = runner.invoke(app, ["maintenance", "--help"])
        assert result.exit_code == 0
        assert "narrative-retention" in result.stdout

    def test_match_command_exists(self):
        result = runner.invoke(app, ["match", "--help"])
        assert result.exit_code == 0


class TestFedList:
    def test_shows_federation_budget(self, monkeypatch, tmp_path):
        from models.db_models import Base
        from models.game_models import WorldDB, GameFederationDB
        import cli.main as cli_main

        engine = _make_cli_engine(tmp_path / "fedlist.db")
        session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

        async def _seed():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with session_factory() as db:
                db.add(WorldDB(id="world-1", name="Test World"))
                db.add(GameFederationDB(
                    id="fed-1", world_id="world-1", name="Apex Wrestling",
                    budget=437431.41, prestige=72,
                ))
                await db.commit()

        asyncio.run(_seed())
        monkeypatch.setattr(cli_main, "_get_db", session_factory)

        result = runner.invoke(app, ["fed", "list", "world-1"])
        asyncio.run(engine.dispose())

        assert result.exit_code == 0
        assert "Apex Wrestling" in result.stdout
        assert "$437,431" in result.stdout
        assert "72" in result.stdout
        assert "$0" not in result.stdout
        assert "?" not in result.stdout


def _parse_cli_usage_examples(docstring: str) -> list[str]:
    """Extract every `llmfed ...` command line from the CLI module Usage block."""
    import re

    examples: list[str] = []
    in_usage = False
    for line in docstring.splitlines():
        if line.strip() == "Usage:":
            in_usage = True
            continue
        if in_usage:
            if not line.strip():
                break
            stripped = line.strip()
            assert stripped.startswith("llmfed "), f"Unexpected Usage line: {line!r}"
            rest = stripped[len("llmfed "):]
            parts = re.split(r"\s{2,}", rest, maxsplit=1)
            if len(parts) == 2:
                cmd = parts[0].strip()
            else:
                match = re.match(r"^(.+?)\s+[A-Z][a-z]", rest)
                assert match, f"Could not split command and description: {line!r}"
                cmd = match.group(1).strip()
            assert cmd, f"Empty command in Usage line: {line!r}"
            examples.append(cmd)
    return examples


class TestCLIUsageExamples:
    def test_every_documented_usage_example_runs(self, monkeypatch, tmp_path):
        import shlex
        import agent_service.database as db_module
        import cli.main as cli_main
        from models.db_models import Base
        from models.game_models import (
            ContractDB,
            GameFederationDB,
            GameWrestlerDB,
            UserDB,
            WorldDB,
        )
        from models.show_models import MatchDB, MatchEventDB

        engine = _make_cli_engine(tmp_path / "usage.db")
        session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

        async def _seed():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with session_factory() as db:
                db.add(UserDB(username="operator", email="operator@example.test", password_hash="unused"))
                db.add(WorldDB(id="world-1", name="Demo World"))
                db.add(GameFederationDB(id="fed-1", world_id="world-1", name="Apex Wrestling"))
                db.add(GameWrestlerDB(
                    id="wrestler-1", world_id="world-1", name="Rook", real_name="Casey Vale",
                ))
                await db.flush()
                db.add(ContractDB(
                    world_id="world-1",
                    federation_id="fed-1",
                    wrestler_id="wrestler-1",
                    status="active",
                    start_date="2026-01-01",
                ))
                db.add(MatchDB(id="match-1", world_id="world-1", match_type="singles"))
                db.add(MatchEventDB(
                    id=1, match_id="match-1", tick=1, event_type="move", description="Opening lockup.",
                ))
                await db.commit()

        async def _fake_init_db():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        asyncio.run(_seed())
        monkeypatch.setattr(cli_main, "_get_db", session_factory)
        monkeypatch.setattr(db_module, "init_db", _fake_init_db)

        examples = _parse_cli_usage_examples(cli_main.__doc__ or "")
        assert examples, "No usage examples found in cli.main.__doc__"

        placeholders = {
            "<name>": "Created World",
            "<username>": "operator",
            "<world_id>": "world-1",
            "<fed_id>": "fed-1",
            "<match_id>": "match-1",
            "N": "1",
        }

        try:
            for example in examples:
                tokens = []
                for token in shlex.split(example):
                    if token in placeholders:
                        tokens.append(placeholders[token])
                    else:
                        assert not (token.startswith("<") and token.endswith(">")), (
                            f"Unhandled placeholder {token!r} in usage example {example!r}"
                        )
                        tokens.append(token)

                result = runner.invoke(app, tokens)
                assert result.exit_code == 0, (
                    f"Usage example `llmfed {example}` failed (exit {result.exit_code}): "
                    f"{result.output or result.stderr}"
                )
                assert "Error:" not in result.stdout, (
                    f"Usage example `llmfed {example}` printed an error: {result.stdout}"
                )
                assert "not found" not in result.stdout.lower(), (
                    f"Usage example `llmfed {example}` hit a missing record: {result.stdout}"
                )
        finally:
            asyncio.run(engine.dispose())
