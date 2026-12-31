# SPDX-License-Identifier: GPL-3.0-only
"""Summarize selected evidence without promoting hints to verified matches."""
from collections import Counter, defaultdict


def overview(report):
    models = {}
    signals = defaultdict(set)
    review = set()
    for row in report["entries"]:
        key = row["key"]
        model = models.setdefault(key, dict(key=key, status=row["status"],
                                            variants=[], ollama_ids=[], hf=[]))
        label = row["evidence"]
        model["variants"].append(dict(variant=row["variant"], evidence=label,
                                      family_hints=row["hints"]))
        if label in ("ambiguous", "partial_evidence"):
            review.add(key)
            signals[key].add(label)
        if label == "filename_candidate":
            signals[key].add(label)
        signals[key].update(h["relation"] for h in row["hints"])

    size_hints = []
    for entry in report.get("ollama", {}).get("entries", []):
        for key in entry["catalog_key_hints"]:
            models[key]["ollama_ids"].append(entry["id"])
            signals[key].add("registration_name")
        if entry["size_only_locations"]:
            size_hints.append(dict(registration_id=entry["id"], bytes=entry["model_bytes"],
                                   locations=entry["size_only_locations"]))
    for entry in report.get("hf", {}).get("entries", []):
        for key in entry["repository_key_hints"]:
            models[key]["hf"].append(dict(id=entry["id"], status=entry["status"]))
            signals[key].add("hf_" + entry["status"])

    counts = Counter()
    for key, model in models.items():
        if not signals[key]:
            signals[key].add("coverage_incomplete" if report["review"] else "no_hint_in_scope")
        model["signals"] = sorted(signals[key])
        counts.update(model["signals"])
    groups = [i for i, group in enumerate(report["groups"], 1)
              if group["layout"].startswith("review")]
    return dict(models=len(models), model_counts=dict(sorted(counts.items())),
                local_coverage_incomplete=report["review"],
                ollama_location=report.get("ollama", {}).get("location_id"),
                hf_location=report.get("hf", {}).get("location_id"),
                review_keys=sorted(review), review_groups=groups, size_only=size_hints,
                contents_verified=False, entries=list(models.values()))


def display(data):
    print("Catalog overview | Metadata hints only | Contents unverified")
    print("Local coverage incomplete", data["local_coverage_incomplete"])
    for name in ("ollama_location", "hf_location"):
        print(name, data[name] if data[name] is not None else "not requested")
    print("Catalog models", data["models"])
    for entry in data["entries"]:
        print(entry["key"], "|", entry["status"], "|", ", ".join(entry["signals"]))
    print("Model counts (overlap)", data["model_counts"])
    print("Review catalog keys", data["review_keys"])
    print("Review local groups", data["review_groups"])
    print("Size-only comparisons", data["size_only"])
