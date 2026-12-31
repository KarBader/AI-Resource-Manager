# SPDX-License-Identifier: GPL-3.0-only
"""Read-only evidence about interrupted Linux transfers. Never authorize resume."""
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
import re
import stat

from .bundle_verification import planned_layout, stamp
from .destination import existing
from .publication import _dir
from .schema import require


def review(target, plan, trusted_fingerprint, *, hash_prefixes=False):
    raw = json.dumps(plan, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    require(hashlib.sha256(raw).hexdigest() == trusted_fingerprint, "Plan fingerprint mismatch")
    plan = json.loads(raw)
    path, identity = existing(target)
    require(plan["format"] == "arm-plan-v1" and plan["destination"] == str(path)
            and plan["directory_identity"] == list(identity), "Wrong transfer destination")
    pins = {entry["path"]: entry["sha256"] for entry in plan["files"]}
    children, entries = planned_layout(plan["files"], plan["total_bytes"], pins)
    prefixes = {}
    states = {key: "missing" for key in entries}
    with ExitStack() as stack:
        root = stack.enter_context(_dir(None, str(path)))
        fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        info = os.fstat(root)
        require((info.st_dev, info.st_ino) == identity, "Destination changed")
        observed = [(None, str(path), stamp(info))]
        names = os.listdir(root)
        require(len(names) == 1 and re.fullmatch(r"\.arm-[0-9a-f]{32}\.partial", names[0]),
                "Expected exactly one partial")

        def directory(parent, name):
            fd = stack.enter_context(_dir(parent, name))
            observed.append((parent, name, stamp(os.fstat(fd))))
            return fd

        stage = directory(root, names[0])
        require(os.listdir(stage) == ["payload"], "Unexpected partial layout")
        folders = {"": directory(stage, "payload")}
        for folder, allowed in children.items():
            if folder not in folders:
                continue
            parent = folders[folder]
            names = os.listdir(parent)
            require(set(names) <= allowed, "Unexpected partial entries")
            for name in names:
                key = folder + "/" + name if folder else name
                if key in children:
                    folders[key] = directory(parent, name)
                    continue
                item = entries[key]
                before = os.stat(name, dir_fd=parent, follow_symlinks=False)
                require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "Unsafe entry")
                observed.append((parent, name, stamp(before)))
                if before.st_size != item["size_bytes"]:
                    states[key] = "short_unverified" if before.st_size < item["size_bytes"] else "oversized"
                    if not hash_prefixes or not 0 < before.st_size < item["size_bytes"]:
                        continue
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
                    require(stamp(os.fstat(stream.fileno())) == stamp(before), "File changed")
                    remaining = before.st_size
                    digest = hashlib.sha256()
                    while remaining:
                        chunk = stream.read(min(remaining, 1048576))
                        require(chunk, "Short read")
                        digest.update(chunk)
                        remaining -= len(chunk)
                    if before.st_size < item["size_bytes"]:
                        prefixes[key] = dict(offset=before.st_size, prefix_sha256=digest.hexdigest())
                        continue
                    states[key] = "matched" if digest.hexdigest() == pins[key] else "hash_mismatch"
        for parent, name, expected in reversed(observed):
            require(stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected,
                    "Partial changed during inspection")
        require(existing(target) == (path, identity), "Destination changed")
    matched = sum(entries[k]["size_bytes"] for k in states if states[k] == "matched")
    return dict(status="partial_review", resume_allowed=False, contents_verified=False,
                matched_bytes=matched, unverified_planned_bytes=plan["total_bytes"] - matched,
                files=[dict(path=k, state=v, **prefixes.get(k, {})) for k, v in states.items()])
