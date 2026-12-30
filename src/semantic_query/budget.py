"""Thread-safe, process-local accounting for model calls."""

import threading


class BudgetExceeded(ValueError):
    """Raised when a reservation exceeds the available call budget."""


def _count(value, name):
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be nonnegative")
    return value


class CallBudget:
    """A fixed-capacity budget whose reservations are single-use tickets."""

    def __init__(self, cap):
        self._cap = _count(cap, "cap")
        self._spent = 0
        self._reserved = 0
        self._lock = threading.Lock()

    def reserve(self, calls):
        calls = _count(calls, "calls")
        with self._lock:
            available = self._cap - self._spent - self._reserved
            if calls > available:
                raise BudgetExceeded(
                    f"cannot reserve {calls} calls; only {available} available"
                )
            self._reserved += calls
            return _Ticket(self, calls)

    def snapshot(self):
        with self._lock:
            return {
                "cap": self._cap,
                "spent": self._spent,
                "reserved": self._reserved,
                "available": self._cap - self._spent - self._reserved,
            }


class _Ticket:
    def __init__(self, budget, remaining):
        self._budget = budget
        self._remaining = remaining
        self._state = "reserved"

    def __enter__(self):
        with self._budget._lock:
            if self._state != "reserved":
                raise RuntimeError("budget ticket has already been used")
            self._state = "entered"
            return self

    def consume(self):
        with self._budget._lock:
            if self._state != "entered":
                raise RuntimeError("calls can only be consumed inside the context")
            if self._remaining == 0:
                raise RuntimeError("budget ticket is exhausted")
            self._remaining -= 1
            self._budget._reserved -= 1
            self._budget._spent += 1

    def __exit__(self, exc_type, exc_value, traceback):
        with self._budget._lock:
            if self._state == "closed":
                return False
            if self._state != "entered":
                raise RuntimeError("budget ticket context was not entered")
            self._budget._reserved -= self._remaining
            self._remaining = 0
            self._state = "closed"
        return False
