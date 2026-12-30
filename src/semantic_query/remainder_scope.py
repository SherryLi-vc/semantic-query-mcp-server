__all__ = ["remaining"]


def _is_digest(value):
    return (
        type(value) is str
        and len(value) == 64
        and value != "0" * 64
        and all(character in "0123456789abcdef" for character in value)
    )


def remaining(parent_ids, snapshot, receipt):
    """Return parent IDs not evaluated by the scan receipt."""
    if type(parent_ids) is not list or not 1 <= len(parent_ids) <= 10000:
        raise ValueError("invalid arguments")
    if any(type(value) is not str or not value.strip() for value in parent_ids):
        raise ValueError("invalid arguments")
    try:
        for value in parent_ids:
            value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("invalid arguments") from None
    if len(set(parent_ids)) != len(parent_ids):
        raise ValueError("invalid arguments")
    if not _is_digest(snapshot) or type(receipt) is not dict:
        raise ValueError("invalid arguments")
    required_keys = {"snapshot_sha256", "audit_tail", "evaluated_ids"}
    if any(type(key) is not str for key in receipt) or set(receipt) != required_keys:
        raise ValueError("invalid arguments")
    if not _is_digest(receipt["snapshot_sha256"]) or not _is_digest(receipt["audit_tail"]):
        raise ValueError("invalid arguments")
    if receipt["snapshot_sha256"] != snapshot:
        raise ValueError("invalid arguments")
    evaluated_ids = receipt["evaluated_ids"]
    if type(evaluated_ids) is not list or not 1 <= len(evaluated_ids) <= 1000:
        raise ValueError("invalid arguments")
    if any(type(value) is not str for value in evaluated_ids):
        raise ValueError("invalid arguments")
    if evaluated_ids != sorted(evaluated_ids) or len(set(evaluated_ids)) != len(evaluated_ids):
        raise ValueError("invalid arguments")
    parent_set = set(parent_ids)
    if not parent_set.issuperset(evaluated_ids):
        raise ValueError("invalid arguments")
    evaluated_set = set(evaluated_ids)
    return [value for value in parent_ids if value not in evaluated_set]
