"""Admin commands.

python -m app.cli sync-sources [--file PATH]   add/refresh sources from config/job_sources.yaml
python -m app.cli make-admin EMAIL              give an existing account the admin role
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from app.db.models.user import User, UserRole
from app.db.session import dispose_engine, get_session_factory
from app.services import audit
from app.services.sources import default_sources_file, load_sources_file, sync_sources


async def _sync(path: Path) -> int:
    entries = load_sources_file(path)
    async with get_session_factory()() as db:
        added, updated = await sync_sources(db, entries)
    print(f"{path}: {len(entries)} sources in file, {added} added, {updated} updated")
    return 0


async def _make_admin(email: str) -> int:
    async with get_session_factory()() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            print(f"No account with email {email}. Create it in the app first.", file=sys.stderr)
            return 1
        user.role = UserRole.ADMIN
        await audit.record(
            db, action="user.made_admin", actor="system", user_id=user.id, entity_type="user"
        )
        await db.commit()
    print(f"{email} is now an admin")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_sync = sub.add_parser("sync-sources", help="add/refresh job sources from the config file")
    p_sync.add_argument("--file", type=Path, default=None)
    p_admin = sub.add_parser("make-admin", help="give an account the admin role")
    p_admin.add_argument("email")
    args = parser.parse_args(argv)

    async def run() -> int:
        try:
            if args.command == "sync-sources":
                return await _sync(args.file or default_sources_file())
            return await _make_admin(args.email)
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
