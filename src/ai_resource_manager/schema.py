# SPDX-License-Identifier: GPL-3.0-only
"""Version 1 display metadata. No network calls, file resolution or execution."""
import re
from urllib.parse import urlsplit

KINDS = ("models", "harnesses", "datasets", "runtimes", "references", "ideas", "benchmarks")
STATES = ("candidate", "approved", "retired")
DETAILS = {"publisher", "format", "quantization", "runtime", "revision"}
COMMON = {"key", "name", "source", "size_bytes", "files"} | DETAILS
TEXT = {"family", "architecture", "parameters", "active_parameters", "license",
        "release_date", "hardware", "summary", "modification"}


class Invalid(ValueError):
    """Safe to display without disclosing submitted values."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def text(value):
    require(isinstance(value, str) and value.strip() and value.isprintable()
            and len(value) <= 512, "expected printable text")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value),
            "invalid key")


def source(value):
    require(isinstance(value, dict), "invalid source")
    if value.get("provider") == "https":
        require(set(value) == {"provider", "url"}, "expected HTTPS URL")
        url = value["url"]
        text(url)
        parsed = urlsplit(url)
        require(parsed.scheme == "https" and parsed.hostname and parsed.username is None
                and not parsed.query and not parsed.fragment and not any(c.isspace() for c in url)
                and chr(92) not in url, "expected plain HTTPS URL without credentials or query")
        _ = parsed.port
    else:
        require(set(value) == {"provider", "repo_id"} and
                value["provider"] in ("huggingface", "github", "gitlab"), "unknown source")
        text(value["repo_id"])
        parts = value["repo_id"].split("/")
        require(len(parts) == 2, "expected owner/repository")
        for part in parts:
            identifier(part)


def artifact(row):
    require(isinstance(row, dict), "expected object")
    identifier(row.get("key"))
    for field in (DETAILS | TEXT | {"name"}) & row.keys():
        text(row[field])
    if "source" in row:
        source(row["source"])
    for field in ("size_bytes", "context_length"):
        if field in row:
            require(type(row[field]) is int and row[field] > 0, "expected positive integer")
    for field in ("files", "tags", "evidence", "capabilities"):
        if field in row:
            values = row[field]
            require(isinstance(values, list), "expected list")
            for value in values:
                text(value)
                if field == "files":
                    require(chr(92) not in value and ":" not in value and
                            all(p not in ("", ".", "..") for p in value.split("/")),
                            "expected relative filename")
            require(len(values) == len(set(values)), "duplicate list item")


def validate(row, kind):
    allowed = COMMON | TEXT | {"status", "variants", "tags", "evidence",
                               "context_length", "capabilities"}
    artifact(row)
    require(row.keys() <= allowed, "unknown entry field")
    require(row.get("status", "candidate") in STATES, "invalid status")
    variants = row.get("variants", [])
    require(isinstance(variants, list) and (kind == "models" or "variants" not in row),
            "variants require a model and a list")
    keys = set()
    for variant in variants:
        artifact(variant)
        require(variant.keys() <= COMMON, "unknown variant field")
        require(variant["key"] not in keys, "duplicate variant")
        keys.add(variant["key"])
    return dict(row, kind=kind, status=row.get("status", "candidate"),
                name=row.get("name", row["key"]))
