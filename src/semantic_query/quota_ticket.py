"""Combined quota budget spanning a local budget and a tenant ledger.

The combined budget fronts two injected interfaces:

``local``
    ``snapshot()`` returning ``cap``, ``spent``, ``reserved``, ``available``
    and ``reserve(n)`` returning a context manager whose entered value exposes
    ``consume()`` decrementing the reservation.

``ledger``
    ``snapshot()`` with the same fields, ``hold(n)`` returning a nonempty
    string token and ``settle(token, used)`` releasing the remainder.
"""

from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from typing import Any, Iterator

__all__ = ["CombinedBudget"]


class _TicketProxy:
    """Single-use consumption handle bound to one combined reservation."""

    __slots__ = ("_budget", "_local_ticket", "_limit", "_consumed", "_closed")

    def __init__(self, budget: "CombinedBudget", local_ticket: Any, limit: int) -> None:
        self._budget = budget
        self._local_ticket = local_ticket
        self._limit = limit
        self._consumed = 0
        self._closed = False

    @property
    def consumed(self) -> int:
        """Number of successful consumptions charged to this ticket."""
        return self._consumed

    def consume(self) -> None:
        """Consume one unit, delegating to the local ticket first."""
        with self._budget._lock:
            if self._closed:
                raise RuntimeError("reservation is closed; cannot consume")
            if self._consumed >= self._limit:
                raise RuntimeError("reservation limit exhausted; cannot consume")
            # Delegate first: a failed local consume is never counted.
            self._local_ticket.consume()
            self._consumed += 1

    def _close(self) -> int:
        """Mark closed and return the successful consumption count."""
        self._closed = True
        return self._consumed


class CombinedBudget:
    """Local budget gated by a tenant ledger.

    A reservation only succeeds when both backends grant it.  The ledger is
    held for the full amount and settled exactly once on exit with the number
    of successful consumptions, whether the block completes normally or
    raises.
    """

    def __init__(self, local: Any, ledger: Any) -> None:
        self._local = local
        self._ledger = ledger
        # Reentrant so nested reservations from one thread still work; it is
        # never held across the caller's ``with`` body.
        self._lock = threading.RLock()

    def snapshot(self) -> dict:
        """Local snapshot with ``available`` capped by the ledger.

        The full ledger snapshot is exposed under ``tenant_budget``.  Both
        backends are read under the budget lock so ledger access is
        serialized with holds and settlements.
        """
        with self._lock:
            local_snapshot = dict(self._local.snapshot())
            ledger_snapshot = dict(self._ledger.snapshot())
        local_snapshot["available"] = min(
            local_snapshot["available"], ledger_snapshot["available"]
        )
        local_snapshot["tenant_budget"] = ledger_snapshot
        return local_snapshot

    @contextmanager
    def reserve(self, n: Any) -> Iterator[_TicketProxy]:
        """Reserve ``n`` units from both backends and yield a ticket proxy."""
        if type(n) is not int:
            raise TypeError("reservation must be a strict int")
        if n < 0:
            raise ValueError("reservation must be nonnegative")

        with self._lock:
            local_cm = self._local.reserve(n)
            local_ticket = local_cm.__enter__()
            try:
                token = self._ledger.hold(n)
            except BaseException:
                local_cm.__exit__(*sys.exc_info())
                raise
            if not isinstance(token, str) or not token:
                local_cm.__exit__(None, None, None)
                raise RuntimeError("ledger hold returned an invalid token")

        proxy = _TicketProxy(self, local_ticket, n)
        try:
            yield proxy
        finally:
            # Close the proxy, settle the ledger and exit the local
            # reservation under one lock so late consumers are rejected
            # and ledger access stays serialized with holds and snapshots.
            # The lock is never held across the caller's ``with`` body.
            exc_info = sys.exc_info()
            with self._lock:
                try:
                    used = proxy._close()
                    self._ledger.settle(token, used)
                finally:
                    local_cm.__exit__(*exc_info)
