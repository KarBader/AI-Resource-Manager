# SPDX-License-Identifier: GPL-3.0-only
"""Read only explicitly saved plans. Never probe destinations while listing."""
from datetime import datetime
import os
from pathlib import Path
import re

from . import transfer_records as records
from .bundle_verification import planned_layout
from .schema import require


def summarize(record, stamp):
    plan = record["plan"]
    folder = plan["destination"]
    identity = plan["directory_identity"]
    require(isinstance(folder, str) and folder.isprintable() and Path(folder).is_absolute()
            and ".." not in Path(folder).parts and isinstance(identity, list) and len(identity) == 2
            and all(type(x) is int and x >= 0 for x in identity), "Invalid path")
    require(plan["format"] == "arm-plan-v1" and plan["provider"] == "huggingface"
            and re.fullmatch("[0-9a-f]{40}", plan["commit"])
            and re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", plan["repository"]), "Invalid model")
    files = plan["files"]
    pins = {f["path"]: f["sha256"] for f in files}
    planned_layout(files, plan["total_bytes"], pins)
    return dict(saved=datetime.fromtimestamp(stamp/1e9).strftime("%Y-%m-%d %H:%M:%S"),
                stamp=stamp, repository=plan["repository"], revision=plan["commit"],
                folder=folder, size=plan["total_bytes"], files=tuple(pins),
                reference=records.digest(records.canonical(record)),
                manifest=record["expected_manifest_sha256"])


def history():
    try:
        fd = records.store_fd()
    except FileNotFoundError:
        return [], 0, False
    rows, skipped, total = [], 0, 0
    limited = False
    try:
        with os.scandir(fd) as entries:
            for i, item in enumerate(entries):
                if i >= 2000 or total >= 32*1024**2:
                    limited = True
                    break
                if not item.name.endswith(".json"):
                    continue
                try:
                    total += min(item.stat(follow_symlinks=False).st_size, 1048576)
                    rows.append(summarize(*records.read_record(fd, item.name)))
                except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, AttributeError):
                    skipped += 1
    finally:
        os.close(fd)
    rows.sort(key=lambda row: row["stamp"], reverse=True)
    return rows, skipped, limited


def matches(row, query):
    fields = (row["repository"], row["folder"], row["revision"], *row["files"])
    return all(any(word in field.casefold() for field in fields) for word in query.casefold().split())
