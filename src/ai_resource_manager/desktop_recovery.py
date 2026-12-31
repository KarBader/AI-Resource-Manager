# SPDX-License-Identifier: GPL-3.0-only
"""Rebuild a pinned two-file plan before asking for a fresh recovery approval."""
from contextlib import contextmanager
import json
from pathlib import Path

from . import bundle_verification, destination, live_recovery, recovery, transfer_records as records
from .desktop_transfer import Selection
from .schema import require


class RecoveryJob:
    recovering = True

    def __init__(self, source, target):
        self.source = str(source)
        self.target = str(target)

    def inspect(self):
        try:
            return recovery.inspect(self.target)
        except Exception:
            return "unavailable"

    @contextmanager
    def inputs(self):
        require(Path(self.source).is_absolute() and Path(self.target).is_absolute(), "Use absolute paths")
        source, identity = destination.existing(self.source)
        target, _ = destination.existing(self.target)
        require(recovery.inspect(source) == "partial_review" and recovery.inspect(target) == "empty",
                "Choose a partial source and an empty destination")
        record = records.load(source, identity)
        plan = record["plan"]
        pins = {item["path"]: item["sha256"] for item in plan["files"]}
        files = record.get("listing_sizes", {item["path"]: item["size_bytes"] for item in plan["files"]})
        rules = dict(repository=plan["repository"], provider="huggingface", kind="models", hashes=pins)
        job = Selection((rules, plan["commit"], files), sorted(pins), str(target), plan["reserve_bytes"])
        with job.inputs() as args:
            args.pop("limit_bytes")
            yield plan, record["plan_fingerprint"], args

    def preview(self):
        with self.inputs() as (original, fingerprint, args):
            view = live_recovery.preview(original, fingerprint, **args)
        plan = view["recovery_plan"]
        manifest = dict(format="arm-hf-bundle-v1", simulated=False, fingerprint=view["plan_fingerprint"],
                        publication_id=view["approval_fingerprint"], repository=plan["repository"],
                        metadata_pin=plan["metadata_pin"], total_bytes=plan["total_bytes"], commit=plan["commit"],
                        files=[dict(item, upstream_matched=True) for item in plan["files"]])
        expected = records.digest(json.dumps(manifest, sort_keys=True, indent=2).encode("ascii"))
        return dict(view, plan=plan, expected_manifest_sha256=expected, source=self.source)

    def execute(self, reviewed, *, approval, cancel, notify):
        require(type(approval) is str and approval == reviewed["approval_fingerprint"]
                and reviewed == self.preview(), "Recovery changed")
        with self.inputs() as (original, fingerprint, args):
            live_recovery.publish(original, fingerprint, allow_download=True, approval=approval,
                                  cancel=cancel, notify=notify, **args)
        notify(dict(state="published"))
        pins = [(item["path"], item["sha256"]) for item in reviewed["plan"]["files"]]
        return bundle_verification.verify_bundle(self.target, reviewed["expected_manifest_sha256"], pins)
