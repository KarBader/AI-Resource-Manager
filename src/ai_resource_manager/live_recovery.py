# SPDX-License-Identifier: GPL-3.0-only
"""Explicit two-file pilot. Only one exact suffix may be requested."""
from contextlib import contextmanager
import hashlib
from http import client

from . import bundle_recovery, file_reuse, hf_transfer, publication, range_recovery
from .schema import require


@contextmanager
def _prepare(original, fingerprint, inputs):
    with bundle_recovery._prepare(original, fingerprint, inputs) as prepared:
        view, frozen, payload, items = prepared
        require(sorted(a["action"] for a in view["actions"]) == ["range", "reuse"],
                "Expected one verified file and one nonempty short file")
        plan = view["recovery_plan"]
        require(plan["revision"] == plan["commit"], "Use a pinned commit")
        actions = {a["path"]: a for a in view["actions"]}
        name = next(k for k, a in actions.items() if a["action"] == "range")
        url = hf_transfer._file_url(plan, items[name])
        hf_transfer._validate_url(url)
        headers = range_recovery.request_headers(actions[name]["local_bytes"], items[name]["size_bytes"])
        token = hashlib.sha256(b"arm-live-range-pilot-v1\0" +
                               view["recovery_fingerprint"].encode("ascii")).hexdigest()
        public = dict(state="preview", network_requested=False, approved=False,
                      recovery_plan=plan, plan_fingerprint=frozen.fingerprint,
                      source_fingerprint=fingerprint, actions=view["actions"],
                      range_header=headers["Range"], requested_bytes=view["requested_bytes"],
                      approval_fingerprint=token)
        yield public, frozen, payload, actions, url, headers


def preview(original, fingerprint, **inputs):
    with _prepare(original, fingerprint, inputs) as prepared:
        return prepared[0]


def publish(original, fingerprint, *, allow_download=False, approval=None, cancel=None, notify=None, **inputs):
    require(allow_download is True and type(approval) is str and len(approval) == 64,
            "Explicit live range approval required")
    with _prepare(original, fingerprint, inputs) as prepared:
        view, frozen, payload, actions, url, headers = prepared
        require(approval == view["approval_fingerprint"], "Live recovery approval mismatch")

        from .download_job import _Progress
        plan = view["recovery_plan"]
        tracker = _Progress(plan["total_bytes"], len(actions), notify, cancel)
        tracker.emit("starting")

        @contextmanager
        def reader(path):
            action = actions[path]
            tracker.index += 1
            tracker.base = tracker.done
            tracker.size = action["local_bytes"] + action["requested_bytes"]
            tracker.emit("reusing" if action["action"] == "reuse" else "connecting")
            offset = action["local_bytes"]
            with file_reuse._local(payload, path, offset) as source:
                if action["action"] == "reuse":
                    yield source
                    tracker.check()
                    if tracker.index == tracker.count:
                        tracker.emit("verifying")
                    return
                with hf_transfer._response(url, headers) as (response, context):
                    try:
                        range_recovery.validate_response(response, offset, offset + action["requested_bytes"])
                    except ValueError:
                        raise hf_transfer.TransferError(f"stage=range {context} code=range_rejected") from None
                    try:
                        tracker.check()
                        yield range_recovery._Combined(source, response, offset)
                        if tracker.index == tracker.count:
                            tracker.emit("verifying")
                    except (client.HTTPException, OSError):
                        raise hf_transfer.TransferError("stage=copy code=interrupted") from None

        return publication._publish(frozen, approval, reader, tracker.update, simulated=False)
