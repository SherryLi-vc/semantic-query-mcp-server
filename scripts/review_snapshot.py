"""Read-only review session shared by release and comparison scorers."""

from contextlib import contextmanager, ExitStack
import os
from pathlib import Path

from src.semantic_query.preflight import _stat_signature, _path_parts
from src.semantic_query.sources.snapshot import SnapshotRoot, MAX_BYTES

ROOT = Path(__file__).resolve().parents[1]


def private_directory(path):
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("private directory required")
    folder = path.resolve(strict=True)
    info = folder.stat()
    if (
        folder.is_relative_to(ROOT)
        or ROOT.is_relative_to(folder)
        or not folder.is_dir()
        or info.st_mode & 0o077
        or info.st_uid != os.getuid()
    ):
        raise ValueError("private directory required")
    return folder


class ReviewRoot(SnapshotRoot):
    """Retain the directory and signatures of all evidence consumed in one run."""

    def __init__(self, path):
        self.requested = path
        super().__init__(private_directory(path))
        self.initial = _stat_signature(self.verify())
        self.files = {}

    def signature(self, name):
        return _stat_signature(os.stat(name, dir_fd=self._fd, follow_symlinks=False))

    def check(self):
        if (
            private_directory(self.requested) != self.path
            or _stat_signature(self.verify()) != self.initial
        ):
            raise ValueError("review directory changed")
        if any(self.signature(name) != before for name, before in self.files.items()):
            raise ValueError("review evidence changed")

    def track(self, path):
        parts = _path_parts(path)
        if len(parts) != 1:
            raise ValueError("review requires a direct file")
        self.check()
        name = parts[0]
        self.files.setdefault(name, self.signature(name))
        return name

    def read(self, path, *, max_bytes=MAX_BYTES):
        name = self.track(path)
        body = super().read(name, max_bytes=max_bytes)
        self.check()
        return body


class FormRoot(ReviewRoot):
    """One exclusive output at the end of the annotation step."""

    outputs = (
        "left.blank.json",
        "right.blank.json",
        "resolve.blank.json",
        "annotation-draft.json",
    )

    def create(self, name, data):
        if name not in self.outputs:
            raise ValueError("unexpected form")
        self.check()
        fd = os.open(
            name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
            0o600,
            dir_fd=self._fd,
        )
        with os.fdopen(fd, "wb") as stream:
            # Creating the output changes the directory timestamps. Recheck its
            # identity, privacy and every input before writing reviewer text.
            self.initial = _stat_signature(self.verify())
            created = os.fstat(fd)
            if created.st_nlink != 1 or created.st_mode & 0o077:
                raise ValueError("unsafe form output")
            self.files[name] = _stat_signature(created)
            self.check()
            stream.write(data)
            stream.flush()
            self.files[name] = _stat_signature(os.fstat(fd))
            self.check()


def track_distinct(files):
    """Bind every role before parsing. Reject aliases even across handles."""
    seen = set()
    for root, name in files:
        identity = root.signature(root.track(name))[:2]  # device, inode
        if identity in seen:
            raise ValueError("distinct inputs required")
        seen.add(identity)


def verify_roots(roots):
    for handle in roots.values():
        handle.check()


@contextmanager
def review_roots(directory, *, cohorts=True):
    """Keep every handle live until the caller has computed the final result."""
    with ExitStack() as stack:

        def bind(path):
            handle = ReviewRoot(path)
            stack.callback(handle.close)
            return handle

        try:
            roots = {"vault": bind(Path(directory))}
            if cohorts:
                for name in ("apples", "logs"):
                    roots[name] = bind(roots["vault"].path / name)
                    if roots[name].path.parent != roots["vault"].path:
                        raise ValueError("unexpected evaluation layout")
            verify_roots(roots)
            yield roots
            verify_roots(roots)
        except OSError:
            raise ValueError("private review unavailable") from None
