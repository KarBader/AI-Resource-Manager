# SPDX-License-Identifier: GPL-3.0-only
"""Group saved observations conservatively for the desktop."""
import os
from .desktop_data import display
from .listings import SHARD
from .transfer_shards import check_selection
from .destination import preview
from pathlib import Path


def resources(rows):
    buckets = {}
    for row in rows:
        name, kind, location, size, path = row
        match = SHARD.fullmatch(name)
        label = match[1] + match[4] if match else name
        key = (location, path.rpartition("/")[0], label, bool(match))
        buckets.setdefault(key, []).append(row)
    result = []
    for (location, folder, label, numbered), members in buckets.items():
        members.sort(key=lambda r: r[0])
        size = None
        status = "Single file"
        names = [m[0] for m in members]
        try:
            if len(set(names)) != len(names):
                raise ValueError("Duplicate filename")
            check_selection(names)
            if not all(type(r[3]) is int and r[3] > 0 for r in members):
                raise ValueError("Size unknown or zero")
            size = sum(r[3] for r in members)
            if numbered:
                status = f"{len(names)} of {len(names)} shards"
        except ValueError as exc:
            status = "Needs review"
            reason = str(exc)
        lines = ["Location " + location + "    /    " + (folder or "."),
                 "Saved total    " + display(size) + "    ·    Contents unverified"]
        if size is None:
            lines.append("Review    " + reason)
        lines.extend(r[0] + "    ·    " + display(r[3]) for r in members)
        result.append((label, status, location, size, "\n".join(lines)))
    return result


def capacity(path, size, reserve):
    if not Path(path).is_absolute() or type(size) is not int or size <= 0:
        raise ValueError("Choose an absolute path and a known size")
    info = preview(dict(known_declared_bytes=size, unknown_sizes=0), path, reserve)
    if info["status"] != "preview_only":
        return "Blocked    ·    " + info["status"].replace("_", " ")
    with os.scandir(path) as entries:
        occupied = next(entries, None) is not None
    lines = ["Occupied    ·    Choose an empty folder for a future transfer" if occupied
             else "Empty folder    ·    Estimate only",
             "Available now    " + display(info["free_bytes"]),
             "After reserve    " + display(info["available_after_reserve"])]
    if info["known_shortfall_bytes"]:
        lines.append("Short by    " + display(info["known_shortfall_bytes"]))
    else:
        lines.append("Remaining after payload    " + display(info["projected_remaining_bytes"]))
    return "\n".join(lines)
