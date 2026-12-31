# SPDX-License-Identifier: GPL-3.0-only
"""Read-only transfer checks using prior evidence outside the bundle."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from . import bundle_verification, destination, partial_review, recovery
from .schema import require

STORE = Path.home()/".arm-verification"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def store_fd(create=False):
    if create:
        STORE.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(STORE, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise ValueError("Private reference folder required")
    return fd


def record_name(path, identity):
    return digest(canonical([str(path), identity])) + ".json"


def save(view, listing_sizes=None):
    plan = view["plan"]
    path, identity = destination.existing(plan["destination"])
    require(list(identity) == plan["directory_identity"] and digest(canonical(plan)) == view["plan_fingerprint"]
            and path != STORE and STORE not in path.parents and path not in STORE.parents,
            "Review reference location or changed plan")
    record = {k: view[k] for k in ("plan", "plan_fingerprint", "expected_manifest_sha256")}
    if listing_sizes is not None:
        record["listing_sizes"] = listing_sizes
    data = canonical(record)
    require(len(data) <= 1048576, "Reference too large")
    fd = store_fd(True)
    try:
        name = record_name(path, identity)
        try:
            output = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        except FileExistsError:
            require(canonical(load(path, identity)) == data, "Different reference exists")
            return
        with os.fdopen(output, "wb") as stream:
            require(stream.write(data) == len(data), "Short reference write")
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(fd)
    finally:
        os.close(fd)


def read_record(fd, name):
    require(re.fullmatch("[0-9a-f]{64}[.]json", name), "Invalid reference name")
    before = os.stat(name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISREG(before.st_mode), "Expected regular record")
    source = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(source, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(os.path.samestat(before, info) and stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 1048576, "Unsafe record")
        raw = stream.read(1048577)
    require(len(raw) == info.st_size, "Reference changed")
    record = json.loads(raw)
    plan = record["plan"]
    require(canonical(record) == raw and digest(canonical(plan)) == record["plan_fingerprint"]
            and record_name(plan["destination"], plan["directory_identity"]) == name
            and re.fullmatch("[a-f0-9]{64}", record["expected_manifest_sha256"]), "Invalid record")
    return record, info.st_mtime_ns


def load(path, identity):
    fd = store_fd()
    try:
        record, _ = read_record(fd, record_name(path, identity))
    finally:
        os.close(fd)
    plan = record["plan"]
    require(plan["destination"] == str(path) and plan["directory_identity"] == list(identity),
            "Wrong destination")
    return record


def inspect(target, *, verify=False, reference=None):
    require(Path(target).is_absolute(), "Select an absolute path")
    path, identity = destination.existing(target)
    if reference is not None:
        require(digest(canonical(load(path, identity))) == reference, "Saved reference changed")
    state = recovery.inspect(path)
    basic = dict(status=state, contents_verified=False, resume_allowed=False)
    if not verify or state not in ("completed_unverified", "partial_review"):
        return basic
    try:
        record = load(path, identity)
    except FileNotFoundError:
        return dict(basic, status="no_reference")
    if reference is not None:
        require(digest(canonical(record)) == reference, "Reference changed")
    plan = record["plan"]
    if state == "partial_review":
        return estimate_recovery(path, record)
    expected = record["expected_manifest_sha256"]
    pins = {item["path"]: item["sha256"] for item in plan["files"]}
    result = bundle_verification.verify_bundle(path, expected, pins.items())
    require(destination.existing(path) == (path, identity), "Directory changed")
    return result


def estimate_recovery(path, record):
    plan = record["plan"]
    evidence = partial_review.review(path, plan, record["plan_fingerprint"], hash_prefixes=True)
    sizes = {item["path"]: item["size_bytes"] for item in plan["files"]}
    estimated = 0
    for item in evidence["files"]:
        size = sizes[item["path"]]
        if item["state"] == "matched":
            item.update(action="reuse", needed=0)
        elif item["state"] == "short_unverified" and "offset" in item:
            offset = item["offset"]
            item.update(action="range", needed=size-offset, header=f"bytes={offset}-{size-1}")
        else:
            item.update(action="replace", needed=size)
        estimated += item["needed"]
    return dict(evidence, estimated_bytes=estimated, full_bytes=plan["total_bytes"],
                network_requested=False, approved=False)
