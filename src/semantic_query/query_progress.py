import threading


class QueryProgress:
    """Thread-safe progress through the query processing phases."""

    _NEXT_PHASE = {
        "QUEUED": "PREPARING",
        "PREPARING": "SCORING",
        "SCORING": "FUSION",
        "FUSION": "REVIEW",
        "REVIEW": "VERIFYING",
    }
    _COUNTED_PHASES = frozenset(("SCORING", "REVIEW"))

    def __init__(self):
        self._lock = threading.Lock()
        self._phase = "QUEUED"
        self._completed = 0
        self._total = None

    def snapshot(self):
        """Return an independent snapshot of the current progress."""
        with self._lock:
            return {
                "phase": self._phase,
                "completed": self._completed,
                "total": self._total,
            }

    def advance(self, phase, completed=0, total=None):
        """Validate and atomically apply a phase or completion update."""
        with self._lock:
            self._validate_phase_name(phase)

            if phase == self._phase:
                if phase not in self._COUNTED_PHASES:
                    self._reject()
                self._validate_counts(completed, total)
                if total != self._total or completed < self._completed:
                    self._reject()
                self._completed = completed
                return None

            next_phase = self._NEXT_PHASE.get(self._phase)
            if phase != next_phase:
                self._reject()

            if phase in self._COUNTED_PHASES:
                self._validate_counts(completed, total)
                if completed != 0:
                    self._reject()
            elif type(completed) is not int or completed != 0 or total is not None:
                self._reject()

            if self._phase in self._COUNTED_PHASES and self._completed != self._total:
                self._reject()

            self._phase = phase
            self._completed = completed
            self._total = total
            return None

    @staticmethod
    def _validate_phase_name(phase):
        if type(phase) is not str or any(
            0xD800 <= ord(character) <= 0xDFFF for character in phase
        ):
            QueryProgress._reject()

    @staticmethod
    def _validate_counts(completed, total):
        if (
            type(completed) is not int
            or type(total) is not int
            or total < 0
            or completed < 0
            or completed > total
        ):
            QueryProgress._reject()

    @staticmethod
    def _reject():
        raise ValueError("invalid progress update")
