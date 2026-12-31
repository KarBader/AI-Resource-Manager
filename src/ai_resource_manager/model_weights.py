# SPDX-License-Identifier: GPL-3.0-only
"""Filename and size evidence only. No file contents are inspected."""

import re

WEIGHT_SUFFIXES = (".gguf", ".safetensors")
SUPPORT_NAMES = {".gitattributes", ".gitignore", "readme", "license", "notice",
                 "merges.txt", "vocab.txt", "tokenizer.model", "spiece.model",
                 "sentencepiece.bpe.model"}
SHARD_ERRORS = {"invalid_shard_number", "conflicting_shard_totals", "incomplete_shard_set"}


COMPONENT_REVIEW = {"adapter_only", "projector_only", "components_only"}


def component(name):
    """Use bounded basename tokens only. Unmarked names remain candidates."""
    tokens = set(re.split(r"[-_. ]+", name.rsplit(".", 1)[0]))
    if tokens & {"mmproj", "projector"}:
        return "projector"
    if tokens & {"adapter", "lora", "qlora"}:
        return "adapter"
    return None


def assess(files, selected, issues):
    """Return a public status for the final selection after exclusions."""
    if not selected:
        return "weights_missing"
    if SHARD_ERRORS.intersection(issues):
        return "shard_review"
    weights = []
    roles = set()
    other = False
    for path in selected:
        name = path.rsplit("/", 1)[-1].lower()
        if name.endswith(WEIGHT_SUFFIXES):
            weights.append(files[path])
            roles.add(component(name))
        elif name not in SUPPORT_NAMES and not name.endswith((".md", ".json", ".yaml", ".yml")):
            other = True
    if other:
        return "weight_format_review"
    if not weights:
        return "support_only"
    if any(size is None or size <= 0 for size in weights):
        return "weight_size_review"
    if None in roles:
        return "weights_present"
    if len(roles) > 1:
        return "components_only"
    return roles.pop() + "_only"
