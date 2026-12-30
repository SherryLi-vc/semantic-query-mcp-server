"""Strict JSON and CSV source parsing shared with the offline review tools."""

import csv
import io
import json

from .sources.records import _object_without_duplicate_keys, _reject_constant


def check(ok):
    if not ok:
        raise ValueError("invalid offline data or policy")


def decode(raw):
    return json.loads(
        raw,
        object_pairs_hook=_object_without_duplicate_keys,
        parse_constant=_reject_constant,
    )


def table_rows(blob, suffix, names):
    if suffix == ".jsonl":
        for line in blob.decode("utf-8-sig").split("\n"):
            if line.strip():
                yield decode(line)
    else:
        check(suffix == ".csv")
        reader = csv.DictReader(
            io.StringIO(blob.decode("utf-8-sig"), newline=""), strict=True
        )
        check(
            reader.fieldnames
            and len(set(reader.fieldnames)) == len(reader.fieldnames)
            and set(names) <= set(reader.fieldnames)
        )
        for row in reader:
            check(None not in row and None not in row.values())
            yield row
