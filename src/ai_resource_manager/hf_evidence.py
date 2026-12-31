# SPDX-License-Identifier: GPL-3.0-only
"""Live repository hints. Never infer a downloaded variant from a directory."""
from collections import defaultdict

from .hf_cache import inspect_cache
from .store_guard import inspect_protected


def observe(root):
    files, bindings = [], {}

    def collect(rel, info, digest):
        files.append((rel.as_posix(), info.st_size, info.st_mtime_ns))

    report = inspect_cache(root, details=True, collect=collect, bindings=bindings)
    if report["review"] or not report["complete"]:
        raise ValueError("Review cache")
    report["storage_files"] = len(files)
    return sorted(files), bindings, report


def sources(items):
    result = defaultdict(set)
    for (kind, key), item in items.items():
        if kind != "models":
            continue
        for variant in item.get("variants") or [{}]:
            source = variant.get("source", item.get("source", {}))
            repo = item.get("legacy_repo_id")
            if source.get("provider") == "huggingface":
                repo = source["repo_id"]
            if repo and repo.count("/") == 1 and all(repo.split("/")):
                result[repo].add(key)
    return result


def evidence(value, number, items, names=False):
    scan, _, report = inspect_protected(value, number, "hf", observe)
    lookup = sources(items)
    entries = []
    for row in sorted(report["entries"], key=lambda r: (r["kind"], r["repository"])):
        revisions = row["revisions"]
        hints = sum(r["weight_hints"] for r in revisions)
        status = ("no_snapshot" if not revisions else
                  "snapshot_weight_hint" if hints else "snapshot_without_weight_hint")
        keys = lookup.get(row["repository"], ()) if row["kind"] == "models" else ()
        entry = dict(id=len(entries)+1, kind=row["kind"], status=status,
                     snapshots=len(revisions), weight_hints=hints,
                     repository_key_hints=sorted(keys))
        if names:
            entry.update(repository=row["repository"], revisions=revisions)
        entries.append(entry)
    return dict(scope="live_hf_metadata", location_id=number, storage_scan=scan,
                storage_files=report["storage_files"], contents_verified=False,
                summary=report["summary"], entries=entries)
