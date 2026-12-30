"""Trusted profile definitions and immutable, scoped source images."""

import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .column_date import date_value
from .column_decimal import decimal_value
from .event_columns import bind_events
from .image_guard import ImageStamp, refresh_image
from .scope_proof import digest
from .source_projection import sqlite_projection
from .source_window import SourceWindow
from .sources.data_source import DataSource
from .sources.snapshot import MAX_BYTES, SnapshotRoot, snapshot_bytes
from .tabular import check, decode, table_rows


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Term(Strict):
    phrase: str = Field(min_length=1)
    name: str
    value: str
    state: Literal[
        "asserted", "confirmed", "denied", "suspected", "quoted", "withdrawn", "unknown"
    ]
    subject: str


class Column(Strict):
    role: str = Field(min_length=1)
    language: str = Field(min_length=1)
    chunk: int = Field(ge=1, le=8192)
    embed_context: int = Field(default=0, ge=0, le=8192, exclude_if=lambda n: n == 0)
    extract_context: int = Field(default=0, ge=0, le=8192, exclude_if=lambda n: n == 0)
    stages: list[Literal["lexical", "embed", "extract"]]
    attributes: list[str]
    terms: list[Term] = []


class Pipeline(Strict):
    encoder: Literal["fastembed", "fixture"]
    version: str = Field(min_length=1)
    dimension: int = Field(gt=0, le=4096)
    prefix: str = ""
    query_prefix: str = ""
    distance: Literal["cosine"] = "cosine"
    normalized: Literal[True] = True
    extractor: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    dictionary: str = Field(min_length=1)


class Clock(Strict):
    occurred: str
    recorded: str
    until: str
    replaces: str
    subject: str
    slot: str
    value: str


COLUMN_PARSERS = {"decimal": decimal_value, "date": date_value}


