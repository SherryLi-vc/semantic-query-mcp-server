"""Create and validate amendment seals using only the Python standard library."""

import hashlib
import json
import re


_MAX_REVISION = 10**18 - 1
_HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_SEAL_PATTERN = re.compile(
    r"v2:([0-9a-f]{64}):([0-9a-f]{64}):([0-9a-f]{64})\Z"
)


def _invalid():
    raise ValueError("invalid argument")


def _validate_hash(value):
    if type(value) is not str or _HASH_PATTERN.fullmatch(value) is None:
        _invalid()


def _validate_name(value):
    if type(value) is not str or not value or value != value.strip():
        _invalid()
    if any("\ud800" <= character <= "\udfff" for character in value):
        _invalid()


def _validate_revision(value):
    if type(value) is not int or not 1 <= value <= _MAX_REVISION:
        _invalid()


def seal(scope, rid, field, revision, text_hash, schema_hash, items_hash):
    """Return a version 2 seal for the supplied field revision."""
    _validate_hash(scope)
    _validate_name(rid)
    _validate_name(field)
    _validate_revision(revision)
    _validate_hash(text_hash)
    _validate_hash(schema_hash)
    _validate_hash(items_hash)

    payload = json.dumps(
        [
            "field-edit-v2",
            scope,
            rid,
            field,
            revision,
            text_hash,
            schema_hash,
            items_hash,
        ],
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return f"v2:{text_hash}:{schema_hash}:{digest}"


def check_seal(
    stored,
    scope,
    rid,
    field,
    stored_revision,
    current_revision,
    current_text_hash,
    current_schema_hash,
    items_hash,
):
    """Return CURRENT or STALE, or raise ValueError for an invalid seal."""
    if type(stored) is not str:
        _invalid()
    _validate_hash(scope)
    _validate_name(rid)
    _validate_name(field)
    _validate_revision(stored_revision)
    _validate_revision(current_revision)
    _validate_hash(current_text_hash)
    _validate_hash(current_schema_hash)
    _validate_hash(items_hash)

    if _HASH_PATTERN.fullmatch(stored) is not None:
        return "STALE"

    match = _SEAL_PATTERN.fullmatch(stored)
    if match is None:
        _invalid()
    stored_text_hash, stored_schema_hash, _ = match.groups()
    expected = seal(
        scope,
        rid,
        field,
        stored_revision,
        stored_text_hash,
        stored_schema_hash,
        items_hash,
    )
    if stored != expected:
        _invalid()

    if (
        stored_revision == current_revision
        and stored_text_hash == current_text_hash
        and stored_schema_hash == current_schema_hash
    ):
        return "CURRENT"
    return "STALE"
