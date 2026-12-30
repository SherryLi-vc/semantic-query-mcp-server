"""Opaque attempt-failure markers bound to an owner, key and count.

A marker is an exact 4-tuple ``(owner, 'failure:' + key, decimal_count, checksum)``
where ``checksum`` is the SHA-256 hex digest of the compact ASCII JSON
``["judge-failure-v1", owner, key, count]``. Decoding validates the exact tuple
shape, the canonical decimal count and the checksum, and binds the marker to the
expected owner and key. Every failure raises a generic ``ValueError`` that never
echoes input values.
"""

import hashlib
import json

_LABEL = "judge-failure-v1"
_TAG_PREFIX = "failure:"
_HEX_DIGITS = frozenset("0123456789abcdef")
_DIGITS = frozenset("0123456789")
_KEY_LENGTH = 64
_MAX_COUNT = 2**63 - 1
_ERROR = "invalid attempt marker"


def _invalid():
    raise ValueError(_ERROR)


def _check_text(value):
    if type(value) is not str:
        _invalid()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(_ERROR) from None


def _check_owner(owner):
    _check_text(owner)
    if owner == "" or owner != owner.strip():
        _invalid()


def _check_key(key):
    _check_text(key)
    if len(key) != _KEY_LENGTH or not all(ch in _HEX_DIGITS for ch in key):
        _invalid()


def _check_count(count):
    if type(count) is not int or count < 1 or count > _MAX_COUNT:
        _invalid()


def _checksum(owner, key, count):
    payload = json.dumps([_LABEL, owner, key, count], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _parse_decimal(text):
    if not text or len(text) > 19 or text[0] == "0" or not all(ch in _DIGITS for ch in text):
        _invalid()
    count = int(text)
    if count < 1 or count > _MAX_COUNT:
        _invalid()
    return count


def encode_marker(owner, key, count):
    """Build a validated marker tuple for (owner, key, count)."""
    _check_owner(owner)
    _check_key(key)
    _check_count(count)
    return (owner, _TAG_PREFIX + key, str(count), _checksum(owner, key, count))


def decode_marker(row, *, owner, key):
    """Validate a marker tuple against the expected owner and key.

    Returns the decoded count, or raises a generic ``ValueError``.
    """
    _check_owner(owner)
    _check_key(key)
    if type(row) is not tuple or len(row) != 4:
        _invalid()
    row_owner, row_tag, row_count, row_checksum = row
    for value in row:
        _check_text(value)
    if row_owner != owner or row_tag != _TAG_PREFIX + key:
        _invalid()
    count = _parse_decimal(row_count)
    if row_checksum != _checksum(owner, key, count):
        _invalid()
    return count
