# SPDX-License-Identifier: GPL-3.0-only
"""Read catalog display fields without resolving or fetching resources."""
import json
import re

from .schema import Invalid, require, validate, KINDS

LIMIT = 1024 * 1024


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def invalid_constant(value):
    raise ValueError("nonstandard JSON constant")


def parse(path, *, legacy_files=False, source_rules=False):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular file")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("over 1 MiB")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    versioned = "schema_version" in data
    if versioned:
        require(type(data["schema_version"]) is int and data["schema_version"] == 1,
                "unsupported schema version")
        require(set(data) == {"schema_version", "kind", "items"}, "invalid catalog fields")
    if "models" in data and "kind" not in data and "items" not in data:
        kind, rows = "models", data["models"]
    else:
        kind, rows = data.get("kind"), data.get("items")
    if kind not in KINDS or not isinstance(rows, list):
        raise ValueError("unknown kind or missing list")
    items = {}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("expected an entry object")
        key = row.get("key")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", key):
            raise ValueError("invalid key")
        name = row.get("name", row.get("repo_id", key))
        if not isinstance(name, str) or not name.strip() or not name.isprintable() or len(name) > 256:
            raise ValueError("invalid display name")
        identity = (kind, key)
        if identity in items:
            raise ValueError("duplicate entry")
        if versioned:
            try:
                items[identity] = validate(row, kind)
            except Invalid as exc:
                raise Invalid(f"entry {number}: {exc}") from exc
        else:
            items[identity] = dict(kind=kind, key=key, name=name, status="unreviewed")
            if legacy_files and "models" in data and kind == "models":
                if isinstance(row.get("repo_id"), str):
                    items[identity]["legacy_repo_id"] = row["repo_id"]
                if source_rules:
                    fields = ("allow_patterns", "ignore_patterns", "fallback_repo_ids",
                              "requires_token", "revision", "repo_id")
                    items[identity]["legacy_rules"] = {k: row[k] for k in fields if k in row}
                patterns = row.get("allow_patterns", [])
                if isinstance(patterns, list) and all(isinstance(x, str) for x in patterns):
                    items[identity]["files"] = patterns
    return items


def browse(source, single=False):
    entries, warnings = {}, []
    try:
        if source.is_symlink():
            raise ValueError("linked source")
        if single:
            paths = [source]
        else:
            paths = sorted((p for p in source.iterdir() if p.suffix.lower() == ".json"),
                           key=lambda p: p.name)
    except FileNotFoundError:
        paths = []
        if single:
            warnings.append("Missing catalog")
    except (OSError, ValueError):
        paths = []
        warnings.append("Cannot read catalog source")
    for path in paths:
        try:
            batch = parse(path)
            if entries.keys() & batch.keys():
                warnings.append(f"{ascii(path.name)} skipped for conflicting keys")
                continue
            entries.update(batch)
        except Invalid as exc:
            warnings.append(f"{ascii(path.name)} skipped ({exc})")
        except (ValueError, OSError, RecursionError) as exc:
            warnings.append(f"{ascii(path.name)} skipped ({type(exc).__name__})")
    return dict(items=[entries[k] for k in sorted(entries)], warnings=warnings)
