"""Bind explicit, ordered metadata filtering to a parent snapshot without logging values."""

import hashlib, json
from .gates import fingerprint
from .scope import select
from .remainder_scope import remaining


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def exact_metadata(rows, fields):
    if not 1 <= len(fields) <= 32 or any(
        type(k) != str
        or not k.strip()
        or len(k) > 128
        or type(v) not in (str, bool, int)
        or type(v) == str
        and len(v) > 4096
        for k, v in fields.items()
    ):
        raise ValueError("invalid metadata equality")
    selected = []
    for row in rows:
        if any(type(row.metadata.get(k)) not in (str, bool, int) for k in fields):
            raise ValueError("missing or unsupported metadata field")
        if all(
            type(row.metadata[k]) is type(v) and row.metadata[k] == v
            for k, v in fields.items()
        ):
            selected.append(row)
    return selected


def step(rows, condition, previous=None):
    if (
        type(condition) != dict
        or not condition
        or not set(condition)
        <= {"quantity", "time_range", "metadata_equals", "number", "remaining_after"}
        or any(type(v) != dict for v in condition.values())
    ):
        raise ValueError("invalid scope operation")
    parent = fingerprint(rows)
    steps = [] if previous is None else previous["steps"]
    if steps and steps[-1]["snapshot_sha256"] != parent:
        raise ValueError("scope parent changed")
    if len(steps) >= 7:
        raise ValueError("too many scope operations")
    ranges = {k: v for k, v in condition.items() if k != "metadata_equals"}
    if "remaining_after" in condition:
        if len(condition) != 1:
            raise ValueError("remainder requires its own scope step")
        keep = set(
            remaining([r.id for r in rows], parent, condition["remaining_after"])
        )
        subset = [r for r in rows if r.id in keep]
    else:
        subset = select(rows, **ranges) if ranges else rows
    if "metadata_equals" in condition:
        exact = {r.id for r in exact_metadata(rows, condition["metadata_equals"])}
        subset = [r for r in subset if r.id in exact]
    entry = dict(
        parent_sha256=parent,
        parent_count=len(rows),
        condition_sha256=digest(condition),
        snapshot_sha256=fingerprint(subset),
        count=len(subset),
    )
    return subset, dict(version="scope-1", steps=[*steps, entry])


def replay(rows, steps):
    if type(steps) != list or not 1 <= len(steps) <= 7:
        raise ValueError("expected one to seven scope operations")
    proof = None
    for condition in steps:
        rows, proof = step(rows, condition, proof)
    return rows, proof


def audit_snapshot(sha, proof):
    """Unfiltered event format is unchanged. Filtered events commit to the entire history."""
    if proof is None:
        return sha
    return digest(["scoped-snapshot-1", sha, proof])
