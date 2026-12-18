"""
LLMFed CLI — command-line management tool for the wrestling simulation.

Usage:
    llmfed init                          Initialize database
    llmfed promote-user <username>      Grant admin to an existing account
    llmfed world create <name>           Create a new game world
    llmfed world list                    List all worlds
    llmfed world status <world_id>       Show world status
    llmfed world advance <world_id> -d N Advance world by N days
    llmfed fed list <world_id>           List federations in a world
    llmfed fed roster <fed_id>           Show federation roster
    llmfed sim run <world_id> --days N   Run simulation for N days
    llmfed match <match_id>              Print match play-by-play
    llmfed maintenance                   Run data cleanup
    llmfed stats                         Show database statistics
"""

import asyncio
import sys
import os
import gzip
import json
import zlib
from typing import Optional

import typer
from sqlalchemy import func, select
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text

# Ensure project root is importable
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root not in sys.path:
    sys.path.insert(0, _root)

app = typer.Typer(name="llmfed", help="LLMFed wrestling simulation CLI")
console = Console()
error_console = Console(stderr=True)

# Sub-commands
world_app = typer.Typer(help="Manage game worlds")
fed_app = typer.Typer(help="Manage federations")
sim_app = typer.Typer(help="Simulation controls")
snapshot_app = typer.Typer(help="Export/import world snapshots to/from files")
app.add_typer(world_app, name="world")
app.add_typer(fed_app, name="fed")
app.add_typer(sim_app, name="sim")
app.add_typer(snapshot_app, name="snapshot")


def _get_db():
    """Get an async database session."""
    from agent_service.database import AsyncSessionLocal
    return AsyncSessionLocal()


# ---------------------------------------------------------------------------
# Top-level commands
# ---------------------------------------------------------------------------

@app.command()
def init():
    """Initialize the database tables."""
    from agent_service.database import init_db
    asyncio.run(init_db())
    console.print("[green]Database initialized successfully.[/green]")


@app.command()
def promote_user(username: str = typer.Argument(..., help="Existing account username")):
    """Grant the admin role to an existing account."""
    from game_service.auth_service import promote_user_to_admin

    async def _run():
        async with _get_db() as db:
            try:
                await promote_user_to_admin(db, username)
            except ValueError as e:
                error_console.print(f"Error: {e}", style="red", markup=False)
                raise typer.Exit(1)

    asyncio.run(_run())
    console.print(f"{username} is now an admin.", style="green", markup=False)


@app.command()
def stats():
    """Show database table statistics."""
    from game_service.maintenance_service import get_table_stats

    async def _run():
        async with _get_db() as db:
            return await get_table_stats(db)

    data = asyncio.run(_run())
    table = Table(title="Database Statistics")
    table.add_column("Table", style="cyan")
    table.add_column("Row Count", justify="right", style="green")
    for name, count in sorted(data.items()):
        table.add_row(name, str(count))
    console.print(table)


@app.command()
def maintenance(
    narrative_retention: int = typer.Option(10000, help="Max narrative logs to keep"),
    request_retention: int = typer.Option(5000, help="Max engine requests to keep"),
):
    """Run data lifecycle maintenance (prune old logs, credit tag partners with stored wins)."""
    from game_service.maintenance_service import run_full_maintenance

    async def _run():
        async with _get_db() as db:
            return await run_full_maintenance(db, narrative_retention, request_retention)

    results = asyncio.run(_run())
    for key, value in results.items():
        console.print(f"  {key}: {value}")
    console.print("[green]Maintenance complete.[/green]")


# ---------------------------------------------------------------------------
# World commands
# ---------------------------------------------------------------------------

@world_app.command("create")
def world_create(name: str = typer.Argument(..., help="World name")):
    """Create a new game world."""
    from game_service.world_service import create_world

    async def _run():
        async with _get_db() as db:
            try:
                world = await create_world(db, name)
                body = Text.assemble(
                    ("World created!", "green"),
                    "\n"
                    f"ID: {world.id}\n"
                    f"Name: {world.name}\n"
                    f"Game date: {world.current_game_date}",
                )
                console.print(Panel(body, title="New World"))
            except Exception as e:
                error_console.print(f"Error: {e}", style="red", markup=False)
                raise typer.Exit(1)

    asyncio.run(_run())


@world_app.command("list")
def world_list():
    """List all game worlds."""
    from models.game_models import WorldDB

    async def _run():
        async with _get_db() as db:
            return list((await db.scalars(select(WorldDB))).all())

    worlds = asyncio.run(_run())
    if not worlds:
        console.print("[yellow]No worlds found. Use 'llmfed world create <name>'.[/yellow]")
        return
    table = Table(title="Game Worlds")
    table.add_column("ID", style="cyan", no_wrap=True, overflow="ignore")
    table.add_column("Name", style="white")
    table.add_column("Game Date", style="green")
    table.add_column("Tick", justify="right")
    table.add_column("Active", justify="center")
    for w in worlds:
        table.add_row(
            str(w.id),
            Text(w.name),
            getattr(w, "current_game_date", "?"),
            str(getattr(w, "current_tick", 0)),
            "Y" if getattr(w, "is_active", True) else "N",
        )
    console.print(table)


