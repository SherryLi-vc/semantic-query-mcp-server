"""Validation for index archive backup receipts (format ``sq-index-backup-v1``).

A receipt is a plain ``dict`` with exactly seven ``str`` keys:
``format``, ``scope``, ``profile``, ``snapshot``, ``heads``,
``database_sha256`` and ``size``. The five digest fields must be nonzero
64-character lowercase ASCII hex digests; ``size`` must be an exact ``int``
in ``[1, 2**63 - 1]``. The four keyword arguments must be independently valid
and equal to the corresponding receipt fields. Any violation raises a plain
``ValueError`` raised ``from None`` with a fixed, generic message that does
not echo any input. This module performs no approval logic, no IO and no
mutation of its inputs.
"""

from __future__ import annotations

__all__ = ["validate_receipt"]

_FORMAT = "sq-index-backup-v1"
_KEYS = (
    "format",
    "scope",
    "profile",
    "snapshot",
    "heads",
    "database_sha256",
    "size",
)
_DIGEST_KEYS = ("scope", "profile", "snapshot", "heads", "database_sha256")
_HEX_DIGITS = frozenset("0123456789abcdef")
_SIZE_MAX = 2**63 - 1


def _fail() -> None:
    raise ValueError("invalid index archive receipt") from None


def _is_hex_digest(value: object) -> bool:
    if type(value) is not str:
        return False
    if len(value) != 64:
        return False
    nonzero = False
    for ch in value:
        if ch not in _HEX_DIGITS:
            return False
        if ch != "0":
            nonzero = True
    return nonzero


def _is_size(value: object) -> bool:
    if type(value) is not int:
        return False
    return 1 <= value <= _SIZE_MAX


def validate_receipt(
    doc: dict,
    *,
    scope: str,
    profile: str,
    database_sha256: str,
    size: int,
) -> None:
    """Validate a receipt ``doc`` against the keyword arguments.

    Raises ``ValueError`` (with no chained cause and no input echo) when the
    document or any keyword argument is invalid or when a keyword argument
    does not match the corresponding field. Returns ``None`` on success.
    """
    if type(doc) is not dict:
        _fail()
    if len(doc) != 7:
        _fail()
    for key in doc:
        if type(key) is not str:
            _fail()
    if set(doc) != set(_KEYS):
        _fail()

    # Exact type checks precede every comparison so that attacker-defined
    # ``__eq__``/``__ne__`` on subclasses or foreign objects are never invoked.
    if type(doc["format"]) is not str:
        _fail()
    if doc["format"] != _FORMAT:
        _fail()
    for key in _DIGEST_KEYS:
        if not _is_hex_digest(doc[key]):
            _fail()
    if not _is_size(doc["size"]):
        _fail()

    if not _is_hex_digest(scope) or not _is_hex_digest(profile):
        _fail()
    if not _is_hex_digest(database_sha256):
        _fail()
    if not _is_size(size):
        _fail()
    if scope != doc["scope"] or profile != doc["profile"]:
        _fail()
    if database_sha256 != doc["database_sha256"] or size != doc["size"]:
        _fail()
