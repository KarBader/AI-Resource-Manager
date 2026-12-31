# SPDX-License-Identifier: GPL-3.0-only
"""Append-only metadata observations for explicitly selected registered roots."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import stat

from . import inventory, volumes
from .database import DatabaseError, transaction
from .hf_cache import inspect_cache
from .locations import rows, validate_root
from .ollama_store import inspect_store


def collect_location(location, database):
    number, kind, name = location
    root = Path(name)
    entry = dict(location_id=number, kind=kind, state="failed", files=0, bytes=0)
    files = []

    def collect(rel, item, digest):
        key = rel.as_posix()
        key.encode("utf-8")
        files.append((key, item.st_size, item.st_mtime_ns))

    def observe(handle, rel, info, device):
        if (info.st_dev == device and stat.S_ISREG(info.st_mode)
                and not inventory.linked(info)
                and inventory.classify(rel.name) in ("gguf_files", "safetensors_files")):
            collect(rel, info, None)

    try:
        if not root.is_absolute() or validate_root(kind, root, database) != root:
            return entry, []
        original = inventory.identity(root.lstat())
        if kind == "local":
            summary = inventory.scan(root, observe=observe)["summary"]
            review = any(summary[k] for k in ("errors", "partial", "other_device",
                                             "repeated_directories", "unknown_identity"))
        else:
            reader = inspect_store if kind == "ollama" else inspect_cache
            review = reader(root, collect=collect)["review"]
        if inventory.identity(root.lstat()) != original:
            return entry, []
    except (FileNotFoundError, PermissionError, NotADirectoryError):
        entry["state"] = "unavailable"
        return entry, []
    except (OSError, ValueError, OverflowError):
        return entry, []
    if review:
        entry["state"] = "partial"
        return entry, []
    entry.update(state="complete", files=len(files), bytes=sum(row[1] for row in files))
    return entry, sorted(files)


def scan_registered(value, *, location_id=None, all_locations=False, dry_run=False,
                    expect=None):
    if all_locations == (location_id is not None) or (expect is not None and dry_run):
        raise DatabaseError("Choose one scope and a valid scan mode")
    path = Path(value).absolute()
    with transaction(path, full=True) as (db, _):
        known = rows(db)
        saved = volumes.pins(db)
        selected = [row for row in known if all_locations or row[0] == location_id]
        if not selected:
            raise DatabaseError("No matching registered location")
        identity = db.execute("SELECT inventory_id FROM inventory_meta").fetchone()[0]
        previous = db.execute("SELECT max(id) FROM scans").fetchone()[0]
    # Avoid holding the database lock while inspecting the stores.
    pending = []
    fingerprint = hashlib.sha256()
    for location in selected:
        started = datetime.now(timezone.utc).isoformat()
        guard = volumes.check(location, saved)[0] if saved is not None else "legacy"
        if guard in ("legacy", "match"):
            entry, files = collect_location(location, path)
            if saved is not None:
                guard = volumes.check(location, saved)[0]
        if guard not in ("legacy", "match"):
            entry = dict(location_id=location[0], kind=location[1], state="unavailable",
                         files=0, bytes=0)
            files = []
        entry["volume"] = guard
        for item in ((identity, previous, location, entry), *files):
            fingerprint.update(json.dumps(item, sort_keys=True).encode("ascii") + b"\n")
        pending.append((started, entry, files))
    token = fingerprint.hexdigest()
    review = any(entry["state"] != "complete" for _, entry, _ in pending)
    if expect is not None and (expect != token or review):
        raise DatabaseError("Preview changed or incomplete. No observations saved")
    if not dry_run:
        with transaction(path, write=True, full=True) as (db, _):
            if (rows(db) != known or volumes.pins(db) != saved or
                    db.execute("SELECT inventory_id FROM inventory_meta").fetchone()[0] != identity or
                    db.execute("SELECT max(id) FROM scans").fetchone()[0] != previous):
                raise DatabaseError("Inventory changed during scan. Retry preview")
            if saved is not None and any(
                    entry["state"] == "complete" and volumes.check(row, saved)[0] != "match"
                    for row, (_, entry, _) in zip(selected, pending)):
                raise DatabaseError("Volume changed before save")
            for started, entry, files in pending:
                cursor = db.execute("INSERT INTO scans(location_id,started_utc,state) VALUES(?,?,?)",
                                    (entry["location_id"], started, entry["state"]))
                scan_id = cursor.lastrowid
                db.executemany("INSERT INTO observations VALUES(?,?,?,?)",
                               ((scan_id, *row) for row in files))
                entry["scan_id"] = scan_id
    entries = [entry for _, entry, _ in pending]
    result = dict(dry_run=dry_run, review=review, entries=entries,
                  files=sum(e["files"] for e in entries), bytes=sum(e["bytes"] for e in entries))
    if dry_run:
        result["preview"] = token
    return result


def history(value, location_id=None):
    with transaction(value) as (db, _):
        if location_id is not None and not any(r[0] == location_id for r in rows(db)):
            raise DatabaseError("No matching registered location")
        cursor = db.execute("""
            SELECT s.id, s.location_id, s.started_utc, s.state,
                   count(o.relative_path), coalesce(sum(o.size_bytes),0)
            FROM scans s LEFT JOIN observations o ON o.scan_id=s.id
            WHERE ? IS NULL OR s.location_id=?
            GROUP BY s.id ORDER BY s.id
        """, (location_id, location_id))
        keys = ("scan_id", "location_id", "started_utc", "state", "files", "bytes")
        entries = [dict(zip(keys, row)) for row in cursor]
    return dict(scans=len(entries), entries=entries)
