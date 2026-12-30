def _invalid():
    raise ValueError("invalid head audit data")


def _valid_id(record_id):
    return (
        type(record_id) is str
        and bool(record_id)
        and record_id == record_id.strip()
        and not any("\ud800" <= char <= "\udfff" for char in record_id)
    )


def _valid_revision(revision):
    return type(revision) is int and 1 <= revision <= 999_999_999_999_999_999


def _valid_hash(digest):
    return (
        type(digest) is str
        and len(digest) == 64
        and all(char in "0123456789abcdef" for char in digest)
    )


def validate_heads(expected, stored):
    """Validate ledger head rows against the complete authorized source scope."""
    if type(expected) is not dict or type(stored) is not list:
        _invalid()

    for record_id, head in expected.items():
        if not _valid_id(record_id) or type(head) is not tuple or len(head) != 3:
            _invalid()
        revision, digest, withdrawn = head
        if (
            not _valid_revision(revision)
            or not _valid_hash(digest)
            or type(withdrawn) is not bool
        ):
            _invalid()

    seen = set()
    matched = 0
    for row in stored:
        if type(row) is not tuple or len(row) != 4:
            _invalid()
        record_id, revision, digest, blocked = row
        if (
            not _valid_id(record_id)
            or not _valid_revision(revision)
            or not _valid_hash(digest)
            or type(blocked) is not int
            or blocked not in (0, 1)
            or record_id in seen
        ):
            _invalid()
        seen.add(record_id)

        if record_id in expected:
            expected_revision, expected_digest, withdrawn = expected[record_id]
            if (
                revision != expected_revision
                or digest != expected_digest
                or blocked != int(withdrawn)
            ):
                _invalid()
            matched += 1
        elif blocked != 1:
            _invalid()

    if matched != len(expected):
        _invalid()
    return None
