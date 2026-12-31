# SPDX-License-Identifier: GPL-3.0-only
"""Explicit live registration hints with a protected saved blob baseline."""
from .store_guard import inspect_protected
from .families import profile
from .ollama_store import inspect_store
from .packages import SHARD


def observe(root):
    files, layers = [], {}

    def collect(rel, info, digest):
        files.append((rel.as_posix(), info.st_size, info.st_mtime_ns))

    report = inspect_store(root, collect=collect, layers=layers)
    if report["review"] or not report["complete"]:
        raise ValueError("Review Ollama store")
    return sorted(files), layers, report["summary"]


def evidence(value, number, index, entries, names=False):
    scan, layers, summary = inspect_protected(value, number, "ollama", observe)
    keys = {item["key"] for item in entries}
    singles = [(loc, size) for filename, rows in index.items()
               if filename.lower().endswith(".gguf") and not SHARD.fullmatch(filename[:-5])
               and not set(profile(filename)["modifiers"]).intersection({"ngram", "mmproj"})
               for loc, _, size in rows if size > 0]
    registrations = []
    for i, (tag, (parts, weights)) in enumerate(sorted(layers.items()), 1):
        model, version = tag.split("/")[-2:]
        alias = model.lower().removesuffix("-local")
        if version.lower() != "latest":
            alias += "-" + version.lower()
        size = weights[0][1] if len(weights) == 1 and weights[0][1] > 0 else None
        item = dict(id=i, components=len(parts), model_layers=len(weights),
                    model_bytes=size, label=profile(alias),
                    catalog_key_hints=[alias] if size and alias in keys else [],
                    size_only_locations=[loc for loc, n in sorted(singles) if n == size])
        if names:
            item["registration"] = tag
        registrations.append(item)
    return dict(scope="live_manifest_hints", location_id=number, blob_scan=scan,
                contents_verified=False, summary=summary, entries=registrations)
