# SPDX-License-Identifier: GPL-3.0-only
"""Offline range protocol rehearsal. No built-in network or publication."""
import hashlib
import os
import stat
import tempfile

from . import hf_transfer, staging
from .bundle_verification import stamp
from .schema import require


def request_headers(offset, total):
    require(type(offset) is int and type(total) is int and 0 < offset < total < 2**63,
            "Expected a nonempty strict prefix")
    return {"Accept": "application/octet-stream", "Accept-Encoding": "identity",
            "Range": f"bytes={offset}-{total-1}"}


def validate_response(response, offset, total):
    request_headers(offset, total)
    h = response.headers
    require(response.status == 206 and not h.defects, "Expected partial content")
    for key in ("Content-Type", "Content-Encoding", "Content-Range", "Content-Length"):
        require(len(h.get_all(key, [])) <= 1, "Duplicate range header")
    require(h.get("Content-Range") == f"bytes {offset}-{total-1}/{total}"
            and h.get("Content-Length") == str(total-offset), "Range bounds mismatch")
    require("Transfer-Encoding" not in h and not response.chunked
            and h.get("Content-Encoding", "identity").lower() == "identity"
            and "Content-Type" in h and h.get_content_maintype() not in ("multipart", "text")
            and h.get_content_type() not in ("application/json", "application/problem+json"),
            "Unsupported range body")


class _Combined:
    def __init__(self, prefix, response, offset):
        self.prefix = prefix
        self.response = response
        self.left = offset

    def read(self, limit):
        if self.left:
            block = self.prefix.read(min(self.left, limit))
            require(block, "Prefix truncated")
            self.left -= len(block)
            return block
        return self.response.read(limit)


def rehearse(frozen, prefix_path, *, exchange):
    """Use a trusted synthetic exchange and a single pinned pilot plan."""
    url, item = hf_transfer._target(frozen)
    total = item["size_bytes"]
    before = os.stat(prefix_path, follow_symlinks=False)
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "Unsafe prefix")
    offset = before.st_size
    headers = request_headers(offset, total)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(prefix_path, flags), "rb") as prefix, tempfile.TemporaryFile() as out:
        require(stamp(os.fstat(prefix.fileno())) == stamp(before), "Prefix replaced")
        with exchange("GET", url, headers=headers) as response:
            validate_response(response, offset, total)
            digest = staging._copy(_Combined(prefix, response, offset), out, total, lambda n: None)
        require(digest == item["sha256"], "Reconstructed SHA-256 mismatch")
        out.seek(0)
        readback = hashlib.sha256()
        while block := out.read(1048576):
            readback.update(block)
        require(out.tell() == total and readback.hexdigest() == digest, "Readback mismatch")
        require(stamp(os.stat(prefix_path, follow_symlinks=False)) == stamp(before)
                == stamp(os.fstat(prefix.fileno())), "Prefix changed")
    return dict(simulated=True, published=False, prefix_bytes=offset, range_bytes=total-offset,
                total_bytes=total, sha256=digest, contents_verified=True)
