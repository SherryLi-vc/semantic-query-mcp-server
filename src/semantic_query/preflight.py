"""Security checks for immutable SQLite snapshot files."""

import os
import stat

from .sources.local_files import read_bytes


_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _path_parts(relative_path):
    path = os.fspath(relative_path)
    if not isinstance(path, str) or not path or path.startswith("/") or "\0" in path:
        raise ValueError("SQLite snapshot path must be relative")
    parts = path.split("/")
    if any(not part or part.startswith(".") for part in parts):
        raise ValueError("Hidden and traversal path components are forbidden")
    return parts


def _reject_sidecars(directory_fd, filename):
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            os.stat(filename + suffix, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise ValueError(f"SQLite sidecar is forbidden: {filename + suffix}")


def _stat_signature(metadata):
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_nlink,
        metadata.st_uid,
        metadata.st_gid,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def preflight_sqlite(root, relative_path) -> bytes:
    """Return database bytes only when *relative_path* is a stable snapshot."""
    parts = _path_parts(relative_path)
    directory_fds = []
    try:
        directory_fds.append(os.open(root, _DIRECTORY_FLAGS))
        for part in parts[:-1]:
            directory_fds.append(
                os.open(part, _DIRECTORY_FLAGS, dir_fd=directory_fds[-1])
            )
        directory_fd = directory_fds[-1]
        filename = parts[-1]
        before = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("SQLite snapshot must be a non-hardlinked regular file")
        _reject_sidecars(directory_fd, filename)

        contents = read_bytes(root, relative_path)

        after = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
        if _stat_signature(before) != _stat_signature(after):
            raise ValueError("SQLite snapshot changed while being read")
        _reject_sidecars(directory_fd, filename)
    except OSError as error:
        raise ValueError("Unable to securely inspect SQLite snapshot") from error
    finally:
        for directory_fd in reversed(directory_fds):
            try:
                os.close(directory_fd)
            except OSError:
                pass

    if not isinstance(contents, bytes) or len(contents) < 100:
        raise ValueError("Invalid SQLite database header")
    if contents[:16] != b"SQLite format 3\0":
        raise ValueError("Invalid SQLite database header")
    if contents[18] != 1 or contents[19] != 1:
        raise ValueError("WAL-mode SQLite snapshots are forbidden")
    return contents
