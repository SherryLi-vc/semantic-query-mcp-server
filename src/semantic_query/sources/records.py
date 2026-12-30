"""Frozen records parsed lazily from JSON Lines text."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional


@dataclass(frozen=True)
class Record:
    """Immutable record; ``metadata`` defaults to an empty dict.

    The freeze is shallow: the ``metadata`` dict itself is not protected.
    """

    id: str
    text: str
    source: str
    metadata: dict = field(default_factory=dict)
    timestamp: Optional[str] = None
    context: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id must be a nonblank string")
        if not isinstance(self.text, str):
            raise ValueError("text must be a string")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be a nonblank string")
        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be an object")
        if self.timestamp is not None and not isinstance(self.timestamp, str):
            raise ValueError("timestamp must be a string or None")
        if self.context is not None and not isinstance(self.context, str):
            raise ValueError("context must be a string or None")


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate object key")
        obj[key] = value
    return obj


def _reject_constant(_name: str) -> None:
    raise ValueError("non-finite numbers are not allowed")


def parse_jsonl(lines: Iterable[str], source: str) -> Iterator[Record]:
    """Yield Records lazily from JSON Lines ``lines``; ``source`` is authoritative.

    Blank lines are skipped. Each line must be a ``str`` holding a JSON object
    with a unique nonblank string ``id`` and a string ``text``; ``metadata``
    defaults to ``{}``. Records are frozen, but ``metadata`` is only shallowly
    frozen: the dict object itself is shared with the caller's parsed data and
    remains mutable.

    Invalid JSON (including NaN/Infinity), duplicate keys, duplicate ids,
    non-string lines and invalid fields raise ValueError citing the line
    number only (never the data).
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be a nonblank string")
    seen: set[str] = set()
    for number, raw in enumerate(lines, start=1):
        if not isinstance(raw, str):
            raise ValueError(f"line {number}: line must be a string")
        if not raw.strip():
            continue
        try:
            data = json.loads(
                raw,
                object_pairs_hook=_object_without_duplicate_keys,
                parse_constant=_reject_constant,
            )
            if not isinstance(data, dict):
                raise ValueError("record must be a JSON object")
            if "id" not in data:
                raise ValueError("missing required id")
            record = Record(
                id=data["id"],
                text=data.get("text"),
                source=source,
                metadata=data.get("metadata", {}),
                timestamp=data.get("timestamp"),
                context=data.get("context"),
            )
        except ValueError as exc:
            raise ValueError(f"line {number}: {_safe_message(exc)}") from None
        if record.id in seen:
            raise ValueError(f"line {number}: duplicate id")
        seen.add(record.id)
        yield record


def _safe_message(exc: Exception) -> str:
    # JSONDecodeError messages carry position info only; anything else is ours.
    return exc.args[0] if exc.args and isinstance(exc.args[0], str) else "invalid line"