@world_app.command("status")
def world_status(world_id: str = typer.Argument(..., help="World ID")):
    """Show detailed status of a game world."""
    from models.game_models import WorldDB, GameFederationDB, GameWrestlerDB

    async def _run():
        async with _get_db() as db:
            world = await db.get(WorldDB, world_id)
            if not world:
                error_console.print(f"World '{world_id}' not found.", style="red", markup=False)
                raise typer.Exit(1)

            fed_count = await db.scalar(
                select(func.count()).select_from(GameFederationDB).where(
                    GameFederationDB.world_id == world_id
                )
            ) or 0
            wrestler_count = await db.scalar(
                select(func.count()).select_from(GameWrestlerDB).where(
                    GameWrestlerDB.world_id == world_id
                )
            ) or 0
            return world, fed_count, wrestler_count

    world, fed_count, wrestler_count = asyncio.run(_run())
    console.print(Panel(
        Text(
            f"Name: {world.name}\n"
            f"Game Date: {getattr(world, 'current_game_date', '?')}\n"
            f"Tick: {getattr(world, 'current_tick', 0)}\n"
            f"Seed: {(world.world_config or {}).get('seed', 'none')}\n"
            f"Federations: {fed_count}\n"
            f"Wrestlers: {wrestler_count}\n"
            f"Active: {getattr(world, 'is_active', True)}",
        ),
        title=Text(f"World: {world.name}"),
    ))


@world_app.command("advance")
def world_advance(
    world_id: str = typer.Argument(..., help="World ID"),
    days: int = typer.Option(1, "-d", "--days", min=1, help="Number of days to advance"),
):
    """Advance a world by N game days."""
    from game_service.world_ticker import WorldTicker

    async def _run():
        async with _get_db() as db:
            try:
                ticker = WorldTicker(db, world_id)
                with console.status(f"Advancing {days} day(s)..."):
                    result = await ticker.tick(days)
                    await db.commit()
                return result
            except Exception as e:
                await db.rollback()
                error_console.print(f"[red]Error: {e}[/red]")
                raise typer.Exit(1)

    result = asyncio.run(_run())
    console.print(f"[green]Advanced {days} day(s). New date: {result.get('new_game_date', '?')}[/green]")


@world_app.command("replay")
def world_replay(
    world_id: str = typer.Argument(..., help="World ID"),
    days: Optional[int] = typer.Option(
        None, "-d", "--days", min=0, help="Days to run (default: as many as the world has run)",
    ),
):
    """Replay a seeded world from day one (LLM off) and check it comes out the same."""
    from game_service.replay_service import replay_from_day_one

    async def _run():
        async with _get_db() as db:
            try:
                with console.status("Replaying from day one..."):
                    return await replay_from_day_one(db, world_id, days)
            except ValueError as e:
                await db.rollback()
                error_console.print(str(e), style="red", markup=False)
                raise typer.Exit(1)

    result = asyncio.run(_run())
    console.print(f"Replay world: {result['replay_world_id']} (seed {result['seed']}, {result['days']} days, inactive)",
                  markup=False)
    if not result["compared"]:
        console.print("Not compared.", markup=False)
    elif result["matches"]:
        console.print("[green]Same world: every table matches.[/green]")
    else:
        console.print("Different in: " + ", ".join(result["differences"]), style="yellow", markup=False)
    for note in result["notes"]:
        console.print(note, markup=False)


# ---------------------------------------------------------------------------
# Federation commands
# ---------------------------------------------------------------------------

@fed_app.command("list")
def fed_list(world_id: str = typer.Argument(..., help="World ID")):
    """List federations in a world."""
    from models.game_models import GameFederationDB

    async def _run():
        async with _get_db() as db:
            return list((await db.scalars(
                select(GameFederationDB).where(GameFederationDB.world_id == world_id)
            )).all())

    feds = asyncio.run(_run())
    if not feds:
        console.print("[yellow]No federations in this world.[/yellow]")
        return
    table = Table(title="Federations")
    table.add_column("ID", style="cyan", no_wrap=True, overflow="ignore")
    table.add_column("Name", style="white")
    table.add_column("Prestige", style="green", justify="right")
    table.add_column("Budget", justify="right")
    for f in feds:
        table.add_row(
            str(f.id),
            f.name,
            str(f.prestige),
            f"${f.budget:,.0f}",
        )
    console.print(table)


@fed_app.command("roster")
def fed_roster(federation_id: str = typer.Argument(..., help="Federation ID")):
    """Show a federation's wrestler roster."""
    from models.game_models import GameWrestlerDB, ContractDB

    async def _run():
        async with _get_db() as db:
            contracts = list((await db.scalars(
                select(ContractDB).where(
                    ContractDB.federation_id == federation_id,
                    ContractDB.status == "active",
                )
            )).all())
            if not contracts:
                return []
            wrestler_ids = [c.wrestler_id for c in contracts]
            return list((await db.scalars(
                select(GameWrestlerDB).where(GameWrestlerDB.id.in_(wrestler_ids))
            )).all())

    wrestlers = asyncio.run(_run())
    if not wrestlers:
        console.print("[yellow]No active contracts for this federation.[/yellow]")
        return
    table = Table(title="Roster")
    table.add_column("Name", style="white")
    table.add_column("Ring Name", style="cyan")
    table.add_column("Alignment", style="yellow")
    table.add_column("Popularity", justify="right", style="green")
    for w in wrestlers:
        table.add_row(
            getattr(w, "real_name", "?"),
            w.name,
            getattr(w, "alignment", "?"),
            str(w.popularity) if w.popularity is not None else "—",
        )
    console.print(table)


