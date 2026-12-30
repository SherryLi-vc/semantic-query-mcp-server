"""Load records from regular files strictly confined beneath a root directory."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import stat
from itertools import islice

from .records import Record, parse_jsonl


def load_records(root, relative_path, *, max_bytes=2097152, max_records=10000) -> list[Record]:
    """Load a UTF-8 JSONL, CSV, text, or Markdown file without following links."""
    try:
        if not isinstance(max_records, int) or isinstance(max_records, bool) or max_records < 0:
            raise ValueError("invalid record limit")
        text = read_bytes(root, relative_path, max_bytes=max_bytes).decode("utf-8", errors="strict")
        suffix = os.path.splitext(relative_path)[1].lower()
        if suffix == ".jsonl":
            records = list(islice(parse_jsonl(text.split("\n"), relative_path), max_records + 1))
        elif suffix == ".csv":
            records = _parse_csv(text, relative_path, max_records)
        elif suffix in (".txt", ".md"):
            if max_records < 1:
                raise ValueError("record limit exceeded")
            stable_id = hashlib.sha256(relative_path.encode("utf-8")).hexdigest()
            records = [Record(stable_id, text, relative_path)]
        else:
            raise ValueError("unsupported extension")
        if len(records) > max_records:
            raise ValueError("record limit exceeded")
        return records
    except Exception:
        raise ValueError("could not load records") from None


def read_bytes(root, relative_path, *, max_bytes=2097152) -> bytes:
    """Read at most max_bytes from a visible regular file beneath root."""
    try:
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError("invalid path")
        if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes < 0:
            raise ValueError("invalid byte limit")
        parts = relative_path.split("/")
        if os.path.isabs(relative_path) or any(
            part in ("", ".", "..") or part.startswith(".") for part in parts
        ):
            raise ValueError("invalid path")
        return _read_regular_file(root, parts, max_bytes)
    except Exception:
        raise ValueError("could not read file") from None


def _read_regular_file(root, parts: list[str], max_bytes: int) -> bytes:
    directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            next_fd = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory_fd,
            )
            os.close(directory_fd)
            directory_fd = next_fd
        file_fd = os.open(
            parts[-1],
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
    finally:
        os.close(directory_fd)
    with os.fdopen(file_fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_bytes:
            raise ValueError("invalid file")
        data = stream.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("byte limit exceeded")
    return data


def _unique_json_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate object key")
    return obj


def _reject_json_constant(_name):
    raise ValueError("non-finite numbers are not allowed")


def _parse_csv(text: str, source: str, max_records: int) -> list[Record]:
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        columns = next(reader)
    except StopIteration:
        raise ValueError("missing CSV header") from None
    allowed = {"id", "text", "metadata"}
    if (
        len(columns) != len(set(columns))
        or not {"id", "text"}.issubset(columns)
        or not set(columns).issubset(allowed)
    ):
        raise ValueError("invalid CSV columns")
    indexes = {name: columns.index(name) for name in columns}
    records = []
    seen = set()
    for row in reader:
        if len(row) != len(columns):
            raise ValueError("invalid CSV row width")
        metadata_text = row[indexes["metadata"]] if "metadata" in indexes else ""
        metadata = (
            json.loads(
                metadata_text,
                object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant,
            )
            if metadata_text
            else {}
        )
        if not isinstance(metadata, dict):
            raise ValueError("metadata must be an object")
        record = Record(row[indexes["id"]], row[indexes["text"]], source, metadata)
        if record.id in seen:
            raise ValueError("duplicate id")
        seen.add(record.id)
        records.append(record)
        if len(records) > max_records:
            raise ValueError("record limit exceeded")
    return records
