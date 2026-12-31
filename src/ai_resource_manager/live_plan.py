# SPDX-License-Identifier: GPL-3.0-only
"""Connect one explicitly authorized public metadata response to a draft."""
from .hf_https import PILOT, pilot_metadata, public_metadata
from .listings import check_pins, resolve_files, summarize, validate_listing
from .schema import require


def integrate(report, pins, details, *, allow_metadata=False, target=None, snapshot=None,
              assess_weights=False):
    require(allow_metadata is True and report["resources"] == 1
            and report["approval_required"] and not report["executable"]
            and "listings" not in report, "Expected one authorized draft")
    check_pins(pins, 1)
    rules = report["sources"]["entries"][0]
    require(rules["kind"] == "models" and rules["provider"] == "huggingface"
            and rules.get("include") and not rules["fallback_count"] and not rules["token_hint"],
            "Expected one public model with explicit files and no fallback or token")
    repo, revision = rules.get("repository"), rules.get("revision")
    if target is None:
        require(repo == PILOT and revision == "main", "Expected GPT-2 at main")
        data = pilot_metadata(allow_metadata=allow_metadata)
    else:
        require(isinstance(target, str) and repo and target == repo + (
            "@" + revision if revision is not None else ""), "Model or revision differs from consent")
        data = public_metadata(repo, revision, allow_metadata=allow_metadata)
    files, commit = validate_listing(data, rules)
    row = resolve_files(files, commit, rules, report["entries"][0], details,
                        pins[0] if pins else None, snapshot, assess_weights)
    if not details:
        report["sources"]["entries"] = [{k: rules[k] for k in (
            "kind", "key", "variant", "provider", "revision_type", "mode", "literals",
            "patterns", "exclusions", "fallback_count", "token_hint", "issues")}]
    report["listings"] = dict(scope="live_hf_metadata", verified=False,
                              repository_files=len(files), entries=[row], summary=summarize([row]))
    if target is not None:
        report["listings"]["repository_known_bytes"] = sum(n or 0 for n in files.values())
        report["listings"]["repository_unknown_sizes"] = sum(n is None for n in files.values())
