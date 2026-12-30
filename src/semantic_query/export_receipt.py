"""Create and verify field export receipts."""

_ERROR_MESSAGE = "invalid export receipt"
_HEX_DIGITS = frozenset("0123456789abcdef")
_MAX_SCOPE = 2**63 - 1
_RECEIPT_KEYS = frozenset(
    {
        "query_id",
        "snapshot",
        "scope",
        "header_sha256",
        "rows_sha256",
        "state",
        "schema",
    }
)


def _invalid():
    raise ValueError(_ERROR_MESSAGE)


def _is_lowercase_hex(value, length):
    return (
        type(value) is str
        and len(value) == length
        and all(character in _HEX_DIGITS for character in value)
    )


def _validate_inputs(query_id, snapshot, scope, header_sha256, rows_sha256):
    if not _is_lowercase_hex(query_id, 40):
        _invalid()
    if not _is_lowercase_hex(snapshot, 64):
        _invalid()
    if type(scope) is not int or not 0 <= scope <= _MAX_SCOPE:
        _invalid()
    if not _is_lowercase_hex(header_sha256, 64):
        _invalid()
    if not _is_lowercase_hex(rows_sha256, 64):
        _invalid()


def seal_export(*, query_id, snapshot, scope, header_sha256, rows_sha256):
    """Return a receipt after validating all caller-computed values."""
    _validate_inputs(query_id, snapshot, scope, header_sha256, rows_sha256)
    return {
        "query_id": query_id,
        "snapshot": snapshot,
        "scope": scope,
        "header_sha256": header_sha256,
        "rows_sha256": rows_sha256,
        "state": "DONE",
        "schema": "field-export-v1",
    }


def check_export(
    receipt, *, query_id, snapshot, scope, header_sha256, rows_sha256
):
    """Validate a receipt and its exact equality with the expected export."""
    _validate_inputs(query_id, snapshot, scope, header_sha256, rows_sha256)
    if type(receipt) is not dict or len(receipt) != len(_RECEIPT_KEYS):
        _invalid()
    if any(type(key) is not str for key in receipt):
        _invalid()
    if frozenset(receipt) != _RECEIPT_KEYS:
        _invalid()

    _validate_inputs(
        receipt["query_id"],
        receipt["snapshot"],
        receipt["scope"],
        receipt["header_sha256"],
        receipt["rows_sha256"],
    )
    if type(receipt["state"]) is not str or receipt["state"] != "DONE":
        _invalid()
    if (
        type(receipt["schema"]) is not str
        or receipt["schema"] != "field-export-v1"
    ):
        _invalid()

    expected = {
        "query_id": query_id,
        "snapshot": snapshot,
        "scope": scope,
        "header_sha256": header_sha256,
        "rows_sha256": rows_sha256,
    }
    if any(receipt[key] != value for key, value in expected.items()):
        _invalid()
