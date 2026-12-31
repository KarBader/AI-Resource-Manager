# SPDX-License-Identifier: GPL-3.0-only
"""Linux offline whole-file recovery rehearsal. No transport or range requests."""
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import io
import json
import os
import re
import stat

from . import destination, frozen_plan, partial_review, publication
from .schema import require


@contextmanager
def _prepare(original, fingerprint, inputs, *, ranges=False):
    # Freeze a private copy before comparing it to a freshly rebuilt plan.
    original = json.loads(json.dumps(original))
    source, identity = destination.existing(original["destination"])
    target, target_id = destination.existing(inputs["target"])
    require(identity != target_id and source not in target.parents and target not in source.parents,
            "Use a separate recovery destination")
    frozen = frozen_plan.build(**inputs)
    plan = frozen.review()["plan"]
    require(dict(plan, destination=str(source), directory_identity=list(identity)) == original,
            "Only the recovery destination may change")
    with publication._dir(None, str(source)) as root:
        fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        info = os.fstat(root)
        require((info.st_dev, info.st_ino) == identity, "Source replaced")
        evidence = partial_review.review(str(source), original, fingerprint, hash_prefixes=ranges)
        names = os.listdir(root)
        require(len(names) == 1 and re.fullmatch(r"\.arm-[0-9a-f]{32}\.partial", names[0]),
                "Partial changed")
        reuse = [item["path"] for item in evidence["files"] if item["state"] == "matched"]
        require(reuse or ranges, "No verified complete files")
        replace = [entry["path"] for entry in plan["files"] if entry["path"] not in reuse]
        proof = json.dumps(["arm-offline-reuse-v1", fingerprint, frozen.fingerprint, evidence],
                           sort_keys=True, separators=(",", ":")).encode("ascii")
        view = dict(simulated=True, approved=False, resume_allowed=False,
                    source_fingerprint=fingerprint, recovery_plan=plan,
                    reuse=reuse, replace=replace, reusable_bytes=evidence["matched_bytes"],
                    replacement_bytes=evidence["unverified_planned_bytes"],
                    recovery_fingerprint=hashlib.sha256(proof).hexdigest())
        if ranges:
            view["evidence"] = evidence["files"]
        with publication._dir(root, names[0]) as stage, publication._dir(stage, "payload") as payload:
            yield view, frozen, payload


def preview(original, fingerprint, **inputs):
    with _prepare(original, fingerprint, inputs) as (view, _, __):
        return view


@contextmanager
def _local(payload, path, size):
    with ExitStack() as stack:
        parts = path.split("/")
        parent = payload
        for part in parts[:-1]:
            parent = stack.enter_context(publication._dir(parent, part))
        before = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_size == size,
                "Source file changed")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=parent), "rb") as stream:
            info = os.fstat(stream.fileno())
            require(os.path.samestat(before, info) and info.st_nlink == 1 and info.st_size == size,
                    "Source file replaced")
            yield stream


def simulate(original, fingerprint, *, approval, replacements, **inputs):
    """Copy matching files and supply complete synthetic bytes for every other path."""
    with _prepare(original, fingerprint, inputs) as (view, frozen, payload):
        require(type(approval) is str and approval == view["recovery_fingerprint"],
                "Offline recovery approval mismatch")
        sizes = {f["path"]: f["size_bytes"] for f in view["recovery_plan"]["files"]}
        require(type(replacements) is dict and set(replacements) == set(view["replace"]),
                "Expected exactly the replacement paths")
        bodies = replacements.copy()
        require(all(type(data) is bytes and len(data) == sizes[k] for k, data in bodies.items()),
                "Complete replacement bytes required")

        def reader(path):
            if path in view["reuse"]:
                return _local(payload, path, sizes[path])
            return io.BytesIO(bodies[path])

        # Publication checks every stream against its original pin and rereads the copy.
        manifest = publication._publish(frozen, approval, reader, None, simulated=True)
        return dict(manifest=manifest, reused_bytes=view["reusable_bytes"],
                    replacement_bytes=view["replacement_bytes"], simulated=True)
