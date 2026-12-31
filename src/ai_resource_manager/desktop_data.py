# SPDX-License-Identifier: GPL-3.0-only
"""Desktop filtering and storage labels."""
from .storage_units import storage


def select(rows, query, category):
    terms = query.casefold().split()
    return [r for r in rows if (not category or r[1] == category)
            and all(t in " ".join(map(str, r)).casefold() for t in terms)]


def display(value):
    if value is None:
        return "Unknown"
    _, units = storage(value, label=" bytes").split(" ", 1)
    return f"{value:,} {units}"
