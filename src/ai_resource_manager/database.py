# SPDX-License-Identifier: GPL-3.0-only
"""Optional, versioned private inventory. No automatic database discovery."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import uuid

APP_ID = 0x41524D37
VERSION = 1
VOLUME_SQL = """CREATE TABLE volume_pins (
    location_id INTEGER PRIMARY KEY REFERENCES locations(id) ON DELETE RESTRICT,
    device TEXT NOT NULL,
    inode TEXT NOT NULL,
    fsid TEXT NOT NULL,
    after_scan INTEGER NOT NULL CHECK(after_scan >= 0)
)"""
CHECKOUT = Path(__file__).resolve().parents[2]
TABLES = {
    "inventory_meta": """CREATE TABLE inventory_meta (
        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
        inventory_id TEXT NOT NULL UNIQUE,
        created_utc TEXT NOT NULL
    )""",
    "locations": """CREATE TABLE locations (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK(kind IN ('local','ollama','hf')),
        root TEXT NOT NULL UNIQUE CHECK(length(root) > 0)
    )""",
    "scans": """CREATE TABLE scans (
        id INTEGER PRIMARY KEY,
        location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE RESTRICT,
        started_utc TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('complete','partial','unavailable','failed'))
    )""",
    "observations": """CREATE TABLE observations (
        scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE RESTRICT,
        relative_path TEXT NOT NULL CHECK(length(relative_path) > 0),
        size_bytes INTEGER NOT NULL CHECK(typeof(size_bytes) = 'integer' AND size_bytes >= 0),
        modified_ns INTEGER,
        PRIMARY KEY(scan_id, relative_path)
    )""",
}


class DatabaseError(ValueError):
    """A public diagnostic that omits private paths."""


def validate_path(value):
    path = Path(value).absolute()
    if path.suffix.lower() != ".sqlite3" or ".." in path.parts:
        raise DatabaseError("Choose a .sqlite3 file without parent traversal")
    if CHECKOUT in path.parents:
        raise DatabaseError("Choose a private location outside the checkout")
    for ancestor in reversed(path.parents):
        info = ancestor.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise DatabaseError("Choose a directory without links or junctions")
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(str(path) + suffix):
            raise DatabaseError("SQLite sidecar present. Leave files intact and review")
    if os.path.lexists(path):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise DatabaseError("Choose a regular file without links")
    return path


def configure(db):
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA foreign_keys").fetchone() != (1,):
        raise DatabaseError("Foreign key enforcement unavailable")


def create_schema(db):
    configure(db)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"PRAGMA application_id={APP_ID}")
        db.execute(f"PRAGMA user_version={VERSION}")
        for sql in TABLES.values():
            db.execute(sql)
        db.execute("INSERT INTO inventory_meta VALUES (1,?,?)",
                   (str(uuid.uuid4()), datetime.now(timezone.utc).isoformat()))


@contextmanager
def transaction(value, *, write=False, full=False):
    """Validate and use the same connection and transaction for all operations."""
    path = validate_path(value)
    if not os.path.lexists(path):
        raise DatabaseError("Inventory does not exist")
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=2)) as db:
        configure(db)
        if not write:
            db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if db.execute("PRAGMA application_id").fetchone() != (APP_ID,):
            raise DatabaseError("Unrecognized database")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (VERSION, 2):
            raise DatabaseError("Unsupported schema version. No migration attempted")
        schema = TABLES if version == VERSION else dict(TABLES, volume_pins=VOLUME_SQL)
        rows = db.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL")
        if set(rows) != {("table", name, sql) for name, sql in schema.items()}:
            raise DatabaseError("Unexpected database schema")
        meta = db.execute("SELECT * FROM inventory_meta").fetchmany(2)
        if len(meta) != 1 or meta[0][0] != 1:
            raise DatabaseError("Invalid inventory metadata")
        try:
            uid, created = meta[0][1:]
            valid = (str(uuid.UUID(uid)) == uid and
                     datetime.fromisoformat(created).tzinfo is not None)
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid:
            raise DatabaseError("Invalid inventory identity or timestamp")
        result = dict(schema_version=version, tables=len(schema), foreign_keys=True)
        if full:
            if db.execute("PRAGMA integrity_check").fetchmany(2) != [("ok",)]:
                raise DatabaseError("SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise DatabaseError("Foreign key check failed")
            result["integrity"] = "ok"
        for name in ("locations", "scans", "observations"):
            result[name] = db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        yield db, result
        if write:
            db.commit()
        # Closing a connection on any exception discards uncommitted changes.


def inspect(value, *, full=False):
    with transaction(value, full=full) as (_, result):
        return result


def initialize(value):
    path = validate_path(value)
    if os.path.lexists(path):
        return dict(action="existing", **inspect(path, full=True))
    # Build privately beside the destination. Publish without replacing a winner.
    with tempfile.TemporaryDirectory(prefix=".arm-", dir=path.parent) as directory:
        stage = Path(directory) / "new.sqlite3"
        stage.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(stage.as_uri() + "?mode=rw", uri=True)) as db:
            create_schema(db)
        inspect(stage, full=True)
        validate_path(path)
        os.link(stage, path)
    return dict(action="created", **inspect(path, full=True))
