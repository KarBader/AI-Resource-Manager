# SPDX-License-Identifier: GPL-3.0-only
"""Offline package hints from named shards and bounded header reads."""
import json
import os
from pathlib import Path
import re
import stat
import struct

from . import inventory

SHARD = re.compile(r"(.+)-([0-9]{5})-of-([0-9]{5})", re.ASCII)
MAX_JSON = 2 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError("Invalid or unsupported header")


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def header(stream, size, fmt):
    if fmt == "gguf":
        magic, version, tensors, meta = struct.unpack("<4sIQQ", stream.read(24))
        require(magic == b"GGUF" and version in (2, 3))
        require(size >= 24 + 24 * tensors + 13 * meta)
        return dict(version=version, tensors=tensors, metadata=meta)
    length, = struct.unpack("<Q", stream.read(8))
    require(2 <= length <= min(MAX_JSON, size - 8))
    raw = stream.read(length)
    require(len(raw) == length and raw.startswith(b"{"))
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    metadata = data.pop("__metadata__", {})
    require(isinstance(metadata, dict) and data)
    spans = []
    for tensor in data.values():
        require(isinstance(tensor, dict))
        require(isinstance(tensor.get("dtype"), str) and tensor["dtype"])
        shape = tensor.get("shape")
        require(isinstance(shape, list) and all(type(n) is int and n >= 0 for n in shape))
        offsets = tensor.get("data_offsets")
        require(isinstance(offsets, list) and len(offsets) == 2)
        require(all(type(n) is int for n in offsets))
        spans.append(tuple(offsets))
    end = 0
    for start, stop in sorted(spans):
        require(start == end and stop >= start)
        end = stop
    require(end == size - 8 - length)
    return dict(tensors=len(data))


def inspect_file(handle, name, expected, fmt):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if inventory.FD_MODE:
        fd = os.open(name, flags, dir_fd=handle)
    else:
        path = handle / name
        require(not inventory.linked(path.lstat()))
        fd = os.open(path, flags)
    with os.fdopen(fd, "rb", buffering=0) as stream:
        actual = os.fstat(fd)
        require(stat.S_ISREG(actual.st_mode) and actual.st_ino)
        require(inventory.identity(actual) == inventory.identity(expected))
        require(actual.st_size == expected.st_size)
        return header(stream, actual.st_size, fmt)


def recognize(root, details=False):
    files, aliases = {}, {}

    def observe(handle, rel, item, device):
        fmt = inventory.classify(rel.name).removesuffix("_files")
        if fmt not in ("gguf", "safetensors"):
            return
        if inventory.linked(item):
            if stat.S_ISLNK(item.st_mode) and SHARD.fullmatch(rel.stem):
                aliases[rel] = None
                try:
                    target = (os.readlink(rel.name, dir_fd=handle) if inventory.FD_MODE
                              else os.readlink(handle / rel.name))
                    path = Path(target)
                    if not path.anchor and ".." not in path.parts:
                        aliases[rel] = rel.parent / path
                except (OSError, NotImplementedError):
                    pass
            return
        if not stat.S_ISREG(item.st_mode) or item.st_dev != device:
            return
        entry = dict(path=rel.as_posix(), bytes=item.st_size)
        try:
            entry.update(inspect_file(handle, rel.name, item, fmt))
        except (OSError, ValueError, struct.error, RecursionError, OverflowError):
            entry["error"] = "unreadable_or_unsupported_header"
        files[rel] = entry

    result = inventory.scan(root, observe=observe)
    # Match only independently observed regular files. Never open a link.
    companions = {}
    unresolved = []
    for alias, target in aliases.items():
        if (target in files and target.suffix.lower() == alias.suffix.lower()
                and not SHARD.fullmatch(target.stem) and target not in companions):
            companions[target] = alias
        else:
            unresolved.append(alias.as_posix())

    groups = {}
    for path, entry in files.items():
        logical = companions.get(path, path)
        if logical != path:
            entry["alias"] = logical.as_posix()
        match = SHARD.fullmatch(logical.stem)
        stem, index, count = ((match[1], int(match[2]), int(match[3]))
                              if match else (logical.stem, 1, 1))
        entry["index"] = index
        key = (logical.parent.as_posix(), stem, logical.suffix.lower(), bool(match))
        group = groups.setdefault(key, dict(directory=key[0], variant=stem,
                                            format=key[2][1:], expected=count,
                                            members=[], issues=[]))
        if count != group["expected"]:
            group["issues"].append("conflicting_totals")
        group["members"].append(entry)

    packages = []
    for key in sorted(groups):
        group = groups[key]
        members = group["members"]
        members.sort(key=lambda entry: entry["index"])
        issues = group["issues"]
        if (len(members) != group["expected"] or
                any(e["index"] != i for i, e in enumerate(members, 1))):
            issues.append("missing_or_invalid_positions")
        if any("error" in e for e in members):
            issues.append("header_review")
        group["tensors"] = sum(e.get("tensors", 0) for e in members)
        for entry in members:
            if entry.get("tensors") == 0:
                if (entry["index"] == 1 and group["expected"] > 1
                        and entry["metadata"] and group["tensors"]):
                    entry["metadata_only"] = True
                else:
                    issues.append("unexpected_empty_shard")
        group["issues"] = sorted(set(issues))
        packages.append(group)

    summary = result["summary"]
    summary.update(packages=len(packages), companions=len(companions),
                   metadata_only=sum(bool(e.get("metadata_only")) for e in files.values()),
                   header_errors=sum("error" in e for e in files.values()),
                   review_packages=sum(bool(g["issues"]) for g in packages),
                   unresolved_aliases=len(unresolved))
    result["review"] = bool(summary["review_packages"] or unresolved or
                            summary["partial"] or not result["complete"])
    if details:
        result.update(packages=packages, unresolved=unresolved)
    return result
