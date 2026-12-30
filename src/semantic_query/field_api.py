"""Read-only adapters. Hosts bind an authenticated principal before construction."""

import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import RLock

from .dataset_profile import check, decode, same_snapshot
from .export_projection import project_row
from .export_receipt import seal_export
from .field_expansion import contract, finish, take
from .field_fingerprint import ResultFingerprint
from .field_recall import check_receipt
from .field_search import propose, search
from .outcome_positions import outcome_positions
from .outcome_view import outcome_view
from .query_progress import QueryProgress
from .recall_policy import enforce_recall
from .result_retention import retention_victims
from .scope_proof import digest


class FieldService:
    def __init__(
        self,
        store,
        planner=None,
        *,
        judge_model=None,
        judge_limit=0,
        offline_review=None,
        max_rows=60000,
        max_traces=240000,
    ):
        self.offline_review = offline_review
        self.judge_model = judge_model
        self.judge_limit = judge_limit
        enforce_recall(
            dict(os.environ),
            vector=any("embed" in c.stages for c in store.p.fields.values()),
            pin=store.p.recall_sha256,
        )
        self.store = store
        self.planner = planner
        self.lock = RLock()
        self.jobs = {}
        self.progress = {}
        self.scopes = {}
        self.sizes = {}
        self.pinned = set()
        self.parents = {}
        self.limits = {"max_jobs": 8, "max_rows": max_rows, "max_traces": max_traces}
        retention_victims([], reserve=False, **self.limits)
        self.image = None
        self.profile = digest(store.p.model_dump())
        self.tokens = {}
        self.positions = {}
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.binding = store.scope

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.tokens.clear()
        self.positions.clear()
        self.jobs.clear()
        self.progress.clear()
        self.scopes.clear()
        self.sizes.clear()
        self.pinned.clear()
        self.parents.clear()
        self.image = None

    def _check(self):
        s = self.store
        p = s.p
        check(digest(p.model_dump()) == self.profile)
        check(
            digest(
                [
                    s.principal,
                    p.dataset,
                    p.source,
                    p.table,
                    p.scope,
                    p.key,
                    p.revision,
                    p.withdrawn,
                ]
            )
            == self.binding
        )

    def _expire(self):
        # The executor is serial. Queued jobs have not seen any source rows yet.
        with self.lock:
            for key in list(self.scopes):
                self.forget(key)
            self.image = None

    def _check_recall(self, snapshot):
        # Caller holds the session lock. A failed pin must also revoke siblings
        # even if an operator restores the receipt before their next page.
        if self.store.p.recall_sha256:
            try:
                check_receipt(self.store, snapshot)
            except Exception:  # noqa: BLE001 - fail closed on unreadable receipts
                self._expire()
                raise ValueError("expired result") from None

    def _observe(self, key, version, epoch, snapshot):
        scope = {"index_version": version, "epoch": epoch, "snapshot": snapshot}
        with self.lock:
            check(key in self.jobs)
            self._check_recall(snapshot)
            if any(other != scope for other in self.scopes.values()):
                self._expire()
            self.scopes[key] = scope

        def valid():
            with self.lock:
                check(self.scopes.get(key) is scope)
                self._check()
                self._check_recall(snapshot)

        return valid

    def _bound_rows(self, query_id):
        try:
            self._check()
            scope = self.scopes[query_id]
            if self.store.p.recall_sha256:
                check_receipt(self.store, scope["snapshot"])
            return self._page_rows(scope)
        except Exception:  # noqa: BLE001 - invalidate all readers of this snapshot
            self._expire()
            raise ValueError("expired result") from None

    def _execute(self, key, request, progress):
        progress.advance("PREPARING")
        try:
            self._check()
        except Exception:
            self._expire()
            raise
        req = deepcopy(request)
        check(
            type(req) is dict
            and "plan" in req
            and set(req)
            <= {
                "plan",
                "filters",
                "mode",
                "limit",
                "time_view",
                "lanes",
                "expand_from",
                "trace_routes",
                "timeline",
            }
        )
        intent = digest(req) if type(req["plan"]) is str else None
        expanding = "expand_from" in req
        prior = None
        budget = self.judge_limit
        parent = None
        if expanding:
            parent = req.pop("expand_from")
            binding = contract(req)
            if parent is None:
                check(req.get("mode") == "fast")
            else:
                check(type(parent) is str)
                with self.lock:
                    job = self.jobs.get(parent)
                    check(
                        job
                        and job.done()
                        and not job.cancelled()
                        and job.exception() is None
                    )
                    self._bound_rows(parent)
                    previous = job.result()
                    prior = take(previous, req, binding)
                    if intent is not None:
                        # Only the server's authorized parent supplies the execution tree.
                        req["plan"] = deepcopy(previous["planning"]["plan"])
                        check(digest(req["plan"]) == prior["plan_sha256"])
                    budget = min(budget, prior["remaining"])

        def observe(version, epoch, snapshot):
            valid = self._observe(key, version, epoch, snapshot)
            if parent is not None:
                with self.lock:
                    check(
                        parent in self.scopes
                        and self.scopes[parent] == self.scopes[key]
                    )
            return valid

        def resolve_plan(text):
            # Use the same checks and irreversible cursor expiry as a page read.
            # Do not hold the session lock across the planner call.
            with self.lock:
                self._bound_rows(key)
            try:
                req["plan"] = propose(self.store.p, text, self.planner)
                return req["plan"]
            finally:
                with self.lock:
                    self._bound_rows(key)

        safe = {}
        result = search(
            self.store,
            on_links=safe.update,
            on_scope=observe,
            on_invalid=self._expire,
            resolve_plan=resolve_plan if intent is not None and prior is None else None,
            judge_model=self.judge_model,
            judge_limit=budget,
            offline_review=self.offline_review,
            progress=progress,
            **req,
        )

        if intent is not None:
            # Bind the original request without storing its raw text as a second copy.
            result["planning"] = {
                "schema": "field-intent-v1",
                "request_sha256": intent,
                "execution_sha256": result["query_sha256"],
                "plan": req["plan"],
            }
            result["query_sha256"] = digest(result["planning"])
        if expanding:
            finish(req, result, binding, prior, budget)
        if self.store.p.temporal:
            result["_visible_links"] = safe
        return result

    def _trim(self, reserve, parent=None):
        # Capacity eviction must not remove the input of a continuation between
        # admission and execution. Revocation still invalidates all readers.
        protected = self.pinned.union(self.parents.values())
        if parent is not None:
            protected.add(parent)
        entries = []
        for key, job in self.jobs.items():
            state = "BUSY"
            if job.done():
                state = "PINNED" if key in protected else "DONE"
                if key not in self.sizes:
                    result = (
                        job.result()
                        if not job.cancelled() and job.exception() is None
                        else {}
                    )
                    self.sizes[key] = (
                        result.get("scope", 0),
                        sum(
                            len(item.get("route_evidence", ()))
                            for item in result.get("results", ())
                        )
                        if "route_widths" in result
                        else 0,
                    )
            rows, traces = self.sizes.get(key, (0, 0))
            entries.append({"key": key, "state": state, "rows": rows, "traces": traces})
        for key in retention_victims(entries, reserve=reserve, **self.limits):
            self.forget(key)

    def _completed(self, future):
        with self.lock:
            self.parents.pop(future, None)
            self._trim(False)

    def begin(self, request, size=50, background=False):
        check(type(size) is int and 1 <= size <= 200 and type(background) is bool)
        with self.lock:
            try:
                self._check()
            except Exception:  # noqa: BLE001 - do not expose file or policy details
                self._expire()
                raise ValueError("expired session") from None
            request = deepcopy(request)
            parent = request.get("expand_from") if type(request) is dict else None
            if parent is not None:
                check(type(parent) is str and parent in self.jobs)
            self._trim(True, parent)
            key = secrets.token_hex(20)
            progress = QueryProgress()
            job = self.pool.submit(self._execute, key, request, progress)
            if parent is not None:
                self.parents[job] = parent
            self.jobs[key] = job
            self.progress[key] = progress
            if not background:
                self.pinned.add(key)
            job.add_done_callback(self._completed)
        if background:
            return {"query_id": key, "state": "QUEUED"}
        try:
            try:
                job.result()
            except Exception:  # noqa: BLE001 - hide provider failures from the client
                with self.lock:
                    self.forget(key)
                raise ValueError("query unavailable") from None
            return self.page(key, size=size)
        finally:
            with self.lock:
                self.pinned.discard(key)
                self._trim(False)

    def forget(self, key):
        self.jobs.pop(key, None)
        self.positions.pop(key, None)
        self.progress.pop(key, None)
        self.scopes.pop(key, None)
        self.sizes.pop(key, None)
        self.pinned.discard(key)
        self.tokens = {k: v for k, v in self.tokens.items() if v[0] != key}
        if not self.jobs:
            self.image = None

    def _generation(self):
        s = self.store
        return (
            s.meta("active"),
            s.meta("epoch"),
            s.db.total_changes,
            s.db.execute("pragma data_version").fetchone()[0],
        )

    def _page_rows(self, result):
        # One private decoded snapshot. Always reread the entire source through
        # the stable-file guard, including inode and SQLite sidecar checks.
        s = self.store
        generation = self._generation()
        check(generation[:2] == (result["index_version"], result["epoch"]))
        if self.image is not None:
            previous, pin, stamp, rows = self.image
            if generation == previous and result["snapshot"] == pin:
                check(same_snapshot(s.root, s.p, s.principal, pin, stamp))
                check(self._generation() == generation)
                return rows, pin
            self.image = None
        stamps = []
        rows, pin, _, _ = s.current(on_image=stamps.append)
        check(pin == result["snapshot"] and self._generation() == generation)
        if stamps:
            self.image = (generation, pin, stamps, rows)
        return rows, pin

    def page(
        self, query_id, cursor=None, size=50, export=False, proof_only=False, group=None
    ):
        check(
            type(query_id) is str
            and type(size) is int
            and 1 <= size <= 200
            and (
                group is None
                or (
                    type(group) is str
                    and group
                    in ("MATCH", "CONFLICT", "UNKNOWN", "PENDING", "ERROR", "STALE")
                )
            )
            and type(export) is bool
            and type(proof_only) is bool
            and (not proof_only or (cursor is None and not export))
        )
        with self.lock:
            try:
                self._check()
            except Exception:  # noqa: BLE001 - do not expose file or policy details
                self._expire()
                raise ValueError("expired session") from None
            job = self.jobs.get(query_id)
            check(job)
            if not job.done():
                if query_id in self.scopes:
                    self._bound_rows(query_id)
                return {
                    "query_id": query_id,
                    "state": "RUNNING" if job.running() else "QUEUED",
                    "progress": self.progress[query_id].snapshot(),
                }
            if job.exception():
                self.forget(query_id)
                return {"query_id": query_id, "state": "FAILED"}
            result = job.result()
            rows, snapshot = self._bound_rows(query_id)
            check(all(result[k] == v for k, v in self.scopes[query_id].items()))
            start = 0
            if cursor is not None:
                check(type(cursor) is str and cursor in self.tokens and not export)
                owner, start, lane = self.tokens[cursor]
                check(lane == group)
                check(owner == query_id)
            items = result["results"]
            view = None
            indices = range(len(items))
            if group is not None:
                # The future owns immutable results. Keep only positions under its
                # existing row budget, and discard them with the parent query.
                if query_id not in self.positions:
                    check(digest(result["coverage"]) == result["coverage_sha256"])
                    slots = outcome_positions(items, result["coverage"])
                    check({k: len(v) for k, v in slots.items()} == result["counts"])
                    self.positions[query_id] = slots
                indices = self.positions[query_id][group]
                view = outcome_view(
                    group,
                    result["counts"],
                    scope=result["scope"],
                    complete=result["complete"],
                    mode=result["mode"],
                )
                check(len(indices) == view["count"])
            total = len(indices)
            end = total if export else start + size
            token = None
            if end < total:
                token = digest(
                    [query_id, end, self.binding, snapshot, result["epoch"], group]
                )
            profile = self.store.p

            def project(item):
                return project_row(
                    item,
                    rows[item["id"]],
                    key=profile.key,
                    revision=profile.revision,
                    replaces=profile.temporal.replaces if profile.temporal else None,
                    links=result.get("_visible_links"),
                )

            header = dict(
                {
                    k: deepcopy(v)
                    for k, v in result.items()
                    if k
                    not in ("results", "epoch", "_visible_links", "_window", "coverage")
                },
                query_id=query_id,
                state="DONE",
            )
            if view is not None:
                header["view"] = view
            if proof_only:
                # The same ordered, redacted representation as the normal export.
                # Do not copy the full result or send any rows in this response.
                fingerprint = ResultFingerprint()
                for i in range(0, total, 200):
                    fingerprint.update(
                        [project(items[j]) for j in indices[i : i + 200]]
                    )
                response = seal_export(
                    query_id=query_id,
                    snapshot=snapshot,
                    scope=total,
                    header_sha256=digest(header),
                    rows_sha256=fingerprint.finish(total),
                )
                if view is not None:
                    response = {
                        "schema": "field-view-v1",
                        "state": "DONE",
                        "snapshot": snapshot,
                        "query_id": query_id,
                        "group": group,
                        "scope": result["scope"],
                        "proof": response,
                    }
            else:
                response = dict(
                    header,
                    cursor=token,
                    results=[project(items[j]) for j in indices[start:end]],
                )
                if export and view is None:
                    response["coverage"] = deepcopy(result["coverage"])
            # Copies of a large export can overlap permission or ledger changes.
            self._bound_rows(query_id)
            if not proof_only and token is not None:
                self.tokens[token] = (query_id, end, group)
            return response


