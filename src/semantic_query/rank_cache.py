"""Per-instance LRU cache for ranking results keyed by a sha256 hex digest."""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from typing import Callable

__all__ = ["RankingCache", "MAX_CAPACITY", "MAX_IDS"]

MAX_CAPACITY = 64
MAX_IDS = 1000

_KEY_RE = re.compile(r"\A[0-9a-f]{64}\Z")

# Lifecycle states of an in-flight computation, observed by same-key waiters.
_RUNNING = "running"
_OK = "ok"
_FAILED = "failed"
_EVICTED = "evicted"


def _check_key(key: object) -> None:
    if not isinstance(key, str) or _KEY_RE.match(key) is None:
        raise ValueError("key must be a lowercase hex sha256 string of 64 characters")


def _check_compute(compute: object) -> None:
    if not callable(compute):
        raise ValueError("compute must be callable")


def _copy_ids(result: object) -> list[str]:
    if type(result) is not list:
        raise ValueError("compute must return a list of ids")
    if len(result) > MAX_IDS:
        raise ValueError("compute returned more ids than allowed")
    seen: set[str] = set()
    ids: list[str] = []
    for item in result:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("ids must be nonblank strings")
        if item in seen:
            raise ValueError("ids must be distinct")
        seen.add(item)
        ids.append(item)
    return ids


class _Pending:
    """Bookkeeping for one in-flight computation shared by same-key waiters."""

    __slots__ = ("event", "state")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.state = _RUNNING


class RankingCache:
    """Thread-safe, fixed-capacity LRU cache of ranking id lists.

    Each instance owns its own storage; nothing is shared at module level.
    Concurrent callers for the same key are serialised so that ``compute``
    runs at most once per cached result.  A same-key waiter either receives
    the owner's result or fails fast: it raises ``TimeoutError`` after at
    most ``_WAIT_TIMEOUT`` seconds, and ``ValueError`` if the owning
    computation failed or its result was dropped (for example by ``clear()``
    while it was running).  Callers may retry explicitly; nothing is retried
    implicitly and nothing is stored from failed or invalid computations.
    """

    _WAIT_TIMEOUT = 30.0

    def __init__(self, capacity: int) -> None:
        if type(capacity) is not int or not 1 <= capacity <= MAX_CAPACITY:
            raise ValueError("capacity must be an integer between 1 and 64")
        self._capacity = capacity
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, list[str]] = OrderedDict()
        self._pending: dict[str, _Pending] = {}
        self._generation = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        """Drop every cached entry and invalidate any in-flight results."""
        with self._lock:
            self._generation += 1
            self._entries.clear()

    def get_or_compute(self, key: str, compute: Callable[[], list[str]]) -> tuple[list[str], bool]:
        _check_key(key)
        _check_compute(compute)

        with self._lock:
            cached = self._entries.get(key)
            if cached is not None:
                self._entries.move_to_end(key)
                return list(cached), True
            pending = self._pending.get(key)
            if pending is None:
                pending = _Pending()
                self._pending[key] = pending
                generation = self._generation
                owner = True
            else:
                owner = False

        if not owner:
            return self._await_result(key, pending)

        try:
            ids = _copy_ids(compute())
        except BaseException:
            with self._lock:
                pending.state = _FAILED
                if self._pending.get(key) is pending:
                    del self._pending[key]
            pending.event.set()
            raise

        with self._lock:
            if generation != self._generation:
                # clear() ran while computing: a stale result must not be stored.
                pending.state = _EVICTED
            else:
                pending.state = _OK
                self._entries[key] = ids
                self._entries.move_to_end(key)
                while len(self._entries) > self._capacity:
                    self._entries.popitem(last=False)
            if self._pending.get(key) is pending:
                del self._pending[key]
        pending.event.set()
        return list(ids), False

    def _await_result(self, key: str, pending: _Pending) -> tuple[list[str], bool]:
        """Wait once for the owner of ``pending``; never retry or wait twice."""
        if not pending.event.wait(self._WAIT_TIMEOUT):
            raise TimeoutError("timed out waiting for a concurrent computation for this key")
        with self._lock:
            if pending.state != _OK:
                raise ValueError(
                    "the concurrent computation for this key failed or its result "
                    "was dropped; retry explicitly"
                )
            cached = self._entries.get(key)
            if cached is None:
                raise ValueError(
                    "the concurrent result for this key was evicted; retry explicitly"
                )
            self._entries.move_to_end(key)
            return list(cached), True