# ---------------------------------------------------------------------------
# Simulation commands
# ---------------------------------------------------------------------------

@sim_app.command("run")
def sim_run(
    world_id: str = typer.Argument(..., help="World ID"),
    days: int = typer.Option(1, "--days", "-d", min=1, help="Days to simulate"),
):
    """Run the simulation for N days (alias for world advance)."""
    world_advance(world_id, days)


@sim_app.command("status")
def sim_status(world_id: str = typer.Argument(..., help="World ID")):
    """Show simulation status (alias for world status)."""
    world_status(world_id)


# ---------------------------------------------------------------------------
# Snapshot export/import
#
# File-backed export/import commands for moving checkpoints between databases
# or backing them up on disk — kept on the CLI (not an HTTP route) since they
# take a server-side file path, which isn't safe to accept from a public API.
# ---------------------------------------------------------------------------

@snapshot_app.command("export")
def snapshot_export(
    world_id: str = typer.Argument(..., help="World ID"),
    filepath: str = typer.Argument(..., help="Output file path"),
    description: str = typer.Option("", "--description", "-m", help="Snapshot description"),
):
    """Create a snapshot of a world and write it to a file."""
    from game_service.snapshot_service import create_snapshot, export_snapshot_to_file

    async def _run():
        async with _get_db() as db:
            try:
                snapshot = await create_snapshot(
                    db, world_id=world_id, description=description, snapshot_type="cli_export",
                )
                path = export_snapshot_to_file(snapshot, filepath)
                console.print(f"[green]Snapshot written to {path} ({snapshot['size_bytes']} bytes)[/green]")
            except (ValueError, OSError) as e:
                await db.rollback()
                error_console.print(f"[red]{e}[/red]")
                raise typer.Exit(1)

    asyncio.run(_run())


@snapshot_app.command("import")
def snapshot_import(
    filepath: str = typer.Argument(..., help="Snapshot file path"),
    target_world_id: Optional[str] = typer.Option(
        None, "--target", help="Overwrite this world instead of creating a new one",
    ),
    seed_mode: str = typer.Option(
        "replay", "--seed-mode",
        help="replay: keep the snapshot's seed; alternate: a new seed (--seed or random)",
    ),
    seed: Optional[int] = typer.Option(None, "--seed", help="Seed for --seed-mode alternate"),
):
    """Restore a world from a snapshot file."""
    from game_service.snapshot_service import import_snapshot_from_file, restore_snapshot

    async def _run():
        async with _get_db() as db:
            try:
                data = import_snapshot_from_file(filepath)
                result = await restore_snapshot(
                    db, snapshot_data=data,
                    target_world_id=target_world_id,
                    create_new_world=target_world_id is None,
                    seed_mode=seed_mode,
                    seed=seed,
                )
                console.print(f"[green]Restored: {result}[/green]")
            except (EOFError, gzip.BadGzipFile, zlib.error, json.JSONDecodeError, UnicodeError):
                await db.rollback()
                error_console.print(f"Invalid or truncated snapshot: {filepath}", style="red", markup=False)
                raise typer.Exit(1)
            except (ValueError, OSError) as e:
                await db.rollback()
                error_console.print(f"[red]{e}[/red]")
                raise typer.Exit(1)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Match replay
# ---------------------------------------------------------------------------

@app.command("match")
def match_replay(match_id: str = typer.Argument(..., help="Match ID")):
    """Replay a match spot-by-spot."""
    from models.show_models import MatchDB, MatchEventDB

    async def _run():
        async with _get_db() as db:
            match = await db.get(MatchDB, match_id)
            if not match:
                error_console.print(f"Match '{match_id}' not found.", style="red", markup=False)
                raise typer.Exit(1)

            events = list((await db.scalars(
                select(MatchEventDB)
                .where(MatchEventDB.match_id == match_id)
                .order_by(MatchEventDB.tick, MatchEventDB.id)
            )).all())
            return match, events

    match, events = asyncio.run(_run())
    console.print(Panel(
        f"Type: {match.match_type}\n"
        f"Stipulation: {match.stipulation or 'Standard'}\n"
        f"Rating: {match.match_rating or '?'} stars\n"
        f"Winner: {match.winner_id or 'N/A'}\n"
        f"Finish: {match.finish_type or '?'} — {match.finish_description or ''}",
        title="Match Details",
    ))

    if events:
        console.print("\n[bold]Play-by-Play:[/bold]")
        for ev in events:
            console.print(f"  [{ev.tick:3d}] {ev.description}")


if __name__ == "__main__":
    app()
