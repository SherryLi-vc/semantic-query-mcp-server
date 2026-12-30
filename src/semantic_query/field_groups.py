_MISSING = object()


def _validate_id(value):
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or any("\ud800" <= character <= "\udfff" for character in value)
    ):
        raise ValueError("invalid id")
    return value


def _record_fields(record):
    try:
        record_id = record["id"]
        kind = record["kind"]
        part = record["part"]
    except (KeyError, IndexError, TypeError):
        raise ValueError("invalid record") from None

    _validate_id(record_id)
    if not isinstance(kind, str) or not kind:
        raise ValueError("invalid kind")
    if type(part) is not int or part < 0:
        raise ValueError("invalid part")
    return record_id, kind, part


def iter_groups(ids, records):
    """Merge authorized ids with ordered records without buffering inputs."""
    authorized_ids = iter(ids)
    source_records = iter(records)
    previous_id = None
    previous_record_id = None
    pending = _MISSING
    records_exhausted = False

    def read_record():
        nonlocal previous_record_id, records_exhausted
        if records_exhausted:
            return _MISSING
        try:
            item = next(source_records)
        except StopIteration:
            records_exhausted = True
            return _MISSING

        fields = _record_fields(item)
        record_id = fields[0]
        if previous_record_id is not None and record_id < previous_record_id:
            raise ValueError("records are not ordered by id")
        previous_record_id = record_id
        return item, fields

    while True:
        try:
            current_id = next(authorized_ids)
        except StopIteration:
            break

        _validate_id(current_id)
        if previous_id is not None and current_id <= previous_id:
            raise ValueError("authorized ids are not strictly increasing")
        previous_id = current_id
        group = {}

        while True:
            if pending is _MISSING:
                pending = read_record()
                if pending is _MISSING:
                    break

            item, (record_id, kind, part) = pending
            if record_id < current_id:
                pending = _MISSING
                continue
            if record_id > current_id:
                break

            key = (kind, part)
            if key in group:
                raise ValueError("duplicate record key in authorized id")
            group[key] = item
            pending = _MISSING

        yield current_id, group

    while read_record() is not _MISSING:
        pass
