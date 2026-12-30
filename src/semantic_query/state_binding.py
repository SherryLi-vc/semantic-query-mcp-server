"""Bind SQLite clients to one private state file throughout an MCP session."""

import os
import sqlite3
import stat
from contextlib import contextmanager
from types import SimpleNamespace

ERROR = "private storage changed or unavailable"


def private_file(info):
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
        and info.st_nlink == 1
    )


class StateFile:
    def __init__(self, folder, directory, *, existing=False):
        self.folder = folder
        self.directory = directory
        self.path = folder / "scans.sqlite"
        # Never open and close an existing SQLite file outside SQLite. On POSIX
        # closing a second descriptor can drop this process's record locks.
        parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            current = os.fstat(parent)
            if (
                not os.path.samestat(directory, current)
                or current.st_mode & 0o077
                or current.st_uid != os.getuid()
            ):
                raise ValueError(ERROR)
            if existing:
                self.identity = os.stat(
                    self.path.name, dir_fd=parent, follow_symlinks=False
                )
                self.check()
                return
            try:
                fd = os.open(
                    self.path.name,
                    os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=parent,
                )
            except FileExistsError:
                self.identity = os.stat(
                    self.path.name, dir_fd=parent, follow_symlinks=False
                )
            else:
                try:
                    self.identity = os.fstat(fd)
                finally:
                    os.close(fd)
        finally:
            os.close(parent)
        self.check()

    def check(self):
        try:
            folder = self.folder.lstat()
            current = self.path.lstat()
            for suffix in ("-journal", "-wal", "-shm"):
                try:
                    sidecar = self.path.with_name(self.path.name + suffix).lstat()
                except FileNotFoundError:
                    continue
                if not private_file(sidecar):
                    raise ValueError(ERROR)
        except OSError:
            raise ValueError(ERROR) from None
        if (
            not os.path.samestat(folder, self.directory)
            or not stat.S_ISDIR(folder.st_mode)
            or folder.st_uid != os.getuid()
            or folder.st_mode & 0o077
            or not os.path.samestat(current, self.identity)
            or not private_file(current)
        ):
            raise ValueError(ERROR)

    def connect(self, *, readonly=False):
        self.check()
        conn = sqlite3.connect(
            self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"),
            uri=True,
            timeout=3,
            check_same_thread=False,
        )
        try:
            self.check()
        except BaseException:
            conn.close()
            raise
        return conn


class CheckedBudget:
    """Check before every outbound request, including retries within one page."""

    def __init__(self, budget, check):
        self.budget = budget
        self.check = check

    def snapshot(self):
        self.check()
        return self.budget.snapshot()

    @contextmanager
    def reserve(self, n):
        self.check()
        with self.budget.reserve(n) as ticket:

            def consume():
                self.check()
                ticket.consume()

            yield SimpleNamespace(consume=consume)
            self.check()


class CheckedLedger:
    """Keep unsettled reservations held when the state boundary is lost."""

    def __init__(self, ledger, check):
        self.ledger = ledger
        self.check = check

    def snapshot(self):
        self.check()
        return self.ledger.snapshot()

    def hold(self, n):
        self.check()
        return self.ledger.hold(n)

    def settle(self, token, used):
        self.check()
        return self.ledger.settle(token, used)
