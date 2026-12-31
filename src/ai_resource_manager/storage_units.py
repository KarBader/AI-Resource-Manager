# SPDX-License-Identifier: GPL-3.0-only
"""Display exact byte counts with decimal and binary approximations."""


def _scaled(value, unit):
    # Round the absolute magnitude to thousandths, with ties away from zero.
    magnitude = abs(value)
    if 0 < magnitude * 1000 < unit:
        return ">-0.001" if value < 0 else "<0.001"
    whole, fraction = divmod((magnitude * 1000 + unit // 2) // unit, 1000)
    sign = "-" if value < 0 else ""
    return f"{sign}{whole}.{fraction:03d}"


def storage(value, *, label=""):
    """Keep the original integer first, including for signed projections."""
    if value is None:
        return "unknown" + label
    if type(value) is not int:
        raise ValueError("Expected integer bytes or unknown")
    return f"{value}{label} ({_scaled(value, 10**9)} GB | {_scaled(value, 2**30)} GiB)"
