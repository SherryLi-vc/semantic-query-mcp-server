"""Compute a six-way partition of the union of two source snapshots."""

_MAX_REVISION = 10 ** 18 - 1
_CATEGORIES = ("absent", "withdrawn", "inserted", "restored", "updated", "unchanged")


def _invalid():
    raise ValueError("invalid source delta input")


def _validate_entry(key, value):
    if type(key) is not str:
        _invalid()
    if not key or key != key.strip():
        _invalid()
    try:
        key.encode("utf-8")
    except UnicodeEncodeError:
        _invalid()
    if type(value) is not tuple or len(value) != 2:
        _invalid()
    revision, withdrawn = value
    if type(revision) is not int:
        _invalid()
    if revision < 1 or revision > _MAX_REVISION:
        _invalid()
    if type(withdrawn) is not bool:
        _invalid()


def _validate_mapping(mapping):
    if type(mapping) is not dict:
        _invalid()
    for key, value in mapping.items():
        _validate_entry(key, value)


def source_delta(before, after):
    """Return plain dict of six integer counts partitioning the key union.

    Categories: absent, withdrawn, inserted, restored, updated, unchanged.
    Shared keys must not regress revision nor flip withdrawal at same revision.
    """
    _validate_mapping(before)
    _validate_mapping(after)

    for key, (revision, withdrawn) in after.items():
        previous = before.get(key)
        if previous is None:
            continue
        previous_revision, previous_withdrawn = previous
        if revision < previous_revision:
            _invalid()
        if revision == previous_revision and withdrawn != previous_withdrawn:
            _invalid()

    counts = dict.fromkeys(_CATEGORIES, 0)
    for key, (revision, withdrawn) in after.items():
        previous = before.get(key)
        if previous is None:
            if withdrawn:
                counts["withdrawn"] += 1
            else:
                counts["inserted"] += 1
            continue
        previous_revision, previous_withdrawn = previous
        if withdrawn:
            counts["withdrawn"] += 1
        elif previous_withdrawn:
            counts["restored"] += 1
        elif revision == previous_revision:
            counts["unchanged"] += 1
        else:
            counts["updated"] += 1
    counts["absent"] = sum(1 for key in before if key not in after)
    return counts
