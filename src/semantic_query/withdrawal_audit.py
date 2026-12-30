"""Read-only proof that source withdrawals are reflected in the index."""

import sqlite3

_MAX_REV = 10**18 - 1
_HEX = frozenset("0123456789abcdef")

_BAD_PLAN = "invalid withdrawal plan"
_PROOF_FAILED = "withdrawal proof mismatch"

_HEAD_SQL = "SELECT rev, hash, blocked FROM heads WHERE id = ?"
_RESIDUAL_SQL = {
    "parts": "SELECT 1 FROM parts WHERE id = ? LIMIT 1",
    "verdicts": "SELECT 1 FROM verdicts WHERE id = ? LIMIT 1",
    "edits": "SELECT 1 FROM edits WHERE id = ? LIMIT 1",
}


def _is_id(value):
    if type(value) is not str:
        return False
    if not value or value.strip() != value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _is_proof(value):
    if type(value) is not tuple or len(value) != 3:
        return False
    rev, digest, blocked = value
    if type(rev) is not int or rev < 1 or rev > _MAX_REV:
        return False
    if type(digest) is not str or len(digest) != 64:
        return False
    if not all(ch in _HEX for ch in digest):
        return False
    return blocked is True


def verify_withdrawals(db, plan):
    """Raise ``ValueError`` unless every planned withdrawal is proven in ``db``.

    ``plan`` maps a trimmed, non-empty UTF-8 ``str`` id to exactly
    ``(rev, hash, True)`` where ``rev`` is a plain ``int`` in
    ``1 .. 10**18 - 1`` and ``hash`` is a plain lowercase 64-char hex ``str``.
    For each id the ``heads`` row must hold the same rev and hash with
    ``blocked`` = 1, and no ``parts``, ``verdicts`` or ``edits`` row may
    reference it. The connection is only read; no transaction state is
    changed. Returns ``None``.
    """
    try:
        if type(plan) is not dict:
            raise ValueError(_BAD_PLAN)
        for ident, proof in plan.items():
            if not _is_id(ident) or not _is_proof(proof):
                raise ValueError(_BAD_PLAN)
        for ident, proof in plan.items():
            rev, digest, _ = proof
            row = db.execute(_HEAD_SQL, (ident,)).fetchone()
            if row is None:
                raise ValueError(_PROOF_FAILED)
            if row[0] != rev or row[1] != digest or row[2] != 1:
                raise ValueError(_PROOF_FAILED)
            for sql in _RESIDUAL_SQL.values():
                if db.execute(sql, (ident,)).fetchone() is not None:
                    raise ValueError(_PROOF_FAILED)
    except sqlite3.Error:
        raise ValueError(_PROOF_FAILED) from None
    return None
