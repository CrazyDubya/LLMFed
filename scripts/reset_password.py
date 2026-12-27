#!/usr/bin/env python3
"""Let somebody who forgot their password pick a new one. For the person who runs the server.

    python scripts/reset_password.py sam
    python scripts/reset_password.py sam --site https://game.example.com
    docker compose exec api python scripts/reset_password.py sam

Prints a code, or with ``--site`` a link, that works once and runs out after a day. Give it only
to the person the account belongs to: whoever has it can pick the password. Nothing changes until
they do. It has to run with the server's own JWT_SECRET_KEY and DATABASE_URL.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, or_  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402


def reset_code(db: Session, who: str) -> str:
    from api_gateway.security import create_reset_code
    from models.game_models import UserDB

    found = db.query(UserDB).filter(
        or_(func.lower(UserDB.username) == who.lower(), func.lower(UserDB.email) == who.lower())).all()
    exact = [u for u in found if who in (u.username, u.email)]
    people = exact or found
    if len(people) != 1:
        raise SystemExit(f"{'More than one' if people else 'No'} account goes by {who}.")
    if not people[0].is_active:
        raise SystemExit(f"{who}'s account is switched off.")
    return create_reset_code(people[0].id, people[0].password_hash)


def main(argv=None) -> None:
    from agent_service.database import SessionLocal
    from api_gateway.security import RESET_CODE_HOURS

    parser = argparse.ArgumentParser(description="Make a code that lets somebody pick a new password.")
    parser.add_argument("who", help="their username or email")
    parser.add_argument("--site", help="the game's address, to print a link instead of a code")
    args = parser.parse_args(argv)
    with SessionLocal() as db:
        code = reset_code(db, args.who)
    # After the #, so the code never reaches a server's or proxy's log.
    print(f"{args.site.rstrip('/')}/login#reset={code}" if args.site else code)
    print(f"It works once, for {RESET_CODE_HOURS} hours. Give it only to {args.who}.", file=sys.stderr)


if __name__ == "__main__":
    main()
