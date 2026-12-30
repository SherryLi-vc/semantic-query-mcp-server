import hashlib
import json
import math


_SCHEMA_VERSION = 1
_HEX_DIGITS = frozenset("0123456789abcdef")


def _validate_plan_value(value, active):
    if value is None or type(value) in (bool, int, str):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("plan must contain only finite JSON numbers")
        return
    if type(value) not in (dict, list):
        raise ValueError("plan must contain only plain JSON values")

    identity = id(value)
    if identity in active:
        raise ValueError("plan must not contain cycles")
    active.add(identity)
    try:
        if type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("plan object keys must be strings")
                _validate_plan_value(item, active)
        else:
            for item in value:
                _validate_plan_value(item, active)
    finally:
        active.remove(identity)


def ranking_key(
    *,
    tenant,
    session,
    snapshot,
    plan,
    model,
    prompt,
    context,
    assets,
    full_query,
    limit,
):
    for name, value in (
        ("tenant", tenant),
        ("session", session),
        ("model", model),
        ("prompt", prompt),
        ("context", context),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a nonblank string")

    for name, value in (("snapshot", snapshot), ("assets", assets)):
        if (
            not isinstance(value, str)
            or len(value) != 64
            or any(character not in _HEX_DIGITS for character in value)
        ):
            raise ValueError(f"{name} must be 64 lowercase hexadecimal characters")

    if type(plan) is not dict or not plan:
        raise ValueError("plan must be a nonempty dictionary")
    _validate_plan_value(plan, set())

    if full_query is not None and (
        not isinstance(full_query, str) or not full_query.strip()
    ):
        raise ValueError("full_query must be None or a nonblank string")
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("limit must be an integer from 1 through 1000")

    payload = {
        "schema_version": _SCHEMA_VERSION,
        "tenant": tenant,
        "session": session,
        "snapshot": snapshot,
        "plan": plan,
        "model": model,
        "prompt": prompt,
        "context": context,
        "assets": assets,
        "full_query": full_query,
        "limit": limit,
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
