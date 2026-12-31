# SPDX-License-Identifier: GPL-3.0-only
"""Compare selected weight names and sizes to one saved local inventory."""
import sqlite3

from .model_weights import WEIGHT_SUFFIXES
from .reconcile import inventory


def load(db):
    try:
        return inventory(db, check_roots=True)
    except (OSError, ValueError, sqlite3.Error, RecursionError, OverflowError):
        raise ValueError("Cannot check protected local inventory") from None


def compare(row, files, selected, snapshot):
    index, included, skipped = snapshot
    paths = [p for p in selected if p.lower().endswith(WEIGHT_SUFFIXES)]
    expected = {p.rsplit("/", 1)[-1]: files[p] for p in paths}
    result = dict(contents_verified=False, coverage_incomplete=bool(skipped or not included),
                  expected=len(paths))

    def finish(status):
        return dict(result, status=status)

    if row["kind"] != "models":
        return finish("category_not_assessed")
    if not row["selection_complete"]:
        return finish("incomplete_selection")
    if not paths:
        return finish("no_supported_weights")
    if len(paths) != len(expected):
        return finish("ambiguous_basenames")
    if any(n is None or n <= 0 for n in expected.values()):
        return finish("unknown_or_empty_weight")
    if not included:
        return finish("no_eligible_inventory")

    groups = {}
    for name, size in expected.items():
        for location, path, observed in index.get(name, []):
            group = groups.setdefault((location, path.rpartition("/")[0]), {})
            group[name] = observed
    exact = sum(group == expected for group in groups.values())
    conflicts = sum(any(expected[k] != n for k, n in g.items()) for g in groups.values())
    result.update(groups=len(groups), complete_name_size_groups=exact, conflict_groups=conflicts,
                  best_names=max(map(len, groups.values()), default=0),
                  best_name_size=max((sum(expected[k] == n for k, n in g.items())
                                      for g in groups.values()), default=0))
    if not groups:
        return finish("coverage_incomplete" if skipped else "no_name_match")
    if len(groups) > 1:
        return finish("multiple_groups_review")
    if conflicts:
        return finish("size_conflict")
    return finish("name_size_candidate" if exact else "partial_group")
