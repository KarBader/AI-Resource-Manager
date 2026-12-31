# SPDX-License-Identifier: GPL-3.0-only
"""Read-only catalog evidence from saved, protected local scans."""
from collections import Counter, defaultdict

from .catalog import parse
from .database import transaction


def inventory(value, *, check_roots=False):
    index = defaultdict(list)
    included, skipped = [], []
    with transaction(value, full=True) as (db, info):
        if info["schema_version"] != 2:
            raise ValueError("Protected inventory required")
        if check_roots:
            from . import volumes
            pins = volumes.pins(db)
        for number, root in db.execute("SELECT id,root FROM locations WHERE kind='local' ORDER BY id"):
            if check_roots and volumes.check((number, "local", root), pins)[0] != "match":
                skipped.append(number)
                continue
            row = db.execute("""
                SELECT s.id,s.state,p.after_scan FROM scans s
                LEFT JOIN volume_pins p ON s.location_id=p.location_id
                WHERE s.location_id=? ORDER BY s.id DESC LIMIT 1
            """, (number,)).fetchone()
            if not row or row[1] != "complete" or row[2] is None or row[0] <= row[2]:
                skipped.append(number)
                continue
            included.append((number, row[0]))
            for path, size in db.execute(
                    "SELECT relative_path,size_bytes FROM observations WHERE scan_id=?", (row[0],)):
                index[path.rsplit("/", 1)[-1]].append((number, path, size))
    return index, included, skipped


def classify(files, index, available):
    names = set()
    for name in files:
        if (name.lower().endswith((".gguf", ".safetensors")) and name.isprintable()
                and len(name) <= 512 and not any(c in name for c in "*?[]:\\")
                and all(p not in ("", ".", "..") for p in name.split("/"))):
            names.add(name)
    if not names:
        return "no_literal_weights", 0, 0
    if not available:
        return "no_eligible_inventory", len(names), 0
    # A candidate package must share one location and one relative prefix.
    groups = Counter()
    for name in names:
        for location, path, size in index.get(name.rsplit("/", 1)[-1], ()):
            if size > 0 and (path == name or path.endswith("/" + name)):
                groups[location, path[:-len(name)]] += 1
    best = max(groups.values(), default=0)
    if not best:
        label = "no_filename_evidence"
    elif best < len(names):
        label = "partial_evidence"
    elif len(groups) > 1:
        label = "ambiguous"
    else:
        label = "filename_candidate"
    return label, len(names), best


def reconcile(value, catalog, *, families=False, ollama_location=None, names=False,
              hf_location=None, repositories=False):
    items = parse(catalog, legacy_files=True)
    return reconcile_items(value, items, families=families, ollama_location=ollama_location,
                           names=names, hf_location=hf_location, repositories=repositories)


def reconcile_items(value, items, *, families=False, ollama_location=None, names=False,
                    hf_location=None, repositories=False, check_roots=False, snapshot=None):
    index, included, skipped = (inventory(value, check_roots=check_roots)
                                if snapshot is None else snapshot)
    entries = []
    for (kind, key), item in sorted(items.items()):
        if kind != "models":
            continue
        common = item.get("files", [])
        for variant in item.get("variants") or [{}]:
            files = common + variant.get("files", [])
            label, expected, matched = classify(files, index, bool(included))
            entries.append(dict(key=key, variant=variant.get("key"), status=item["status"],
                                evidence=label, literal_weights=expected, best_group=matched))
    result = dict(scope="saved_local_metadata", scans=included, skipped_local_ids=skipped,
                local_files=sum(map(len, index.values())), models=len({r["key"] for r in entries}),
                counts=dict(Counter(r["evidence"] for r in entries)),
                review=bool(skipped or not included), entries=entries)
    if families:
        from .families import annotate
        result["groups"] = annotate(entries, index, items)
    if ollama_location is not None:
        from .ollama_evidence import evidence
        result["ollama"] = evidence(value, ollama_location, index, entries, names)
    if hf_location is not None:
        from .hf_evidence import evidence as hf_evidence
        result["hf"] = hf_evidence(value, hf_location, items, repositories)
    return result
