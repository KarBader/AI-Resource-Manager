# SPDX-License-Identifier: GPL-3.0-only
"""Small, explicitly approved multi-file HF transfers on Linux. No CLI."""
import hashlib
import sys

from . import bundle_verification, frozen_plan, hf_transfer, publication
from .schema import require
from .transfer_shards import check_selection


def _prepare(inputs):
    require(sys.platform == "linux", "Linux publication required")
    frozen = frozen_plan.build(**inputs)
    plan = frozen.review()["plan"]
    files = plan["files"]
    require(plan["kind"] == "models" and plan["provider"] == "huggingface"
            and 2 <= len(files) <= 16 and 0 < plan["total_bytes"] < hf_transfer.LIMIT,
            "Expected 2 to 16 files totaling fewer than ten million bytes")
    check_selection(item["path"] for item in files)
    pins = {item["path"]: item["sha256"] for item in files}
    require(all(pins.values()), "Every selected file requires upstream SHA-256")
    bundle_verification.planned_layout(files, plan["total_bytes"], pins)
    targets = {}
    for item in files:
        url = hf_transfer._file_url(plan, item)
        hf_transfer._validate_url(url)
        targets[item["path"]] = (url, item)
    token = hashlib.sha256(b"arm-hf-multi-publish-v1/completed/payload\0" +
                           frozen.canonical).hexdigest()
    return frozen, targets, token


def preview(**inputs):
    frozen, _, token = _prepare(inputs)
    return dict(state="preview", approved=False, network_requested=False,
                plan=frozen.review()["plan"], plan_fingerprint=frozen.fingerprint,
                bundle_fingerprint=token)


def publish(*, allow_download=False, approval=None, progress=None, **inputs):
    require(allow_download is True and type(approval) is str and len(approval) == 64,
            "Explicit multi-file approval required")
    frozen, targets, token = _prepare(inputs)
    require(approval == token, "Bundle approval mismatch")

    def source(path):
        require(path in targets, "Unexpected file")
        return hf_transfer._open_item(*targets[path])

    return publication._publish(frozen, token, source, progress, simulated=False)
