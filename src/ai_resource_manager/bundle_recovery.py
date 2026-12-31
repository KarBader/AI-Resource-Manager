# SPDX-License-Identifier: GPL-3.0-only
"""Mixed whole-file, range and replacement recovery using synthetic HTTP only."""
from contextlib import contextmanager
import hashlib
import json

from . import file_reuse, hf_transfer, publication, range_recovery, transfer_shards
from .schema import require


@contextmanager
def _prepare(original, fingerprint, inputs):
    with file_reuse._prepare(original, fingerprint, inputs, ranges=True) as (view, frozen, payload):
        plan = view["recovery_plan"]
        items = {item["path"]: item for item in plan["files"]}
        require(2 <= len(items) <= 16 and plan["total_bytes"] < hf_transfer.LIMIT,
                "Small bundles only")
        transfer_shards.check_selection(items)
        actions = []
        for entry in view["evidence"]:
            name = entry["path"]
            size = items[name]["size_bytes"]
            if entry["state"] == "matched":
                action, local = "reuse", size
            elif "offset" in entry:
                action, local = "range", entry["offset"]
            else:
                action, local = "replace", 0
            actions.append(dict(path=name, action=action, local_bytes=local,
                                requested_bytes=size-local))
        proof = json.dumps(["arm-offline-mixed-v1", view["recovery_fingerprint"], actions],
                           sort_keys=True, separators=(",", ":")).encode("ascii")
        result = dict(simulated=True, approved=False, network_requested=False,
                      recovery_fingerprint=hashlib.sha256(proof).hexdigest(),
                      actions=actions, recovery_plan=plan, source_fingerprint=fingerprint,
                      requested_bytes=sum(a["requested_bytes"] for a in actions))
        yield result, frozen, payload, items


def preview(original, fingerprint, **inputs):
    with _prepare(original, fingerprint, inputs) as prepared:
        return prepared[0]


def simulate(original, fingerprint, *, approval, exchange, **inputs):
    """Use a trusted mock exchange. The result is always an offline bundle."""
    with _prepare(original, fingerprint, inputs) as (view, frozen, payload, items):
        require(type(approval) is str and approval == view["recovery_fingerprint"],
                "Mixed recovery approval mismatch")
        actions = {a["path"]: a for a in view["actions"]}

        @contextmanager
        def reader(path):
            action = actions[path]
            item = items[path]
            size = item["size_bytes"]
            offset = action["local_bytes"]
            if action["action"] == "reuse":
                with file_reuse._local(payload, path, size) as source:
                    yield source
                return
            url = hf_transfer._file_url(view["recovery_plan"], item)
            hf_transfer._validate_url(url)
            if action["action"] == "range":
                headers = range_recovery.request_headers(offset, size)
                with file_reuse._local(payload, path, offset) as prefix:
                    with exchange("GET", url, headers=headers) as response:
                        range_recovery.validate_response(response, offset, size)
                        yield range_recovery._Combined(prefix, response, offset)
                return
            headers = {"Accept": "application/octet-stream", "Accept-Encoding": "identity"}
            with exchange("GET", url, headers=headers) as response:
                h = response.headers
                require(not h.defects and all(len(h.get_all(k, [])) <= 1 for k in
                        ("Content-Length", "Transfer-Encoding", "Content-Encoding", "Content-Type")),
                        "Invalid replacement headers")
                hf_transfer._validate_body(response, size)
                yield response

        manifest = publication._publish(frozen, approval, reader, None, simulated=True)
        return dict(simulated=True, manifest=manifest, actions=view["actions"],
                    requested_bytes=view["requested_bytes"])
