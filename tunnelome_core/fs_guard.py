"""Detect filesystem indirection at dataset-bundle boundaries.

``Path.is_symlink()`` is false for NTFS directory junctions (mount-point reparse
points), so a junction would otherwise be traversed like an ordinary directory.
Symlinks and junctions are both treated as links here. Other reparse-point types
(for example cloud-file placeholders) are not links and are left alone.

These are path-based checks made before a path is used. They do not protect
against an entry being replaced between the check and a later access.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Iterator

_MOUNT_POINT_TAG = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def _has_mount_point_tag(info: os.stat_result) -> bool:
    return getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT_TAG


def is_junction(path: str | os.PathLike[str]) -> bool:
    """True for an NTFS junction; ``os.path.isjunction`` exists from Python 3.12."""
    native = getattr(os.path, "isjunction", None)
    if native is not None:
        return native(path)
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        return False
    return _has_mount_point_tag(info)


def is_link(path: str | os.PathLike[str]) -> bool:
    """True if ``path`` itself is a symlink or a junction."""
    return os.path.islink(path) or is_junction(path)


def _is_link_entry(entry: os.DirEntry[str]) -> bool:
    # The reparse tag comes with the directory listing, so this costs no extra
    # system call on Windows and is zero everywhere else.
    return entry.is_symlink() or _has_mount_point_tag(entry.stat(follow_symlinks=False))


def walk_entries(root: Path) -> Iterator[tuple[Path, bool]]:
    """Yield ``(path, is_link)`` for every entry below ``root``.

    Links are reported but never entered, so nothing behind them is listed or
    read. An unlistable directory raises ``OSError`` instead of being skipped.
    """
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as iterator:
            entries = list(iterator)
        for entry in entries:
            path = directory / entry.name
            link = _is_link_entry(entry)
            yield path, link
            if not link and entry.is_dir(follow_symlinks=False):
                pending.append(path)
