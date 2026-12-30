"""Build read-only SQLite projection queries for one scoped table.

The module only produces SQL text and a bound-parameter tuple.  It never
executes statements and never touches the filesystem, the network or any
subprocess.
"""

import re

__all__ = ["sqlite_projection"]

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")

_MSG_TABLE = "invalid table identifier"
_MSG_COLUMNS = "invalid column list"
_MSG_KEY = "invalid key identifier"
_MSG_SCOPE = "invalid scope identifier"
_MSG_PRINCIPAL = "invalid principal"


def _check_text(value, message):
    """Require a plain ``str`` free of surrogate characters."""
    if type(value) is not str:
        raise ValueError(message)
    if any("\ud800" <= character <= "\udfff" for character in value):
        raise ValueError(message)
    return value


def _quote(value, message):
    """Validate one identifier and return it double-quoted."""
    _check_text(value, message)
    if _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(message)
    return '"' + value + '"'


def _validate_columns(columns, key, scope):
    if type(columns) is not list or not columns:
        raise ValueError(_MSG_COLUMNS)
    folded = set()
    for column in columns:
        _quote(column, _MSG_COLUMNS)
        casefolded = column.casefold()
        if casefolded in folded:
            raise ValueError(_MSG_COLUMNS)
        folded.add(casefolded)
    if key not in columns:
        raise ValueError(_MSG_COLUMNS)
    if scope not in columns:
        raise ValueError(_MSG_COLUMNS)
    if key.casefold() == scope.casefold():
        raise ValueError(_MSG_KEY)


def _validate_principal(principal):
    _check_text(principal, _MSG_PRINCIPAL)
    if not principal or principal.strip() != principal:
        raise ValueError(_MSG_PRINCIPAL)


def sqlite_projection(*, table, columns, key, scope, principal):
    """Return ``(census_sql, rows_sql, params)`` for a scoped projection.

    Both statements read only from ``"main"."<table>"``.  ``census_sql``
    selects just the key with ``NOT INDEXED``; ``rows_sql`` selects every
    column exactly as given.  ``params`` is the single tuple ``(principal,)``
    shared by both statements.
    """
    table_sql = _quote(table, _MSG_TABLE)
    key_sql = _quote(key, _MSG_KEY)
    scope_sql = _quote(scope, _MSG_SCOPE)
    _validate_columns(columns, key, scope)
    _validate_principal(principal)

    source = '"main".' + table_sql
    where = (
        "typeof(" + scope_sql + ") = 'text' AND +"
        + scope_sql + " COLLATE BINARY = ?"
    )
    order = "ORDER BY " + key_sql + " COLLATE BINARY ASC"
    census_sql = (
        "SELECT " + key_sql + " FROM " + source + " NOT INDEXED WHERE "
        + where + " " + order
    )
    rows_sql = (
        "SELECT "
        + ", ".join(_quote(column, _MSG_COLUMNS) for column in columns)
        + " FROM " + source + " WHERE " + where + " " + order
    )
    return census_sql, rows_sql, (principal,)
