"""Incremental SHA256 fingerprinting of exact ordered field results.

The fingerprint equals ``hashlib.sha256(json.dumps(concatenated_rows,
sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()``
but is computed one row at a time so that neither pages nor a full
serialization are ever retained. Only the set of unique row ids and the
running hash are kept.
"""

import hashlib
import json
import math

__all__ = ["ResultFingerprint"]

_MAX_LOW_SURROGATE = 0xD800
_MAX_HIGH_SURROGATE = 0xDFFF


def _validate_value(value, ancestors):
    """Raise ValueError unless ``value`` is a plain JSON-compatible tree."""
    kind = type(value)
    if value is None or kind is bool or kind is int or kind is str:
        return
    if kind is float:
        if not math.isfinite(value):
            raise ValueError("invalid value")
        return
    if kind is dict or kind is list:
        marker = id(value)
        if marker in ancestors:
            raise ValueError("invalid value")
        ancestors.add(marker)
        if kind is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("invalid value")
                _validate_value(item, ancestors)
        else:
            for item in value:
                _validate_value(item, ancestors)
        ancestors.discard(marker)
        return
    raise ValueError("invalid value")


def _validate_row(row):
    """Validate one plain result dict and return its id."""
    if type(row) is not dict:
        raise ValueError("invalid row")
    if "id" not in row:
        raise ValueError("invalid row")
    row_id = row["id"]
    if type(row_id) is not str:
        raise ValueError("invalid row")
    if not row_id or row_id != row_id.strip():
        raise ValueError("invalid row")
    if any(_MAX_LOW_SURROGATE <= ord(char) <= _MAX_HIGH_SURROGATE for char in row_id):
        raise ValueError("invalid row")
    _validate_value(row, set())
    return row_id


def _serialize_row(row):
    """Serialize a single validated row exactly like the reference encoder."""
    return json.dumps(
        row, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


class ResultFingerprint:
    """Verify exact ordered field results without storing pages."""

    def __init__(self):
        self._hash = hashlib.sha256(b"[")
        self._ids = set()
        self._count = 0
        self._sealed = False
        self._poisoned = False

    def _poison(self):
        self._poisoned = True
        self._ids = set()
        self._hash = None
        self._count = 0

    def _ensure_open(self):
        if self._poisoned or self._sealed:
            self._poison()
            raise ValueError("fingerprint unavailable")

    def update(self, rows):
        """Absorb one plain list of plain result dicts with unique ids."""
        self._ensure_open()
        batch_ids = set()
        try:
            if type(rows) is not list:
                raise ValueError("invalid rows")
            for row in rows:
                row_id = _validate_row(row)
                if row_id in self._ids or row_id in batch_ids:
                    raise ValueError("invalid rows")
                batch_ids.add(row_id)
        except RecursionError:
            self._poison()
            raise ValueError("invalid rows") from None
        except ValueError:
            self._poison()
            raise
        try:
            for row in rows:
                if self._count:
                    self._hash.update(b",")
                self._hash.update(_serialize_row(row))
                self._count += 1
        except (TypeError, ValueError, RecursionError):
            self._poison()
            raise ValueError("invalid rows") from None
        self._ids.update(batch_ids)

    def finish(self, expected_count):
        """Seal the fingerprint and return the hex digest.

        ``expected_count`` must equal the number of absorbed rows.
        """
        self._ensure_open()
        if type(expected_count) is not int or expected_count < 0:
            self._poison()
            raise ValueError("invalid count")
        if len(self._ids) != expected_count:
            self._poison()
            raise ValueError("invalid count")
        self._hash.update(b"]")
        digest = self._hash.hexdigest()
        self._sealed = True
        self._ids = set()
        return digest
