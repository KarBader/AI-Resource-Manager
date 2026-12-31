# SPDX-License-Identifier: GPL-3.0-only
"""Read-only per-location inventory from the most recent complete scans."""
from .database import DatabaseError, transaction


def current(value, location_id=None):
    # IDs define append order even when the host clock moves backwards.
    # Aggregate observations only after selecting one complete scan per root.
    with transaction(value) as (db, _):
        cursor = db.execute("""
            WITH chosen AS (
                SELECT l.id, l.kind, max(s.id) AS attempt,
                       max(CASE WHEN s.state='complete' THEN s.id END) AS good
                FROM locations l LEFT JOIN scans s ON s.location_id=l.id
                WHERE ? IS NULL OR l.id=?
                GROUP BY l.id, l.kind
            )
            SELECT c.id, c.kind, c.attempt, coalesce(a.state, 'unscanned'),
                   c.good, g.started_utc, count(o.relative_path),
                   coalesce(sum(o.size_bytes),0)
            FROM chosen c
            LEFT JOIN scans a ON a.id=c.attempt
            LEFT JOIN scans g ON g.id=c.good
            LEFT JOIN observations o ON o.scan_id=c.good
            GROUP BY c.id, c.kind, c.attempt, a.state, c.good, g.started_utc
            ORDER BY c.id
        """, (location_id, location_id))
        names = ("location_id", "kind", "attempt_id", "state", "complete_id",
                 "complete_utc", "files", "bytes")
        entries = [dict(zip(names, row)) for row in cursor]
    if location_id is not None and not entries:
        raise DatabaseError("No matching registered location")
    for entry in entries:
        entry["stale"] = (entry["complete_id"] is not None
                          and entry["complete_id"] != entry["attempt_id"])
    fresh = [entry for entry in entries if entry["state"] == "complete"]
    return dict(locations=len(entries), complete=len(fresh),
                stale=sum(e["stale"] for e in entries),
                without_baseline=sum(e["complete_id"] is None for e in entries),
                latest_files=sum(e["files"] for e in fresh),
                latest_bytes=sum(e["bytes"] for e in fresh),
                last_known_files=sum(e["files"] for e in entries),
                last_known_bytes=sum(e["bytes"] for e in entries),
                review=len(fresh) != len(entries), entries=entries)
