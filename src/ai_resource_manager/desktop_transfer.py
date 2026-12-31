# SPDX-License-Identifier: GPL-3.0-only
"""Build an isolated per-selection job without editing the user's catalog."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
from . import download_job, bundle_verification, recovery
from .desktop_discovery import review
from .schema import require


class Selection:
    def __init__(self, snapshot, chosen, target, reserve):
        rules, self.commit, files = snapshot
        result = review(snapshot, chosen)
        require(1 <= len(chosen) <= 128 and not result["issues"]
                and 0 < result["total"] < 2**63, "Review the selected files")
        if len(chosen) == 2 and result["total"] < 10_000_000:
            self.listing_sizes = dict(files)
        self.names = sorted(chosen)
        self.repo = rules["repository"]
        self.pins = {name: rules.get("hashes", {}).get(name, "") for name in self.names}
        require(all(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
                    for value in self.pins.values()), "Missing SHA-256")
        self.entries = [dict(path=k, size_bytes=files[k], sha256=self.pins[k]) for k in self.names]
        require(Path(target).is_absolute(), "Choose an absolute directory")
        self.target = target
        self.reserve = reserve
        self.size = result["total"]
        self.pin = result["pin"]
        siblings = [dict(rfilename=k, size=v) for k, v in files.items()]
        for entry in siblings:
            if entry["rfilename"] in self.pins:
                entry["lfs"] = dict(size=entry["size"], sha256=self.pins[entry["rfilename"]])
        self.snapshot = json.dumps(dict(format="hf_model_info_v1", complete=True, revision=self.commit,
                                       model_info=dict(id=self.repo, sha=self.commit, siblings=siblings)))

    @contextmanager
    def inputs(self):
        row = dict(key="desktop-model", name="Desktop selection", status="approved",
                   source=dict(provider="huggingface", repo_id=self.repo), revision=self.commit,
                   size_bytes=self.size, files=self.names)
        # The private catalog describes the selected item. Transfer approval is separate.
        with TemporaryDirectory() as base:
            catalog = Path(base)/"catalog.json"
            listing = Path(base)/"listing.json"
            catalog.write_text(json.dumps(dict(schema_version=1, kind="models", items=[row])))
            listing.write_text(self.snapshot)
            yield dict(catalog=catalog, listing=listing, select="models/desktop-model", pin=self.pin,
                       target=self.target, reserve=self.reserve, limit_bytes=self.size)

    def preview(self):
        with self.inputs() as args:
            view = download_job.preview(**args)
        plan = view["plan"]
        require(plan["files"] == self.entries and plan["total_bytes"] == self.size
                and plan["commit"] == self.commit and plan["repository"] == self.repo
                and plan["metadata_pin"] == self.pin, "Unexpected selection")
        return view

    def execute(self, reviewed, *, approval, cancel, notify):
        require(type(approval) is str and approval == reviewed["approval_fingerprint"]
                and reviewed == self.preview(), "Approval or plan changed")
        with self.inputs() as args:
            download_job.publish(**args, approval=approval, allow_download=True,
                                 cancel=cancel, notify=notify)
        notify(dict(state="published"))
        result = bundle_verification.verify_bundle(self.target, reviewed["expected_manifest_sha256"],
                                                   self.pins.items())
        if len(self.names) > 1:
            return result
        return dict(result, file_sha256=result["files"][0]["sha256"])

    def inspect(self):
        try:
            return recovery.inspect(self.target)
        except Exception:
            return "unavailable"
