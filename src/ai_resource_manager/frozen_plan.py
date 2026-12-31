# SPDX-License-Identifier: GPL-3.0-only
"""Build one offline, reviewable transfer specification. No transfer capability."""
from dataclasses import dataclass
import hashlib
import json
import re
import unicodedata

from . import destination, health, listings, readiness
from .catalog import invalid_constant, unique
from .hf_metadata import normalize
from .planning import draft
from .schema import require


@dataclass(frozen=True)
class FrozenPlan:
    canonical: bytes

    @property
    def fingerprint(self):
        return hashlib.sha256(self.canonical).hexdigest()

    def review(self, approval=None):
        if approval is not None:
            require(approval == self.fingerprint, "Plan changed or fingerprint incorrect")
        return dict(plan=json.loads(self.canonical), fingerprint=self.fingerprint,
                    approved=approval is not None, executable=False, contents_verified=False)


def snapshot(path, rules):
    require(path.is_file() and not path.is_symlink(), "Expected regular listing")
    with path.open("rb") as stream:
        raw = stream.read(listings.LIMIT + 1)
    require(len(raw) <= listings.LIMIT, "Listing too large")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=invalid_constant)
    hashes = {}
    if isinstance(data, dict) and data.get("format") == "hf_model_info_v1":
        normalized = normalize(data)
        for obj in data["model_info"]["siblings"]:
            digest = (obj.get("lfs") or {}).get("sha256")
            if digest is not None:
                require(isinstance(digest, str) and re.fullmatch("[a-fA-F0-9]{64}", digest),
                        "Invalid upstream SHA-256")
                hashes[obj["rfilename"]] = digest.lower()
        data = normalized
    files, commit = listings.validate_listing(data, rules)
    return files, commit, hashes


def portable(paths):
    seen = {}
    for path in paths:
        prefix = []
        for part in path.split("/"):
            prefix.append(part)
            key = unicodedata.normalize("NFC", "/".join(prefix)).casefold()
            # Distinguish files from directories even on case-insensitive volumes.
            value = (tuple(prefix), len(prefix) == len(path.split("/")))
            require(seen.setdefault(key, value) == value, "Ambiguous target paths")
            require(not part.endswith((" ", ".")) and not re.fullmatch(
                r"con|prn|aux|nul|com[1-9]|lpt[1-9]", part.split(".")[0].lower()),
                "Nonportable file name")


def build(catalog, select, listing, pin, target, reserve=0, protected=()):
    require(isinstance(target, str) and target.strip(), "Explicit destination required")
    require(type(reserve) is int and reserve >= 0, "Invalid reserve")
    report = draft([catalog], [select], sources=True, details=True)
    row, = report["entries"]
    rules, = report["sources"]["entries"]
    require(row["kind"] == "models" and rules["provider"] == "huggingface",
            "Expected one Hugging Face model")
    listings.check_pins([pin], 1)
    files, commit, hashes = snapshot(listing, rules)
    item = listings.resolve_files(files, commit, rules, row, True, pin, assess_weights=True)
    summary = listings.summarize([item])
    directory, identity = destination.existing(target)
    dest = destination.preview(report, target, reserve, protected=protected)
    report["destination"] = dest
    report["listings"] = dict(entries=[item], summary=summary,
                              capacity=destination.listing_capacity(dest, summary))
    report["health"] = health.summarize(report)
    result = readiness.assess(report)
    require(result["status"] == "eligible_for_approval",
            "Plan unavailable. Check " + ", ".join(result["blockers"] + result["review"]))
    require(not any(directory.iterdir()), "Use an empty dedicated destination")
    require(destination.existing(target) == (directory, identity), "Destination changed")
    portable(f["path"] for f in item["files"])
    selected = [dict(f, sha256=hashes.get(f["path"])) for f in item["files"]]
    payload = dict(format="arm-plan-v1", kind=row["kind"], key=row["key"], variant=row["variant"],
                   provider=rules["provider"], repository=rules["repository"],
                   revision=rules["revision"], commit=commit.lower(), metadata_pin=item["metadata_pin"],
                   include=sorted(rules["include"]), exclude=sorted(rules["exclude"]),
                   files=selected, total_bytes=item["total_bytes"], destination=str(directory),
                   directory_identity=identity, reserve_bytes=reserve, existing_files="refuse",
                   protected_dirs=sorted(str(destination.existing(p)[0]) for p in protected))
    return FrozenPlan(json.dumps(payload, sort_keys=True, ensure_ascii=True,
                                 separators=(",", ":")).encode("ascii"))
