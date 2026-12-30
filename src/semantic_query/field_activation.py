"""Read-only verification of one promoted field-activation metadata record.

The record is a plain dict describing the locally served state of a promoted
index.  Verification is pure: no filesystem, network, deployment, subprocess
or mutation of any input.  Every failure is a generic ``ValueError`` that
never echoes input values.
"""

_HEX_DIGITS = frozenset("0123456789abcdef")
_ASCII_DIGITS = frozenset("0123456789")
_EPOCH_MAX = 9223372036854775807
_FIELD_NAMES = ("scope", "profile_hash", "active", "snapshot", "verified", "epoch")
_FIELD_SET = frozenset(_FIELD_NAMES)

_MSG_SCOPE = "invalid expected scope"
_MSG_PROFILE_HASH = "invalid expected profile hash"
_MSG_VERSION = "invalid expected version"
_MSG_SNAPSHOT = "invalid expected snapshot"
_MSG_EPOCH = "invalid expected epoch"
_MSG_RECORD = "invalid activation record"
_MSG_MISMATCH = "activation record mismatch"


def _check_digest(value, message):
    """Require an exact plain str holding 64 lowercase hex characters."""
    if type(value) is not str:
        raise ValueError(message)
    if len(value) != 64:
        raise ValueError(message)
    for char in value:
        if char not in _HEX_DIGITS:
            raise ValueError(message)


def _check_version(value, message):
    """Require an exact plain str: trimmed, nonblank, no surrogate code points."""
    if type(value) is not str:
        raise ValueError(message)
    if value == "" or value != value.strip():
        raise ValueError(message)
    for char in value:
        if 0xD800 <= ord(char) <= 0xDFFF:
            raise ValueError(message)


def _check_epoch(value, message):
    """Require an exact plain str: canonical decimal in [0, 2**63 - 1]."""
    if type(value) is not str:
        raise ValueError(message)
    if not value or len(value) > 19:
        raise ValueError(message)
    for char in value:
        if char not in _ASCII_DIGITS:
            raise ValueError(message)
    if len(value) > 1 and value[0] == "0":
        raise ValueError(message)
    if int(value) > _EPOCH_MAX:
        raise ValueError(message)


def _check_record_shape(row):
    """Require an exact plain dict with exact plain str keys and str values."""
    if type(row) is not dict:
        raise ValueError(_MSG_RECORD)
    if len(row) != len(_FIELD_NAMES):
        raise ValueError(_MSG_RECORD)
    for key in row:
        if type(key) is not str:
            raise ValueError(_MSG_RECORD)
    if set(row) != _FIELD_SET:
        raise ValueError(_MSG_RECORD)
    for value in row.values():
        if type(value) is not str:
            raise ValueError(_MSG_RECORD)


def check_activation(row, *, scope, profile_hash, version, snapshot, epoch):
    """Verify one promoted index metadata record on local read-only serving.

    ``row`` must be a plain dict with exactly the keys ``scope``,
    ``profile_hash``, ``active``, ``snapshot``, ``verified`` and ``epoch``.
    Expected inputs must be well formed: ``scope``, ``profile_hash`` and
    ``snapshot`` lowercase hex SHA256 strings, ``version`` a trimmed nonblank
    plain str without surrogates, and ``epoch`` a canonical decimal plain str
    in ``0..9223372036854775807``.

    The record must match exactly: ``scope``/``profile_hash``/``epoch`` equal
    their expected values, ``active`` equals ``version``, and both
    ``snapshot`` and ``verified`` equal the expected snapshot.

    Returns ``None`` on success; raises a generic ``ValueError`` otherwise.
    No input is mutated.
    """
    _check_digest(scope, _MSG_SCOPE)
    _check_digest(profile_hash, _MSG_PROFILE_HASH)
    _check_version(version, _MSG_VERSION)
    _check_digest(snapshot, _MSG_SNAPSHOT)
    _check_epoch(epoch, _MSG_EPOCH)

    _check_record_shape(row)

    if (
        row["scope"] != scope
        or row["profile_hash"] != profile_hash
        or row["active"] != version
        or row["snapshot"] != snapshot
        or row["verified"] != snapshot
        or row["epoch"] != epoch
    ):
        raise ValueError(_MSG_MISMATCH)
    return None
