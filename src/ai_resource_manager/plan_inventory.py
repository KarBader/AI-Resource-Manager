# SPDX-License-Identifier: GPL-3.0-only
"""Optional model evidence for drafts. No change to choices or capacity."""
import sqlite3

from .overview import overview
from .reconcile import reconcile_items


def warnings(db, items, selected, ollama_location, hf_location, snapshot=None):
    models = {}
    for identity, row in selected.items():
        if identity[0] == "models":
            item = items[identity]
            variants = [v for v in item.get("variants", []) if v["key"] == row["variant"]]
            models[identity] = dict(item, variants=variants)
    try:
        evidence = reconcile_items(db, models, families=True, check_roots=True, snapshot=snapshot,
                                   ollama_location=ollama_location, hf_location=hf_location)
    except (OSError, ValueError, sqlite3.Error, RecursionError, OverflowError):
        raise ValueError("Check protected inventory, selected store and latest scan") from None
    summary = overview(evidence)
    by_key = {item["key"]: item for item in summary["entries"]}
    rows = []
    for (kind, key), row in selected.items():
        entry = dict(kind=kind, key=key, variant=row["variant"])
        if kind != "models":
            entry.update(signals=["category_not_assessed"])
        else:
            model = by_key[key]
            variant = model["variants"][0]
            entry.update(signals=model["signals"], local_evidence=variant["evidence"],
                         family_hints=variant["family_hints"], hf=model["hf"],
                         ollama_ids=model["ollama_ids"])
        rows.append(entry)
    return dict(contents_verified=False, local_scans=evidence["scans"],
                skipped_local_ids=evidence["skipped_local_ids"],
                coverage_incomplete=summary["local_coverage_incomplete"],
                ollama_location=ollama_location, hf_location=hf_location,
                blob_scan=evidence.get("ollama", {}).get("blob_scan"),
                storage_scan=evidence.get("hf", {}).get("storage_scan"),
                entries=rows, store_review_groups=[
                    dict(group=i, **evidence["groups"][i-1]) for i in summary["review_groups"]],
                store_size_only=summary["size_only"])


def display_warnings(data):
    print("Inventory | Saved local metadata | Contents unverified")
    print("Local scans", data["local_scans"])
    if data["coverage_incomplete"]:
        print("WARNING | Incomplete local coverage | Skipped IDs", data["skipped_local_ids"])
    for store in ("ollama_location", "hf_location"):
        print(store, data[store] if data[store] is not None else "not requested")
    for row in data["entries"]:
        label = row["kind"] + "/" + row["key"]
        if row["variant"]:
            label += "@" + row["variant"]
        print(label, "|", ", ".join(row["signals"]))
    for group in data["store_review_groups"]:
        print("Store-wide review | Group", group["group"], group["family"], group["layout"])
    for match in data["store_size_only"]:
        print("Store-wide size hint | Registration", match["registration_id"],
              "| Bytes", match["bytes"], "| Locations", match["locations"])
