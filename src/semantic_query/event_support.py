"""Build joint (event, subject) witness sets for logical predicates."""

_ERROR = "invalid event support input"


def _invalid():
    raise ValueError(_ERROR)


def _validate_identifier(value):
    if type(value) is not str or not value or value.strip() != value:
        _invalid()
    if any("\ud800" <= character <= "\udfff" for character in value):
        _invalid()


def event_support(events, subjects):
    """Return per-predicate sets of joint event and subject witnesses."""
    if type(events) is not dict or type(subjects) is not dict:
        _invalid()

    for predicate, event_id in events.items():
        _validate_identifier(predicate)
        if event_id is not None:
            _validate_identifier(event_id)

    for predicate, restrictions in subjects.items():
        _validate_identifier(predicate)
        if type(restrictions) is not list:
            _invalid()
        seen = set()
        for subject in restrictions:
            _validate_identifier(subject)
            if subject in seen:
                _invalid()
            seen.add(subject)

    if events.keys() != subjects.keys():
        _invalid()

    subjects_by_event = {}
    for predicate, event_id in events.items():
        if event_id is not None:
            for subject in subjects[predicate]:
                subjects_by_event.setdefault(event_id, set()).add(subject)

    result = {}
    for predicate, event_id in events.items():
        if event_id is None:
            result[predicate] = set()
        elif subjects[predicate]:
            result[predicate] = {
                (event_id, subject) for subject in subjects[predicate]
            }
        else:
            event_subjects = subjects_by_event.get(event_id)
            if event_subjects:
                result[predicate] = {
                    (event_id, subject) for subject in event_subjects
                }
            else:
                result[predicate] = {(event_id, None)}

    return result
