# SPDX-License-Identifier: GPL-3.0-only
"""Compare observed storage objects without opening weights or verifying content."""
from collections import defaultdict
import os
from pathlib import Path
import re
import stat

from . import inventory
from .hf_cache import inspect_cache
from .ollama_store import inspect_store

LIMIT = 2 * 1024 * 1024
LINE = re.compile(r"([a-fA-F0-9]{64}) [ *](.+)")
VARIANT = re.compile(
    r"(.+?)[.-]((?:GSQ-RCO-|UD-)?(?:I?Q[0-9][A-Z0-9_]*|MXFP4|FP8|NVFP4))"
    r"(?:-[0-9]{5}-of-[0-9]{5})?\.gguf", re.I | re.ASCII)


def read_records(path):
    """Only explicitly supplied SHA256SUMS files. Never open a listed path."""
    path = Path(path).absolute()
    if ".." in path.parts or not re.fullmatch(r"SHA256SUMS(?:\.local)?(?:\.txt)?", path.name, re.I):
        raise ValueError("Expected SHA256SUMS file")
    for ancestor in reversed(path.parents):
        info = ancestor.lstat()
        if inventory.linked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Invalid ancestor")
    info = path.lstat()
    if (inventory.linked(info) or not stat.S_ISREG(info.st_mode)
            or not 0 < info.st_size <= LIMIT or not info.st_ino):
        raise ValueError("Invalid checksum input")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb", buffering=0) as stream:
        current = os.fstat(stream.fileno())
        if (inventory.identity(info) != inventory.identity(current)
                or not stat.S_ISREG(current.st_mode)):
            raise ValueError("Changed checksum file")
        raw = stream.read(LIMIT + 1)
        if len(raw) != info.st_size:
            raise ValueError("Changed checksum file")
    return raw.decode("utf-8-sig").splitlines()


def compare(stores, checksums=(), details=False, min_bytes=1048576):
    if not stores or min_bytes < 1:
        raise ValueError("Select stores and a positive size floor")
    paths, objects = {}, {}
    sizes, records, families = defaultdict(list), defaultdict(set), defaultdict(dict)
    warnings = []
    reports = []
    roots = []
    shared_dependencies = 0
    for number, (kind, location) in enumerate(stores, 1):
        root = Path(location).absolute()
        if any(root == r or root in r.parents or r in root.parents for r in roots):
            raise ValueError("Overlapping roots")
        roots.append(root)
        label = f"{kind}-{number}"

        blob_keys = {}

        def collect(rel, info, digest):
            path = root / rel
            key = inventory.identity(info) if info.st_ino else path
            paths[path] = key
            display = label + "/" + rel.as_posix()
            if key not in objects:
                objects[key] = dict(size=info.st_size, names=[])
                sizes[info.st_size].append(key)
            elif objects[key]["size"] != info.st_size:
                raise ValueError("Object changed during comparison")
            objects[key]["names"].append(display)
            if digest:
                records[key].add(digest)
                blob_keys[digest] = key
            match = VARIANT.fullmatch(rel.name)
            if match and len(objects[key]["names"]) == 1:
                families[match[1].casefold()].setdefault(match[2].upper(), display)

        def observe(handle, rel, info, device):
            if (info.st_dev == device and stat.S_ISREG(info.st_mode)
                    and not inventory.linked(info)
                    and inventory.classify(rel.name) in ("gguf_files", "safetensors_files")):
                collect(rel, info, None)

        before = len(paths)
        if kind == "local":
            report = inventory.scan(root, observe=observe)
            s = report["summary"]
            review = any(s[k] for k in ("partial", "errors", "unknown_identity",
                                        "other_device", "repeated_directories"))
        elif kind in ("ollama", "hf"):
            if kind == "ollama":
                tags = {}
                report = inspect_store(root, collect=collect, registrations=tags)
                for digest, names in tags.items():
                    obj = objects[blob_keys[digest]]
                    for i, value in enumerate(obj["names"]):
                        if value == label + "/blobs/sha256-" + digest:
                            obj["names"][i] = value + " @ " + ", ".join(sorted(names))
            else:
                report = inspect_cache(root, collect=collect)
            s = report["summary"]
            review = report["review"]
            shared_dependencies += s.get("shared", s.get("shared_objects", 0))
        else:
            raise ValueError("Unknown store")
        if review:
            warnings.append(label + ": inventory needs review")
        reports.append(dict(store=label, paths=len(paths) - before, links=s.get("links", 0),
                            review=review))

    matched = rejected = 0
    for source, base in checksums:
        base = Path(base).absolute()
        for line in read_records(source):
            match = LINE.fullmatch(line)
            if not match or "\x00" in line:
                rejected += 1
                continue
            name = Path(match[2])
            path = base / name
            if ".." in path.parts or path not in paths:
                rejected += 1
                continue
            matched += 1
            records[paths[path]].add(match[1].lower())
    if rejected:
        warnings.append("Invalid or unmatched checksum rows")

    groups = []

    def emit(kind, names, size=None):
        groups.append(dict(kind=kind, members=sorted(names), bytes_per_file=size))

    digests = defaultdict(list)
    for key, obj in objects.items():
        if len(obj["names"]) > 1:
            emit("SHARED_PHYSICAL_FILE", obj["names"], obj["size"])
        if len(records[key]) == 1:
            digests[next(iter(records[key]))].append(key)
        elif records[key]:
            warnings.append("Conflicting digest records for one object")
    conflicts = set()
    for keys in digests.values():
        if len({objects[k]["size"] for k in keys}) > 1:
            conflicts.update(keys)
            warnings.append("Digest record has inconsistent file sizes")
        elif len(keys) > 1:
            emit("RECORDED_DIGEST_MATCH", [objects[k]["names"][0] for k in keys],
                 objects[keys[0]]["size"])
    for size, keys in sizes.items():
        if size < min_bytes or len(keys) < 2:
            continue
        known = {d for k in keys for d in records[k]}
        if len(known) == 1 and all(len(records[k]) == 1 and k not in conflicts for k in keys):
            continue
        emit("SIZE_MATCH", [objects[k]["names"][0] for k in keys], size)
    for variants in families.values():
        if len(variants) > 1:
            emit("MODEL_VARIANT_HINT", variants.values())
    summary = dict(paths=len(paths), objects=len(objects),
                   unique_bytes=sum(o["size"] for o in objects.values()),
                   shared_dependencies=shared_dependencies,
                   matched_rows=matched, rejected_rows=rejected,
                   verified_duplicates=0)
    for kind in ("SHARED_PHYSICAL_FILE", "RECORDED_DIGEST_MATCH", "SIZE_MATCH",
                 "MODEL_VARIANT_HINT"):
        summary[kind] = sum(g["kind"] == kind for g in groups)
    result = dict(summary=summary, stores=reports, review=bool(warnings), warnings=warnings)
    if details:
        result["groups"] = groups
    return result
