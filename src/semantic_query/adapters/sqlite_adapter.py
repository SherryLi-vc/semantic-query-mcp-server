"""Read-only keyword search for SQLite records."""


def search_keywords(conn, terms, *, operator="AND", filters=None) -> list[str]:
    """Return IDs whose text matches every or any literal substring."""
    if not isinstance(terms, list) or not terms:
        raise ValueError("terms must be a nonempty list")
    if any(
        not isinstance(term, str) or not term.strip() or "\0" in term
        for term in terms
    ):
        raise ValueError("terms must contain nonblank strings without NUL")
    if operator not in ("AND", "OR"):
        raise ValueError("operator must be AND or OR")
    if filters is None:
        filters = {}
    if not isinstance(filters, dict):
        raise ValueError("filters must be a dict or None")
    for field, value in filters.items():
        if field not in ("id", "source"):
            raise ValueError(f"unknown filter: {field}")
        if not isinstance(value, str) or "\0" in value:
            raise ValueError("filter values must be strings without NUL")

    escaped = [
        "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        for term in terms
    ]
    condition = f" {operator} ".join(["text LIKE ? ESCAPE '\\'"] * len(terms))
    sql = f"SELECT id FROM records WHERE ({condition})"
    params = list(escaped)
    for field in ("id", "source"):
        if field in filters:
            sql += f" AND {field} = ?"
            params.append(filters[field])
    sql += " ORDER BY id"
    return [row[0] for row in conn.execute(sql, params)]
