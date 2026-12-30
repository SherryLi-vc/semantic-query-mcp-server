"""Count paired selection outcomes for each gold label."""


_LABELS = ("MATCH", "CONFLICT", "UNKNOWN")
_FIELDS = ("retained", "gained", "lost", "neither")


def _invalid():
    raise ValueError("invalid input")


def _contains_surrogate(value):
    return any("\ud800" <= character <= "\udfff" for character in value)


def paired(gold, before, after):
    """Return retained, gained, lost, and neither counts per gold label."""
    if type(gold) is not dict or not gold:
        _invalid()
    if type(before) is not set or type(after) is not set:
        _invalid()

    for identifier, label in gold.items():
        if type(identifier) is not str or not identifier:
            _invalid()
        if identifier != identifier.strip() or _contains_surrogate(identifier):
            _invalid()
        if type(label) is not str or label not in _LABELS:
            _invalid()

    for selection in (before, after):
        for identifier in selection:
            if type(identifier) is not str or identifier not in gold:
                _invalid()

    result = {
        label: {field: 0 for field in _FIELDS}
        for label in _LABELS
    }
    for identifier, label in gold.items():
        was_selected = identifier in before
        is_selected = identifier in after
        if was_selected and is_selected:
            field = "retained"
        elif is_selected:
            field = "gained"
        elif was_selected:
            field = "lost"
        else:
            field = "neither"
        result[label][field] += 1

    return result
