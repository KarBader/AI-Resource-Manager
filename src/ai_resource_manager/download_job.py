# SPDX-License-Identifier: GPL-3.0-only
"""Blocking Linux download job for a worker thread. No GUI dependencies."""
from contextlib import contextmanager
import hashlib
import json
import math
import sys
import time

from . import bundle_verification, frozen_plan, hf_transfer, publication
from .schema import require
from .transfer_shards import check_selection


class Cancelled(Exception):
    """Staging stopped before publication. Preserve any partial."""


def _prepare(limit_bytes, inputs):
    require(sys.platform == "linux" and type(limit_bytes) is int and 0 < limit_bytes < 2**63,
            "Linux and an explicit positive byte budget required")
    frozen = frozen_plan.build(**inputs)
    plan = frozen.review()["plan"]
    files = plan["files"]
    require(plan["provider"] == "huggingface" and plan["kind"] == "models"
            and plan["revision"] == plan["commit"], "Pinned Hugging Face model required")
    require(0 < plan["total_bytes"] <= limit_bytes, "Selection exceeds budget")
    pins = {f["path"]: f["sha256"] for f in files}
    bundle_verification.planned_layout(files, plan["total_bytes"], pins)
    check_selection(pins)
    targets = {}
    for i, item in enumerate(files, 1):
        url = hf_transfer._file_url(plan, item)
        hf_transfer._validate_url(url)
        targets[item["path"]] = (i, url, item)
    token = hashlib.sha256(b"arm-download-job-v1\0" + str(limit_bytes).encode("ascii")
                           + b"\0" + frozen.canonical).hexdigest()
    manifest = dict(format="arm-hf-bundle-v1", simulated=False, fingerprint=frozen.fingerprint,
                    publication_id=token, commit=plan["commit"], total_bytes=plan["total_bytes"],
                    repository=plan["repository"], metadata_pin=plan["metadata_pin"],
                    files=[dict(item, upstream_matched=True) for item in files])
    raw = json.dumps(manifest, sort_keys=True, indent=2).encode("ascii")
    require(len(raw) <= 262144, "Selection exceeds verification manifest limit")
    view = dict(state="preview", approved=False, network_requested=False, plan=plan,
                plan_fingerprint=frozen.fingerprint, approval_fingerprint=token,
                expected_manifest_sha256=hashlib.sha256(raw).hexdigest(), limit_bytes=limit_bytes)
    return view, frozen, targets


def preview(*, limit_bytes, **inputs):
    return _prepare(limit_bytes, inputs)[0]


class _Progress:
    def __init__(self, total, count, notify, cancel):
        self.total, self.count = total, count
        self.notify, self.cancel = notify, cancel
        self.start = time.monotonic()
        self.done = self.base = self.index = self.size = 0

    def check(self):
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled("Stopped before publication")

    def emit(self, state):
        self.check()
        elapsed = max(0, time.monotonic() - self.start)
        rate = self.done / elapsed if elapsed and self.done else None
        eta = math.ceil((self.total-self.done)/rate) if rate else None
        if self.notify is not None:
            self.notify(dict(state=state, file_index=self.index, file_count=self.count,
                             file_bytes=self.done-self.base, file_total=self.size,
                             staged_bytes=self.done, total_bytes=self.total,
                             percent=self.done*100/self.total, elapsed_seconds=elapsed,
                             average_bytes_per_second=rate, staging_eta_seconds=eta))
        self.check()

    def update(self, done, total):
        require(total == self.total and self.done < done <= self.base+self.size <= total,
                "Inconsistent progress")
        self.done = done
        self.emit("staging")


def publish(*, limit_bytes, approval=None, allow_download=False, notify=None, cancel=None, **inputs):
    require(allow_download is True and type(approval) is str and len(approval) == 64,
            "Explicit download approval required")
    view, frozen, targets = _prepare(limit_bytes, inputs)
    require(approval == view["approval_fingerprint"], "Review changed plan or budget")
    tracker = _Progress(view["plan"]["total_bytes"], len(targets), notify, cancel)
    tracker.emit("starting")

    @contextmanager
    def source(path):
        i, url, item = targets[path]
        tracker.index, tracker.size, tracker.base = i, item["size_bytes"], tracker.done
        tracker.emit("connecting")
        with hf_transfer._open_item(url, item) as stream:
            tracker.check()
            yield stream
        if i == len(targets):
            tracker.emit("verifying")

    # No observer runs after the publication point. Only a successful return signals completion.
    return publication._publish(frozen, approval, source, tracker.update, simulated=False)
