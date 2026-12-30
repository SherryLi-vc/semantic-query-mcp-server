"""Compute explicit withdrawal tombstones from stored and observed heads."""


_MAX_REVISION = 10**18 - 1
_HEX_DIGITS = frozenset("0123456789abcdef")


def _reject():
    raise ValueError("invalid input")


def _validate(records):
    if type(records) is not dict:
        _reject()

    for identifier, record in records.items():
        if (
            type(identifier) is not str
            or not identifier
            or identifier != identifier.strip()
        ):
            _reject()
        try:
            identifier.encode("utf-8")
        except UnicodeEncodeError:
            _reject()

        if type(record) is not tuple or len(record) != 3:
            _reject()
        revision, digest, blocked = record

        if (
            type(revision) is not int
            or revision < 1
            or revision > _MAX_REVISION
        ):
            _reject()
        if (
            type(digest) is not str
            or len(digest) != 64
            or any(character not in _HEX_DIGITS for character in digest)
        ):
            _reject()
        if type(blocked) is not bool:
            _reject()


def withdrawal_plan(stored, observed):
    """Return observed blocked heads that are new or newer than stored heads.

    Both inputs must be plain dictionaries mapping trimmed, nonblank UTF-8
    string identifiers to exact ``(revision, hash, blocked)`` tuples. Missing
    observed identifiers never imply withdrawal.
    """
    _validate(stored)
    _validate(observed)

    plan = {}
    for identifier, record in observed.items():
        revision, _, blocked = record

        if identifier not in stored:
            if blocked:
                plan[identifier] = record
            continue

        stored_record = stored[identifier]
        stored_revision = stored_record[0]
        if revision < stored_revision:
            _reject()
        if revision == stored_revision:
            if record != stored_record:
                _reject()
            continue
        if blocked:
            plan[identifier] = record

    return plan
