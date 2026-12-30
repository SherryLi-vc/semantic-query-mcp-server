"""Input reconstruction for ordered fusion replay."""


_ERROR_MESSAGE = "invalid fusion inputs"


def _reject():
    raise ValueError(_ERROR_MESSAGE)


def ordered_groups(groups, *, order):
    """Return record IDs sorted by rank for each declared, nonempty channel."""
    if type(groups) is not dict or type(order) is not list:
        _reject()

    try:
        declared_channels = set(order)
    except (TypeError, ValueError):
        raise ValueError(_ERROR_MESSAGE) from None
    if len(declared_channels) != len(order):
        _reject()

    for channel in groups:
        if channel not in declared_channels:
            _reject()

    result = []
    for channel in order:
        if channel not in groups:
            continue

        entries = groups[channel]
        if type(entries) is not list or not entries:
            _reject()

        seen_ids = set()
        seen_ranks = set()
        for entry in entries:
            if type(entry) is not tuple or len(entry) != 2:
                _reject()
            record_id, rank = entry

            if type(record_id) is not str:
                _reject()
            if not record_id or record_id != record_id.strip():
                _reject()
            try:
                record_id.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError(_ERROR_MESSAGE) from None

            if type(rank) is not int or rank <= 0:
                _reject()
            if record_id in seen_ids or rank in seen_ranks:
                _reject()
            seen_ids.add(record_id)
            seen_ranks.add(rank)

        entry_count = len(entries)
        if min(seen_ranks) != 1 or max(seen_ranks) != entry_count:
            _reject()

        ranked_entries = sorted(entries, key=lambda entry: entry[1])
        result.append([entry[0] for entry in ranked_entries])

    return result
