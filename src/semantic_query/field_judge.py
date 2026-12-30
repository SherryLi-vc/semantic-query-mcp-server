"""Explicit host-approved semantic review. No provider is selected by the caller."""

import json

from .adapters.lotus_adapter import PROMPT_VERSION, map_records
from .attempt_marker import decode_marker, encode_marker
from .attempt_order import select_attempts
from .dataset_profile import check, decode
from .engine import run_page
from .evidence import validate_evidence
from .field_proposal import proposal_spans
from .field_store import pack
from .review_claim import claim_review
from .runtime_source import RUNTIME_SOURCE_SHA256
from .scope_proof import digest
from .sources.records import Record


def checked_proposal(proposal, profile, row, pred, *, model=None):
    """Only return source-verified decisions. A malformed claim is an execution error."""
    try:
        field = pred["field"]
        spans = proposal_spans(
            proposal,
            field=field,
            rid=row[profile.key],
            revision=row[profile.revision],
            model=model,
            prompt=PROMPT_VERSION if model is not None else None,
        )
        validate_evidence(proposal[0], spans, {field: row[field]})
        return [proposal[0], [dict(item) for item in proposal[1]]]
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
        return ["ERROR", []]


def identity(store, row, pred, model):
    p = store.p
    field = pred["field"]
    rid = row[p.key]
    text = row[field]
    definition = json.dumps(
        {"condition": pred, "role": p.fields[field].role},
        ensure_ascii=False,
        sort_keys=True,
    )
    key = digest(
        [
            store.scope,
            p.model_dump(),
            rid,
            row[p.revision],
            field,
            text,
            definition,
            model.model,
            PROMPT_VERSION,
            RUNTIME_SOURCE_SHA256,
        ]
    )
    return definition, key


def history(store, rid, key):
    # Markers use a separate key namespace, never a semantic verdict.
    rows = store.db.execute(
        "select id,k,payload,checksum from verdicts where k in (?,?)",
        (key, "failure:" + key),
    ).fetchall()
    if not rows:
        return None, 0
    check(len(rows) == 1 and rows[0][0] == rid)
    row = tuple(rows[0])
    if row[1] == key:
        return row[2:], 0
    return None, decode_marker(row, owner=rid, key=key)


def schedule(store, model, budget, eligible):
    """Fast path retains lazy cache reads when no previous failure exists."""
    if (
        not budget
        or not store.db.execute(
            "select 1 from verdicts where k glob 'failure:*' limit 1"
        ).fetchone()
    ):
        return None
    tasks = []
    counts = []
    fresh = 0
    for row, pred in eligible:
        rid = row[store.p.key]
        _, key = identity(store, row, pred, model)
        try:
            old, failures = history(store, rid, key)
        except ValueError:
            continue  # The final read reports corrupt state as ERROR.
        if old is not None:
            continue
        tasks.append((rid, pred["id"]))
        counts.append(failures)
        fresh += failures == 0
        if fresh == budget:
            break
    return {tasks[i] for i in select_attempts(counts, budget=budget)}


def judge(store, row, pred, model, budget, authorize, usage):
    """Reserve only a cache miss. Never hold a SQLite transaction over a call."""
    p = store.p
    rid = row[p.key]
    definition, key = identity(store, row, pred, model)

    def lookup():
        try:
            old, failures = history(store, rid, key)
        except ValueError:
            usage["cache_invalid"] += 1
            return ["ERROR", []], 0
        if old is not None:
            value = cached_proposal(old, key, p, row, pred, model)
            usage["cache_invalid" if value[0] == "ERROR" else "cache_hit"] += 1
            return value, 0
        return None, failures

    value, failures = lookup()
    if value is not None:
        return value
    if not budget[0]:
        usage["prior_failure" if failures else "deferred"] += 1
        return ["ERROR", []] if failures else None

    check(not store.readonly)
    store.file.check()
    with claim_review(store.file.folder, key) as acquired:
        # A peer may have committed between the first read and this claim.
        store.file.check()
        value, current = lookup()
        if value is not None:
            return value
        if not acquired:
            usage["busy"] += 1
            return ["ERROR", []] if current else None
        if current > failures:
            # A concurrent failure already consumed this retry opportunity.
            usage["prior_failure"] += 1
            return ["ERROR", []]
        return _call(store, row, pred, model, budget, authorize, usage, definition, key)


def infer(rid, text, field, definition, model):
    """Execute the same validated LOTUS page for live and disconnected review."""
    query = {
        "required_constraints": [{"id": "condition", "definition": definition}],
        "search_mode": "exhaustive",
    }
    return run_page(
        [Record(rid, text, field)],
        query,
        lambda batch, q: map_records(batch, q, model),
        model=model.model,
        prompt_version=PROMPT_VERSION,
    )["results"][0]


def _call(store, row, pred, model, budget, authorize, usage, definition, key):
    p = store.p
    field = pred["field"]
    rid = row[p.key]
    text = row[field]
    authorize()
    budget[0] -= 1
    try:
        result = infer(rid, text, field, definition, model)
    finally:
        authorize()
    decision = proposal(result, p, row, pred, model)
    usage["called_error" if decision[0] == "ERROR" else "called_ok"] += 1
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        authorize()
        try:
            prior, count = history(store, rid, key)
        except ValueError:
            return ["ERROR", []]
        if prior is not None:
            # A competing writer committed first. Never emit a different verdict.
            return cached_proposal(prior, key, p, row, pred, model)
        if decision[0] == "ERROR":
            marker = encode_marker(rid, key, min(count + 1, 2**63 - 1))
            store.db.execute("insert or replace into verdicts values(?,?,?,?)", marker)
        else:
            payload = pack(decision)
            store.db.execute("delete from verdicts where k=?", ("failure:" + key,))
            store.db.execute(
                "insert into verdicts values(?,?,?,?)",
                (rid, key, payload, digest([key, payload])),
            )
    return decision


def proposal(result, p, row, pred, model):
    field = pred["field"]
    if result["execution_status"] != "SUCCESS":
        return ["ERROR", []]
    evidence = [
        dict(
            e,
            model=model.model,
            prompt=PROMPT_VERSION,
            field=field,
            revision=row[p.revision],
            review="MODEL_ONLY",
        )
        for e in result["evidence"]
    ]
    decision = checked_proposal(
        [result["overall_status"], evidence], p, row, pred, model=model.model
    )
    return decision


def cached_proposal(old, key, p, row, pred, model):
    try:
        check(type(old[0]) is str and old[1] == digest([key, old[0]]))
        cached = decode(old[0])
    except (ValueError, TypeError, RecursionError, OverflowError):
        return ["ERROR", []]
    return checked_proposal(cached, p, row, pred, model=model.model)
