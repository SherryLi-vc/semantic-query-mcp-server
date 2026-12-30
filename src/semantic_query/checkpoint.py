import hashlib
import json
import math
import sqlite3

from .sources.records import _object_without_duplicate_keys


_SCHEMA = """
CREATE TABLE IF NOT EXISTS _checkpoints (
    tenant TEXT NOT NULL,
    scan_id TEXT NOT NULL,
    signature TEXT NOT NULL,
    revision INTEGER NOT NULL,
    payload TEXT NOT NULL,
    checksum TEXT NOT NULL,
    PRIMARY KEY (tenant, scan_id)
)
"""


def _nonblank(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonblank string")
    return value


def _check_json(value):
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for item in value:
            _check_json(item)
        return
    if type(value) is dict and all(type(key) is str for key in value):
        for item in value.values():
            _check_json(item)
        return
    raise ValueError("not a plain, finite JSON value")


def _encode_state(state):
    try:
        if type(state) is not dict:
            raise ValueError("state must be a JSON object")
        _check_json(state)
        return json.dumps(
            state, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ValueError("state must be a plain, finite JSON object") from error


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON number")
    return value


def _reject_constant(value):
    raise ValueError("nonfinite JSON number")


def _decode_state(payload):
    try:
        state = json.loads(
            payload, parse_float=_finite_float, parse_constant=_reject_constant,
            object_pairs_hook=_object_without_duplicate_keys,
        )
        if type(state) is not dict:
            raise ValueError("persisted state is not a JSON object")
        _check_json(state)
        return state
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ValueError("malformed persisted payload") from error


def _checksum(tenant, scan_id, signature, revision, payload):
    bound = json.dumps(
        [tenant, scan_id, signature, revision, payload],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(bound.encode("utf-8")).hexdigest()


class Checkpoints:
    def __init__(self, db, tenant):
        if not isinstance(db, sqlite3.Connection):
            raise ValueError("db must be an open sqlite3.Connection")
        self._db = db
        self._tenant = _nonblank(tenant, "tenant")
        self._db.execute(_SCHEMA)
        self._db.commit()

    def _read_row(self, row, scan_id, signature):
        stored_signature, revision, payload, checksum = row
        if stored_signature != signature:
            raise ValueError("checkpoint signature mismatch")
        if (type(revision) is not int or revision < 1 or
                type(payload) is not str or type(checksum) is not str):
            raise ValueError("malformed persisted checkpoint")
        expected = _checksum(
            self._tenant, scan_id, stored_signature, revision, payload
        )
        if checksum != expected:
            raise ValueError("checkpoint integrity check failed")
        return revision, _decode_state(payload)

    def save(self, scan_id, signature, expected_revision, state):
        scan_id = _nonblank(scan_id, "scan_id")
        signature = _nonblank(signature, "signature")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("expected_revision must be a nonnegative integer")
        payload = _encode_state(state)
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                "SELECT signature, revision, payload, checksum FROM _checkpoints "
                "WHERE tenant = ? AND scan_id = ?",
                (self._tenant, scan_id),
            ).fetchone()
            if row is None:
                if expected_revision != 0:
                    raise ValueError("cannot create a missing checkpoint at this revision")
                revision = 1
                checksum = _checksum(
                    self._tenant, scan_id, signature, revision, payload
                )
                self._db.execute(
                    "INSERT INTO _checkpoints "
                    "(tenant, scan_id, signature, revision, payload, checksum) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (self._tenant, scan_id, signature, revision, payload, checksum),
                )
            else:
                current, _ = self._read_row(row, scan_id, signature)
                if expected_revision != current:
                    raise ValueError("stale checkpoint revision")
                revision = current + 1
                checksum = _checksum(
                    self._tenant, scan_id, signature, revision, payload
                )
                cursor = self._db.execute(
                    "UPDATE _checkpoints SET revision = ?, payload = ?, checksum = ? "
                    "WHERE tenant = ? AND scan_id = ? AND signature = ? AND revision = ?",
                    (revision, payload, checksum, self._tenant, scan_id, signature,
                     current),
                )
                if cursor.rowcount != 1:
                    raise ValueError("stale checkpoint revision")
        return revision

    def load(self, scan_id, signature):
        scan_id = _nonblank(scan_id, "scan_id")
        signature = _nonblank(signature, "signature")
        row = self._db.execute(
            "SELECT signature, revision, payload, checksum FROM _checkpoints "
            "WHERE tenant = ? AND scan_id = ?",
            (self._tenant, scan_id),
        ).fetchone()
        if row is None:
            return None
        return self._read_row(row, scan_id, signature)