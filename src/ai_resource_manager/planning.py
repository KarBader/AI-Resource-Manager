# SPDX-License-Identifier: GPL-3.0-only
"""Offline selection drafts. No transfer operations or persistent state."""
from .catalog import parse
from .schema import KINDS, identifier, require


def selection(text):
    resource, sep, variant = text.partition("@")
    kind, _, key = resource.partition("/")
    require(kind in KINDS, "Unknown resource category")
    identifier(key)
    if sep:
        identifier(variant)
    return (kind, key), variant or None


def describe(item, choice):
    require(item["status"] != "retired", "Retired resources cannot enter a draft")
    variants = {v["key"]: v for v in item.get("variants", [])}
    if variants and choice is None:
        raise ValueError("Select a variant with @ followed by one of " + ", ".join(sorted(variants)))
    require(choice is None or choice in variants, "Unknown variant")
    variant = variants.get(choice, {})
    source = variant.get("source", item.get("source", {}))
    provider = source.get("provider")
    legacy = item["status"] == "unreviewed"
    if legacy and item.get("legacy_repo_id"):
        provider = "legacy_repository_hint"
    revision = variant.get("revision")
    if "source" not in variant or source == item.get("source"):
        revision = revision or item.get("revision")
    size = (variant if choice else item).get("size_bytes")
    common = item.get("files", [])
    extra = variant.get("files", [])
    issues = []
    if item["status"] != "approved":
        issues.append("catalog_review")
    if legacy:
        issues.append("legacy_metadata")
    if not provider:
        issues.append("source_missing")
    if not revision:
        issues.append("revision_unspecified")
    if not common and not extra:
        issues.append("files_unspecified")
    if set(common).intersection(extra):
        issues.append("overlapping_file_lists")
    if size is None:
        issues.append("size_unknown")
    return dict(kind=item["kind"], key=item["key"], variant=choice,
                catalog_status=item["status"], provider=provider,
                revision_declared=bool(revision), declared_bytes=size,
                common_file_specs=len(common), variant_file_specs=len(extra),
                issues=issues)


def draft(catalogs, selections, *, db=None, ollama_location=None, hf_location=None,
          sources=False, details=False, listings=None, pins=None, snapshot=None, assess_weights=False):
    require(pins is None or listings, "Pins require listings")
    require(not listings or sources, "Listings require --sources")
    require(not details or sources, "Source details require --sources")
    if db is None and (ollama_location is not None or hf_location is not None):
        raise ValueError("Store checks require --db")
    require(catalogs and selections, "Specify catalogs and selections")
    items = {}
    for path in catalogs:
        try:
            incoming = parse(path, legacy_files=True, source_rules=sources)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            raise ValueError("Check catalog format and accessibility") from None
        require(not items.keys() & incoming.keys(), "Conflicting catalog identities")
        items.update(incoming)
    selected = {}
    for text in selections:
        identity, variant = selection(text)
        require(identity in items, "Selection missing from catalogs")
        require(identity not in selected, "Select each resource once per draft")
        selected[identity] = describe(items[identity], variant)
    entries = list(selected.values())
    unknown = sum(row["declared_bytes"] is None for row in entries)
    known = sum(row["declared_bytes"] or 0 for row in entries)
    report = dict(plan_version=1, state="draft", executable=False, approval_required=True,
                resources=len(entries), known_declared_bytes=known, unknown_sizes=unknown,
                total_declared_bytes=None if unknown else known, entries=entries)
    if sources:
        from .source_rules import preview
        report["sources"] = preview(items, selected, details)
    if listings:
        from .listings import preview as listing_preview
        report["listings"] = listing_preview(listings, items, selected, details, pins, snapshot, assess_weights)
    if db is not None:
        from .plan_inventory import warnings
        report["inventory"] = warnings(db, items, selected, ollama_location, hf_location, snapshot)
    return report