def register(server, service):
    @server.tool(structured_output=True)
    def field_search(
        request: dict, size: int = 50, background: bool = False
    ) -> dict[str, object]:
        """Search the host-bound indexed dataset. No file paths or client identity."""
        return service.begin(request, size, background)

    @server.tool(structured_output=True)
    def field_page(
        query_id: str,
        cursor: str | None = None,
        size: int = 50,
        export: bool = False,
        proof_only: bool = False,
        group: str | None = None,
    ) -> dict[str, object]:
        """Poll, page, export or verify. Optional group selects MATCH, CONFLICT, UNKNOWN, ERROR, PENDING or STALE. Use view.count for group length."""
        return service.page(query_id, cursor, size, export, proof_only, group)


def http_app(service, identity):
    from starlette.applications import Starlette
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def route(request):
        headers = {"Cache-Control": "no-store"}
        try:
            actor = identity(request.scope)
        except Exception:  # noqa: BLE001 - sanitize failures at the public boundary
            actor = None
        if type(actor) is not str or actor != service.store.principal:
            return JSONResponse({"error": "denied"}, status_code=403, headers=headers)
        try:
            raw = bytearray()
            async for piece in request.stream():
                check(len(raw) + len(piece) <= 65536)
                raw.extend(piece)
            args = decode(bytes(raw))
            check(type(args) is dict)
            fn = service.begin if request.url.path.endswith("/search") else service.page
            data = await run_in_threadpool(fn, **args)
            return JSONResponse(data, headers=headers)
        except Exception:  # noqa: BLE001 - sanitize failures at the public boundary
            return JSONResponse(
                {"error": "invalid or expired"}, status_code=400, headers=headers
            )

    return Starlette(
        routes=[
            Route("/fields/" + k, route, methods=["POST"]) for k in ("search", "page")
        ]
    )
