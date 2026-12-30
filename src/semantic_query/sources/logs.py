"""Parse raw log text into Records split on ISO datetime line starts.

Each block keeps its exact raw text (including trailing newline/CRLF and any
multiline stack trace). Records are identified by a hash of source + block plus
an occurrence counter, so identical blocks stay unique and ids are stable
across runs. Only ``trace_id``/``request_id`` appearing as explicit,
whole ``key=value`` tokens on a timestamped header line become trusted
metadata; any duplicate or malformed token for a key rejects that key.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Iterable

from .records import Record

KEYS = ("trace_id", "request_id")
_ALT = "|".join(KEYS)
_VALUE = r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}"
_START = re.compile(r"(?:^|[\s\[])(" + _ALT + r")=")
# A token is whole only when its value ends at end, whitespace, ']' ',' or ';'.
_TOKEN = re.compile(r"(" + _ALT + r")=(" + _VALUE + r")(?=$|[\s\],;])")
_VALID_VALUE = re.compile(_VALUE)
_DT = r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
_BOUNDARY = re.compile(r"^\[?(?P<dt>" + _DT + r")(?![\w:.\-])", re.MULTILINE)
_LONG_FRACTION = re.compile(r"(\.\d{6})\d+")
_TZ_NO_COLON = re.compile(r"([+-]\d{2})(\d{2})$")


def _parse_dt(token: str) -> datetime | None:
    text = _TZ_NO_COLON.sub(r"\1:\2", _LONG_FRACTION.sub(r"\1", token.replace(" ", "T", 1).replace(",", ".", 1)))
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _header_keys(header: str) -> dict[str, str]:
    """Return trusted keys from explicit ``key=value`` tokens on ``header``.

    The header must itself start with a valid timestamp (never a preamble).
    Any duplicate token for a key, or any token whose value is not a whole
    valid value, rejects that key entirely.
    """
    match = _BOUNDARY.match(header)
    if match is None or _parse_dt(match.group("dt")) is None:
        return {}
    found: dict[str, str | None] = {}
    for start in _START.finditer(header):
        key = start.group(1)
        token = _TOKEN.match(header, start.start(1))
        found[key] = token.group(2) if key not in found and token else None
    return {key: value for key, value in found.items() if value is not None}


def _trusted(record: Record) -> dict[str, str]:
    keys: dict[str, str] = {}
    for key in KEYS:
        value = record.metadata.get(key)
        if isinstance(value, str) and _VALID_VALUE.fullmatch(value):
            keys[key] = value
    return keys


def parse_log(text: str, source: str) -> list[Record]:
    """Split log ``text`` into Records; ``source`` is authoritative.

    A line starting with an ISO 8601 datetime (optionally ``[``-prefixed)
    begins a new block; everything before the first boundary, or the whole
    text when no boundary exists, forms a single block. Raises ValueError for
    non-string ``text``, blank ``source`` or (defensively) duplicate ids.
    """
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be a nonblank string")
    if not text:
        return []
    bounds: list[tuple[int, str | None]] = []
    for match in _BOUNDARY.finditer(text):
        parsed = _parse_dt(match.group("dt"))
        if parsed is not None:
            bounds.append((match.start(), parsed.isoformat()))
    if not bounds or bounds[0][0] != 0:
        bounds.insert(0, (0, None))
    records: list[Record] = []
    occurrences: dict[str, int] = {}
    seen: set[str] = set()
    for (start, timestamp), (end, _) in zip(bounds, bounds[1:] + [(len(text), None)]):
        block = text[start:end]
        digest = hashlib.sha256(f"{len(source)}:{source}{block}".encode("utf-8")).hexdigest()[:16]
        occurrences[digest] = occurrence = occurrences.get(digest, 0) + 1
        record_id = f"{digest}-{occurrence}"
        if record_id in seen:
            raise ValueError("duplicate id")
        seen.add(record_id)
        records.append(Record(
            id=record_id,
            text=block,
            source=source,
            metadata=_header_keys(block.split("\n", 1)[0].rstrip("\r")),
            timestamp=timestamp,
        ))
    return records


def related(records: Iterable[Record], record_id: str) -> list[Record]:
    """Return other records of the same source that share at least one trusted
    ``trace_id``/``request_id`` value with ``record_id`` and disagree on none.

    Only direct comparisons are made (no transitive joins) and only trusted
    metadata is consulted. Raises ValueError for invalid input, non-Record
    entries, duplicate ids or an unknown ``record_id``.
    """
    if not isinstance(record_id, str) or not record_id.strip():
        raise ValueError("record_id must be a nonblank string")
    try:
        items = list(records)
    except TypeError:
        raise ValueError("records must be an iterable of Record") from None
    by_id: dict[str, Record] = {}
    for record in items:
        if not isinstance(record, Record):
            raise ValueError("records must contain Record instances")
        if record.id in by_id:
            raise ValueError("duplicate id")
        by_id[record.id] = record
    if record_id not in by_id:
        raise ValueError("unknown record id")
    target = _trusted(by_id[record_id])
    if not target:
        return []
    return [
        record for record in items
        if record.id != record_id and record.source == by_id[record_id].source
        and (shared := [key for key in target if key in (other := _trusted(record))])
        and all(other[key] == target[key] for key in shared)
    ]
