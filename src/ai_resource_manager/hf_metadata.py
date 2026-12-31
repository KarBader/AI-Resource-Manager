# SPDX-License-Identifier: GPL-3.0-only
"""Normalize a locally captured model-info response. No Hub client or network."""
from .schema import require


def normalize(snapshot):
    require(set(snapshot) == {"format", "revision", "complete", "model_info"}
            and snapshot["complete"] is True, "Expected a complete model-info snapshot")
    info = snapshot["model_info"]
    require(isinstance(info, dict) and "error" not in info
            and isinstance(info.get("id"), str) and isinstance(info.get("sha"), str)
            and isinstance(info.get("siblings"), list), "Invalid model-info response")
    require(info.get("modelId", info["id"]) == info["id"], "Conflicting model IDs")
    files = []
    for entry in info["siblings"]:
        require(isinstance(entry, dict) and isinstance(entry.get("rfilename"), str),
                "Invalid model-info file")
        size = entry.get("size")
        lfs = entry.get("lfs")
        if lfs is not None:
            require(isinstance(lfs, dict), "Invalid LFS metadata")
            other = lfs.get("size")
            if other is not None:
                require(type(other) is int and 0 <= other < 2**63
                        and (size is None or size == other), "Invalid or conflicting LFS size")
                if size is None:
                    size = other
        files.append(dict(path=entry["rfilename"], size_bytes=size))
    return dict(schema_version=1, kind="models", provider="huggingface",
                repo_id=info["id"], revision=snapshot["revision"], commit=info["sha"],
                complete=True, files=files)
