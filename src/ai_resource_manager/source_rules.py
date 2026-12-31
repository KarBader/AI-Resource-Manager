# SPDX-License-Identifier: GPL-3.0-only
"""Interpret catalog declarations without resolving remote resources."""
from fnmatch import fnmatchcase
import re
from urllib.parse import urlsplit

from .schema import require, source


def strings(value):
    require(isinstance(value, list) and all(isinstance(v, str) for v in value),
            "Invalid source list")
    require(len(set(value)) == len(value), "Duplicate source rule")
    return value


def check_path(name, *, pattern=False):
    require(0 < len(name) <= 512 and name.isprintable()
            and all(p and p not in (".", "..") and not p.endswith((" ", "."))
                    for p in name.split("/"))
            and not any(c in name for c in '\\:<>|"[]')
            and (pattern or not any(c in name for c in "*?")),
            "Unsafe or unsupported file rule")


def matches(name, include, exclude):
    """Match one hypothetical repository path. Empty includes select nothing."""
    check_path(name)
    for rule in [*include, *exclude]:
        check_path(rule, pattern=True)
    return (any(fnmatchcase(name, p) for p in include)
            and not any(fnmatchcase(name, p) for p in exclude))


def interpret(item, row, details):
    legacy = item.get("legacy_rules")
    choice = next((v for v in item.get("variants", []) if v["key"] == row["variant"]), {})
    fallback, exclude, token = [], [], None
    issues = []
    if legacy is not None:
        spec = {}
        if "repo_id" in legacy:
            spec = dict(provider="huggingface", repo_id=legacy["repo_id"])
            source(spec)
        fallback = strings(legacy.get("fallback_repo_ids", []))
        for repo in fallback:
            source(dict(provider="huggingface", repo_id=repo))
        token = legacy.get("requires_token")
        require("requires_token" not in legacy or type(token) is bool, "Invalid token flag")
        revision = legacy.get("revision")
        include = strings(legacy.get("allow_patterns", []))
        exclude = strings(legacy.get("ignore_patterns", []))
        issues.append("legacy_declaration")
    else:
        spec = choice.get("source", item.get("source", {}))
        revision = choice.get("revision")
        if spec == item.get("source", {}):
            revision = revision or item.get("revision")
        include = strings(item.get("files", []) + choice.get("files", []))
    provider = spec.get("provider")
    if not provider:
        issues.append("source_missing")
    if provider == "https":
        url = urlsplit(spec["url"])
        try:
            port = url.port
        except ValueError:
            raise ValueError("Invalid URL port") from None
        require(url.scheme == "https" and url.hostname and port != 0
                and not any(c in spec["url"] for c in "\\?#"), "Unsupported URL")
        issues.append("url_requires_review")
    if revision is not None:
        require(isinstance(revision, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,255}",
                                                          revision)
                and ".." not in revision and "//" not in revision
                and not revision.endswith(("/", ".")), "Unsupported revision")
        rev_type = "commit_like" if re.fullmatch(r"[a-fA-F0-9]{40}", revision) else "named"
    else:
        rev_type = "unspecified"
        issues.append("revision_unspecified")
    for rule in include + exclude:
        check_path(rule, pattern=True)
    patterns = sum("*" in p or "?" in p for p in include)
    mode = "unspecified" if not include else "patterns" if patterns else "literal"
    if not include:
        issues.append("file_scope_unresolved")
    if patterns or exclude:
        issues.append("listing_required")
    if token:
        issues.append("access_review")
    if fallback:
        issues.append("fallback_review")
    result = dict(kind=row["kind"], key=row["key"], variant=row["variant"],
                  provider=provider, revision_type=rev_type, mode=mode,
                  literals=len(include)-patterns, patterns=patterns, exclusions=len(exclude),
                  fallback_count=len(fallback), token_hint=token, issues=issues)
    if details:
        result.update(repository=spec.get("repo_id"), revision=revision, include=include,
                      exclude=exclude, fallback_repositories=fallback)
    return result


def preview(items, selected, details=False):
    return dict(scope="offline_declarations", resolved=False, entries=[
        interpret(items[identity], row, details) for identity, row in selected.items()])
