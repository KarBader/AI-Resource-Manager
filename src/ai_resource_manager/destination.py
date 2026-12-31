# SPDX-License-Identifier: GPL-3.0-only
"""Read-only destination estimates. Never create a directory or test file."""
import os
from pathlib import Path
import shutil
import stat

from .inventory import linked
from .storage_units import storage

CHECKOUT = Path(__file__).resolve().parents[2]


def estimate(free, reserve, known, unknown):
    if any(type(n) is not int or n < 0 for n in (free, reserve, known, unknown)):
        raise ValueError("Expected nonnegative integer counts")
    remaining = free - reserve - known
    status = ("insufficient" if remaining < 0 else
              "unknown_size" if unknown else "declared_bytes_fit")
    return dict(free_bytes=free, reserve_bytes=reserve, capacity=status,
                available_after_reserve=max(0, free - reserve),
                known_shortfall_bytes=max(0, -remaining),
                projected_remaining_bytes=None if unknown else remaining)


def existing(value):
    if not str(value).strip() or not str(value).isprintable():
        raise ValueError("Specify a printable directory path")
    path = Path(value)
    if ".." in path.parts or (path.anchor and not path.is_absolute()):
        raise ValueError("Avoid parent traversal and partially rooted paths")
    path = path.absolute()
    if not str(path).isprintable():
        raise ValueError("Invalid absolute path")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Choose an existing directory without links or junctions")
    return path.resolve(strict=True), (info.st_dev, info.st_ino)


def preview(plan, destination=None, reserve=0, *, protected=()):
    try:
        path, identity = existing(Path.cwd() if destination is None else destination)
        guards = [CHECKOUT, Path.home()/".arm-desktop", Path.home()/".arm-verification"]
        guards.extend(existing(value)[0] for value in protected)
        blocked = path == path.parent or any(
            path == guard or guard in path.parents or path in guard.parents for guard in guards)
        if blocked:
            status = "protected"
        elif not os.access(path, os.W_OK | os.X_OK):
            status = "access_denied"
        else:
            status = "preview_only"
        free = shutil.disk_usage(path).free
        if existing(path) != (path, identity):
            raise ValueError("Directory changed during preview")
    except (OSError, RuntimeError, OverflowError):
        raise ValueError("Cannot inspect destination or protected directory") from None
    return dict(path=str(path), suggested=destination is None, status=status,
                **estimate(free, reserve, plan["known_declared_bytes"], plan["unknown_sizes"]))


def display(data):
    print("Suggested directory" if data["suggested"] else "Selected directory", data["path"])
    print("Directory status", data["status"])
    print("Free bytes", storage(data["free_bytes"]), "| Reserve bytes", storage(data["reserve_bytes"]))
    print("Available bytes after reserve", storage(data["available_after_reserve"]))
    print("Capacity estimate", data["capacity"], "| Shortfall bytes", storage(data["known_shortfall_bytes"]))
    print("Declared projected remaining bytes", storage(data["projected_remaining_bytes"]))


def listing_capacity(destination, summary):
    """Reuse the same free-space reading and reserve as the catalog estimate."""
    result = estimate(destination["free_bytes"], destination["reserve_bytes"],
                      summary["known_bytes"], summary["unknown_sizes"] +
                      summary["incomplete_resources"])
    if result["capacity"] == "declared_bytes_fit":
        result["capacity"] = "listed_bytes_fit"
    return result
