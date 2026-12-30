"""Pure offline helpers for batching embedding requests and aligning vectors."""

import math

__all__ = ["align", "batches"]


def _is_int(value):
    return type(value) is int


def _check_id(value):
    if type(value) is not str:
        raise ValueError("invalid identifier")
    if not value or value != value.strip():
        raise ValueError("invalid identifier")
    for char in value:
        if 0xD800 <= ord(char) <= 0xDFFF:
            raise ValueError("invalid identifier")


def batches(entries, max_items, max_tokens):
    """Split ``(id, tokens)`` entries into greedy order-preserving batches."""
    if type(entries) is not list:
        raise ValueError("invalid entries")
    if not _is_int(max_items) or max_items <= 0:
        raise ValueError("invalid item budget")
    if not _is_int(max_tokens) or max_tokens <= 0:
        raise ValueError("invalid token budget")
    seen = set()
    parsed = []
    for entry in entries:
        if type(entry) is not tuple or len(entry) != 2:
            raise ValueError("invalid entry")
        entry_id, tokens = entry
        _check_id(entry_id)
        if entry_id in seen:
            raise ValueError("duplicate identifier")
        seen.add(entry_id)
        if not _is_int(tokens) or tokens <= 0:
            raise ValueError("invalid token count")
        if tokens > max_tokens:
            raise ValueError("entry exceeds token budget")
        parsed.append((entry_id, tokens))
    result = []
    current = []
    current_tokens = 0
    for entry_id, tokens in parsed:
        if current and (len(current) >= max_items or current_tokens + tokens > max_tokens):
            result.append(current)
            current = []
            current_tokens = 0
        current.append(entry_id)
        current_tokens += tokens
    if current:
        result.append(current)
    return result


def align(ids, rows, dimension):
    """Return unit vectors for ``ids`` in requested order."""
    if type(ids) is not list or not ids:
        raise ValueError("invalid identifiers")
    seen = set()
    for requested_id in ids:
        _check_id(requested_id)
        if requested_id in seen:
            raise ValueError("duplicate identifier")
        seen.add(requested_id)
    if not _is_int(dimension) or dimension <= 0:
        raise ValueError("invalid dimension")
    if type(rows) is not list:
        raise ValueError("invalid rows")
    normalized = [None] * len(ids)
    filled = [False] * len(ids)
    for row in rows:
        if type(row) is not dict:
            raise ValueError("invalid row")
        if len(row) != 3:
            raise ValueError("invalid row")
        for key in row:
            if type(key) is not str:
                raise ValueError("invalid row")
        if set(row) != {"id", "index", "vector"}:
            raise ValueError("invalid row")
        row_id = row["id"]
        _check_id(row_id)
        index = row["index"]
        if not _is_int(index) or index < 0:
            raise ValueError("invalid index")
        if index >= len(ids) or ids[index] != row_id:
            raise ValueError("misaligned row")
        if filled[index]:
            raise ValueError("duplicate row")
        vector = row["vector"]
        if type(vector) is not list or len(vector) != dimension:
            raise ValueError("invalid vector")
        values = []
        for component in vector:
            if type(component) not in (int, float):
                raise ValueError("invalid vector component")
            try:
                value = float(component)
            except OverflowError:
                raise ValueError("invalid vector component") from None
            if not math.isfinite(value):
                raise ValueError("invalid vector component")
            values.append(value)
        norm = math.hypot(*values)
        if norm == 0.0 or not math.isfinite(norm):
            raise ValueError("invalid vector norm")
        unit = [value / norm for value in values]
        if not math.isclose(math.hypot(*unit), 1.0, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("unsafe vector norm")
        normalized[index] = unit
        filled[index] = True
    if not all(filled):
        raise ValueError("missing row")
    return normalized
