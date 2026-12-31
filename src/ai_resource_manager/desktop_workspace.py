# SPDX-License-Identifier: GPL-3.0-only
"""Session-only Linux workspace. Inspect names and sizes without opening payloads."""
import os
from pathlib import Path
import shutil
import stat

from .destination import existing

CATALOG = (
    ("optimum-intel-internal-testing/tiny-random-bert", "8301186e0724d418a8d4f5eb17011c9226f5b766"),
    ("ggml-org/models-moved", "499bc8821c6b12b4e53c5bffcb21ec206f212d81"),
)
LIMIT = 10000
DEPTH = 12


def scan(folder):
    if not Path(folder).is_absolute():
        raise ValueError("Select an absolute directory")
    path, identity = existing(folder)
    if path == path.parent:
        raise ValueError("Select a model folder")
    rows = []
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    count = 0
    partial = False

    def walk(fd, relative, level):
        nonlocal count, partial
        with os.scandir(fd) as entries:
            for entry in entries:
                if count >= LIMIT:
                    partial = True
                    return
                count += 1
                name = entry.name
                if name.startswith(".") or not name.isprintable():
                    continue
                child = relative/name
                try:
                    info = entry.stat(follow_symlinks=False)
                    if info.st_dev != identity[0] or stat.S_ISLNK(info.st_mode):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if level >= DEPTH:
                            partial = True
                            continue
                        opened = os.open(name, flags, dir_fd=fd)
                        try:
                            if os.path.samestat(info, os.fstat(opened)):
                                walk(opened, child, level+1)
                            else:
                                partial = True
                        finally:
                            os.close(opened)
                    elif stat.S_ISREG(info.st_mode):
                        kind = {".gguf": "GGUF", ".safetensors": "Safetensors"}.get(child.suffix.lower())
                        if kind:
                            rows.append((name, kind, "1", info.st_size, str(child)))
                except OSError:
                    partial = True

    fd = os.open(path, flags)
    try:
        root = os.fstat(fd)
        if (root.st_dev, root.st_ino) != identity:
            raise ValueError("Folder changed")
        walk(fd, Path(), 0)
        if existing(path) != (path, identity):
            raise ValueError("Folder changed")
        return sorted(rows, key=lambda row: row[4].casefold()), partial, shutil.disk_usage(fd)
    finally:
        os.close(fd)


def read(folder=""):
    result = dict(errors=[], inventory=[], catalog=[(repo, "Example", "Pinned", revision)
                  for repo, revision in CATALOG], disk=None, roots=0,
                  incomplete=False, folder=folder)
    if folder:
        try:
            rows, partial, disk = scan(folder)
            result.update(inventory=rows, roots=1, incomplete=partial, disk=disk)
        except (ValueError, OSError, RuntimeError):
            result["errors"].append("Cannot read this location. Choose an accessible model folder without links.")
    return result
