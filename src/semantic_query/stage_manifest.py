"""Validation helpers for durable checkpoint stage manifests."""

import json
import re


_ALLOWED_STAGES = frozenset(("lexical", "embed", "extract"))
_ALLOWED_STATUSES = frozenset(
    ("RUNNING", "PAUSED", "CANCELLED", "STALE", "PARTIAL", "SUCCESS")
)
_RECORD_KEYS = frozenset(("job", "v", "snap", "status", "stages"))
_LOWER_HEX_64 = re.compile(r"[0-9a-f]{64}")


def _has_surrogate(value):
    return any("\ud800" <= character <= "\udfff" for character in value)


def _is_trimmed_nonblank_text(value):
    return (
        type(value) is str
        and bool(value.strip())
        and value == value.strip()
        and not _has_surrogate(value)
    )


def stage_manifest(stages):
    """Return a new sorted list after validating selected pipeline stages."""
    if type(stages) not in (list, tuple) or not stages:
        raise ValueError("invalid stage manifest")
    if any(type(stage) is not str for stage in stages):
        raise ValueError("invalid stage manifest")
    if any(stage not in _ALLOWED_STAGES for stage in stages):
        raise ValueError("invalid stage manifest")
    if len(set(stages)) != len(stages):
        raise ValueError("invalid stage manifest")
    return sorted(stages)


def validate_checkpoint(scope, record, hash_value):
    """Validate a checkpoint and its injected digest, returning sorted stages."""
    if not _is_trimmed_nonblank_text(scope):
        raise ValueError("invalid checkpoint")
    if not callable(hash_value):
        raise ValueError("invalid checkpoint")
    if type(record) is not dict or len(record) != len(_RECORD_KEYS):
        raise ValueError("invalid checkpoint")
    if any(type(key) is not str for key in record) or set(record) != _RECORD_KEYS:
        raise ValueError("invalid checkpoint")

    job = record["job"]
    version = record["v"]
    snap = record["snap"]
    status = record["status"]
    stages_json = record["stages"]

    if type(job) is not str or _LOWER_HEX_64.fullmatch(job) is None:
        raise ValueError("invalid checkpoint")
    if not _is_trimmed_nonblank_text(version):
        raise ValueError("invalid checkpoint")
    if type(snap) is not str or _LOWER_HEX_64.fullmatch(snap) is None:
        raise ValueError("invalid checkpoint")
    if type(status) is not str or status not in _ALLOWED_STATUSES:
        raise ValueError("invalid checkpoint")
    if type(stages_json) is not str or _has_surrogate(stages_json):
        raise ValueError("invalid checkpoint")

    try:
        decoded_stages = json.loads(stages_json)
        sorted_stages = stage_manifest(decoded_stages)
    except (ValueError, RecursionError):
        raise ValueError("invalid checkpoint") from None

    expected_job = hash_value([scope, version, snap, sorted_stages])
    if type(expected_job) is not str or expected_job != job:
        raise ValueError("invalid checkpoint")
    return sorted_stages
