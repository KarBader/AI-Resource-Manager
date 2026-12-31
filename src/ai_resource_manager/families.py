# SPDX-License-Identifier: GPL-3.0-only
"""Conservative labels from saved weight names. Never open a weight."""
from collections import defaultdict
import re

from .packages import SHARD

FAMILY = re.compile(
    r"(?:^|-)(qwen|deepseek|glm|gemma|nemotron|llama|mistral|gpt-oss)"
    r"(?:-?([vr]?\d+(?:[.-]\d+)?))?(?=-|$)")
QUANT = re.compile(
    r"(?:^|-)((?:ud-)?i?q[0-9]+(?:-(?:k|m|s|l|xl|xs|xxs|0|1|nl|x[1-4]))*"
    r"|mxfp4|nvfp4|bf16|fp16|fp8|f16)(?=-|$)")
MODS = {"flash", "next", "pro", "distill", "super", "ultra", "lightning", "instruct",
        "uncensored", "heretic", "coder", "thinking", "vl", "embedding", "reranker",
        "mtp", "chat", "qat", "it", "moe", "scout", "small", "ngram", "mmproj"}


def profile(text):
    text = re.sub(r"[_ -]+", "-", text.lower())
    text = re.sub(r"\.(?=[a-z])", "-", text)
    families = list(FAMILY.finditer(text))
    if len(families) > 1 and families[0][1] == families[1][1] and not families[0][2]:
        families.pop(0)
    family = families[0] if families else None
    target = families[1][1] if len(families) > 1 and "distill" in text.split("-") else None
    quant = QUANT.search(text)
    def size(prefix):
        m = re.search(r"(?:^|-)" + prefix + r"(\d+(?:\.\d+)?b)(?=-|$)", text)
        return m[1].upper() if m else None
    return dict(target=target, family=family[1] if family else None,
                generation=(family[2] or "").replace("-", ".") or None if family else None,
                parameters=size(""), active=size("a"),
                quantization=quant[1].upper().replace("-", "_").replace("UD_", "UD-")
                if quant else None, modifiers=sorted(MODS.intersection(text.split("-"))))


def groups(index):
    buckets = defaultdict(list)
    for records in index.values():
        for loc, path, size in records:
            parent, _, name = path.rpartition("/")
            stem, _, fmt = name.rpartition(".")
            match = SHARD.fullmatch(stem)
            base, pos, total = (match.groups() if match else (stem, None, None))
            buckets[loc, parent, base, fmt, bool(match)].append((pos, total, size))
    result = []
    for (loc, _, stem, fmt, split), parts in sorted(buckets.items()):
        info = profile(stem)
        companion = bool({"mmproj", "ngram"} & set(info["modifiers"]))
        state = "single"
        expected = 1
        if split:
            totals = {int(t) for _, t, _ in parts}
            positions = {int(i) for i, _, _ in parts}
            expected = next(iter(totals)) if len(totals) == 1 else None
            valid = (expected and len(positions) == len(parts) == expected
                     and min(positions) == 1 and max(positions) == expected)
            state = "sequence_present" if valid else "review_sequence"
        if any(n <= 0 for _, _, n in parts):
            state = "review_size"
        result.append(dict(location=loc, format=fmt.lower(), role="companion" if companion
                           else "weight", layout=state, files=len(parts), expected=expected,
                           **info))
    return result


def relate(catalog, package):
    if (not catalog["family"] or catalog["family"] != package["family"]
            or package["role"] != "weight" or package["layout"].startswith("review")):
        return None
    for field in ("generation", "parameters", "active", "target"):
        if catalog[field] and package[field] and catalog[field] != package[field]:
            return None
    if catalog["modifiers"] != package["modifiers"]:
        return None
    if not ((catalog["generation"] and package["generation"]) or
            (catalog["parameters"] and package["parameters"])):
        return "related_family"
    q, other = catalog["quantization"], package["quantization"]
    if q and other:
        if q == other:
            return "same_quantization_hint"
        if not (q.startswith(other + "_") or other.startswith(q + "_")):
            return "different_quantization_hint"
    return "related_family"


def annotate(entries, index, items):
    packages = groups(index)
    for entry in entries:
        model = profile(entry["key"])
        if entry["variant"]:
            variant = profile(entry["variant"])
            model["quantization"] = variant["quantization"] or model["quantization"]
            model["modifiers"] = sorted(set(model["modifiers"] + variant["modifiers"]))
        item = items["models", entry["key"]]
        spec = next((v for v in item.get("variants", []) if v["key"] == entry["variant"]), {})
        if item.get("family"):
            declared = profile(item["family"])
            model["family"] = declared["family"]
            model["generation"] = declared["generation"] or model["generation"]
        quant = spec.get("quantization") or item.get("quantization")
        if quant:
            model["quantization"] = profile(quant)["quantization"]
        entry["hints"] = [dict(group=i, relation=hint)
                          for i, package in enumerate(packages, 1)
                          if (hint := relate(model, package))]
    return packages
