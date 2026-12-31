# SPDX-License-Identifier: GPL-3.0-only
"""Summarize an internal draft only. No I/O or authorization."""
BLOCK = {"source_missing", "scope_unresolved", "selection_incomplete", "size_unknown",
         "weights_missing", "weights_unassessed", "weight_size_review", "shard_review"}


def assess(report):
    if (report.get("state") != "draft" or report.get("executable") is not False
            or report.get("approval_required") is not True):
        raise ValueError("Readiness requires a non-executable draft")
    entries = report["entries"]
    health = report["health"]["entries"]
    listings = report.get("listings")
    files = listings["entries"] if listings is not None else [None] * len(entries)
    if not entries or not len(entries) == len(health) == len(files) == report["resources"]:
        raise ValueError("Unexpected readiness evidence count")

    blocks, reviews, rows = set(), set(), []
    dest = report.get("destination")
    if dest is None or dest["suggested"]:
        blocks.add("explicit_destination_required")
    if dest and dest["status"] != "preview_only":
        blocks.add("destination_" + dest["status"])
    if listings is not None:
        budget = listings.get("capacity", {})
        if budget.get("capacity") != "listed_bytes_fit":
            blocks.add("capacity_" + budget.get("capacity", "unchecked"))
        if listings["summary"]["total_bytes"] is None:
            blocks.add("listed_total_unknown")
    inventory = report.get("inventory", {})
    if inventory.get("coverage_incomplete"):
        reviews.add("coverage_incomplete")
    if inventory.get("store_review_groups") or inventory.get("store_size_only"):
        reviews.add("inventory_review")

    for entry, check, item in zip(entries, health, files):
        identity = {k: entry[k] for k in ("kind", "key", "variant")}
        for evidence in (check, item):
            if evidence is not None and any(evidence[k] != v for k, v in identity.items()):
                raise ValueError("Readiness evidence out of order")
        flags = set(check["flags"])
        blocked, review = flags & BLOCK, flags - BLOCK
        if entry["catalog_status"] != "approved":
            review.add("catalog_review")
        if "overlapping_file_lists" in entry["issues"]:
            review.add("overlapping_file_lists")
        if item is None:
            blocked.add("listing_required")
        else:
            if not item["selection_complete"] or not item["selected_count"]:
                blocked.add("selection_incomplete")
            if item["total_bytes"] is None or item["unknown_sizes"]:
                blocked.add("listed_total_unknown")
            if item.get("pin_matched") != "metadata":
                review.add("metadata_pin_required")
            if item.get("local_weights", {}).get("status") == "name_size_candidate":
                review.add("possible_local_copy")
            if check["status"] != "ready_for_review" and not blocked and not review:
                review.add("health_review")
        blocks.update(blocked)
        reviews.update(review)
        rows.append(dict(identity, blockers=sorted(blocked), review=sorted(review)))
    status = "blocked" if blocks else "review_required" if reviews else "eligible_for_approval"
    return dict(status=status, blockers=sorted(blocks), review=sorted(reviews), entries=rows,
                approved=False, executable=False, contents_verified=False)


def display(result):
    print("Download readiness |", result["status"], "| Draft only | No approval or transfer")
    for label, field in (("Blockers", "blockers"), ("Review", "review")):
        print(label, len(result[field]), "|", ", ".join(result[field]) or "none")
    for row in result["entries"]:
        if row["blockers"] or row["review"]:
            resource = row["kind"] + "/" + row["key"]
            if row["variant"]:
                resource += "@" + row["variant"]
            print(" ", resource, "|", ", ".join(row["blockers"] + row["review"]))
