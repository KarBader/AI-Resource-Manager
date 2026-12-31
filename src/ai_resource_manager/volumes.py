# SPDX-License-Identifier: GPL-3.0-only
"""Private, explicit directory and filesystem identity checks."""
import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from .database import DatabaseError, VOLUME_SQL, transaction
from .locations import directory, rows


def linux_uuid(root, device):
    """Use a verified local ext4 mount when findmnt provides a UUID."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        data = subprocess.check_output(
            ["/usr/bin/findmnt", "-rn", "-o", "FSTYPE,MAJ:MIN,UUID", "-T", str(root)],
            stderr=subprocess.DEVNULL, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = data.splitlines()
    if len(lines) != 1:
        raise DatabaseError("Ambiguous mount")
    fields = lines[0].split()
    if not fields or fields[0] != b"ext4":
        return None
    expected = f"{os.major(device)}:{os.minor(device)}".encode()
    if len(fields) not in (2, 3) or fields[1] != expected:
        raise DatabaseError("Mount device changed")
    if len(fields) == 2:
        return None
    value = uuid.UUID(fields[2].decode("ascii"))
    if not value.int:
        raise DatabaseError("Empty UUID")
    return "ext4:" + str(value)


def probe(name, *, legacy=False):
    root = Path(name)
    if not root.is_absolute() or ".." in root.parts or root == root.parent:
        raise DatabaseError("Invalid root")
    info = directory(root)
    fsid = getattr(os.statvfs(root), "f_fsid", None) if hasattr(os, "statvfs") else None
    if not legacy:
        fsid = linux_uuid(root, info.st_dev) or fsid
    again = directory(root)
    if not info.st_ino or not info.st_dev or not os.path.samestat(info, again):
        raise DatabaseError("Unstable or unknown identity")
    return str(info.st_dev), str(info.st_ino), str(fsid or "")


def pins(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return None
    return {i: (device, inode, fsid) for i, device, inode, fsid in db.execute(
        "SELECT location_id,device,inode,fsid FROM volume_pins")}


def check(location, saved):
    number, _, name = location
    try:
        previous = saved.get(number)
        stable = previous is not None and str(previous[2]).startswith("ext4:")
        current = probe(name, legacy=True) if previous and not stable else probe(name)
    except (OSError, ValueError, OverflowError):
        return "unavailable", None
    if number not in saved:
        return "unbound", current
    if stable and not current[2].startswith("ext4:"):
        return "unavailable", None
    same = current[1:] == previous[1:] if stable else current == previous
    return ("match" if same else "mismatch"), current


def volumes(value, *, expect=None):
    with transaction(value, write=expect is not None, full=True) as (db, _):
        known = rows(db)
        saved = pins(db)
        uid = db.execute("SELECT inventory_id FROM inventory_meta").fetchone()[0]
        last = db.execute("SELECT coalesce(max(id),0) FROM scans").fetchone()[0]
        checks = [check(row, saved or {}) for row in known]
        entries = [dict(location_id=i, kind=k, status=status)
                   for (i, k, _), (status, _) in zip(known, checks)]
        review = any(status in ("unavailable", "mismatch") for status, _ in checks)
        pending = [(row, identity) for row, (status, identity) in zip(known, checks)
                   if status == "unbound"]
        result = dict(locations=len(known), protected=saved is not None,
                      pending=len(pending), review=review, entries=entries)
        token = None
        if pending and not review:
            payload = [uid, last, known, saved, checks]
            token = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if expect is None:
            return dict(result, preview=token)
        if token != expect or not token:
            raise DatabaseError("Invalid or changed identity preview")
        if saved is None:
            db.execute(VOLUME_SQL)
            db.execute("PRAGMA user_version=2")
        for (number, _, _), identity in pending:
            db.execute("INSERT INTO volume_pins VALUES(?,?,?,?,?)", (number, *identity, last))
        bound = pins(db)
        if any(check(row, bound)[0] != "match" for row in known):
            raise DatabaseError("Identity changed during enrollment")
        for entry in entries:
            entry["status"] = "match"
        return dict(result, protected=True, pending=0, enrolled=len(pending))
