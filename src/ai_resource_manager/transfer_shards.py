# SPDX-License-Identifier: GPL-3.0-only
"""Conservative filename checks for the small HF transfer pilots."""
import re

from .listings import SHARD
from .model_weights import component
from .schema import require

_NUMBERED = re.compile(r"-(?:[0-9]+-of-[^.]*|[^./-]*-of-[0-9]+)$", re.I)
_SUFFIXES = (".gguf", ".safetensors", ".bin")


def check_selection(paths):
    """Validate the selected names only. Never add adjacent files."""
    group = None
    numbers = set()
    plain_weights = False
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if not name.lower().endswith(_SUFFIXES):
            continue
        match = SHARD.fullmatch(name)
        if not match:
            require(not _NUMBERED.search(name.rsplit(".", 1)[0]),
                    "Unsupported shard numbering. Review the file selection")
            if component(name.lower()) is None:
                plain_weights = True
            continue
        prefix, index, count, suffix = match.groups()
        index, count = int(index), int(count)
        require(1 <= index <= count, "Invalid shard number")
        key = (path.rpartition("/")[0], prefix, suffix, count)
        require(group is None or key == group, "Select one numbered shard group")
        group = key
        require(index not in numbers, "Duplicate shard number")
        numbers.add(index)
    if group is not None:
        require(len(numbers) == group[-1], "Incomplete shard group")
        require(not plain_weights, "Review extra unnumbered weights")
