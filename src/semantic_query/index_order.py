def _valid_text(value):
    if type(value) is not str or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def positions(identities, filters):
    if type(filters) is not dict or any(
        type(key) is not str
        or key not in ("id", "source")
        or not _valid_text(value)
        for key, value in filters.items()
    ):
        raise ValueError("invalid filters")

    try:
        iterator = iter(identities)
    except TypeError:
        raise ValueError("invalid identities") from None

    seen = set()
    selected = []
    for index, identity in enumerate(iterator):
        if index >= 10_000:
            raise ValueError("identity limit exceeded")
        if type(identity) is not tuple or len(identity) != 2:
            raise ValueError("invalid identity")
        record_id, source = identity
        if not _valid_text(record_id) or not _valid_text(source):
            raise ValueError("invalid identity")
        if record_id in seen:
            raise ValueError("duplicate identity id")
        seen.add(record_id)
        if (filters.get("id", record_id) == record_id
                and filters.get("source", source) == source):
            selected.append((record_id, index))

    selected.sort(key=lambda item: item[0])
    return [index for _, index in selected]
