"""Bounded-memory accounting for a fresh ledger's task windows."""


class ColdWindows:
    """Consume ledger tasks and validate batches for each eligible window."""

    __slots__ = (
        "_size",
        "_tokens",
        "_split",
        "_entries",
        "_slots",
        "_windows",
        "_eligible",
        "_over_budget",
        "_token_total",
        "_batches",
        "_peak_batch_tokens",
        "_finished",
        "_failed",
    )

    def __init__(self, size, tokens, split):
        if type(size) is not int or not 0 < size <= 1024:
            raise ValueError("invalid size")
        if type(tokens) is not int or not 0 < tokens <= 1000000:
            raise ValueError("invalid tokens")
        if not callable(split):
            raise ValueError("invalid split")

        self._size = size
        self._tokens = tokens
        self._split = split
        self._entries = []
        self._slots = 0
        self._windows = 0
        self._eligible = 0
        self._over_budget = 0
        self._token_total = 0
        self._batches = 0
        self._peak_batch_tokens = 0
        self._finished = False
        self._failed = False

    def push(self, count):
        """Account for one task, closing a window when it reaches capacity."""
        if self._finished or self._failed:
            raise ValueError("ledger is not accepting tasks")
        if count is not None and (type(count) is not int or count <= 0):
            raise ValueError("invalid count")

        task_id = str(self._slots)
        self._slots += 1
        if count is not None:
            if count > self._tokens:
                self._over_budget += 1
            else:
                self._entries.append((task_id, count))
                self._eligible += 1
                self._token_total += count

        if self._slots % self._size == 0:
            self._close_window()

    def finish(self):
        """Close a short tail window and return a fresh statistics dictionary."""
        if self._failed:
            raise ValueError("ledger split failed")
        if not self._finished:
            if self._slots % self._size:
                self._close_window()
            self._finished = True
        return {
            "slots": self._slots,
            "windows": self._windows,
            "eligible": self._eligible,
            "over_budget": self._over_budget,
            "token_total": self._token_total,
            "batches": self._batches,
            "peak_batch_tokens": self._peak_batch_tokens,
        }

    def _close_window(self):
        if self._entries:
            batches, peak = self._validate_split()
            self._batches += batches
            if peak > self._peak_batch_tokens:
                self._peak_batch_tokens = peak
        self._entries.clear()
        self._windows += 1

    def _validate_split(self):
        entries = list(self._entries)
        expected = tuple(entries)
        self._failed = True
        try:
            result = self._split(entries, self._size, self._tokens)
            if type(result) is not list:
                raise ValueError("invalid split result")

            position = 0
            peak = 0
            for batch in result:
                if type(batch) is not list or not batch:
                    raise ValueError("invalid split batch")
                batch_tokens = 0
                for task_id in batch:
                    if type(task_id) is not str or any(
                        0xD800 <= ord(character) <= 0xDFFF
                        for character in task_id
                    ):
                        raise ValueError("invalid split id")
                    if (
                        position >= len(expected)
                        or task_id != expected[position][0]
                    ):
                        raise ValueError("invalid split coverage")
                    batch_tokens += expected[position][1]
                    position += 1
                if batch_tokens > self._tokens:
                    raise ValueError("split batch exceeds budget")
                if batch_tokens > peak:
                    peak = batch_tokens

            if position != len(expected):
                raise ValueError("incomplete split coverage")
        except Exception:
            raise ValueError("split failed") from None

        self._failed = False
        return len(result), peak
