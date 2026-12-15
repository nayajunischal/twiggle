"""The API and the worker use the same disposable PostgreSQL database."""

import hashlib
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["RELAY_DB"], connect_timeout=5, row_factory=dict_row)


class MigrationConflict(Exception):
    pass


def migrate():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(4101)")
        db.execute("CREATE TABLE IF NOT EXISTS migrations (version int PRIMARY KEY, digest text NOT NULL)")
        applied = {row["version"]: row["digest"] for row in db.execute("SELECT * FROM migrations")}
        seen = set()
        for path in sorted(Path("migrations").glob("*.sql")):
            version = int(path.name.split("_", 1)[0])
            sql = path.read_bytes()
            digest = hashlib.sha256(sql).hexdigest()
            if version != len(seen) + 1 or applied.get(version, digest) != digest:
                raise MigrationConflict(f"Conflicting migration: {path.name}")
            seen.add(version)
            if version not in applied:
                db.execute(sql.decode())
                db.execute("INSERT INTO migrations VALUES (%s, %s)", (version, digest))
        if not seen or applied.keys() - seen:
            raise MigrationConflict("Missing migration")
        return len(seen)


def tickets():
    with connect() as db:
        return db.execute("SELECT * FROM tickets ORDER BY resolved, urgent DESC, id DESC").fetchall()
