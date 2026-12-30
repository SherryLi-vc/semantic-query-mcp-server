"""Strict decoding of model judgment responses; no normalization or salvage."""
import json

__all__ = ["decode_judgments"]

_STATUSES = frozenset({"MATCH", "UNKNOWN", "CONFLICT"})
_JUDGMENT_KEYS = frozenset({"constraint_id", "status", "reason", "evidence"})
_EVIDENCE_KEYS = frozenset({"source_id", "quote"})


def _object_without_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate object key")
        obj[key] = value
    return obj


def _reject_constant(_name):
    raise ValueError("nonfinite number")


def _nonblank(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _decode_evidence(item, where, record_id, text):
    if not isinstance(item, dict):
        raise ValueError(f"{where}: not an object")
    keys = frozenset(item)
    if keys != _EVIDENCE_KEYS and keys != _EVIDENCE_KEYS | {"start", "end"}:
        raise ValueError(f"{where}: keys invalid")
    source_id = item["source_id"]
    if not isinstance(source_id, str) or source_id != record_id:
        raise ValueError(f"{where}: unsupported source_id")
    quote = item["quote"]
    if not _nonblank(quote):
        raise ValueError(f"{where}: quote invalid")
    if "start" in item:
        start, end = item["start"], item["end"]
        if type(start) is not int or type(end) is not int:
            raise ValueError(f"{where}: offsets invalid")
        if not 0 <= start < end <= len(text) or text[start:end] != quote:
            raise ValueError(f"{where}: offsets do not match quote")
    else:
        start = text.find(quote)
        if start < 0:
            raise ValueError(f"{where}: quote not found in text")
        if text.find(quote, start + 1) >= 0:
            raise ValueError(f"{where}: quote is ambiguous in text")
        end = start + len(quote)
    return {"source_id": source_id, "quote": quote, "start": start, "end": end}


def decode_judgments(raw: str, record_id: str, text: str) -> list[dict]:
    """Decode a strict judgment response against ``record_id`` and its ``text``.

    Returns the judgments with evidence offsets as Python codepoint [start, end).
    Raises ValueError (never echoing raw/text) on any deviation.
    """
    if not isinstance(raw, str) or not isinstance(record_id, str) or not isinstance(text, str):
        raise ValueError("invalid argument types")
    try:
        data = json.loads(raw, object_pairs_hook=_object_without_duplicates, parse_constant=_reject_constant)
    except json.JSONDecodeError:
        raise ValueError("invalid JSON") from None
    if not isinstance(data, dict) or frozenset(data) != {"record_id", "judgments"}:
        raise ValueError("top-level keys invalid")
    if not isinstance(data["record_id"], str) or data["record_id"] != record_id:
        raise ValueError("record_id mismatch")
    judgments = data["judgments"]
    if not isinstance(judgments, list) or not judgments:
        raise ValueError("judgments must be a non-empty list")

    seen: set[str] = set()
    result: list[dict] = []
    for index, item in enumerate(judgments):
        where = f"judgments[{index}]"
        if not isinstance(item, dict) or frozenset(item) != _JUDGMENT_KEYS:
            raise ValueError(f"{where}: keys invalid")
        constraint_id = item["constraint_id"]
        if not isinstance(constraint_id, str):
            raise ValueError(f"{where}: constraint_id invalid")
        if constraint_id in seen:
            raise ValueError(f"{where}: duplicate constraint_id")
        seen.add(constraint_id)
        status = item["status"]
        if not isinstance(status, str) or status not in _STATUSES:
            raise ValueError(f"{where}: status invalid")
        if not _nonblank(item["reason"]):
            raise ValueError(f"{where}: reason invalid")
        evidence_in = item["evidence"]
        if not isinstance(evidence_in, list):
            raise ValueError(f"{where}: evidence invalid")
        if status != "UNKNOWN" and not evidence_in:
            raise ValueError(f"{where}: evidence required")
        evidence_out = [
            _decode_evidence(ev, f"{where}.evidence[{n}]", record_id, text)
            for n, ev in enumerate(evidence_in)
        ]
        result.append({
            "constraint_id": constraint_id,
            "status": status,
            "reason": item["reason"],
            "evidence": evidence_out,
        })
    return result
