# SPDX-License-Identifier: GPL-3.0-only
"""Offline, unverified file selection from user-supplied repository snapshots."""
from fnmatch import fnmatchcase
import hashlib
import json
import re

from .catalog import unique, invalid_constant
from .schema import require
from .source_rules import check_path, interpret

LIMIT = 8 * 1024 * 1024


def load(path, rules):
    require(path.is_file() and not path.is_symlink(), "Expected a regular listing file")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "Listing exceeds 8 MiB")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=invalid_constant)
    if isinstance(data, dict) and data.get("format") == "hf_model_info_v1":
        from .hf_metadata import normalize
        data = normalize(data)
    return validate_listing(data, rules)


def validate_listing(data, rules):
    require(isinstance(data, dict) and set(data) == {
        "schema_version", "kind", "provider", "repo_id", "revision", "commit",
        "complete", "files"}, "Invalid listing fields")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1
            and data["complete"] is True, "Expected a complete v1 listing")
    require(rules["repository"] and data["kind"] == rules["kind"]
            and data["provider"] == rules["provider"]
            and data["repo_id"] == rules["repository"]
            and data["revision"] == rules["revision"], "Listing source mismatch")
    commit = data["commit"]
    require(isinstance(commit, str) and re.fullmatch("[0-9a-fA-F]{40}", commit)
            and (rules["revision_type"] != "commit_like"
                 or commit.lower() == rules["revision"].lower()), "Invalid listing commit")
    files = {}
    require(isinstance(data["files"], list), "Expected listing files")
    for entry in data["files"]:
        require(isinstance(entry, dict) and set(entry) == {"path", "size_bytes"},
                "Invalid listing entry")
        name, size = entry["path"], entry["size_bytes"]
        require(isinstance(name, str) and name not in files, "Invalid or duplicate path")
        check_path(name)
        require(size is None or type(size) is int and 0 <= size < 2**63, "Invalid file size")
        files[name] = size
    for name in files:
        require(all(name[:i] not in files for i, c in enumerate(name) if c == "/"),
                "File also used as directory")
    return files, commit


def metadata_pin(rules, commit, files, selected):
    """Bind a normalized snapshot and exact file selection to a commit."""
    payload = ["metadata-v1", rules["provider"], rules["kind"], rules["repository"],
               commit.lower(), sorted(files.items()), sorted(selected)]
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return commit.lower() + ":" + hashlib.sha256(raw).hexdigest()


def resolve(path, rules, row, details, expected=None, snapshot=None, assess_weights=False):
    files, commit = load(path, rules)
    return resolve_files(files, commit, rules, row, details, expected, snapshot, assess_weights)


