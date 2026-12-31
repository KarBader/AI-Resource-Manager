# SPDX-License-Identifier: GPL-3.0-only
"""Linux publication for synthetic readers and the explicit single-file pilot."""
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
import secrets
import stat
import sys

from . import frozen_plan, staging
from .schema import require


class DurabilityUnknown(OSError):
    """Publication succeeded but the parent directory sync failed."""


def publication_id(frozen):
    return hashlib.sha256(b"arm-offline-bundle-v1/completed/payload\0" + frozen.canonical).hexdigest()


def _rename(fd, name):
    # Linux renameat2 with RENAME_NOREPLACE. Never fall back to replacing rename.
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        raise OSError("renameat2 unavailable")
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(fd, os.fsencode(name), fd, b"completed", 1):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


@contextmanager
def _dir(parent, name, create=False):
    if create:
        os.mkdir(name, 0o700, dir_fd=parent)
    fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _parent(root, path):
    parts = path.split("/")
    current = os.dup(root)
    try:
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=current)
                os.fsync(current)
            except FileExistsError:
                pass
            child = os.open(part, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = child
        yield current, parts[-1]
    finally:
        os.close(current)


def _new(fd, name):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    return os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb", buffering=0)


def _verify(fd, entries):
    names = {}
    for path, item in entries.items():
        head, sep, tail = path.partition("/")
        if sep:
            names.setdefault(head, {})[tail] = item
        else:
            names[head] = item
    require(set(os.listdir(fd)) == set(names), "Unexpected staging contents")
    for name, value in names.items():
        if name not in entries:
            with _dir(fd, name) as child:
                _verify(child, value)
            continue
        raw = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(raw, "rb", buffering=0) as stream:
            info = os.fstat(raw)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and info.st_size == value["size_bytes"], "Staged file changed")
            digest = hashlib.sha256()
            while chunk := stream.read(staging.CHUNK):
                digest.update(chunk)
            require(digest.hexdigest() == value["sha256"], "Staged readback mismatch")
    os.fsync(fd)


def _sync_parent(fd):
    os.fsync(fd)


def publish_simulated(*, approval, open_source, progress=None, **inputs):
    """Publish a single synthetic bundle. Never trust a serialized plan."""
    require(sys.platform == "linux", "Requires Linux no-replace publication")
    frozen = frozen_plan.build(**inputs)
    require(type(approval) is str and approval == publication_id(frozen),
            "Separate offline publication approval required")
    return _publish(frozen, approval, open_source, progress, simulated=True)


def _publish(frozen, approval, open_source, progress, *, simulated):
    plan = frozen.review()["plan"]
    total = plan["total_bytes"]
    done = 0
    entries = {}
    name = ".arm-" + secrets.token_hex(16) + ".partial"
    with staging._directory(plan) as root:
        # Both contenders can pass the initial empty-directory check.
        import fcntl
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not os.listdir(root), "Destination occupied while acquiring lock")

        def update(n):
            nonlocal done
            done += n
            if progress is not None:
                progress(done, total)
            staging._check(root, plan, total - done)

        staging._check(root, plan, total)
        with _dir(root, name, True) as stage:
            os.fsync(root)
            with _dir(stage, "payload", True) as payload:
                for item in plan["files"]:
                    path = item["path"]
                    staging._check(root, plan, total - done)
                    with _parent(payload, path) as (parent, leaf):
                        with open_source(path) as reader, _new(parent, leaf) as out:
                            digest = staging._copy(reader, out, item["size_bytes"], update)
                        expected = item["sha256"]
                        require(expected is None or expected == digest, "Upstream SHA-256 mismatch")
                        entries[path] = dict(path=path, size_bytes=item["size_bytes"],
                                             sha256=digest, upstream_matched=expected is not None)
                require(done == total, "Unexpected transfer total")
                _verify(payload, entries)
                require(os.path.samestat(os.fstat(payload), os.stat(
                    "payload", dir_fd=stage, follow_symlinks=False)), "Payload replaced")
            manifest = dict(format="arm-offline-bundle-v1" if simulated else "arm-hf-bundle-v1",
                            simulated=simulated,
                            fingerprint=frozen.fingerprint, publication_id=approval,
                            commit=plan["commit"], total_bytes=done, files=list(entries.values()))
            if not simulated:
                manifest.update(repository=plan["repository"], metadata_pin=plan["metadata_pin"])
            data = json.dumps(manifest, sort_keys=True, indent=2).encode("ascii")
            staging._check(root, plan, len(data))
            with _new(stage, "manifest.json") as stream:
                require(stream.write(data) == len(data), "Short manifest write")
                os.fsync(stream.fileno())
            os.fsync(stage)
            staging._check(root, plan, 0)
            require(set(os.listdir(stage)) == {"payload", "manifest.json"}
                    and os.listdir(root) == [name] and os.path.samestat(os.fstat(stage),
                        os.stat(name, dir_fd=root, follow_symlinks=False)), "Staging changed")
            _rename(root, name)
            try:
                _sync_parent(root)
            except OSError as exc:
                raise DurabilityUnknown("completed is visible. Inspect before retrying") from exc
    return manifest
