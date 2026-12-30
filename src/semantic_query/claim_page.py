"""Deterministic paged offline review bounds for a trusted claim digest.

Cursors are integrity-checked only (consistency, NOT authorization).
"""

import hashlib
import hmac

_TOTAL_MAX = 2**63 - 1
_SIZE_MAX = 100
_HEX = frozenset("0123456789abcdef")


def _is_hex(text, length):
    return type(text) is str and len(text) == length and all(c in _HEX for c in text)


def _digest(binding, total, size, stop):
    text = f"claim-page-v1|{binding}|{total}|{size}|{stop}"
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def cursor_at(offset, *, total, size, binding):
    """Reissue a validated page start after the current writer changes the epoch."""
    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("invalid offset")
    if type(total) is not int or type(size) is not int or not _is_hex(binding, 64):
        raise ValueError("invalid scope")
    token = None if offset == 0 else _token(binding, total, size, offset)
    page_bounds(total, size=size, binding=binding, cursor=token)
    return token


def _token(binding, total, size, offset):
    return f"{offset:016x}" + _digest(binding, total, size, offset)


def page_bounds(total, *, size, binding, cursor=None):
    """Return ``(start, stop, next_cursor)`` for one page.

    ``total``: plain int in ``0..2**63-1``. ``size``: plain int in ``1..100``.
    ``binding``: plain lowercase 64-hex string. ``cursor``: ``None`` for the
    first page, otherwise an 80-char lowercase hex string (16 hex stop + 64 hex
    digest). Raises a generic ``ValueError`` on any invalid input.
    """
    if type(total) is not int or total < 0 or total > _TOTAL_MAX:
        raise ValueError("invalid total")
    if type(size) is not int or size < 1 or size > _SIZE_MAX:
        raise ValueError("invalid size")
    if not _is_hex(binding, 64):
        raise ValueError("invalid binding")

    if cursor is None:
        start = 0
    else:
        if not _is_hex(cursor, 80):
            raise ValueError("invalid cursor")
        start = int(cursor[:16], 16)
        if start <= 0 or start % size != 0 or start >= total:
            raise ValueError("invalid cursor")
        expected = _digest(binding, total, size, start)
        if not hmac.compare_digest(cursor[16:], expected):
            raise ValueError("invalid cursor")

    stop = start + size
    stop = min(stop, total)
    if stop == total:
        next_cursor = None
    else:
        next_cursor = _token(binding, total, size, stop)
    return start, stop, next_cursor
