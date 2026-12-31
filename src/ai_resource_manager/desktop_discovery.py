# SPDX-License-Identifier: GPL-3.0-only
"""Public repository lookup and non-executable selection review."""
import re
from . import hf_https, listings, model_weights
from .hf_request import model_url
from .transfer_shards import check_selection


def lookup(repo, revision, *, consent=False, with_hashes=False):
    if consent is not True:
        raise ValueError("Explicit metadata request required")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}", repo):
        raise ValueError("Enter owner/model")
    if not revision:
        raise ValueError("Enter a revision")
    model_url(repo, revision)
    if with_hashes:
        response, pins = hf_https.public_metadata(repo, revision, allow_metadata=True, with_hashes=True)
    else:
        response = hf_https.public_metadata(repo, revision, allow_metadata=True)
    rules = dict(repository=repo, provider="huggingface", kind="models", revision=revision,
                 revision_type="commit_like" if re.fullmatch("[0-9a-fA-F]{40}", revision) else "other")
    files, commit = listings.validate_listing(response, rules)
    if not 0 < len(files) <= 5000:
        raise ValueError("Expected 1 to 5000 files")
    if with_hashes:
        rules["hashes"] = pins
    return rules, commit, files


def review(snapshot, chosen):
    rules, commit, files = snapshot
    if not chosen or not set(chosen) <= files.keys() or len(chosen) != len(set(chosen)):
        raise ValueError("Invalid selection")
    issues = listings.shard_issues(chosen)
    try:
        check_selection(chosen)
    except ValueError:
        if not issues:
            issues.append("review_weight_combination_or_numbering")
    weights = model_weights.assess(files, chosen, issues)
    if weights != "weights_present":
        issues.append(weights)
    if len(chosen) > 128:
        issues.append("over_128_files")
    unknown = sum(files[k] is None for k in chosen)
    known = sum(files[k] or 0 for k in chosen)
    if known >= 2**63:
        issues.append("payload_too_large")
    if unknown:
        issues.append("unknown_size")
    if any(files[k] == 0 for k in chosen):
        issues.append("zero_byte_file")
    return dict(known=known, total=None if unknown else known, unknown=unknown,
                issues=issues, pin=listings.metadata_pin(rules, commit, files, chosen),
                approved=False, executable=False, contents_verified=False)


def evidence(path, size, rows):
    hits = [r[3] for r in rows if r[0] == path.rsplit("/", 1)[-1]]
    if not hits:
        return "No name match"
    if size is None or any(n is None for n in hits):
        return "Name only"
    if any(n != size for n in hits):
        return "Size conflict"
    return "Name + size only"

def shard_family(path, files):
    """Return only explicitly listed members of the same numbered group."""
    match = listings.SHARD.fullmatch(path)
    if not match or path not in files:
        return []
    key = match[1], match[4]
    members = []
    for name in files:
        parsed = listings.SHARD.fullmatch(name)
        if parsed and (parsed[1], parsed[4]) == key:
            members.append(name)
    check_selection(members)
    return sorted(members)
