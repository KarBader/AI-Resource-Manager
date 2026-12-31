# SPDX-License-Identifier: GPL-3.0-only
"""Offline rehearsal using injected binary readers and private temporary files."""
from contextlib import contextmanager
import hashlib
import os
import secrets

from . import frozen_plan
from .schema import require

CHUNK = 8 * 1024 * 1024


@contextmanager
def _directory(plan):
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "fstatvfs"):
        raise OSError("Directory-relative staging unavailable")
    fd = os.open(plan["destination"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require([info.st_dev, info.st_ino] == plan["directory_identity"], "Destination replaced")
        require(not os.listdir(fd), "Destination occupied")
        yield fd
    finally:
        os.close(fd)


def _check(fd, plan, remaining):
    path, identity = frozen_plan.destination.existing(plan["destination"])
    require(list(identity) == plan["directory_identity"], "Destination changed")
    stats = os.fstatvfs(fd)
    require(stats.f_bavail * stats.f_frsize >= remaining + plan["reserve_bytes"],
            "Insufficient space after reserve")


def _part(fd):
    name = ".arm-" + secrets.token_hex(16) + ".part"
    handle = os.open(name, os.O_RDWR | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW,
                     0o600, dir_fd=fd)
    try:
        # Remove the temporary name immediately. Keep the inode open for this rehearsal.
        os.unlink(name, dir_fd=fd)
        return os.fdopen(handle, "w+b", buffering=0)
    except BaseException:
        os.close(handle)
        raise


def _copy(reader, out, size, on_chunk):
    digest = hashlib.sha256()
    left = size
    while left:
        limit = min(CHUNK, left)
        data = reader.read(limit)
        require(type(data) is bytes and 0 < len(data) <= limit, "Invalid or truncated stream")
        require(out.write(data) == len(data), "Short staging write")
        digest.update(data)
        left -= len(data)
        on_chunk(len(data))
        del data
    require(reader.read(1) == b"", "Excess stream data")
    os.fsync(out.fileno())
    return digest.hexdigest()


def simulate(*, approval, open_source, progress=None, **inputs):
    """Rebuild from the original inputs. Never consume a saved approval or plan JSON."""
    require(type(approval) is str and bool(approval), "Explicit fingerprint required")
    review = frozen_plan.build(**inputs).review(approval)
    plan = review["plan"]
    total = plan["total_bytes"]
    done = 0
    results = []
    with _directory(plan) as fd:
        def update(count):
            nonlocal done
            done += count
            if progress is not None:
                progress(done, total)
            _check(fd, plan, total - done)

        for item in plan["files"]:
            _check(fd, plan, total - done)
            with open_source(item["path"]) as reader, _part(fd) as out:
                digest = _copy(reader, out, item["size_bytes"], update)
                expected = item["sha256"]
                require(expected is None or digest == expected, "SHA-256 mismatch")
                results.append(dict(path=item["path"], size_bytes=item["size_bytes"],
                                    sha256=digest, digest_matched=expected is not None))
            _check(fd, plan, total - done)
            require(not os.listdir(fd), "Destination occupied during simulation")
    require(done == total, "Unexpected byte count")
    return dict(simulated=True, finalized=False, bytes_written=done, files=results)
