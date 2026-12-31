# SPDX-License-Identifier: GPL-3.0-only
"""Local filesystem metadata only. No model imports or file content reads."""
import os
from contextlib import contextmanager
from pathlib import Path
import stat

EXCLUDE = {".git", ".venv", "node_modules", "__pycache__", ".ssh", ".gnupg"}
FIELDS = ("files unique_files logical_bytes unique_bytes directories links special "
          "gguf_files gguf_bytes safetensors_files vocab_files metadata partial excluded "
          "other_device repeated_directories unknown_identity errors").split()
FD_MODE = (os.name == "posix" and os.listdir in os.supports_fd
           and os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
           and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"))


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def identity(info):
    return info.st_dev, info.st_ino


def list_names(handle):
    return sorted(os.listdir(handle))


def classify(name):
    name = name.lower()
    if name.endswith((".incomplete", ".part", ".partial", ".tmp")):
        return "partial"
    if name.endswith(".gguf"):
        return "vocab_files" if name.startswith("ggml-vocab-") else "gguf_files"
    if name.endswith(".safetensors"):
        return "safetensors_files"
    if (name in {".download_complete", "config.json", "tokenizer.json", "local_model_notes.md"}
            or name.endswith(("manifest.json", "inventory.json", ".index.json", ".sha256"))
            or name.startswith("sha256sums")):
        return "metadata"
    return "other"


@contextmanager
def directory(path, expected, parent=None):
    if FD_MODE:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(path if parent is None else path.name, flags, dir_fd=parent)
        try:
            if identity(os.fstat(fd)) != identity(expected):
                raise OSError("Directory changed")
            yield fd
        finally:
            os.close(fd)
    else:
        current = path.lstat()
        if linked(current) or identity(current) != identity(expected):
            raise OSError("Directory changed")
        yield path


def scan(root, details=False, *, observe=None, roots=None):
    root = Path(root).absolute()
    if ".." in root.parts:
        raise ValueError("Choose a path without parent traversal")
    for part in [*reversed(root.parents), root]:
        info = part.lstat()
        if linked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Choose a real directory without links")
    device = info.st_dev
    visited = {identity(info)}
    files = {}
    counts = dict.fromkeys(FIELDS, 0)
    result = {"summary": counts}
    if details:
        result["entries"] = []

    def record(relative, kind, **fields):
        if details:
            result["entries"].append(dict(path=relative.as_posix(), kind=kind, **fields))

    if roots is not None:
        result["roots"] = []

    def walk(handle, relative):
        for name in list_names(handle):
            if roots is not None and not relative.parts and name not in roots:
                continue
            rel = relative / name
            try:
                item = (os.stat(name, dir_fd=handle, follow_symlinks=False)
                        if FD_MODE else (handle / name).lstat())
                key = identity(item)
                if observe is not None:
                    observe(handle, rel, item, device)
                if linked(item):
                    kind = "links"
                elif item.st_dev != device:
                    kind = "other_device"
                elif stat.S_ISDIR(item.st_mode):
                    if name.lower() in EXCLUDE:
                        kind = "excluded"
                    elif item.st_ino and key in visited:
                        kind = "repeated_directories"
                    elif len(rel.parts) > 128:
                        raise OSError("Directory depth limit")
                    else:
                        if item.st_ino:
                            visited.add(key)
                        if roots is not None and not relative.parts:
                            result["roots"].append(name)
                        counts["directories"] += 1
                        record(rel, "directory")
                        with directory(root / rel, item, handle) as child:
                            walk(child, rel)
                        continue
                elif stat.S_ISREG(item.st_mode):
                    kind = classify(name)
                    counts["files"] += 1
                    counts["logical_bytes"] += item.st_size
                    if kind != "other":
                        counts[kind] += 1
                    if kind == "gguf_files":
                        counts["gguf_bytes"] += item.st_size
                    original = files.get(key) if item.st_ino else None
                    if original is None:
                        counts["unique_files"] += 1
                        counts["unique_bytes"] += item.st_size
                        if item.st_ino:
                            files[key] = rel.as_posix() if details else True
                        else:
                            counts["unknown_identity"] += 1
                    record(rel, kind.removesuffix("_files"), bytes=item.st_size,
                           same_file_as=original)
                    continue
                else:
                    kind = "special"
                counts[kind] += 1
                record(rel, kind)
            except OSError as error:
                counts["errors"] += 1
                record(rel, "error", reason=type(error).__name__)

    with directory(root, info) as handle:
        walk(handle, Path())
    result["complete"] = counts["errors"] == 0
    return result
