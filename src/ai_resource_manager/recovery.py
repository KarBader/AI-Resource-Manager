# SPDX-License-Identifier: GPL-3.0-only
"""Read-only destination classification. Never resume, delete or trust a marker."""
import os
import re
import stat
import sys

from .destination import existing
from .schema import require


def inspect(target):
    require(sys.platform == "linux", "Linux inspection only")
    import fcntl
    path, identity = existing(target)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require((info.st_dev, info.st_ino) == identity, "Destination replaced")
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        names = os.listdir(fd)
        state = "review_required"
        if not names:
            state = "empty"
        elif len(names) == 1:
            name = names[0]
            entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(entry.st_mode):
                if name == "completed":
                    state = "completed_unverified"
                elif re.fullmatch(r"\.arm-[0-9a-f]{32}\.partial", name):
                    state = "partial_review"
        require(existing(target) == (path, identity) and set(os.listdir(fd)) == set(names),
                "Destination changed during inspection")
        return state
    finally:
        os.close(fd)
