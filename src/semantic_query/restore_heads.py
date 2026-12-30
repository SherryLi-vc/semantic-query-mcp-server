"""Compute archived heads to purge before re-indexing."""

from .withdrawal_plan import _validate


_ZERO_DIGEST = "0" * 64


def _reject():
    raise ValueError("invalid input") from None


def _validate_records(records):
    try:
        _validate(records)
    except ValueError:
        _reject()

    for _, digest, _ in records.values():
        if digest == _ZERO_DIGEST:
            _reject()


def restore_plan(archived, current):
    """Return sorted archived identifiers that are blocked or have advanced.

    The current ledger is authoritative and complete. Archived identifiers
    absent from it, revision regressions, and inconsistent equal-revision
    records are invalid rather than deletion signals.
    """
    _validate_records(archived)
    _validate_records(current)

    plan = []
    for identifier, archived_record in archived.items():
        if identifier not in current:
            _reject()

        current_record = current[identifier]
        archived_revision, archived_digest, archived_blocked = archived_record
        current_revision, current_digest, current_blocked = current_record

        if current_revision < archived_revision:
            _reject()
        if current_revision == archived_revision:
            if current_digest != archived_digest:
                _reject()
            if archived_blocked and not current_blocked:
                _reject()

        if current_blocked or current_revision > archived_revision:
            plan.append(identifier)

    plan.sort()
    return plan
