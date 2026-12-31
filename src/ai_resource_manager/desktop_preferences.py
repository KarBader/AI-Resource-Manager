# SPDX-License-Identifier: GPL-3.0-only
"""Local Linux desktop options. No approval or network settings."""
import json
import os
from pathlib import Path
import secrets
import stat

ROOT = Path.home()/".arm-desktop"
NAME = "preferences.json"
DEFAULTS = dict(folder="", reserve=10, binary=False, hashes=False)
current = DEFAULTS.copy()


def validate(options):
    if (type(options) is not dict or options.keys() != DEFAULTS.keys()
            or type(options["reserve"]) is not int or not 0 <= options["reserve"] <= 1000000
            or any(type(options[key]) is not bool for key in ("binary", "hashes"))):
        raise ValueError("Invalid preferences")
    folder = options["folder"]
    if type(folder) is not str or (folder and (not Path(folder).is_absolute()
            or not folder.isprintable() or ".." in Path(folder).parts or len(folder) > 4096)):
        raise ValueError("Invalid starting folder")
    return options.copy()


def directory():
    fd = os.open(ROOT, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        os.close(fd)
        raise ValueError("Private folder required")
    return fd


def read(fd):
    try:
        info = os.stat(NAME, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return DEFAULTS.copy()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 65536):
        raise ValueError("Unsafe preferences")
    source = os.open(NAME, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    with os.fdopen(source, "rb") as stream:
        if not os.path.samestat(info, os.fstat(source)):
            raise ValueError("Preferences changed")
        return validate(json.loads(stream.read(65537)))


def load():
    try:
        fd = directory()
    except FileNotFoundError:
        return DEFAULTS.copy()
    try:
        return read(fd)
    finally:
        os.close(fd)


def save(options):
    options = validate(options)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    fd = directory()
    name = ".tmp-" + secrets.token_hex(16)
    created = False
    try:
        read(fd)
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        created = True
        with os.fdopen(out, "wb") as stream:
            stream.write(json.dumps(options, sort_keys=True).encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, NAME, src_dir_fd=fd, dst_dir_fd=fd)
        created = False
        os.fsync(fd)
    finally:
        try:
            if created:
                os.unlink(name, dir_fd=fd)
        finally:
            os.close(fd)
    current.update(options)


def size(n, *, exact=False, binary=None):
    if n is None:
        return "Unknown"
    if binary is None:
        binary = current["binary"]
    base = 1024 if binary else 1000
    units = ("KiB", "MiB", "GiB", "TiB", "PiB", "EiB") if binary else ("kB", "MB", "GB", "TB", "PB", "EB")
    raw = f"{n:,} byte" + ("" if n == 1 else "s")
    if n < base:
        return raw
    factor = base
    for unit in units:
        if n < factor * base and round(n/factor, 2) < base:
            break
        if unit != units[-1]:
            factor *= base
    short = f"{n/factor:,.2f} {unit}"
    return f"{short}   ({raw})" if exact else short


def detail(n):
    return size(n, exact=True)
