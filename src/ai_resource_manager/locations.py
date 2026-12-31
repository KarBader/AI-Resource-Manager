# SPDX-License-Identifier: GPL-3.0-only
"""Explicit private registrations. No recursive scans or changes to resource roots."""
import os
from pathlib import Path
import stat

from .database import CHECKOUT, DatabaseError, transaction
from .hf_cache import CacheRoots
from .inventory import linked


def directory(path):
    for part in [*reversed(path.parents), path]:
        info = part.lstat()
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise DatabaseError("Expected a directory without links or junctions")
    if not os.access(path, os.R_OK | os.X_OK):
        raise DatabaseError("Directory is not accessible")
    return info


def overlaps(a, b):
    return a == b or a in b.parents or b in a.parents


def validate_root(kind, value, db_path):
    if kind not in ("local", "ollama", "hf") or not str(value).strip():
        raise DatabaseError("Specify local, ollama or hf and a directory")
    root = Path(value).absolute()
    if ".." in root.parts or root == root.parent:
        raise DatabaseError("Choose a specific directory without parent traversal")
    directory(root)
    root = root.resolve(strict=True)
    if overlaps(root, CHECKOUT) or overlaps(root, db_path.parent):
        raise DatabaseError("Keep application and private inventory directories separate")
    if kind == "ollama":
        for name in ("manifests", "blobs"):
            directory(root / name)
    if kind == "hf":
        with os.scandir(root) as items:
            found = any(item.name in CacheRoots() and item.is_dir(follow_symlinks=False)
                        and not linked(item.stat(follow_symlinks=False)) for item in items)
        if not found:
            raise DatabaseError("Expected a Hugging Face hub cache directory")
    return root


def rows(db):
    return list(db.execute("SELECT id, kind, root FROM locations ORDER BY id"))


def record(number, kind, root, details):
    entry = dict(id=number, kind=kind)
    if details:
        entry["root"] = str(root)
    return entry


def list_locations(value, *, details=False):
    # Listing works even when a registered drive is offline.
    with transaction(value) as (db, _):
        entries = [record(*row, details) for row in rows(db)]
    return dict(locations=len(entries), entries=entries)


def register(value, requested, *, dry_run=False, details=False):
    if not requested:
        raise DatabaseError("No storage locations supplied")
    db_path = Path(value).absolute()
    entries = []
    with transaction(value, write=not dry_run, full=True) as (db, _):
        known = rows(db)
        original = len(known)
        for position, (kind, name) in enumerate(requested, 1):
            try:
                root = validate_root(kind, name, db_path)
                for number, previous, existing in known:
                    other = Path(existing)
                    if root == other:
                        if previous != kind:
                            raise DatabaseError("Storage type conflicts with a registration")
                        action = "existing" if number is not None else "already_planned"
                        break
                    if overlaps(root, other):
                        raise DatabaseError("Overlapping registration")
                else:
                    number = None
                    action = "would_add"
                    if not dry_run:
                        cursor = db.execute("INSERT INTO locations(kind,root) VALUES (?,?)",
                                            (kind, str(root)))
                        number = cursor.lastrowid
                        action = "added"
                    known.append((number, kind, str(root)))
                entries.append(dict(action=action, **record(number, kind, root, details)))
            except (OSError, DatabaseError) as exc:
                reason = str(exc) if isinstance(exc, DatabaseError) else type(exc).__name__
                raise DatabaseError(f"Location {position}: {reason}") from exc
    return dict(dry_run=dry_run, before=original, new=len(known) - original,
                locations=original if dry_run else len(known), entries=entries)
