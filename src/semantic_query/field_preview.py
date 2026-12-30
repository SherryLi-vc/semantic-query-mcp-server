"""Read-only work estimates for one authorized snapshot, before any model is loaded."""

from decimal import Decimal, InvalidOperation
from math import isfinite

from .cold_windows import ColdWindows
from .dataset_profile import check
from .embedding_batch import batches
from .embedding_load import window_load
from .field_pipeline import preview_counter, slices, stage_piece
from .field_workload import workload
from .phrase_gaps import phrase_gaps
from .rule_pressure import rule_pressure
from .stage_manifest import stage_manifest

ATTEMPTS = 3


def parse_rate(text):
    """Reject underflow: a rounded zero would silently turn throttling off."""
    try:
        value = float(text)
        if not isfinite(value) or (not value and not Decimal(text).is_zero()):
            raise ValueError
    except (ValueError, InvalidOperation, OverflowError):
        raise ValueError("invalid rate") from None
    return value


def validate_limits(batch, tokens, rate, stop_after):
    check(
        type(batch) is int
        and 1 <= batch <= 1024
        and type(tokens) is int
        and 1 <= tokens <= 1000000
        and type(rate) in (float, int)
        and isfinite(rate)
        and rate >= 0
        and (not rate or isfinite(1 / rate))
        and (stop_after is None or type(stop_after) is int and stop_after > 0)
    )


def inspect(
    p,
    rows,
    batch=64,
    *,
    tokens=8192,
    stages=("lexical", "embed", "extract"),
    rate=0,
    stop_after=None,
    tokenize=False,
    rules=False,
    assets=None,
):
    validate_limits(batch, tokens, rate, stop_after)
    selected = stage_manifest(stages)
    check(type(tokenize) is bool)
    columns = {
        name: {"stages": spec.stages, "chunks": 0, "oversized": 0}
        for name, spec in p.fields.items()
    }
    empty = {name: 0 for name in columns}
    expanded = {
        name: window_load([])
        for name, spec in p.fields.items()
        if spec.embed_context and "embed" in selected
    }
    windows = ColdWindows(batch, tokens, batches) if tokenize else None
    audits = {}
    if rules:
        check(p.pipeline.extractor == "rules" and "extract" in selected)
        audits = {
            name: dict(occurrences=0, outside_window=0, suppressed_overlap=0,
                       affected_records=0, over_limit_windows=0)
            for name, spec in p.fields.items() if "extract" in spec.stages
        }
        check(bool(audits))
    counter = None
    records = overflow = chunks = 0
    for row in rows.values():
        if row[p.withdrawn]:
            continue
        records += 1
        for name, spec in p.fields.items():
            text = row[name] or ""
            pieces = slices(text, spec.chunk)
            if not text.strip():
                empty[name] += 1
            else:
                chunks += len(pieces)
            stats = columns[name]
            audit = audits.get(name)
            if audit is not None:
                phrases = [term.phrase for term in spec.terms]
                affected = False
                for phrase in phrases:
                    total, outside, suppressed = phrase_gaps(
                        text, phrase, spec.chunk, spec.extract_context
                    )
                    audit["occurrences"] += total
                    audit["outside_window"] += outside
                    audit["suppressed_overlap"] += suppressed
                    affected |= outside + suppressed > 0
            lengths = []
            for start, piece in pieces:
                count = None
                if piece.strip():
                    stats["chunks"] += 1
                    _, window = stage_piece(spec, "extract", text, start, piece)
                    stats["oversized"] += int(len(window.encode()) > tokens)
                    # The extraction cap applies before ownership filtering.
                    if audit is not None and rule_pressure(
                        window, phrases, bool(spec.extract_context)
                    ) > 256:
                        audit["over_limit_windows"] += 1
                        affected = True
                    embedding = piece
                    if name in expanded:
                        _, embedding = stage_piece(spec, "embed", text, start, piece)
                        load = window_load([(len(piece), len(embedding))])
                        for key, value in load.items():
                            if key == "max_input_chars":
                                expanded[name][key] = max(expanded[name][key], value)
                            else:
                                expanded[name][key] += value
                    if tokenize and "embed" in selected and "embed" in spec.stages:
                        if counter is None:
                            counter = preview_counter(p.pipeline, assets)
                        count = counter(p.pipeline.prefix + embedding)
                        if count is None:
                            overflow += 1
                if tokenize:
                    lengths.append(count)
            if audit is not None:
                audit["affected_records"] += int(affected)
            if windows is not None:
                # The executor forms windows before skipping empty/unselected slots.
                for kind in spec.stages:
                    for length in lengths:
                        windows.push(length if kind == "embed" else None)

    limits = workload(columns, selected, p.pipeline.extractor != "rules", ATTEMPTS)
    fields = limits["by_field"]
    for name, detail in fields.items():
        if name in audits:
            detail["rule_preflight"] = audits[name]
        if name in expanded:
            detail["embed_context"] = p.fields[name].embed_context
            detail["embedding_load"] = expanded[name]
        if p.fields[name].extract_context:
            spec = p.fields[name]
            detail["extract_context"] = spec.extract_context
            detail["terms_at_boundary_risk"] = sum(
                len(t.phrase) > spec.extract_context + 1 for t in spec.terms
            )
        detail["empty"] = empty[name]
        detail["nonblank_chunks"] = columns[name]["chunks"]
    totals = {
        stage: sum(detail.get(stage, 0) for detail in fields.values())
        for stage in ("lexical", "embed", "extract")
    }
    cold = None
    if windows is not None:
        cold = windows.finish()
        cold["context_overflow"] = overflow
        check(cold["eligible"] + cold["over_budget"] + overflow == totals["embed"])
        limits["embedding_batches"] = [0, cold["eligible"] * ATTEMPTS]
    return {
        "records": records,
        "fields": records * len(columns),
        "empty": sum(empty.values()),
        "chunks": chunks,
        **totals,
        **limits,
        "dry_run": True,
        "estimate_scope": "one_snapshot_pass",
        "selected": selected,
        "batch_size": batch,
        "max_tokens": tokens,
        "cold_embedding": cold,
        "attempts_per_call": ATTEMPTS,
    }
