"""Brings the database to this release: python -m hosted.migrate. Safe to run again, and by two at once: the second waits."""
import json, sys
from pathlib import Path
import psycopg
from psycopg import sql
from .config import address, setting
from .db import Database
from .library import Library

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ROLES = ("deepcut_api", "deepcut_worker")
LOCK = 2


def migrate(url, passwords):
    """passwords: {role: password}. Each file in migrations/ runs once, in the order of its name, whole or not at all."""
    done = []
    with psycopg.connect(url, autocommit=True) as db:
        db.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
        for role in ROLES:
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone(): db.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS").format(sql.Identifier(role)))
            db.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(passwords[role])))
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        db.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY, at timestamptz NOT NULL DEFAULT now())")
        for file in sorted((HERE / "migrations").glob("*.sql")):
            with db.transaction():
                if db.execute("SELECT 1 FROM migrations WHERE name = %s", (file.name,)).fetchone(): continue
                db.execute(file.read_text("utf8"))
                db.execute("INSERT INTO migrations (name) VALUES (%s)", (file.name,))
                done.append(file.name)
    return done


def read(path): return json.loads((ROOT / path).read_text("utf8"))


def fill(url, topics=None, channels=None, seed=ROOT / "data" / "library.json"):
    """The videos that come with Deepcut."""
    database = Database(url, 1)
    database.open()
    try: Library(database, None, topics or read("server/topics.json")).prepare(channels or read("server/channels.json"), seed)
    finally: database.close()


if __name__ == "__main__":
    url = address("OWNER_DATABASE_URL")
    print("Migrated:", ", ".join(migrate(url, {"deepcut_api": setting("API_DB_PASSWORD"), "deepcut_worker": setting("WORKER_DB_PASSWORD")})) or "nothing new", file=sys.stderr)
    fill(url)
