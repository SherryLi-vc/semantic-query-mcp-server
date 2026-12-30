"""One private, single-principal local store. SQLite is both task ledger and index."""

import fcntl
import json
import os
import sqlite3
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .amendment_batch import plan_amendments
from .amendment_seal import check_seal, seal
from .dataset_profile import check, decode, same_snapshot, snapshot
from .derived_audit import verify_derived
from .embed_commit import checked_vectors
from .embed_recovery import recover_batches
from .embedding_batch import batches
from .field_claims import validate_claims
from .field_pipeline import (
    Encoder,
    extract,
    packed,
    partition,
    reusable,
    scan_validator,
    slices,
    stage_key,
    stage_piece,
    unpacked,
)
from .field_preview import ATTEMPTS, validate_limits
from .field_preview import (
    inspect as inspect,  # noqa: PLC0414 - retain the public import path
)
from .head_audit import validate_heads
from .job_admission import admit_job
from .part_inventory import inventory_complete
from .recall_policy import enforce_recall
from .release_parts import release_parts
from .scope_proof import digest
from .stage_manifest import stage_manifest, validate_checkpoint
from .stage_summary import stage_summary
from .state_binding import StateFile
from .sync_delta import source_delta
from .sync_receipt import summarize_passes
from .withdrawal_audit import verify_withdrawals
from .withdrawal_plan import withdrawal_plan

FIELD_READ_INDEX = "CREATE INDEX IF NOT EXISTS by_field ON parts(v,field,id)"
WORDS_SCHEMA = "CREATE VIRTUAL TABLE words USING fts5(body,tokenize='trigram')"
DDL = f"""
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS versions(v TEXT PRIMARY KEY,config TEXT,snap TEXT,verified TEXT);
CREATE TABLE IF NOT EXISTS heads(id TEXT PRIMARY KEY,rev INTEGER,hash TEXT,blocked INTEGER);
CREATE TABLE IF NOT EXISTS jobs(job TEXT PRIMARY KEY,v TEXT,snap TEXT,status TEXT,stages TEXT);
CREATE TABLE IF NOT EXISTS parts(v TEXT,id TEXT,field TEXT,kind TEXT,part INTEGER,rev INTEGER,sig TEXT,status TEXT,payload TEXT,checksum TEXT,PRIMARY KEY(v,id,field,kind,part));
CREATE INDEX IF NOT EXISTS by_id ON parts(id);
CREATE INDEX IF NOT EXISTS reuse ON parts(sig,status);
CREATE TABLE IF NOT EXISTS verdicts(id TEXT,k TEXT PRIMARY KEY,payload TEXT,checksum TEXT);
CREATE INDEX IF NOT EXISTS verdict_owners ON verdicts(id);
CREATE TABLE IF NOT EXISTS edits(id TEXT,field TEXT,revision INTEGER,hash TEXT,items TEXT,PRIMARY KEY(id,field));
{WORDS_SCHEMA.replace("TABLE words", "TABLE IF NOT EXISTS words")};
"""


# Direct repairs, deletes and imports must also invalidate live page cursors.
for event in ("INSERT", "UPDATE", "DELETE"):
    DDL += f"""
CREATE TRIGGER IF NOT EXISTS edits_epoch_{event} AFTER {event} ON edits
BEGIN
    UPDATE meta SET v=cast(v AS integer)+1 WHERE k='epoch';
END;
"""


def review_schema(profile, field):
    spec = profile.fields[field]
    return digest(
        [
            profile.schema_version,
            *([profile.event_keys[field]] if profile.event_keys else []),
            spec.role,
            spec.language,
            sorted(spec.attributes),
            profile.pipeline.dictionary,
            [term.model_dump() for term in spec.terms],
            profile.temporal.model_dump() if profile.temporal else None,
        ]
    )


# Read the ledger and its FTS content in the same statement snapshot.
PARTS_WITH_BODY = (
    "select p.*, case when p.kind='lexical' then "
    "(select body from words where rowid=p.rowid) end as indexed_text from parts p "
)


def agrees_with_source(entry, text):
    present = bool(text.strip())
    if entry["status"] != ("SUCCESS" if present else "EMPTY"):
        return False
    has_payload = entry["payload"] != "null"
    if has_payload != present:
        return False
    if entry["kind"] == "lexical":
        return entry["indexed_text"] == (text if present else None)
    return True


