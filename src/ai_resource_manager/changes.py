# SPDX-License-Identifier: GPL-3.0-only
"""Compare saved metadata without opening registered storage."""
from .database import DatabaseError, transaction


def _files(db, scan):
    return {path: (size, stamp) for path, size, stamp in db.execute(
        "SELECT relative_path,size_bytes,modified_ns FROM observations WHERE scan_id=?",
        (scan,))}


def _classify(old, new):
    if old is None:
        return "added"
    if new is None:
        return "missing"
    if old[0] != new[0]:
        return "size_changed"
    if type(old[1]) is not int or type(new[1]) is not int:
        return "timestamp_unknown"
    return "timestamp_changed" if old[1] != new[1] else "unchanged_metadata"


def _compare(db, number, kind, pair, details):
    if pair is None:
        rows = db.execute("SELECT id,state FROM scans WHERE location_id=? "
                          "ORDER BY id DESC LIMIT 2", (number,)).fetchall()[::-1]
    else:
        rows = db.execute("SELECT id,state FROM scans WHERE location_id=? "
                          "AND id IN (?,?) ORDER BY id", (number, *pair)).fetchall()
        if len(rows) != 2:
            raise DatabaseError("Both scans must exist at the selected location")
    entry = dict(location_id=number, kind=kind,
                 from_scan=rows[0][0] if len(rows) == 2 else None,
                 to_scan=rows[-1][0] if rows else None,
                 states=[state for _, state in rows])
    if any(state != "complete" for _, state in rows):
        return dict(entry, status="incomplete_attempt")
    if len(rows) < 2:
        return dict(entry, status="insufficient_history")
    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        pin = db.execute("SELECT after_scan FROM volume_pins WHERE location_id=?",
                         (number,)).fetchone()
        if not pin or rows[0][0] <= pin[0]:
            return dict(entry, status="unverified_identity")
    before, after = (_files(db, scan) for scan, _ in rows)
    counts = dict(added=0, missing=0, size_changed=0, timestamp_changed=0,
                  timestamp_unknown=0, unchanged_metadata=0)
    changes = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        label = _classify(old, new)
        counts[label] += 1
        if details and label != "unchanged_metadata":
            changes.append(dict(path=path, change=label,
                                before_bytes=old and old[0], after_bytes=new and new[0]))
    if details:
        entry["details"] = changes
    delta = sum(v[0] for v in after.values()) - sum(v[0] for v in before.values())
    return dict(entry, status="compared", byte_delta=delta, **counts)


def changes(value, location_id=None, *, from_scan=None, to_scan=None, details=False):
    pair = None
    if from_scan is not None or to_scan is not None:
        if (location_id is None or type(from_scan) is not int or type(to_scan) is not int
                or not 0 < from_scan < to_scan):
            raise DatabaseError("Select one location and two increasing positive scan IDs")
        pair = (from_scan, to_scan)
    with transaction(value) as (db, _):
        roots = db.execute("SELECT id,kind FROM locations WHERE ? IS NULL OR id=? ORDER BY id",
                           (location_id, location_id)).fetchall()
        if location_id is not None and not roots:
            raise DatabaseError("No matching registered location")
        entries = [_compare(db, n, k, pair, details) for n, k in roots]
    compared = [e for e in entries if e["status"] == "compared"]
    return dict(locations=len(entries), compared=len(compared),
                insufficient_history=sum(e["status"] == "insufficient_history" for e in entries),
                incomplete_attempt=sum(e["status"] == "incomplete_attempt" for e in entries),
                unverified_identity=sum(e["status"] == "unverified_identity" for e in entries),
                review=any(e["status"] in ("incomplete_attempt", "unverified_identity") or e.get("timestamp_unknown")
                           for e in entries), entries=entries)
