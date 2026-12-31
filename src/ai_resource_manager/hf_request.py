# SPDX-License-Identifier: GPL-3.0-only
"""Public model metadata protocol. No built-in transport, credentials or CLI."""
import json
import re
from urllib.parse import quote

from .catalog import invalid_constant, unique
from .hf_metadata import normalize
from .listings import LIMIT, validate_listing
from .schema import require, source


def model_url(repository, revision):
    source(dict(provider="huggingface", repo_id=repository))
    require(len(repository.split("/")[1]) <= 96 and ".." not in repository
            and "--" not in repository and not repository.endswith(".git")
            and all(not part.endswith((".", "-")) for part in repository.split("/")),
            "Unsupported model repository")
    path = "https://huggingface.co/api/models/" + repository
    if revision is not None:
        require(isinstance(revision, str) and re.fullmatch(
            r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,255}", revision)
            and ".." not in revision and all(p and p != "." and not p.endswith(".")
                                            for p in revision.split("/")),
            "Unsupported model revision")
        path += "/revision/" + quote(revision, safe="")
    return path + "?blobs=true"


def exchange(repository, revision=None, *, allow_metadata=False, transport, with_hashes=False):
    """Use only a trusted, explicitly supplied transport. Return private data."""
    require(allow_metadata is True, "Metadata request requires explicit opt-in")
    url = model_url(repository, revision)
    try:
        with transport("GET", url, headers={"Accept": "application/json",
                       "Accept-Encoding": "identity"}, timeout=10,
                       follow_redirects=False) as response:
            status = response.status
            if status != 200:
                return reject_status(status)
            require(response.url == url, "Unexpected metadata destination")
            require(response.media_type == "application/json"
                    and response.encoding in (None, "identity") and not response.partial,
                    "Unsupported or partial metadata response")
            length = response.length
            require(length is None or type(length) is int and 0 <= length <= LIMIT,
                    "Invalid metadata length")
            raw = response.read(LIMIT + 1)
            require(isinstance(raw, bytes) and len(raw) <= LIMIT
                    and (length is None or length == len(raw)), "Invalid metadata body size")
    except TimeoutError:
        raise ValueError("Metadata request timed out") from None
    except OSError:
        raise ValueError("Metadata transport failed") from None
    try:
        info = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                          parse_constant=invalid_constant)
        require(isinstance(info, dict) and info.get("private") is False
                and info.get("gated") is False and info.get("disabled", False) is False,
                "Expected public model metadata")
        data = normalize(dict(model_info=info, format="hf_model_info_v1",
                              revision=revision, complete=True))
        pinned = revision and re.fullmatch("[a-fA-F0-9]{40}", revision)
        validate_listing(data, dict(kind="models", provider="huggingface",
                         repository=repository, revision=revision,
                         revision_type="commit_like" if pinned else "other"))
        if with_hashes:
            hashes = {}
            for entry in info["siblings"]:
                value = (entry.get("lfs") or {}).get("sha256")
                if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{64}", value):
                    hashes[entry["rfilename"]] = value.lower()
            return data, hashes
        return data
    except (ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid or restricted model metadata") from None


def reject_status(status):
    messages = {401: "Metadata access denied", 403: "Metadata access denied",
                404: "Model unavailable", 429: "Metadata rate limited"}
    raise ValueError(messages.get(status, "Metadata request rejected"))
