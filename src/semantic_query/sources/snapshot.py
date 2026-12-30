"""Read exactly one regular file under an authorized, stable directory."""

import os
import stat
import weakref
from contextlib import ExitStack
from pathlib import Path

from ..preflight import _DIRECTORY_FLAGS, _path_parts, _reject_sidecars, _stat_signature

MAX_BYTES = 2 * 1024 * 1024
SQLITE = {".db", ".sqlite", ".sqlite3"}


def _bounded_read(fd, size):
    with os.fdopen(fd, "rb", closefd=False) as stream:
        return stream.read(size + 1)


def _check_directory(fd, path, parent=None):
    current = os.stat(path, dir_fd=parent, follow_symlinks=False)
    if not os.path.samestat(os.fstat(fd), current):
        raise ValueError("directory identity changed")


class SnapshotRoot:
    """Keep the directory inode alive for the lifetime of an MCP server."""

    def __init__(self, root, *, protected=None):
        self.protected = protected
        self.path = Path(root).absolute()
        self._fd = os.open(self.path, _DIRECTORY_FLAGS)
        self.close = weakref.finalize(self, os.close, self._fd)

    def verify(self):
        if not self.close.alive:
            raise ValueError("closed directory")
        _check_directory(self._fd, self.path)
        return os.fstat(self._fd)

    def read(self, path, *, max_bytes=MAX_BYTES):
        if type(max_bytes) is not int or not 0 <= max_bytes <= 64 * 1024 * 1024:
            raise ValueError("invalid byte bound")
        if not self.close.alive:
            raise ValueError("closed directory")
        parts = _path_parts(path)
        sqlite = Path(path).suffix.lower() in SQLITE
        with ExitStack() as handles:
            parent = self._fd
            _check_directory(parent, self.path)
            parents = []
            for part in parts[:-1]:
                child = os.open(part, _DIRECTORY_FLAGS, dir_fd=parent)
                handles.callback(os.close, child)
                if self.protected is not None:
                    self.protected.exclude(child)
                parents.append((child, part, parent))
                parent = child
            name = parts[-1]
            before = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (
                not stat.S_ISREG(before.st_mode)
                or before.st_nlink != 1
                or before.st_size > max_bytes
            ):
                raise ValueError("invalid source")
            if sqlite:
                _reject_sidecars(parent, name)
            fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            handles.callback(os.close, fd)
            signature = _stat_signature(before)
            if _stat_signature(os.fstat(fd)) != signature:
                raise ValueError("file changed before read")
            raw = _bounded_read(fd, before.st_size)
            if (
                len(raw) != before.st_size
                or _stat_signature(os.fstat(fd)) != signature
                or _stat_signature(os.stat(name, dir_fd=parent, follow_symlinks=False))
                != signature
            ):
                raise ValueError("file changed during read")
            if sqlite:
                _reject_sidecars(parent, name)
                if len(raw) < 100 or raw[18:20] != b"\x01\x01":
                    raise ValueError("expected SQLite rollback-mode snapshot")
            for child, part, ancestor in reversed(parents):
                _check_directory(child, part, ancestor)
            _check_directory(self._fd, self.path)
            return raw


def snapshot_bytes(root, path, *, max_bytes=MAX_BYTES):
    """No partial bytes or sensitive filenames in error messages."""
    try:
        if isinstance(root, SnapshotRoot):
            return root.read(path, max_bytes=max_bytes)
        handle = SnapshotRoot(root)
        try:
            return handle.read(path, max_bytes=max_bytes)
        finally:
            handle.close()
    except (OSError, TypeError, ValueError):
        raise ValueError("stable snapshot unavailable") from None