def resolve_files(files, commit, rules, row, details, expected=None, snapshot=None, assess_weights=False):
    include, exclude = rules["include"], rules["exclude"]
    require(len(files) * (len(include) + len(exclude)) <= 5_000_000,
            "Listing and rule combination too large")
    missing, unmatched, blocked = [], [], []
    selected, excluded = set(), set()
    ignored = {n for n in files if any(fnmatchcase(n, p) for p in exclude)}
    for rule in include:
        wildcard = "*" in rule or "?" in rule
        hits = ({n for n in files if fnmatchcase(n, rule)} if wildcard
                else {rule} if rule in files else set())
        if not hits:
            (unmatched if wildcard else missing).append(rule)
        elif hits <= ignored:
            blocked.append(rule)
        excluded.update(hits & ignored)
        selected.update(hits - ignored)
    known = sum(files[n] or 0 for n in selected)
    unknown = sum(files[n] is None for n in selected)
    issues = [code for condition, code in (
        (not include, "file_scope_unresolved"), (missing, "missing_literals"),
        (unmatched, "unmatched_patterns"), (blocked, "fully_excluded_rules"),
        (not selected, "empty_selection")) if condition]
    issues.extend(shard_issues(selected))
    complete = not issues
    total = known if complete and not unknown else None
    if unknown:
        issues.append("unknown_file_sizes")
    if total is not None and row["declared_bytes"] not in (None, total):
        issues.append("declared_size_mismatch")
    result = dict(kind=row["kind"], key=row["key"], variant=row["variant"],
                  selection_complete=complete, selected_count=len(selected),
                  excluded_count=len(excluded), missing_literals=len(missing),
                  unmatched_patterns=len(unmatched), fully_excluded_rules=len(blocked),
                  known_bytes=known, unknown_sizes=unknown, total_bytes=total, issues=issues)
    if assess_weights and result["kind"] == "models":
        from .model_weights import assess
        result["model_weights"] = assess(files, selected, issues)
    if snapshot is not None:
        from .weight_evidence import compare
        result["local_weights"] = compare(row=result, files=files, selected=selected,
                                          snapshot=snapshot)
    if details or expected is not None:
        pin = None
        if total is not None:
            pin = metadata_pin(rules, commit, files, selected)
            if details:
                result["metadata_pin"] = pin
        if expected is not None:
            full = ":" in expected
            require(total is not None and expected.lower() == (pin if full else commit.lower()),
                    "Metadata pin mismatch or incomplete selection")
            result["pin_matched"] = "metadata" if full else "commit"
    if details:
        result.update(commit=commit, files=[dict(path=n, size_bytes=files[n])
                      for n in sorted(selected)], excluded=sorted(excluded),
                      missing=missing, unmatched=unmatched, blocked=blocked)
    return result


def preview(paths, items, selected, details, pins=None, snapshot=None, assess_weights=False):
    require(len(paths) == len(selected), "Supply one listing per selection in order")
    check_pins(pins, len(paths))
    try:
        entries = [resolve(path, interpret(items[key], row, True), row, details,
                           None if pins is None else pins[i], snapshot, assess_weights)
                   for i, (path, (key, row)) in enumerate(zip(paths, selected.items()))]
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError, OverflowError):
        raise ValueError("Check listing format and accessibility") from None
    return dict(scope="offline_listings", verified=False, entries=entries, summary=summarize(entries))


def summarize(entries):
    """Budget one independent copy per resource, including shared files."""
    known = sum(row["known_bytes"] for row in entries)
    incomplete = sum(not row["selection_complete"] for row in entries)
    unknown = sum(row["unknown_sizes"] for row in entries)
    return dict(selected_count=sum(row["selected_count"] for row in entries),
                incomplete_resources=incomplete, unknown_sizes=unknown,
                declared_size_mismatches=sum("declared_size_mismatch" in row["issues"]
                                             for row in entries),
                known_bytes=known, total_bytes=None if incomplete or unknown else known)


SHARD = re.compile(r"(.+)-([0-9]{5})-of-([0-9]{5})(\.(?:gguf|safetensors|bin))", re.I)


def shard_issues(selected):
    """Check selected names only. Never construct or select absent files."""
    groups = {}
    issues = set()
    for name in selected:
        match = SHARD.fullmatch(name)
        if not match:
            continue
        prefix, index, count, extension = match.groups()
        index, count = int(index), int(count)
        if not 1 <= index <= count:
            issues.add("invalid_shard_number")
        totals = groups.setdefault((prefix, extension), {})
        totals[count] = totals.get(count, 0) + 1
    for totals in groups.values():
        if len(totals) > 1:
            issues.add("conflicting_shard_totals")
        if any(found < expected for expected, found in totals.items()):
            issues.add("incomplete_shard_set")
    return sorted(issues)


def check_pins(pins, count):
    if pins is not None:
        require(isinstance(pins, (list, tuple)) and len(pins) == count
                and all(isinstance(pin, str) and re.fullmatch(
                    r"[0-9a-fA-F]{40}(:[0-9a-fA-F]{64})?", pin) for pin in pins),
                "Supply one commit or commit:digest per listing in order")
