# SPDX-License-Identifier: GPL-3.0-only
"""Summarize planning evidence without reading files or contacting providers."""
from collections import Counter

from .model_weights import COMPONENT_REVIEW


def classify(row, source, listing):
    identity = {k: row[k] for k in ("kind", "key", "variant")}
    for evidence in (source, listing):
        if evidence is not None and any(evidence[k] != v for k, v in identity.items()):
            raise ValueError("Planning evidence out of order")

    flags = []
    if not source["provider"]:
        flags.append("source_missing")
    elif source["provider"] == "https":
        flags.append("url_requires_review")
    if source["mode"] == "unspecified":
        flags.append("scope_unresolved")
    if source["fallback_count"]:
        flags.append("fallback_review")
    if source["token_hint"]:
        flags.append("authentication_review")

    if listing is None:
        status = "review_required" if flags else "listing_required"
        size = row["declared_bytes"]
    else:
        size = listing["total_bytes"]
        if not listing["selection_complete"] or not listing["selected_count"]:
            flags.append("selection_incomplete")
        if "declared_size_mismatch" in listing["issues"]:
            flags.append("declared_size_mismatch")
        if row["kind"] == "models":
            evidence = listing.get("model_weights")
            if evidence == "weights_present":
                identity["model_weights"] = evidence
            else:
                flags.append(evidence if evidence in COMPONENT_REVIEW or evidence in (
                             "weights_missing", "shard_review",
                             "weight_format_review", "support_only", "weight_size_review")
                             else "weights_unassessed")
                identity["model_weights"] = flags[-1]
        local = listing.get("local_weights", {})
        if local.get("conflict_groups") or local.get("status") == "size_conflict":
            flags.append("local_conflict")
        if local.get("coverage_incomplete"):
            flags.append("coverage_incomplete")
        if local.get("status") in ("partial_group", "multiple_groups_review",
                                   "ambiguous_basenames", "unknown_or_empty_weight",
                                   "no_supported_weights"):
            flags.append("local_review")
        status = "review_required" if flags or size is None else "ready_for_review"

    if size is None:
        flags.append("size_unknown")
    if source["revision_type"] != "commit_like" and not (listing and listing.get("pin_matched")):
        flags.append("revision_unpinned")
    if "catalog_review" in row["issues"]:
        flags.append("catalog_review")
    return dict(identity, status=status, flags=flags)


def summarize(report):
    entries = report["entries"]
    sources = report["sources"]["entries"]
    listings = report["listings"]["entries"] if "listings" in report else [None] * len(entries)
    if not len(entries) == len(sources) == len(listings):
        raise ValueError("Planning evidence count mismatch")
    rows = [classify(*items) for items in zip(entries, sources, listings)]
    return dict(entries=rows, statuses=dict(Counter(r["status"] for r in rows)),
                flags=dict(Counter(flag for r in rows for flag in r["flags"])))
