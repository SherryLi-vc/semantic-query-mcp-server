"""Canonical, checksummed receipts for recall probe statistics.

The checksum detects accidental corruption; it does not provide authenticity.
"""

import hashlib
import json


__all__ = ["seal_recall", "verify_recall"]

_VERSION = 1
_MAX_RAW_LENGTH = 32768
_MAX_SCOPE = 2**63 - 1
_PROBE_KEYS = frozenset({"scope", "scored", "required", "limit", "worst_rank"})
_PAYLOAD_KEYS = frozenset({"scope", "profile", "snapshot", "pin", "probes"})
_ENVELOPE_KEYS = frozenset({"version", "payload", "checksum"})
_HEX_DIGITS = frozenset("0123456789abcdef")
_ERROR_MESSAGE = "invalid recall receipt"


def _reject():
    raise ValueError(_ERROR_MESSAGE)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _is_hex64(value):
    return (
        type(value) is str
        and len(value) == 64
        and all(character in _HEX_DIGITS for character in value)
    )


def _validate_bindings(scope, profile, snapshot, pin):
    if not all(_is_hex64(value) for value in (scope, profile, snapshot, pin)):
        _reject()


def _has_exact_keys(value, keys):
    return (
        type(value) is dict
        and len(value) == len(keys)
        and all(type(key) is str for key in value)
        and set(value) == keys
    )


def _validate_probes(probes):
    if type(probes) is not list or not 1 <= len(probes) <= 64:
        _reject()
    for probe in probes:
        if not _has_exact_keys(probe, _PROBE_KEYS):
            _reject()
        if any(type(probe[key]) is not int for key in _PROBE_KEYS):
            _reject()
        scope = probe["scope"]
        scored = probe["scored"]
        required = probe["required"]
        limit = probe["limit"]
        worst_rank = probe["worst_rank"]
        if not (
            1 <= required <= worst_rank <= limit <= 1000
            and limit < scored <= scope <= _MAX_SCOPE
        ):
            _reject()


def _payload_checksum(payload):
    encoded = _canonical(payload).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _seal_validated(probes, scope, profile, snapshot, pin):
    payload = {
        "scope": scope,
        "profile": profile,
        "snapshot": snapshot,
        "pin": pin,
        "probes": probes,
    }
    envelope = {
        "version": _VERSION,
        "payload": payload,
        "checksum": _payload_checksum(payload),
    }
    return _canonical(envelope)


def seal_recall(probes, *, scope, profile, snapshot, pin):
    """Return a canonical JSON receipt without modifying any supplied value."""
    _validate_bindings(scope, profile, snapshot, pin)
    _validate_probes(probes)
    return _seal_validated(probes, scope, profile, snapshot, pin)


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _reject()
        result[key] = value
    return result


def _reject_constant(_value):
    _reject()


def _decode_raw(raw):
    if type(raw) is not str or not raw or len(raw) > _MAX_RAW_LENGTH:
        _reject()
    if any(0xD800 <= ord(character) <= 0xDFFF for character in raw):
        _reject()
    try:
        return json.loads(
            raw,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
        )
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(_ERROR_MESSAGE) from None


def verify_recall(raw, *, scope, profile, snapshot, pin):
    """Validate a receipt and its bindings, returning ``None`` on success."""
    _validate_bindings(scope, profile, snapshot, pin)
    document = _decode_raw(raw)
    if not _has_exact_keys(document, _ENVELOPE_KEYS):
        _reject()
    if type(document["version"]) is not int or document["version"] != _VERSION:
        _reject()
    if not _is_hex64(document["checksum"]):
        _reject()

    payload = document["payload"]
    if not _has_exact_keys(payload, _PAYLOAD_KEYS):
        _reject()
    _validate_bindings(
        payload["scope"], payload["profile"], payload["snapshot"], payload["pin"]
    )
    _validate_probes(payload["probes"])
    if (payload["scope"], payload["profile"], payload["snapshot"], payload["pin"]) != (
        scope,
        profile,
        snapshot,
        pin,
    ):
        _reject()
    if document["checksum"] != _payload_checksum(payload):
        _reject()

    regenerated = _seal_validated(
        payload["probes"], scope, profile, snapshot, pin
    )
    if raw != regenerated:
        _reject()
    return None
