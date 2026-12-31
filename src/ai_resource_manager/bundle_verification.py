# SPDX-License-Identifier: GPL-3.0-only
"""Recheck a published HF bundle against independent manifest and file pins."""
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import re


def check(ok):
    if not ok:
        raise ValueError("Bundle check failed")


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_mode, info.st_nlink)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        check(key not in result)
        result[key] = value
    return result


def _layout(doc, pins):
    files = doc.get("files")
    result = planned_layout(files, doc.get("total_bytes"), pins)
    check(all(item.get("upstream_matched") is True for item in files))
    return result


def planned_layout(files, total_bytes, pins):
    check(isinstance(files, list) and 1 <= len(files) <= 128 and len(files) == len(pins))
    children = {"": set()}
    entries = {}
    total = 0
    for item in files:
        check(isinstance(item, dict))
        name = item.get("path")
        check(isinstance(name, str) and name in pins and name not in entries
              and len(name) <= 1024 and "\\" not in name and name.isprintable())
        parts = name.split("/")
        check(len(parts) <= 16 and all(p not in ("", ".", "..") for p in parts))
        size = item.get("size_bytes")
        check(type(size) is int and size > 0)
        check(isinstance(pins[name], str) and re.fullmatch("[0-9a-f]{64}", pins[name])
              and pins[name] == item.get("sha256"))
        parent = ""
        for part in parts[:-1]:
            children[parent].add(part)
            parent = (parent + "/" if parent else "") + part
            check(parent not in entries)
            children.setdefault(parent, set())
        check(name not in children and len(children) <= 128)
        children[parent].add(parts[-1])
        entries[name] = dict(path=name, sha256=pins[name], size_bytes=size)
        total += size
    check(type(total_bytes) is int and total_bytes == total)
    return children, entries


def verify(destination, manifest_sha256, file_sha256):
    return _verify(destination, manifest_sha256, {"model.safetensors": file_sha256}, True)


def verify_bundle(destination, manifest_sha256, file_pins):
    return _verify(destination, manifest_sha256, _unique(file_pins), False)


def _verify(destination, manifest_sha256, pins, pilot):
    path = Path(destination)
    check(path.is_absolute() and path.name and ".." not in path.parts)
    with ExitStack() as stack:
        opened = []

        def acquire(parent, name, directory=True):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if directory:
                flags |= os.O_DIRECTORY
            else:
                check(stat.S_ISREG(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode))
            fd = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if not directory:
                check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            opened.append((parent, name, stamp(info), directory))
            return fd

        root = acquire(None, "/")
        for part in path.parts[1:]:
            root = acquire(root, part)
        fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        check(os.listdir(root) == ["completed"])
        bundle = acquire(root, "completed")
        check(set(os.listdir(bundle)) == {"manifest.json", "payload"})
        payload = acquire(bundle, "payload")
        meta = acquire(bundle, "manifest.json", False)
        with os.fdopen(meta, "rb", closefd=False) as stream:
            raw = stream.read(262145)
        check(len(raw) <= 262144 and hashlib.sha256(raw).hexdigest() == manifest_sha256)
        doc = json.loads(raw, object_pairs_hook=_unique)
        check(isinstance(doc, dict) and doc.get("format") == "arm-hf-bundle-v1"
              and doc.get("simulated") is False)
        children, entries = _layout(doc, pins)
        directories = {"": payload}
        for folder, expected in children.items():
            if folder:
                parent, _, leaf = folder.rpartition("/")
                directories[folder] = acquire(directories[parent], leaf)
            check(set(os.listdir(directories[folder])) == expected)
        for name, item in entries.items():
            folder, _, leaf = name.rpartition("/")
            fd = acquire(directories[folder], leaf, False)
            size = item["size_bytes"]
            check(os.fstat(fd).st_size == size)
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                block = os.read(fd, min(remaining, 1024 * 1024))
                check(block)
                digest.update(block)
                remaining -= len(block)
            check(not os.read(fd, 1) and digest.hexdigest() == item["sha256"])
        for index, (parent, name, before, directory) in enumerate(opened):
            after = stamp(os.stat(name, dir_fd=parent, follow_symlinks=False))
            # Ancestors can change for unrelated reasons. Compare their identities only.
            if index < len(path.parts) - 1:
                check(before[:2] == after[:2])
            else:
                check(before == after)
        if not pilot:
            return dict(format="arm-bundle-verification-v1", status="verified",
                        contents_verified=True, manifest_sha256=manifest_sha256,
                        total_bytes=doc["total_bytes"], file_count=len(entries),
                        files=list(entries.values()))
        return dict(format="arm-verification-v1", status="verified", contents_verified=True,
                    manifest_sha256=manifest_sha256, file_sha256=digest.hexdigest(),
                    size_bytes=size, path=item["path"])
