"""One bounded, read-only snapshot for the MCP and offline readers."""

import csv
import hashlib
from copy import deepcopy
from itertools import islice
from pathlib import Path

from ..context_review import collect
from ..gates import fingerprint
from ..scope_proof import step
from .local_files import _parse_csv
from .logs import parse_log
from .records import Record, parse_jsonl
from .snapshot import SQLITE, snapshot_bytes
from .sqlite_source import read_sqlite


class DataSource:
    """All public reads are detached, including nested metadata."""

    def __init__(self, records):
        if (
            not isinstance(records, list)
            or len(records) > 10000
            or any(not isinstance(r, Record) for r in records)
        ):
            raise ValueError("invalid dataset")
        self._rows = deepcopy(records)
        self._index = {r.id: r for r in self._rows}
        if len(self._index) != len(self._rows):
            raise ValueError("duplicate IDs")
        self._sha = fingerprint(self._rows)
        self._proof = None

    @classmethod
    def open(cls, root, path):
        try:
            suffix = Path(path).suffix.lower()
            if suffix not in SQLITE | {".log", ".txt", ".md", ".csv", ".jsonl"}:
                raise ValueError("unsupported source")
            raw = snapshot_bytes(root, path)
        except (OSError, ValueError, TypeError):
            raise ValueError("cannot load a stable authorized snapshot") from None
        return cls._from_image(raw, path)

    @classmethod
    def _from_image(cls, raw, path):
        """Decode a previously guarded image without reopening the source."""
        try:
            suffix = Path(path).suffix.lower()
            if suffix in SQLITE:
                rows = sorted(read_sqlite(raw, path), key=lambda r: r.id)
            else:
                text = raw.decode("utf-8")
                if suffix == ".log":
                    rows = parse_log(text, path)
                elif suffix == ".csv":
                    rows = _parse_csv(text, path, 10000)
                elif suffix == ".jsonl":
                    rows = list(islice(parse_jsonl(text.split("\n"), path), 10001))
                else:
                    rows = [
                        Record(hashlib.sha256(path.encode()).hexdigest(), text, path)
                    ]
            return cls(rows)
        except (
            OSError,
            ValueError,
            TypeError,
            RecursionError,
            OverflowError,
            csv.Error,
        ):
            # Never return source text, filesystem errors or partial records to MCP.
            raise ValueError("cannot load a stable authorized snapshot") from None

    @property
    def sha(self):
        return self._sha

    @property
    def proof(self):
        return deepcopy(self._proof)

    def count(self):
        return len(self._rows)

    def scan(self, offset=0, limit=10000):
        if (
            type(offset) != int
            or not 0 <= offset <= self.count()
            or type(limit) != int
            or not 1 <= limit <= 10000
        ):
            raise ValueError("invalid page")
        return deepcopy(self._rows[offset : offset + limit])

    def fetch_by_id(self, record_id):
        if type(record_id) != str or record_id not in self._index:
            raise ValueError("unknown record")
        return deepcopy(self._index[record_id])

    def fetch_context(self, record_id, window_seconds=300):
        return collect(self._rows, self.sha, record_id, window_seconds)[0]

    def filter_by_metadata(
        self,
        *,
        quantity=None,
        time_range=None,
        metadata_equals=None,
        number=None,
        remaining_after=None,
    ):
        condition = {
            k: v
            for k, v in (
                ("quantity", quantity),
                ("number", number),
                ("remaining_after", remaining_after),
                ("time_range", time_range),
                ("metadata_equals", metadata_equals),
            )
            if v is not None
        }
        if fingerprint(self._rows) != self.sha:
            raise ValueError("snapshot drift")
        selected, proof = step(self._rows, condition, self._proof)
        child = DataSource(selected)
        child._proof = proof
        return child
