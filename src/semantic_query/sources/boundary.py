"""Validate host-selected roots and retain private directory identities per server."""

import os
from itertools import combinations
from pathlib import Path

from .snapshot import SnapshotRoot

REPO = Path(__file__).resolve().parents[3]
STATE = "SQ_STATE_DIR"
ASSETS = "SQ_HYBRID_ROOT"


def _contains(parent, child):
    # Filesystem aliases (including case-insensitive mounts) need identity checks.
    if child.is_relative_to(parent):
        return True
    if not parent.exists():
        return False
    identity = parent.stat()
    return any(
        path.exists() and os.path.samestat(identity, path.stat())
        for path in (child, *child.parents)
    )


def _configured():
    return {
        key: Path(os.environ[key]).absolute()
        for key in (STATE, "SQ_EVALUATION_DIR", ASSETS)
        if os.environ.get(key)
    }


def data_root(value):
    root = Path(value).resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor) or _contains(root, REPO):
        raise ValueError("select a dedicated data directory")
    for private in (".git", ".venv", ".agents", "reports"):
        if _contains(REPO / private, root):
            raise ValueError("private project directory")
    paths = [root, *(path.resolve() for path in _configured().values())]
    for left, right in combinations(paths, 2):
        if _contains(left, right) or _contains(right, left):
            raise ValueError("overlapping storage directories")
    return root


class PrivateRoots:
    """Reject drift even when the original pathname now names another directory."""

    def __init__(self):
        self.handles = {}
        for key, path in _configured().items():
            if key == ASSETS and not path.exists():
                continue  # Optional retrieval stays unavailable until restart.
            self.handles[key] = (path, SnapshotRoot(path.resolve(strict=True)))
        self.check()

    @property
    def assets(self):
        return str(self.handles[ASSETS][1].path) if ASSETS in self.handles else None

    def check(self):
        try:
            for key, (path, handle) in self.handles.items():
                if path.resolve(strict=True) != handle.path:
                    raise ValueError
                st = handle.verify()
                if key == STATE and (st.st_uid != os.getuid() or st.st_mode & 0o077):
                    raise ValueError
        except (OSError, ValueError, RuntimeError):
            raise ValueError("private storage changed or unavailable") from None

    def exclude(self, fd):
        current = os.fstat(fd)
        if any(
            os.path.samestat(current, handle.verify())
            for _, handle in self.handles.values()
        ):
            raise ValueError("private storage")