def pack(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def signature(scope, rid, field, kind, n, pipeline, text):
    return digest([scope, rid, field, kind, n, pipeline, text])


def scope_digest(p, principal):
    return digest(
        [
            principal,
            p.dataset,
            p.source,
            p.table,
            p.scope,
            p.key,
            p.revision,
            p.withdrawn,
        ]
    )


class Store:
    def __init__(
        self, root, path, p, principal, *, assets=None, model=None, readonly=False
    ):
        self.readonly = readonly
        self.root = Path(root).resolve(strict=True)
        path = Path(path)
        check(not path.is_symlink())
        path = path.resolve(strict=True)
        check(not path.is_relative_to(self.root) and not self.root.is_relative_to(path))
        self.file = StateFile(path, path.stat(), existing=readonly)
        self.db = self.file.connect(readonly=readonly)
        self.db.row_factory = sqlite3.Row
        if readonly:
            self.db.execute("pragma query_only=on")
        else:
            self.db.executescript(DDL)
            self.db.execute(FIELD_READ_INDEX)
        self.principal = principal
        self.assets = assets
        self.model = model
        self.p = p
        self.scope = scope_digest(p, principal)
        self.encoder = None
        if readonly:
            try:
                check(self.meta("scope") == self.scope)
            except BaseException:
                self.close()
                raise
            return
        with self.db:
            self.db.execute(
                "insert or ignore into meta values('scope',?)", (self.scope,)
            )
            check(self.meta("scope") == self.scope)
            self.db.execute("insert or ignore into meta values('epoch','0')")

    def close(self):
        self.db.close()

    def meta(self, k):
        self.file.check()
        row = self.db.execute("select v from meta where k=?", (k,)).fetchone()
        return row[0] if row else None

    @contextmanager
    def writer(self):
        check(not self.readonly)
        with self._directory_lock(fcntl.LOCK_EX):
            yield

    @contextmanager
    def read_window(self):
        """Keep all benchmark arms on one ledger without acquiring write access."""
        with self._directory_lock(fcntl.LOCK_SH):
            initial = self._generation(), self.db.total_changes
            yield
            self._check_scope()
            check(initial == (self._generation(), self.db.total_changes))

    @contextmanager
    def _directory_lock(self, mode):
        fd = os.open(self.file.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
            self.file.check()
            self._check_scope()
            yield
        finally:
            os.close(fd)

    def _check_scope(self):
        check(scope_digest(self.p, self.principal) == self.scope == self.meta("scope"))

    def _snapshot(self, *, on_image=None):
        self._check_scope()
        result = snapshot(self.root, self.p, self.principal, on_image=on_image)
        self._check_scope()
        return result

    def current(self, *, on_image=None):
        rows, snap = self._snapshot(on_image=on_image)
        heads = {r["id"]: r for r in self.db.execute("select * from heads")}
        live = {}
        for rid, row in rows.items():
            old = heads.get(rid)
            rev = row[self.p.revision]
            if old:
                check(
                    rev >= old["rev"]
                    and (
                        rev > old["rev"]
                        or (
                            digest(row) == old["hash"]
                            and (not old["blocked"] or row[self.p.withdrawn])
                        )
                    )
                )
            if not row[self.p.withdrawn]:
                live[rid] = row
        return live, snap, rows, heads

    def bump(self):
        self.db.execute("update meta set v=cast(v as integer)+1 where k='epoch'")

    def purge(self, ids):
        for rid in ids:
            self.db.execute(
                "delete from words where rowid in (select rowid from parts where id=? and kind='lexical')",
                (rid,),
            )
            self.db.execute("delete from parts where id=?", (rid,))
            self.db.execute("delete from verdicts where id=?", (rid,))
            self.db.execute("delete from edits where id=?", (rid,))
            self.db.execute("update heads set blocked=1 where id=?", (rid,))

    def _withdraw_explicit(self, rows):
        """Writer only. Never infer deletion from absence or publish a watermark."""
        p = self.p
        observed = {
            key: (r[p.revision], digest(r), True)
            for key, r in rows.items()
            if r[p.withdrawn]
        }
        if not observed:
            return
        db = self.db
        check(db.in_transaction)
        stored = {
            r["id"]: (r["rev"], r["hash"], bool(r["blocked"]))
            for r in db.execute("select * from heads")
            if r["id"] in observed
        }
        plan = withdrawal_plan(stored, observed)
        if not plan:
            return
        self.purge(plan)
        db.executemany(
            "insert or replace into heads values(?,?,?,1)",
            ((key, rev, stamp) for key, (rev, stamp, _) in plan.items()),
        )
        db.execute("update versions set verified=NULL")
        self.bump()
        verify_withdrawals(db, plan)
        verify_derived(db)

    def _checkpoint(self, job):
        self._check_scope()
        record = self.db.execute("select * from jobs where job=?", (job,)).fetchone()
        check(record)
        stages = validate_checkpoint(self.scope, dict(record), digest)
        return record, stages

    def _refresh_withdrawals(self):
        """Called under the writer lock. Missing rows are never tombstones here."""
        latest, _ = self._snapshot()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._withdraw_explicit(latest)

    def cancel(self, job):
        """Commit the stop signal before any potentially failing source read."""
        check(not self.readonly and not self.db.in_transaction)
        self.file.check()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            record, _ = self._checkpoint(job)
            check(record["v"] == self.p.index_version)
            config = self.db.execute(
                "select config from versions where v=?", (record["v"],)
            ).fetchone()
            check(config and decode(config[0]) == self.p.model_dump())
            check(
                self.db.execute(
                    "update jobs set status='CANCELLED' where job=? and status in ('PAUSED','RUNNING')",
                    (job,),
                ).rowcount
                == 1
            )
        # The signal remains durable even if recovery or source parsing fails.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._check_scope()
            if release_parts(self.db, job=job, version=record["v"], status="CANCELLED"):
                self.bump()
        with ExitStack() as stack:
            try:
                stack.enter_context(self.writer())
            except BlockingIOError:
                # Never wait for an encoder to finish. Its discard path checks again.
                return dict(self.status(job), withdrawal_check="DEFERRED")
            self._refresh_withdrawals()
            return dict(self.status(job), withdrawal_check="CHECKED")

    def _generation(self):
        self.file.check()
        return self.db.execute("pragma data_version").fetchone()[0]

    def status(self, job):
        initial = self._generation()
        record, stages = self._checkpoint(job)
        v = record["v"]
        stamps = []
        live, now, *_ = self.current(on_image=stamps.append)
        version = self.db.execute(
            "select snap from versions where v=?", (v,)
        ).fetchone()
        check(version)
        changed = record["snap"] != now or version["snap"] != now
        counts = Counter()
        failures = []
        selected = {}
        if not changed:
            groups = [
                tuple(r)
                for r in self.db.execute(
                    "select kind,status,count(*) from parts where v=? group by kind,status",
                    (v,),
                )
            ]
            selected = stage_summary(groups, stages)
            for _, status, count in groups:
                counts[status] += count
            failures = [
                dict(r)
                for r in self.db.execute(
                    "select id,field,kind,part from parts where v=? and status='FAILED' order by id,field,kind,part",
                    (v,),
                )
                if r["id"] in live and r["kind"] in stages
            ]
        active = self.meta("active")
        if not changed and not same_snapshot(
            self.root, self.p, self.principal, now, stamps
        ):
            changed = True
            counts.clear()
            selected = {}
            failures = []
        check(initial == self._generation())
        return dict(
            dict(record),
            counts=dict(counts),
            selected_stages=selected,
            failed=failures,
            active=active,
            source_changed=changed,
        )

    def failure_page(self, job, request):
        """Return a bounded view of the current failed parts without payloads."""
        from itertools import islice

        from .claim_page import page_bounds
        from .failure_scope import failure_scope
        from .failure_stream import summarize_failures

        check(self.readonly and not self.db.in_transaction)
        initial = self._generation()
        record, stages = self._checkpoint(job)
        p = self.p
        version = self.db.execute(
            "select snap,config from versions where v=?", (record["v"],)
        ).fetchone()
        check(
            record["v"] == p.index_version
            and version
            and decode(version["config"]) == p.model_dump()
        )
        layout = {field: list(spec.stages) for field, spec in p.fields.items()}
        lanes = failure_scope(request, layout=layout, stages=stages)
        keys = {(f, k): stage_key(p, f, k) for f, k in lanes}
        stamps = []
        live, snap, *_ = self.current(on_image=stamps.append)
        check(snap == record["snap"] == version["snap"])

        def failures():
            last = None
            for row in self.db.execute(
                "select id,field,kind,part,rev,sig from parts where v=? and status='FAILED' order by id,field,kind,part",
                (p.index_version,),
            ):
                rid, f, k, n, rev, sig = row
                check(rid in live and f in layout and k in layout[f])
                if (f, k) not in keys:
                    continue
                if last != (rid, f):
                    last = (rid, f)
                    text = live[rid][f] or ""
                    pieces = slices(text, p.fields[f].chunk)
                check(
                    rev == live[rid][p.revision]
                    and type(n) is int
                    and 0 <= n < len(pieces)
                )
                _, piece = stage_piece(p.fields[f], k, text, *pieces[n])
                check(sig == signature(self.scope, rid, f, k, n, keys[f, k], piece))
                yield tuple(row)

        summary = summarize_failures(failures())
        size = request.get("size", 20)
        filters = {k: request[k] for k in ("field", "kind") if k in request}
        binding = digest(
            ["failed-parts-v1", dict(record), p.model_dump(), filters, summary]
        )
        start, stop, cursor = page_bounds(
            summary["parts"], size=size, binding=binding, cursor=request.get("cursor")
        )
        page = [
            {"id": rid, "field": f, "kind": k, "part": n, "revision": rev}
            for rid, f, k, n, rev, _ in islice(failures(), start, stop)
        ]
        check(len(page) == stop - start)
        check(same_snapshot(self.root, p, self.principal, snap, stamps))
        check(initial == self._generation())
        return {
            "job": job,
            "v": p.index_version,
            "snap": snap,
            "status": record["status"],
            "filters": filters,
            "summary": summary,
            "start": start,
            "stop": stop,
            "failed": page,
            "cursor": cursor,
            "release_authorized": False,
        }

    def job_coverage(self, job):
        """Read current work against the authorized source, without invoking encoders."""
        from .part_state import part_state
        from .part_totals import part_totals

        db, p = self.db, self.p
        check(self.readonly and not db.in_transaction)

        # Avoid holding a long rollback-journal read lock while a writer commits.
        initial = self._generation()
        receipt = db.execute("select * from jobs where job=?", (job,)).fetchone()
        check(receipt)
        stages = validate_checkpoint(self.scope, dict(receipt), digest)
        v = p.index_version
        check(receipt["v"] == v)
        version = db.execute(
            "select snap,config from versions where v=?", (v,)
        ).fetchone()
        check(version and decode(version["config"]) == p.model_dump())
        live, snap, *_ = self.current()
        result = {
            "job": job,
            "v": v,
            "snap": receipt["snap"],
            "status": receipt["status"],
            "selected": stages,
            "source_changed": True,
            "coverage": None,
            "ledger_complete": False,
        }
        if snap != receipt["snap"] or snap != version["snap"]:
            return result
        layout = {f: list(spec.stages) for f, spec in p.fields.items()}
        keys = {
            (f, k): stage_key(p, f, k) for f, kinds in layout.items() for k in kinds
        }
        read = scan_validator(p)
        surplus = 0

        def observations():
            nonlocal surplus
            seen = 0
            for rid, row in live.items():
                rev = row[p.revision]
                # Expected work comes from the current row. Do not treat a tail
                # left over from an older, longer revision as completed work.
                stored = {}
                for part in db.execute(
                    PARTS_WITH_BODY + "where v=? and id=?", (v, rid)
                ):
                    f, k, n = part["field"], part["kind"], part["part"]
                    check((f, k) in keys and type(n) is int and n >= 0)
                    stored[f, k, n] = part
                    seen += 1
                for f, spec in p.fields.items():
                    raw = row[f] or ""
                    for n, (start, core) in enumerate(slices(raw, spec.chunk)):
                        for k in layout[f]:
                            offset, text = stage_piece(spec, k, raw, start, core)
                            sig = signature(self.scope, rid, f, k, n, keys[f, k], text)
                            part = stored.pop((f, k, n), None)
                            meta = None
                            valid = False
                            if part is not None:
                                meta = (part["rev"], part["sig"], part["status"])
                                payload = part["payload"]
                                valid = (
                                    part["rev"] == rev
                                    and part["sig"] == sig
                                    and agrees_with_source(part, text)
                                    and type(payload) is str
                                    and digest([sig, payload]) == part["checksum"]
                                    and reusable(read, f, k, payload, offset, text, n)
                                )
                            yield f, k, part_state(rev, sig, meta, valid=valid)
                surplus += len(stored)
            check(
                seen
                == db.execute("select count(*) from parts where v=?", (v,)).fetchone()[
                    0
                ]
            )

        stats = part_totals(layout, observations())
        latest = self.meta("last_job:" + v)
        if self.current()[1] != snap:
            return result
        check(self._generation() == initial)
        result.update(
            source_changed=False,
            coverage=stats,
            surplus=surplus,
            latest=latest == job,
            ledger_complete=latest == job
            and receipt["status"] == "SUCCESS"
            and not surplus
            and stats["total"]["remaining"] == 0,
        )
        return result

    def _carry_local(self, carry, live, todo, results):
        """Retain only authorized unchanged local fields for the next pass."""
        p = self.p
        latest, pin, *_ = self.current()
        keep = {}
        for ref, _, sig, _, _ in todo:
            _, rid, field, kind, _ = ref
            if (
                sig not in results
                or rid not in latest
                or latest[rid][field] != live[rid][field]
                or (kind == "extract" and p.pipeline.extractor != "rules")
            ):
                continue
            raw = pack(results[sig])
            keep[sig] = (raw, digest([sig, raw]))
        carry[pin] = keep

    def catch_up(self, *, since=None, passes=3, sync_report=False, **kwargs):
        # Keep each stale attempt in resource accounting. Do not count it as
        # progress against the final authorized snapshot.
        check(type(passes) is int and 1 <= passes <= 8 and type(sync_report) is bool)
        history = []
        deltas = []
        carry = {}
        discarded = []
        for _ in range(passes):
            result = self._run(
                carry,
                since=since,
                on_delta=deltas.append if sync_report else None,
                **kwargs,
            )
            discarded.append(result.get("discarded", 0))
            history.append(
                {
                    k: result[k]
                    for k in ("job", "snap", "status", "calls", "computed", "reused")
                }
            )
            if result["status"] != "STALE":
                break
            since = result["snap"]
        summary = summarize_passes(history, passes)
        if sync_report or len(history) > 1 or summary["exhausted"]:
            result.update(summary["totals"])
            if any(discarded):
                summary["discarded_by_pass"] = discarded
                result["discarded"] = sum(discarded)
            result["sync_report"] = summary
            if sync_report:
                summary["source_deltas"] = deltas
        return result

    def run(
        self,
        *,
        stages=("lexical", "embed", "extract"),
        batch=64,
        tokens=8192,
        stop_after=None,
        rate=0,
        expected=None,
        since=None,
        job=None,
        retry_failed=False,
        on_delta=None,
    ):
        return self._run(
            None,
            stages=stages,
            batch=batch,
            tokens=tokens,
            stop_after=stop_after,
            rate=rate,
            expected=expected,
            since=since,
            job=job,
            retry_failed=retry_failed,
            on_delta=on_delta,
        )

    def _run(
        self,
        carry,
        /,
        *,
        stages=("lexical", "embed", "extract"),
        batch=64,
        tokens=8192,
        stop_after=None,
        rate=0,
        expected=None,
        since=None,
        job=None,
        retry_failed=False,
        on_delta=None,
    ):
        rebuild = job is None and since is None and expected is None
        generation = self._generation()
        writes = self.db.total_changes
        with self.writer():
            p = self.p
            v = p.index_version
            stamps = []
            live, snap, rows, heads = self.current(on_image=stamps.append)
            # Never persist a rejected batch. Only the immediately following
            # attempt may consume local outputs on the same observed snapshot.
            fallback = {}
            if carry is not None:
                fallback = carry.pop(snap, {})
                carry.clear()
            if on_delta is not None:
                on_delta(
                    source_delta(
                        {
                            rid: (old["rev"], bool(old["blocked"]))
                            for rid, old in heads.items()
                        },
                        {
                            rid: (r[p.revision], r[p.withdrawn])
                            for rid, r in rows.items()
                        },
                    )
                )
            config = pack(p.model_dump())
            check(expected is None or expected == snap)
            db = self.db
            prior = db.execute("select * from versions where v=?", (v,)).fetchone()
            check(not prior or decode(prior["config"]) == p.model_dump())
            if since is not None:
                check(
                    prior
                    and (
                        prior["snap"] == since
                        or prior["snap"] == snap
                        and db.execute(
                            "select 1 from jobs where v=? and snap=?", (v, since)
                        ).fetchone()
                    )
                )
            validate_limits(batch, tokens, rate, stop_after)
            check(type(retry_failed) is bool and (not retry_failed or job is not None))
            retry_keys = set()
            if job is not None:
                old = self.status(job)
                check(
                    old["v"] == v and old["snap"] == snap and not old["source_changed"]
                )
                stages = decode(old["stages"])
                if retry_failed:
                    check(old["status"] == "PARTIAL" and old["failed"])
                    retry_keys = {
                        (v, x["id"], x["field"], x["kind"], x["part"])
                        for x in old["failed"]
                    }
            stages = stage_manifest(stages)
            identity = digest([self.scope, v, snap, stages])
            check(job is None or job == identity)
            job = identity
            missing = set(heads) - set(rows)
            # Only an operator-confirmed complete snapshot can turn absence into a tombstone.
            if expected is None and any(not heads[k]["blocked"] for k in missing):
                # Missing rows may indicate an incomplete page. Explicit tombstones
                # in the same validated source still bind every index version.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    self._withdraw_explicit(rows)
                raise ValueError("complete source confirmation required")
            with db:
                db.execute("BEGIN IMMEDIATE")
                self.file.check()
                # cancel() is allowed to commit while the writer owns the directory.
                # A deliberate resume begun after cancellation has a new generation.
                if (
                    self._generation() != generation or db.total_changes != writes
                ) and db.execute(
                    "select 1 from jobs where job=? and status='CANCELLED'", (job,)
                ).fetchone():
                    db.commit()
                    self._refresh_withdrawals()
                    return dict(self.status(job), computed=0, reused=0, calls=0)
                check(
                    db.total_changes == writes
                    and same_snapshot(self.root, p, self.principal, snap, stamps)
                )
                # A fresh backfill can reconstruct a damaged stage manifest
                # from its computed job ID. Resume and sync may never do this.
                if rebuild and prior and prior["snap"] == snap:
                    db.execute(
                        "update jobs set stages=? where job=? and v=? and snap=? "
                        "and status='SUCCESS' and stages is not ?",
                        (pack(stages), job, v, snap, pack(stages)),
                    )
                admit_job(
                    db,
                    job=job,
                    version=v,
                    snapshot=snap,
                    stages=pack(stages),
                    generation=generation,
                )
                db.execute(
                    "insert or replace into meta values(?,?)", ("last_job:" + v, job)
                )
                if prior is None or prior["snap"] != snap:
                    db.execute(
                        "insert or replace into versions values(?,?,?,NULL)",
                        (v, config, snap),
                    )
                self.purge(missing | (set(rows) - set(live)))
                for k, row in rows.items():
                    if k not in heads or heads[k]["rev"] != row[p.revision]:
                        db.execute("delete from verdicts where id=?", (k,))
                        db.execute(
                            "insert or replace into heads values(?,?,?,?)",
                            (k, row[p.revision], digest(row), int(row[p.withdrawn])),
                        )
                if missing or set(rows) != set(live):
                    self._audit_scope(rows)
                if not prior or prior["snap"] != snap:
                    self.bump()
            keys = {
                (f, k): stage_key(p, f, k)
                for f, c in p.fields.items()
                for k in c.stages
            }
            read_payload = scan_validator(p)
            changed = 0
            calls = 0
            cached = 0

            incomplete = False

            expected_parts = Counter()

            def tasks():
                nonlocal cached, incomplete
                for rid, row in live.items():
                    rev = row[p.revision]
                    for f, c in p.fields.items():
                        chunks = slices(row[f] or "", c.chunk)
                        for kind in c.stages:
                            expected_parts[f, kind] += len(chunks)
                            for n, (start, core) in enumerate(chunks):
                                offset, text = stage_piece(
                                    c, kind, row[f] or "", start, core
                                )
                                sig = signature(
                                    self.scope, rid, f, kind, n, keys[f, kind], text
                                )
                                ref = (v, rid, f, kind, n)
                                previous = db.execute(
                                    PARTS_WITH_BODY
                                    + "where v=? and id=? and field=? and kind=? and part=?",
                                    ref,
                                ).fetchone()
                                if (
                                    previous
                                    and previous["sig"] == sig
                                    and previous["rev"] == rev
                                    and agrees_with_source(previous, text)
                                    and type(previous["payload"]) is str
                                    and digest([sig, previous["payload"]])
                                    == previous["checksum"]
                                    and reusable(
                                        read_payload,
                                        f,
                                        kind,
                                        previous["payload"],
                                        offset,
                                        text,
                                        n,
                                    )
                                ):
                                    cached += 1
                                    continue
                                # Preserve failures until their own stage is retried.
                                failed = (
                                    previous
                                    and previous["status"] == "FAILED"
                                    and previous["sig"] == sig
                                    and previous["rev"] == rev
                                )
                                if retry_failed:
                                    if ref not in retry_keys:
                                        incomplete = True
                                        continue
                                    if not failed:
                                        incomplete = True
                                        continue
                                    retry_keys.remove(ref)
                                elif failed and kind not in stages:
                                    continue
                                yield ref, rev, sig, offset, text

            def save(task, status, value):
                ref, rev, sig, _, text = task
                raw = pack(value)
                db.execute(
                    "insert into parts values(?,?,?,?,?,?,?,?,?,?) on conflict(v,id,field,kind,part) do update set rev=excluded.rev,sig=excluded.sig,status=excluded.status,payload=excluded.payload,checksum=excluded.checksum",
                    (*ref, rev, sig, status, raw, digest([sig, raw])),
                )
                if ref[3] == "lexical":
                    key = db.execute(
                        "select rowid from parts where v=? and id=? and field=? and kind=? and part=?",
                        ref,
                    ).fetchone()[0]
                    db.execute("delete from words where rowid=?", (key,))
                    if status == "SUCCESS":
                        db.execute(
                            "insert into words(rowid,body) values(?,?)", (key, text)
                        )

            def cancelled():
                return (
                    db.execute(
                        "select status from jobs where job=?", (job,)
                    ).fetchone()[0]
                    == "CANCELLED"
                )

            def discard(*, stale=False):
                with db:
                    if not db.in_transaction:
                        db.execute("BEGIN IMMEDIATE")
                    if stale:
                        db.execute(
                            "update jobs set status='STALE' where job=? and status!='CANCELLED'",
                            (job,),
                        )
                    terminal = "CANCELLED" if cancelled() else "STALE"
                    if release_parts(db, job=job, version=v, status=terminal):
                        self.bump()
                # Cancellation can race with revocation even after the last model
                # request. Keep the cancellation durable if the source is invalid.
                self._refresh_withdrawals()
                return dict(
                    self.status(job), computed=changed, reused=cached, calls=calls
                )

            drift = False

            def fresh():
                nonlocal drift
                if not drift:
                    try:
                        drift = not same_snapshot(
                            self.root, p, self.principal, snap, stamps
                        )
                    except Exception:  # noqa: BLE001 - unverifiable authorization stops this batch
                        drift = True
                return not drift

            def attempt(fn, *, external=False, ceiling=None):
                nonlocal calls
                for i in range(ATTEMPTS):
                    if ceiling is not None and calls >= ceiling:
                        raise TimeoutError("batch budget exhausted")
                    try:
                        if rate:
                            deadline = time.monotonic() + 1 / rate
                            while (remaining := deadline - time.monotonic()) > 0:
                                if cancelled():
                                    raise ValueError("cancelled")
                                time.sleep(min(remaining, 0.25))
                        if cancelled():
                            raise ValueError("cancelled")
                        if external:
                            check(fresh() and not cancelled())
                        calls += 1
                        return fn()
                    except (TimeoutError, ConnectionError):
                        if i + 1 == ATTEMPTS:
                            raise
                        time.sleep(0.05 * 2**i)

            from itertools import islice

            stream = tasks()
            stopped = False
            while group := list(islice(stream, batch)):
                todo = []
                reused_in_batch = 0
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if cancelled():
                        return discard()
                    for task in group:
                        ref, _rev, sig, offset, text = task
                        reuse = db.execute(
                            "select payload,checksum from parts where sig=? and status='SUCCESS' and payload<>'null' limit 1",
                            (sig,),
                        ).fetchone()
                        if reuse is None:
                            reuse = fallback.pop(sig, None)
                        if not text.strip():
                            save(task, "EMPTY", None)
                        elif (
                            reuse
                            and type(reuse[0]) is str
                            and digest([sig, reuse[0]]) == reuse[1]
                            and reusable(
                                read_payload,
                                ref[2],
                                ref[3],
                                reuse[0],
                                offset,
                                text,
                                ref[4],
                            )
                        ):
                            save(task, "SUCCESS", decode(reuse[0]))
                            reused_in_batch += 1
                        elif ref[3] not in stages:
                            save(task, "PENDING", None)
                        else:
                            save(task, "RUNNING", None)
                            todo.append(task)
                    # Reuse and empty-field writes also publish derived state.
                    if not fresh():
                        db.rollback()
                        return discard(stale=True)
                    # Even empty or cache-only repairs change the served index.
                    db.execute("update versions set verified=NULL where v=?", (v,))
                    self.bump()
                cached += reused_in_batch
                results = {}
                vectors = {}
                sizes = []
                for task in todo:
                    if cancelled():
                        return discard()
                    ref, _rev, sig, offset, text = task
                    field, kind = ref[2:4]
                    try:
                        if kind == "embed":
                            if not self.encoder:
                                self.encoder = Encoder(p.pipeline, self.assets)
                            count = self.encoder.count(p.pipeline.prefix + text)
                            check(count <= tokens)
                            sizes.append((sig, count))
                            vectors[sig] = text
                        elif kind == "extract":
                            check(len(text.encode()) <= tokens)
                            proposals = (
                                attempt(
                                    lambda field=field, text=text, offset=offset: (
                                        extract(p, field, text, offset, self.model)
                                    ),
                                    external=True,
                                )
                                if p.pipeline.extractor != "rules"
                                else extract(p, field, text, offset, None)
                            )
                            results[sig] = partition(p.fields[field], ref[4], proposals)
                        else:
                            results[sig] = True
                    except (
                        ValueError,
                        RuntimeError,
                        TimeoutError,
                        ConnectionError,
                        TypeError,
                        KeyError,
                        ImportError,
                    ):
                        pass
                    if drift:
                        return discard(stale=True)
                if (
                    p.pipeline.extractor != "rules"
                    and any(t[0][3] == "extract" for t in todo)
                    and not fresh()
                ):
                    return discard(stale=True)
                for ids in batches(sizes, batch, tokens):
                    if cancelled():
                        return discard()
                    # Split only during explicit repair of a failed local batch.
                    # Each child is a subset of a validated token/item window.
                    cap = calls + ATTEMPTS * len(ids)

                    def encode_batch(keys, vectors=vectors, cap=cap):
                        if cancelled() or calls >= cap:
                            return {}
                        try:
                            encoded = attempt(
                                lambda: self.encoder.encode(
                                    [(key, vectors[key]) for key in keys]
                                ),
                                ceiling=cap,
                            )
                            return checked_vectors(
                                keys,
                                encoded,
                                p.pipeline.dimension,
                                pack=packed,
                                unpack=unpacked,
                            )
                        except (TimeoutError, ConnectionError, ImportError):
                            return {}
                        except (ValueError, RuntimeError, TypeError, OverflowError):
                            return None

                    results.update(
                        recover_batches(
                            ids, encode_batch, limit=23 if retry_failed else 1
                        )
                    )
                with db:
                    # Serialize final ownership check and publication against CLI cancel.
                    db.execute("BEGIN IMMEDIATE")
                    if cancelled():
                        return discard()
                    for task in todo:
                        sig = task[2]
                        save(
                            task,
                            "SUCCESS" if sig in results else "FAILED",
                            results.get(sig),
                        )
                    if todo:
                        if not fresh():
                            db.rollback()
                            receipt = discard(stale=True)
                            receipt["discarded"] = len(todo)
                            if carry is not None and receipt["status"] == "STALE":
                                self._carry_local(carry, live, todo, results)
                            return receipt
                        self.bump()
                changed += len(todo)
                if stop_after is not None and changed >= stop_after:
                    stopped = True
                    break
            with db:
                db.execute("BEGIN IMMEDIATE")
                if cancelled():
                    return discard()
                if not stopped and not retry_failed:
                    before_trim = db.total_changes
                    # Trim obsolete trailing chunks only after walking all source rows.
                    for rid, row in live.items():
                        for f, c in p.fields.items():
                            n = len(slices(row[f] or "", c.chunk))
                            params = (v, rid, f, n)
                            db.execute(
                                "delete from words where rowid in (select rowid from parts where v=? and id=? and field=? and part>=? and kind='lexical')",
                                params,
                            )
                            db.execute(
                                "delete from parts where v=? and id=? and field=? and part>=?",
                                params,
                            )
                    if db.total_changes != before_trim:
                        db.execute("update versions set verified=NULL where v=?", (v,))
                        self.bump()
                latest, pin = self._snapshot()
                lag = pin != snap
                if lag:
                    self._withdraw_explicit(latest)
                status = (
                    "STALE"
                    if lag
                    else "PAUSED"
                    if stopped
                    else "PARTIAL"
                    if incomplete
                    or retry_keys
                    or not inventory_complete(
                        dict(expected_parts),
                        (
                            tuple(r)
                            for r in db.execute(
                                "select field,kind,status,count(*) from parts where v=? group by field,kind,status",
                                (v,),
                            )
                        ),
                    )
                    else "SUCCESS"
                )
                db.execute(
                    "update jobs set status=? where job=? and status!='CANCELLED'",
                    (status, job),
                )
            return dict(self.status(job), computed=changed, reused=cached, calls=calls)

    def _audit_scope(self, rows):
        p = self.p
        expected = {
            k: (r[p.revision], digest(r), r[p.withdrawn]) for k, r in rows.items()
        }
        stored = [
            tuple(r) for r in self.db.execute("select id,rev,hash,blocked from heads")
        ]
        validate_heads(expected, stored)
        verify_derived(self.db)

    def completed_job(self, snap):
        """A prior successful stage cannot stand in for the latest job."""
        v = self.p.index_version
        latest = self.meta("last_job:" + v)
        # In a legacy ledger no unfinished receipt can be ruled out as newer.
        if (
            latest is None
            and self.db.execute(
                "select 1 from jobs where v=? and snap=? and status is not 'SUCCESS' limit 1",
                (v, snap),
            ).fetchone()
        ):
            return False
        row = self.db.execute(
            "select * from jobs where v=? and snap=? and status='SUCCESS' and (? is null or job=?)",
            (v, snap, latest, latest),
        ).fetchone()
        if not row:
            return False
        validate_checkpoint(self.scope, dict(row), digest)
        return True

    def verify(self, promote=False, *, recall=None, all_vectors=False):
        """Verify pinned retrieval examples on a private transaction connection."""
        check(not self.readonly and type(promote) is bool and type(all_vectors) is bool)
        if not self.p.recall_sha256:
            return self._verify(promote, recall, all_vectors)
        from contextlib import closing
        from copy import copy

        check(
            not self.db.in_transaction
            and not self.db.execute("pragma query_only").fetchone()[0]
        )
        # Never expose the provisional active version, even to another thread
        # sharing the original Store. Keep the same principal and guarded file.
        with closing(self.file.connect()) as connection:
            connection.row_factory = sqlite3.Row
            candidate = copy(self)
            candidate.db = connection
            candidate.p = self.p.model_copy(deep=True)
            candidate.encoder = None
            return candidate._verify(promote, recall, all_vectors)

    def _verify(self, promote, recall, all_vectors):
        enforce_recall(
            dict(os.environ),
            vector=any("embed" in c.stages for c in self.p.fields.values()),
            pin=self.p.recall_sha256,
        )
        samples = None
        if self.p.recall_sha256:
            from .field_recall import read_samples

            samples = read_samples(self.p, recall)
        else:
            check(recall is None)
        with self.writer():
            check(not self.db.in_transaction)
            p = self.p
            v = p.index_version
            generation = self._generation(), self.db.total_changes
            live, snap, rows, _ = self.current()
            stored = self.db.execute(
                "select * from versions where v=?", (v,)
            ).fetchone()
            check(
                stored
                and stored["snap"] == snap
                and decode(stored["config"]) == p.model_dump()
            )
            keys = {
                (f, k): stage_key(p, f, k)
                for f, c in p.fields.items()
                for k in c.stages
            }
            check(self.completed_job(snap))
            count = 0
            from .fts_audit import verify_fts
            from .vector_replay import verify_batch

            sampled = set()
            pending = []
            probes = 0
            vectors = 0
            encoder = None

            def flush():
                nonlocal probes, encoder
                if not pending:
                    return
                if encoder is None:
                    encoder = self.encoder or Encoder(p.pipeline, self.assets)
                    self.encoder = encoder
                probes += verify_batch(pending, p.pipeline.dimension, encoder.encode)
                pending.clear()

            read_payload = scan_validator(p)
            for rid, row in live.items():
                for f, c in p.fields.items():
                    for n, (start, core) in enumerate(slices(row[f] or "", c.chunk)):
                        for kind in c.stages:
                            offset, text = stage_piece(
                                c, kind, row[f] or "", start, core
                            )
                            item = self.db.execute(
                                PARTS_WITH_BODY
                                + "where v=? and id=? and field=? and kind=? and part=?",
                                (v, rid, f, kind, n),
                            ).fetchone()
                            sig = signature(
                                self.scope, rid, f, kind, n, keys[f, kind], text
                            )
                            check(
                                item
                                and item["rev"] == row[p.revision]
                                and item["sig"] == sig
                                and agrees_with_source(item, text)
                                and type(item["payload"]) is str
                                and item["checksum"] == digest([sig, item["payload"]])
                            )
                            actual = read_payload(
                                f, kind, item["payload"], offset, text, n
                            )
                            if kind == "embed" and text.strip():
                                vectors += 1
                                if all_vectors or f not in sampled:
                                    sampled.add(f)
                                    pending.append((text, actual))
                                    if not all_vectors or len(pending) == 32:
                                        flush()
                            count += 1
            flush()
            check(probes == (vectors if all_vectors else len(sampled)))
            check(
                self.db.execute(
                    "select count(*) from parts where v=?", (v,)
                ).fetchone()[0]
                == count
            )
            schemas = {f: review_schema(p, f) for f in p.fields}
            for edit in self.db.execute("select * from edits"):
                if edit["id"] in live and edit["field"] in schemas:
                    self.read_amendment(edit, live[edit["id"]], schemas[edit["field"]])
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                check(generation == (self._generation(), self.db.total_changes))
                self._audit_scope(rows)
                # FTS5 also supports external content and different tokenizers.
                # Only our internal trigram table implements this ledger contract.
                schema = self.db.execute(
                    "select sql from main.sqlite_master where name='words' and type='table'"
                ).fetchone()
                check(schema and schema[0] == WORDS_SCHEMA)
                verify_fts(self.db)
                check(self._snapshot()[1] == snap)
                self.db.execute("update versions set verified=? where v=?", (snap, v))
                summary = {}
                if all_vectors:
                    summary.update(vector_scope="all_nonempty_chunks", vector_chunks=vectors)
                if samples:
                    from .field_recall import probe_samples, save_receipt

                    self.db.execute("SAVEPOINT recall_check")
                    self.db.execute(
                        "insert or replace into meta values('active',?)", (v,)
                    )
                    summary["vector_recall"] = probe_samples(self, samples, snap)
                    self.db.execute("ROLLBACK TO recall_check")
                    self.db.execute("RELEASE recall_check")
                    save_receipt(self, snap, summary["vector_recall"])
                    check(self._snapshot()[1] == snap)
                if promote:
                    self.db.execute(
                        "insert or replace into meta values('active',?)", (v,)
                    )
                if promote or (stored["verified"] != snap and self.meta("active") == v):
                    self.bump()
            return {
                **summary,
                "snapshot": snap,
                "parts": count,
                "vector_probes": probes,
                "active": self.meta("active"),
                "verified": True,
                "release_authorized": False,
            }

    def read_amendment(self, edit, row, schema):
        p = self.p
        f = edit["field"]
        check(type(edit["items"]) is str)
        status = check_seal(
            edit["hash"],
            self.scope,
            row[p.key],
            f,
            edit["revision"],
            row[p.revision],
            digest(row[f]),
            schema,
            digest(edit["items"]),
        )
        if status == "STALE":
            return None
        check(status == "CURRENT")
        return validate_claims(
            decode(edit["items"]),
            field=f,
            text=row[f],
            offset=0,
            allowed=p.fields[f].attributes,
        )

    def amend(self, rid, field, items):
        self.amend_batch([{"rid": rid, "field": field, "items": items}])

    def amend_batch(self, data, *, expected=None):
        return self._amend_batch(data, expected=expected)["reviewed"]

    def amend_page(self, packet, *, expected):
        check(type(packet) is dict)
        return self._amend_batch(packet, expected=expected)

    def _amend_batch(self, data, *, expected):
        with self.writer(), self.db:
            rows, snap, _, heads = self.current()
            check(expected is None or expected == snap)
            packet = None
            if type(data) is dict:
                from .field_review import confirm_page, reviewed_changes

                check(expected is not None and self.meta("epoch") is not None)
                packet = data
                data, before = reviewed_changes(self, packet)
            plan = plan_amendments(
                data,
                {rid: r[self.p.revision] for rid, r in rows.items()},
                list(self.p.fields),
            )
            # A pre-index correction must have an owner even if the row is
            # withdrawn or disappears before the first backfill.
            for rid in {entry[0] for entry in plan}:
                row = rows[rid]
                rev = row[self.p.revision]
                if rid not in heads or heads[rid]["rev"] != rev:
                    self.db.execute("delete from verdicts where id=?", (rid,))
                    self.db.execute(
                        "insert or replace into heads values(?,?,?,0)",
                        (rid, rev, digest(row)),
                    )
            for rid, field, _, items in plan:
                self._amend(rows, rid, field, items)
            result = {"reviewed": len(plan)}
            if packet is not None:
                result["continuation"] = confirm_page(self, packet, before)
            check(self.current()[1] == snap)
            return result

    def _amend(self, rows, rid, field, items):
        row = rows[rid]
        text = row[field]
        revision = row[self.p.revision]
        checked = validate_claims(
            items,
            field=field,
            text=text,
            offset=0,
            allowed=self.p.fields[field].attributes,
        )
        payload = pack(checked)
        stamp = seal(
            self.scope,
            rid,
            field,
            revision,
            digest(text),
            review_schema(self.p, field),
            digest(payload),
        )
        self.db.execute(
            """insert into edits values(?,?,?,?,?)
               on conflict(id,field) do update set revision=excluded.revision,
                   hash=excluded.hash,items=excluded.items
               where edits.hash is not excluded.hash or edits.items is not excluded.items
                   or edits.revision is not excluded.revision""",
            (rid, field, revision, stamp, payload),
        )
