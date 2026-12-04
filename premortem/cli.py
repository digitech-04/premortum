"""Local operator commands. Run from the application checkout."""
import argparse
import sqlite3
from pathlib import Path

from .config import Settings
from .db import Database, execute, one
from .sample import SAMPLES
from .models import blank
from .store import create_project


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage a PreMortem AI installation")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate")
    admin = sub.add_parser("grant-admin")
    admin.add_argument("email")
    seed = sub.add_parser("seed")
    seed.add_argument("email")
    backup = sub.add_parser("backup")
    backup.add_argument("destination")
    args = parser.parse_args()
    settings = Settings.load()
    db = Database(settings.database)
    db.migrate()
    if args.command == "migrate":
        print("SQLite schema version 1 is ready.")
    if args.command == "backup":
        destination = Path(args.destination)
        if destination.exists():
            parser.error("The destination already exists.")
        destination.touch(mode=0o600, exist_ok=False)
        with sqlite3.connect(settings.database) as source, sqlite3.connect(destination) as target:
            source.backup(target)
        print("Backup written.")
    if args.command in {"grant-admin", "seed"}:
        with db.transaction(write=True) as connection:
            account = one(connection, "SELECT id,plan FROM users WHERE email=:email", email=args.email.strip().casefold())
            if not account:
                parser.error("Register this account first.")
            if args.command == "grant-admin":
                execute(connection, "UPDATE users SET role='admin' WHERE id=:id", id=account["id"])
                print("Administrator role granted.")
            else:
                if settings.environment == "production":
                    parser.error("Sample seeding is for development and test only.")
                execute(connection, "UPDATE users SET plan='pro' WHERE id=:id", id=account["id"])
                for sample in SAMPLES:
                    title = f"Sample · {sample['title']}"
                    if not one(connection, "SELECT id FROM projects WHERE user_id=:user AND title=:title", user=account["id"], title=title):
                        create_project(connection, account, {**blank(), **sample, "title": title})
                print("Sample project drafts are ready. The development account now has the Pro allowance.")


if __name__ == "__main__":
    main()