class DatasetProfile(Strict):
    schema_version: Literal["1"]
    dataset: str
    source: str
    key: str
    revision: str
    scope: str
    withdrawn: str
    table: str = "records"
    static_principal: str | None = None
    columns: dict[str, list[Literal["eq", "lt", "gt", "ge", "le"]]]
    fields: dict[str, Column]
    temporal: Clock | None = None
    column_types: dict[str, Literal["decimal", "date"]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    event_keys: dict[str, str] = Field(default_factory=dict, exclude_if=lambda v: not v)
    pipeline: Pipeline
    index_version: str
    recall_sha256: str = Field(
        default="", pattern="^[a-f0-9]{64}$", exclude_if=lambda v: not v
    )

    @model_validator(mode="after")
    def validate_fields(self):
        names = [self.key, self.scope, self.revision, self.withdrawn, *self.fields]
        check(
            self.fields
            and len(set(names)) == len(names)
            and not set(self.columns) & set(self.fields)
        )
        check(not set(self.columns) & {self.scope, self.withdrawn})
        if self.column_types:
            reserved = set(names) | set(self.event_keys.values())
            if self.temporal:
                reserved.update(self.temporal.model_dump().values())
            check(self.column_types.keys() <= self.columns.keys() - reserved)
        if self.event_keys:
            check(self.event_keys.keys() == self.fields.keys())
            for key in self.event_keys.values():
                check(
                    key in self.columns
                    and "eq" in self.columns[key]
                    and key not in names
                )
                check(
                    not self.temporal or key not in self.temporal.model_dump().values()
                )
        if self.temporal:
            mapping = self.temporal.model_dump()
            target = mapping.pop("replaces")
            check(target not in names and target not in mapping.values())
        for k in [
            *names,
            *self.columns,
            self.table,
            self.dataset,
            self.index_version,
            *(self.temporal.model_dump().values() if self.temporal else []),
        ]:
            check(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", k))
        check(re.fullmatch(r"[\w-]+\.(jsonl|csv|sqlite|db|log|txt|md)", self.source))
        for f in self.fields.values():
            if f.embed_context:
                check("embed" in f.stages and f.embed_context <= f.chunk)
            if f.extract_context:
                check("extract" in f.stages and f.extract_context <= f.chunk)
            check(f.stages and len(set(f.stages)) == len(f.stages))
            check(
                len(set(f.attributes)) == len(f.attributes)
                and all(a.strip() for a in f.attributes)
            )
            check("extract" not in f.stages or f.attributes)
            check(
                all(
                    t.name in f.attributes
                    and t.phrase.strip()
                    and t.value.strip()
                    and t.subject.strip()
                    for t in f.terms
                )
            )
        check(
            self.pipeline.dimension == 384
            if self.pipeline.encoder == "fastembed"
            else self.pipeline.dimension <= 32
        )
        return self

    @property
    def names(self):
        return sorted(
            {
                self.key,
                self.scope,
                self.revision,
                self.withdrawn,
                *self.fields,
                *self.columns,
                *(self.temporal.model_dump().values() if self.temporal else []),
            }
        )


def load_profile(folder, name):
    check(type(name) is str and re.fullmatch("[a-zA-Z0-9_-]+", name))
    return DatasetProfile.model_validate(decode(snapshot_bytes(folder, name + ".json")))


PAGE_SIZE = 1024


def sql_rows(blob, p, principal, *, receipt=None):
    names = p.names
    census, projection, params = sqlite_projection(
        table=p.table, columns=names, key=p.key, scope=p.scope, principal=principal
    )
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(blob)
        db.execute("pragma trusted_schema=off")
        db.execute("pragma temp_store=memory")
        db.execute("pragma query_only=on")
        db.set_progress_handler(lambda: 1, 50000000)
        check(
            any(
                r[0] == "main" and r[1] == p.table and r[2] == "table"
                for r in db.execute("pragma table_list")
            )
        )
        cols = {r[1] for r in db.execute(f'pragma table_info("{p.table}")')}
        check(set(p.names) <= cols)
        # Check the full authorized key stream separately from the payload cursor.
        # Both statements read the same immutable image, without positional offsets.
        keys = [r[0] for r in db.execute(census, params)]
        window = SourceWindow(keys, page_size=PAGE_SIZE)
        cursor = db.execute(projection, params)
        key_at = names.index(p.key)
        scope_at = names.index(p.scope)
        while page := cursor.fetchmany(PAGE_SIZE):
            window.accept([r[key_at] for r in page])
            for values in page:
                check(values[scope_at] == principal)
                yield dict(zip(names, values, strict=True))
        proof = window.finish()
        if receipt is not None:
            receipt.update(
                {
                    "page_size": PAGE_SIZE,
                    "pages": proof["pages"],
                    "authorized_rows": proof["count"],
                    "keys_sha256": digest([principal, p.dataset, keys]),
                    "bounds_sha256": digest(
                        [principal, p.dataset, proof["first"], proof["last"]]
                    ),
                }
            )


_STATIC = (".txt", ".log", ".md")


def _image_context(root, p, principal):
    check(type(principal) is str and principal.strip() == principal and principal)
    folder = root.path if isinstance(root, SnapshotRoot) else Path(root).absolute()
    return digest(["scope-image-v1", str(folder), p.model_dump(), principal])


def _read_image(root, p, principal):
    static = Path(p.source).suffix in _STATIC
    if static:
        check(p.static_principal == principal)
    return snapshot_bytes(
        root, p.source, max_bytes=MAX_BYTES if static else 64 * 1024**2
    )


def source_rows(root, p, principal, *, receipt=None, on_image=None):
    blob = _read_image(root, p, principal)
    if on_image is not None:
        on_image(sha256(blob).digest())
    yield from _image_rows(blob, p, principal, receipt)


def _image_rows(blob, p, principal, receipt):
    suffix = Path(p.source).suffix
    if suffix in _STATIC:
        for r in DataSource._from_image(blob, p.source).scan():
            check(len(p.fields) == 1 and not p.columns and not p.temporal)
            yield {
                p.key: r.id,
                p.revision: 1,
                p.scope: principal,
                p.withdrawn: False,
                next(iter(p.fields)): r.text,
            }
        return
    if suffix in (".sqlite", ".db"):
        yield from sql_rows(blob, p, principal, receipt=receipt)
    else:
        yield from table_rows(blob, suffix, p.names)


def snapshot(root, p, principal, *, receipt=None, on_image=None):
    check(type(principal) is str and principal.strip() == principal and principal)
    context = _image_context(root, p, principal) if on_image is not None else None
    blob = _read_image(root, p, principal)
    rows, pin = _project(blob, p, principal, receipt)
    if on_image is not None:
        check(context == _image_context(root, p, principal))
        on_image(ImageStamp(context, pin, sha256(blob).hexdigest()))
    return rows, pin


def _project(blob, p, principal, receipt=None):
    rows = {}
    proof = {} if receipt is not None else None
    for item in _image_rows(blob, p, principal, proof):
        check(type(item) is dict and type(item.get(p.scope)) is str)
        if item[p.scope] != principal:
            continue
        check(set(p.names) <= item.keys())
        row = {k: item[k] for k in p.names}
        rid = row[p.key]
        check(type(rid) is str and rid.strip() == rid and rid and rid not in rows)
        rev = row[p.revision]
        check(type(rev) in (int, str) and re.fullmatch("[1-9][0-9]{0,17}", str(rev)))
        row[p.revision] = int(rev)
        flag = row[p.withdrawn]
        check(
            type(flag) in (bool, int, str)
            and str(flag).lower() in ("false", "true", "0", "1")
        )
        row[p.withdrawn] = str(flag).lower() in ("true", "1")
        for field in p.fields:
            check(row[field] is None or type(row[field]) is str)
        for col in p.columns:
            check(row[col] is None or type(row[col]) in (str, int, float, bool))
        # Validate only live authorized values. Preserve exact stored spellings for export.
        if not row[p.withdrawn]:
            for col, kind in p.column_types.items():
                if row[col] is not None and row[col] != "":
                    COLUMN_PARSERS[kind](row[col])
        if p.event_keys and not row[p.withdrawn]:
            bind_events(p.event_keys, row)
        if p.temporal:
            c = p.temporal
            for k in (c.occurred, c.recorded, c.until):
                val = row[k]
                if k == c.until and val in (None, ""):
                    row[k] = None
                else:
                    check(
                        type(val) in (int, str)
                        and re.fullmatch("-?[0-9]{1,18}", str(val))
                    )
                    row[k] = int(val)
            if row[c.replaces] == "":
                row[c.replaces] = None
        rows[rid] = row
    pin = digest([principal, p.dataset, rows])
    if proof:
        check(proof["authorized_rows"] == len(rows))
        receipt.update(proof, snapshot=pin)
    return dict(sorted(rows.items())), pin


def same_snapshot(root, profile, principal, pin, stamps):
    """Refresh only after an identical scoped projection and stable second read."""
    if not stamps:
        return snapshot(root, profile, principal)[1] == pin
    check(type(stamps) is list and len(stamps) == 1)
    context = _image_context(root, profile, principal)
    observed = refresh_image(
        stamps[0],
        context=context,
        pin=pin,
        read=lambda: _read_image(root, profile, principal),
        project=lambda blob: _project(blob, profile, principal)[1],
    )
    if observed is None:
        return False
    check(context == _image_context(root, profile, principal))
    stamps[0] = observed
    return True
