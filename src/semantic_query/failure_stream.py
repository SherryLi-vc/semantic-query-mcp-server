import hashlib
import json


_MAX_INT = 2**63 - 1
_HEX_DIGITS = "0123456789abcdef"


def summarize_failures(rows):
    """Validate and summarize an ordered iterable of failure rows."""
    if isinstance(rows, (str, bytes, dict)):
        raise ValueError
    try:
        iterator = iter(rows)
    except TypeError:
        raise ValueError from None

    digest = hashlib.sha256()
    parts = 0
    records = 0
    previous_key = None

    for row in iterator:
        if type(row) is not tuple or len(row) != 6:
            raise ValueError
        rid, field, kind, part, rev, sig = row

        if (
            type(rid) is not str
            or not rid
            or rid != rid.strip()
            or type(field) is not str
            or not field
            or field != field.strip()
        ):
            raise ValueError
        try:
            rid.encode("utf-8")
            field.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError from None

        if type(kind) is not str or kind not in ("embed", "extract", "lexical"):
            raise ValueError
        if (
            type(part) is not int
            or not 0 <= part <= _MAX_INT
            or type(rev) is not int
            or not 0 <= rev <= _MAX_INT
        ):
            raise ValueError
        if (
            type(sig) is not str
            or len(sig) != 64
            or any(character not in _HEX_DIGITS for character in sig)
        ):
            raise ValueError

        key = (rid, field, kind, part)
        if previous_key is not None:
            if key <= previous_key:
                raise ValueError
            if rid != previous_key[0]:
                records += 1
        else:
            records = 1

        encoded = json.dumps(
            row, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")
        digest.update(encoded + b"\n")
        parts += 1
        previous_key = key

    return {"parts": parts, "records": records, "sha256": digest.hexdigest()}
