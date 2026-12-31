# SPDX-License-Identifier: GPL-3.0-only
"""Offline Ollama registration inventory. Blob contents are never opened."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import stat

from . import inventory

LIMIT = 1024 * 1024
DIGEST = re.compile(r"sha256:([0-9a-f]{64})")
BLOB = re.compile(r"sha256-([0-9a-f]{64})")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


def invalid_constant(_):
    raise ValueError("Non-finite constant")


def read_manifest(handle, name, expected):
    if not 0 < expected.st_size <= LIMIT:
        raise ValueError("Manifest size")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if inventory.FD_MODE:
        fd = os.open(name, flags, dir_fd=handle)
    else:
        path = handle / name
        if inventory.linked(path.lstat()):
            raise ValueError("Link")
        fd = os.open(path, flags)
    with os.fdopen(fd, "rb", buffering=0) as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or not info.st_ino
                or inventory.identity(info) != inventory.identity(expected)
                or info.st_size != expected.st_size):
            raise ValueError("Manifest changed")
        raw = stream.read(LIMIT + 1)
        if len(raw) != info.st_size:
            raise ValueError("Short or changing file")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                     parse_constant=invalid_constant)
    if (not isinstance(doc, dict) or type(doc.get("schemaVersion")) is not int
            or doc["schemaVersion"] != 2 or not isinstance(doc.get("layers"), list)):
        raise ValueError("Unsupported schema")
    parts = []
    for descriptor in [doc.get("config"), *doc["layers"]]:
        if not isinstance(descriptor, dict):
            raise ValueError("Invalid descriptor")
        digest, size = descriptor.get("digest"), descriptor.get("size")
        if (not isinstance(digest, str) or not DIGEST.fullmatch(digest)
                or type(size) is not int or not 0 <= size < 2**63):
            raise ValueError("Invalid digest or size")
        parts.append((digest[7:], size))
    weights = [part for part, layer in zip(parts[1:], doc["layers"])
               if layer.get("mediaType") == "application/vnd.ollama.image.model"]
    return parts, weights


def inspect_store(root, details=False, *, collect=None, registrations=None, layers=None):
    root = Path(root).absolute()
    blobs, manifests, invalid = {}, {}, []
    unexpected = 0

    def observe(handle, rel, info, device):
        nonlocal unexpected
        if inventory.linked(info) or info.st_dev != device:
            return
        if stat.S_ISDIR(info.st_mode):
            if (rel.parts[0] == "blobs" and len(rel.parts) > 1) or len(rel.parts) > 4:
                unexpected += 1
            return
        if not stat.S_ISREG(info.st_mode):
            return
        if rel.parts[0] == "blobs":
            match = BLOB.fullmatch(rel.name)
            if len(rel.parts) == 2 and match:
                blobs[match[1]] = info.st_size
                if collect is not None:
                    collect(rel, info, match[1])
            else:
                unexpected += 1
        elif len(rel.parts) == 5:
            tag = "/".join(rel.parts[1:])
            try:
                manifests[tag], weights = read_manifest(handle, rel.name, info)
                if layers is not None:
                    layers[tag] = (manifests[tag], weights)
            except (OSError, ValueError, RecursionError, OverflowError):
                invalid.append(tag)
        else:
            unexpected += 1

    report = inventory.scan(root, observe=observe, roots={"manifests", "blobs"})
    counts = report["summary"]
    if set(report["roots"]) != {"manifests", "blobs"}:
        raise ValueError("Choose a store containing manifests and blobs")
    skipped = sum(counts[k] for k in ("links", "special", "other_device",
                                      "excluded", "repeated_directories"))
    complete = not (counts["errors"] or skipped or invalid or unexpected)
    usage = Counter()
    missing, mismatches = set(), set()
    entries = []
    for tag, parts in sorted(manifests.items()):
        usage.update({digest for digest, _ in parts})
        if registrations is not None:
            for digest, size in parts:
                if blobs.get(digest) == size:
                    registrations.setdefault(digest, set()).add(tag)
        absent = {d for d, _ in parts if d not in blobs}
        wrong = {d for d, size in parts if d in blobs and blobs[d] != size}
        missing.update(absent)
        mismatches.update(wrong)
        if details:
            entries.append(dict(registration=tag, components=len(parts),
                                declared_bytes=sum(n for _, n in parts),
                                missing=len(absent), mismatches=len(wrong)))
    candidates = set(blobs).difference(usage) if complete else set()
    summary = dict(manifests=len(manifests), invalid_manifests=len(invalid),
                   blobs=len(blobs), blob_bytes=sum(blobs.values()),
                   referenced=len(usage), shared=sum(n > 1 for n in usage.values()),
                   missing=len(missing), mismatches=len(mismatches),
                   candidates_assessed=int(complete), unreferenced=len(candidates),
                   unreferenced_bytes=sum(blobs[d] for d in candidates),
                   skipped=skipped, unexpected=unexpected, errors=counts["errors"])
    result = dict(summary=summary, complete=complete,
                  review=bool(not complete or missing or mismatches or candidates))
    if details:
        result["entries"] = entries + [dict(registration=t, invalid=True) for t in invalid]
    return result
