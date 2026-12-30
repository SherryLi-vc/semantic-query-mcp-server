"""Pure batch verifier for Qdrant read-after-write of snapshot points."""

import re
import uuid

__all__ = ["verify_points"]

_MAX_POINTS = 64
_KEYS = frozenset(("record_id", "source", "snapshot_sha256"))
_UUID5_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _fail():
    raise ValueError("invalid point data")


def _check_str(value):
    if type(value) is not str:
        _fail()


def _check_nonblank(value):
    _check_str(value)
    if not value.strip():
        _fail()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        _fail()


def _validate_list(points):
    if type(points) is not list or not 1 <= len(points) <= _MAX_POINTS:
        _fail()
    index = {}
    snapshot = None
    for item in points:
        if type(item) is not tuple or len(item) != 2:
            _fail()
        point_id, payload = item
        _check_str(point_id)
        if _UUID5_RE.fullmatch(point_id) is None:
            _fail()
        if type(payload) is not dict:
            _fail()
        for key in payload:
            if type(key) is not str:
                _fail()
        if set(payload.keys()) != _KEYS:
            _fail()
        record_id = payload["record_id"]
        source = payload["source"]
        sha = payload["snapshot_sha256"]
        _check_nonblank(record_id)
        _check_nonblank(source)
        _check_str(sha)
        if _SHA256_RE.fullmatch(sha) is None:
            _fail()
        if snapshot is None:
            snapshot = sha
        elif sha != snapshot:
            _fail()
        if point_id in index:
            _fail()
        index[point_id] = (record_id, source, sha)
    return index, snapshot


def verify_points(expected, observed):
    """Return the matched point count or raise ValueError on any mismatch."""
    exp_index, snapshot = _validate_list(expected)
    obs_index, obs_snapshot = _validate_list(observed)
    if snapshot != obs_snapshot:
        _fail()
    if exp_index.keys() != obs_index.keys():
        _fail()
    seen_records = set()
    for point_id, (record_id, source, sha) in exp_index.items():
        if obs_index[point_id] != (record_id, source, sha):
            _fail()
        if record_id in seen_records:
            _fail()
        seen_records.add(record_id)
    if len(seen_records) != len(exp_index):
        _fail()
    namespace = uuid.uuid5(uuid.NAMESPACE_URL, snapshot)
    for point_id, (record_id, _source, _sha) in exp_index.items():
        if str(uuid.uuid5(namespace, record_id)) != point_id:
            _fail()
    return len(exp_index)
