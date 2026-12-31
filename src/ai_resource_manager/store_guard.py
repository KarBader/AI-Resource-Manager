# SPDX-License-Identifier: GPL-3.0-only
"""Require matching post-enrollment observations and stable live metadata."""
from pathlib import Path

from . import volumes
from .database import transaction
from .locations import validate_root


def inspect_protected(value, number, kind, observe):
    if type(number) is not int or number <= 0:
        raise ValueError("Invalid location")
    with transaction(value, full=True) as (db, info):
        if info["schema_version"] != 2:
            raise ValueError("Enrollment required")
        row = db.execute("""
            SELECT l.root,s.id,s.state,p.after_scan FROM locations l
            JOIN scans s ON s.location_id=l.id JOIN volume_pins p ON p.location_id=l.id
            WHERE l.id=? AND l.kind=? ORDER BY s.id DESC LIMIT 1
        """, (number, kind)).fetchone()
        if not row or row[2] != "complete" or row[1] <= row[3]:
            raise ValueError("Protected scan required")
        name, scan = row[:2]
        saved = list(db.execute("""
            SELECT relative_path,size_bytes,modified_ns FROM observations
            WHERE scan_id=? ORDER BY relative_path
        """, (scan,)))
        pins = volumes.pins(db)
        location = (number, kind, name)
        root = Path(name)
        if not root.is_absolute() or validate_root(kind, root, Path(value).absolute()) != root:
            raise ValueError("Invalid root")
        if volumes.check(location, pins)[0] != "match":
            raise ValueError("Storage mismatch")
        first = observe(root)
        if first[0] != saved or observe(root) != first:
            raise ValueError("Changed store")
        if volumes.check(location, pins)[0] != "match":
            raise ValueError("Storage changed")
        return scan, first[1], first[2]
