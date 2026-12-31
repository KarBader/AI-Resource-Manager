# SPDX-License-Identifier: GPL-3.0-only
"""Offline cache inventory. Only directory entries, stat and link text are used."""
from collections import Counter, defaultdict
import os
from pathlib import Path
import re
import stat

from . import inventory

REPO = re.compile(r"(models|datasets|spaces)--([\w.-]+(?:--[\w.-]+)?)")
WEIGHTS = (".gguf", ".safetensors", ".bin", ".pt", ".pth", ".ckpt", ".onnx")


class CacheRoots:
    """Limit inventory to cache repository directories and the shared blob pool."""

    def __contains__(self, name):
        return name == "blobs" or bool(REPO.fullmatch(name))


def link_key(rel, text):
    # Only accept relative paths with a leading run of parent steps.
    # Never normalize through an unobserved intermediate directory.
    dest = Path(text)
    if dest.anchor:
        return None
    parts = list(rel.parent.parts)
    descending = False
    for name in dest.parts:
        if name == "..":
            if descending or not parts:
                return None
            parts.pop()
        else:
            descending = True
            parts.append(name)
    return Path(*parts)


def inspect_cache(root, details=False, *, collect=None, bindings=None):
    repositories = {}
    snapshots = defaultdict(list)
    storage, links = {}, {}
    pool = set()
    unexpected = 0

    def observe(handle, rel, item, device):
        nonlocal unexpected
        parts = rel.parts
        repo = parts[0]
        local_blob = len(parts) >= 3 and parts[1] == "blobs"
        blob = repo == "blobs" or local_blob
        snap = len(parts) >= 3 and repo != "blobs" and parts[1] == "snapshots"
        if inventory.linked(item):
            if not ((snap and len(parts) > 3) or local_blob):
                unexpected += 1
                return
            links[rel] = None
            if stat.S_ISLNK(item.st_mode):
                text = (os.readlink(rel.name, dir_fd=handle) if inventory.FD_MODE
                        else os.readlink(handle / rel.name))
                target = link_key(rel, text)
                if target and (target.parts[:1] == ("blobs",)
                               or target.parts[:2] == (repo, "blobs")):
                    links[rel] = target
            if snap:
                snapshots[repo, parts[2]].append(rel)
            return
        if item.st_dev != device:
            return
        if stat.S_ISDIR(item.st_mode):
            if len(parts) == 1 and repo != "blobs":
                kind, name = REPO.fullmatch(repo).groups()
                repositories[repo] = dict(kind=kind, repository=name.replace("--", "/"),
                                          revisions=[])
            if snap and len(parts) == 3:
                snapshots[repo, parts[2]] = []
            return
        if not stat.S_ISREG(item.st_mode):
            return
        if len(parts) == 1 or (snap and len(parts) == 3):
            unexpected += 1
            return
        if inventory.classify(rel.name) == "partial":
            return
        if blob or snap:
            key = inventory.identity(item) if item.st_ino else rel
            storage[rel] = (key, item.st_size)
            if collect is not None:
                collect(rel, item, None)
            if blob:
                pool.add(rel)
            else:
                snapshots[repo, parts[2]].append(rel)

    report = inventory.scan(root, roots=CacheRoots(), observe=observe)
    if not report["roots"]:
        raise ValueError("No cache directories")
    counts = report["summary"]
    resolved = dict(storage)
    # Resolve at most snapshot -> repository blob -> shared pool.
    for _ in range(2):
        resolved.update({p: resolved[t] for p, t in links.items() if t in resolved})
    if bindings is not None:
        bindings.update(links)
        bindings.update({path: value for path, value in storage.items()})
    unresolved = set(links).difference(resolved)
    usage = Counter()
    direct = weights = matched = 0
    for (repo, revision), paths in sorted(snapshots.items()):
        objects = {}
        hints = broken = aliases = 0
        for path in paths:
            if path not in resolved:
                broken += 1
                continue
            key, size = resolved[path]
            objects[key] = size
            aliases += int(path in links)
            hints += int(path.name.lower().endswith(WEIGHTS))
        usage.update(objects.keys())
        direct += len(paths) - broken - aliases
        matched += aliases
        weights += hints
        repositories[repo]["revisions"].append(
            dict(revision=revision, direct=len(paths) - aliases - broken,
                 linked=aliases, unresolved=broken, weight_hints=hints,
                 unique_bytes=sum(objects.values())))
    skipped = sum(counts[k] for k in ("special", "excluded", "other_device",
                                      "unknown_identity", "repeated_directories"))
    summary = {k: counts[k] for k in ("files", "unique_files", "logical_bytes",
                                       "unique_bytes", "links", "partial", "errors")}
    summary.update(repositories=len(repositories), snapshots=len(snapshots),
                   without_snapshots=sum(not r["revisions"] for r in repositories.values()),
                   local_blobs=sum(p.parts[0] != "blobs" for p in pool),
                   pool_blobs=sum(p.parts[0] == "blobs" for p in pool),
                   direct_files=direct, linked_files=matched, weight_hints=weights,
                   shared_objects=sum(n > 1 for n in usage.values()),
                   unresolved=len(unresolved), unexpected=unexpected, skipped=skipped)
    complete = not (skipped or unexpected or counts["errors"] or unresolved)
    result = dict(summary=summary, complete=complete,
                  review=bool(not complete or counts["partial"]))
    if details:
        result["entries"] = list(repositories.values())
        result["unresolved"] = sorted(p.as_posix() for p in unresolved)
    return result
