"""Exercise the real isolated CLI and stdio MCP over local pipes on disposable data."""

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from src.semantic_query.dataset_profile import check, load_profile
from src.semantic_query.scope_proof import digest

from .field_audit import freeze
from .field_client import expand, group_pages
from .field_client import pages as verified_pages
from .host_config import field_config
from .offline_loop import OfflinePolicy

BASE = Path(__file__).resolve().parents[1]
FIX = BASE / "examples/fields"


async def exercise(root, name, app, *, pinned=False, archive_check=False):
    state = root / "private"
    state.mkdir(mode=0o700)
    tables = root / "data"
    tables.mkdir()
    source = tables / (name + ".jsonl")
    source.write_bytes((FIX / "data" / source.name).read_bytes())
    env = {
        "SQ_FIELD_PROFILE": name,
        "SQ_PRINCIPAL": "sample",
        "SQ_PROFILES": str(FIX / "profiles"),
        "SQ_TABLES": str(tables),
        "SQ_INDEX_HOME": str(state),
        "SQ_FIELD_ASSETS": str(Path(os.environ["SQ_HYBRID_ROOT"]).resolve()),
    }
    if pinned:
        profiles = root / "profiles"
        profiles.mkdir()
        sample = (FIX / "probes" / (name + ".recall.json")).read_bytes()
        config = json.loads((FIX / "profiles" / (name + ".json")).read_bytes())
        config["recall_sha256"] = sha256(sample).hexdigest()
        (profiles / (name + ".json")).write_text(json.dumps(config))
        (profiles / (name + ".recall.json")).write_bytes(sample)
        env.update(SQ_PROFILES=str(profiles), SQ_REQUIRE_RECALL="1")
    cfg = field_config(dict(env, SQ_LOCAL_TOKEN="untrusted"))["mcpServers"][
        "semantic-query-fields"
    ]
    check(cfg["env"] == env)
    cfg["args"][2] = str(app / "scripts/field_stdio.py")
    admin_env = dict(
        env,
        HOME=str(root),
        HF_HUB_OFFLINE="1",
        SQ_QDRANT_MODE="memory",
        TRANSFORMERS_OFFLINE="1",
    )

    async def command(*args, body=b"", expected=0):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-B",
            str(app / "scripts/field_admin.py"),
            *args,
            "--profile",
            name,
            cwd=root,
            env=admin_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        data, err = await proc.communicate(body)
        check(proc.returncode == expected)
        if expected == 2:
            check(not data and json.loads(err)["status"] == "REJECTED")
            return None
        return json.loads(data)

    job = await command("backfill", "--sync-report")
    check(job["status"] == "SUCCESS")
    flags = ["--all-vectors"] if pinned else []
    promotion = await command("promote", "--index-version", "v1", *flags)
    if pinned:
        check(promotion["vector_scope"] == "all_nonempty_chunks")
        with closing(sqlite3.connect(state / "scans.sqlite")) as index:
            vector_count = index.execute(
                "select count(*) from parts where v='v1' and kind='embed' "
                "and status='SUCCESS'"
            ).fetchone()[0]
        check(promotion["vector_probes"] == promotion["vector_chunks"] == vector_count > 0)
        check(promotion["vector_recall"]["sha256"] == config["recall_sha256"])
    request = json.loads((FIX / "requests" / (name + ".json")).read_bytes())
    db = state / "scans.sqlite"
    sample = json.loads((FIX / "requests" / (name + "-review.json")).read_bytes())
    change = sample.pop(0)
    criteria = {"field": change["field"], "size": 2}
    if "time_view" in request:
        criteria["time_view"] = request["time_view"]

    async def inspect_claims(params):
        before = sha256(db.read_bytes()).hexdigest()
        page = await command("inspect", "--claims", body=json.dumps(params).encode())
        check(before == sha256(db.read_bytes()).hexdigest())
        check(page.pop("page_sha256") == digest(page))
        return page

    initial = await inspect_claims(criteria)
    first = initial["records"][0]
    check(
        first["rid"] == change["rid"]
        and first["state"] == "PENDING"
        and first["contexts"]
    )
    # Read unmapped text only through the administrator's authorized page.
    full_request = dict(criteria, size=100)
    claims = await inspect_claims(full_request)
    unknown = next(r for r in claims["records"] if r["state"] == "UNMAPPED")
    request_body = {
        "request": full_request,
        "page_sha256": digest(claims),
        "passages": {
            "rid": unknown["rid"],
            "revision": unknown["revision"],
            "width": 4,
            "size": 1,
        },
    }
    stamp = sha256(db.read_bytes()).digest()
    start = 0
    pieces = []
    while True:
        window = await command(
            "inspect", "--claims", body=json.dumps(request_body).encode()
        )
        (item,) = window["passages"]
        check(
            item["start"] == start
            and item["end"] == start + len(item["quote"])
            and 1 <= len(item["quote"]) <= 4
        )
        pieces.append(item["quote"])
        start = item["end"]
        if window["cursor"] is None:
            break
        request_body["passages"]["cursor"] = window["cursor"]
    check(
        start == unknown["characters"]
        and digest("".join(pieces)) == unknown["field_sha256"]
        and len(pieces) == window["total_windows"]
    )
    check(sha256(db.read_bytes()).digest() == stamp)
    # Only the fixture's pre-written human correction is submitted, never proposed claims.
    packet = json.dumps(
        {
            "request": criteria,
            "page_sha256": digest(initial),
            "changes": [dict(change, revision=first["revision"])],
        }
    ).encode()
    args = ("amend", "--snapshot", job["snap"])
    saved = await command(*args, body=packet)
    check(saved["reviewed"] == 1)
    await command(
        "inspect", "--claims", body=json.dumps(request_body).encode(), expected=2
    )
    revisit = saved["continuation"]
    check(revisit["action"] == "REVISIT" and revisit["remaining"] == 1)
    await command(*args, body=packet, expected=2)
    current = await inspect_claims(revisit["request"])
    check(digest(current) == revisit["page_sha256"])
    approved = current["records"][0]
    check(approved["state"] == "APPROVED" and approved["approved"] == change["items"])
    second = current["records"][1]
    edit = next(
        x
        for x in sample
        if x["rid"] == second["rid"] and x["field"] == criteria["field"]
    )
    sample.remove(edit)
    other = json.dumps(
        {
            "request": revisit["request"],
            "page_sha256": digest(current),
            "changes": [dict(edit, revision=second["revision"])],
        }
    ).encode()
    following = (await command(*args, body=other))["continuation"]
    check(following["action"] == "NEXT" and following["remaining"] == 0)
    following_page = await inspect_claims(following["request"])
    check(following_page["start"] == initial["stop"])
    await command(*args, body=json.dumps(sample).encode())
    summary_request = {k: v for k, v in criteria.items() if k != "size"}
    summary = await command(
        "inspect",
        "--claims",
        body=json.dumps(dict(summary_request, summary=True)).encode(),
    )
    check(summary["total"] == initial["scope"] and "records" not in summary)
    stamp = sha256(db.read_bytes()).hexdigest()
    (root / "src").mkdir()
    (root / "src/__init__.py").write_text("raise RuntimeError('wrong checkout')")
    cfg["env"]["PYTHONPATH"] = str(root)
    session = StdioServerParameters(**cfg, cwd=root)
    async with stdio_client(session) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names = sorted(t.name for t in (await client.list_tools()).tools)
        check(names == ["field_page", "field_search"])

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            check(not result.isError)
            return result.structuredContent

        check(
            (
                await client.call_tool(
                    "field_search", {"request": request, "principal": "else"}
                )
            ).isError
        )
        page = await call("field_search", request=request, size=2)
        first_page = page
        q = page["query_id"]
        rows = list(page["results"])
        pages = 1
        while page["cursor"]:
            page = await call("field_page", query_id=q, cursor=page["cursor"], size=2)
            rows.extend(page["results"])
            pages += 1
        full = await call("field_page", query_id=q, export=True)
        freeze(full, plan=request["plan"], dataset=name)
        check(full["complete"] and rows == full["results"] and pages > 1)
        # Reference labels for synthetic examples. No stored model replies.
        labels = json.loads((FIX / "requests" / (name + "-labels.json")).read_bytes())
        check({row["id"]: row["status"] for row in rows} == labels)
        check(set(full["coverage"]["expected_ids"]) == set(labels))
        check(set(full["coverage"]["evaluated_ids"]) == set(labels))
        for status, key in (("MATCH", "matched_ids"), ("CONFLICT", "conflicted_ids"), ("UNKNOWN", "unknown_ids")):
            check(set(full["coverage"][key]) == {i for i, verdict in labels.items() if verdict == status})
        job = await call("field_search", request=request, size=2, background=True)
        for _ in range(500):
            ready = await call("field_page", query_id=job["query_id"], export=True)
            if ready["state"] == "DONE":
                break
            check(ready["state"] in ("QUEUED", "RUNNING"))
            await asyncio.sleep(0.02)
        check(ready["state"] == "DONE" and ready["results"] == rows)

        class Pipe:
            async def call_tool(self, name, kwargs):
                return None, await call(name, **kwargs)

        partitions = {}
        for group in full["counts"]:
            part = await group_pages(Pipe(), full, group, size=1)
            check(
                part["results"]
                == [r for r in rows if (r["status"] or r["execution"]) == group]
            )
            partitions[group] = len(part["results"])
        check(partitions == full["counts"])
        profile = load_profile(Path(env["SQ_PROFILES"]), name)

        # Replay the genuine first response against a different request. A
        # continuation would already retrieve rows from the wrong query.
        class Replay:
            async def call_tool(self, tool, kwargs):
                if tool != "field_search":
                    raise AssertionError("continued mismatched request")
                return None, first_page

        for query, owner in (
            (dict(request, limit=17), env["SQ_PRINCIPAL"]),
            (request, "wrong-owner"),
        ):
            try:
                await verified_pages(
                    Replay(),
                    query,
                    2,
                    profile=profile,
                    expected_principal=owner,
                    paged_export=True,
                )
            except ValueError:
                pass
            else:
                raise AssertionError("accepted mismatched first page")
        history = {}
        if name == "memory":
            query = dict(
                request,
                timeline=True,
                time_view={"mode": "history", "at": 45, "known_at": 45},
            )
            past = await verified_pages(
                Pipe(),
                query,
                2,
                profile=profile,
                expected_principal=env["SQ_PRINCIPAL"],
                paged_export=True,
            )
            check(past["complete"] and past["scope"] == 7)
            history = {
                "history_proof": {
                    "rows": past["scope"],
                    "timeline_sha256": digest(past["timeline"]),
                    "rows_sha256": digest(past["results"]),
                }
            }
        expanded = await expand(
            Pipe(),
            request,
            2,
            start=1,
            ceiling=4,
            complete=True,
            dataset=name,
            profile=profile,
            expected_principal=env["SQ_PRINCIPAL"],
            paged_export=True,
        )
        check(expanded["export"]["results"] == rows and expanded["export"]["complete"])
        check(expanded["export"]["coverage"] == full["coverage"])
        before = source.read_bytes()
        original = [json.loads(line) for line in before.splitlines()]
        original[0].update(rev=2, deleted=True)
        source.write_text("".join(json.dumps(r) + "\n" for r in original))
        check(
            (
                await client.call_tool("field_page", {"query_id": q, "export": True})
            ).isError
        )
        # Restoring identical fixture bytes must not resurrect a sibling handle.
        source.write_bytes(before)
        check(
            (
                await client.call_tool(
                    "field_page", {"query_id": job["query_id"], "export": True}
                )
            ).isError
        )
        new_page = await call("field_search", request=request, size=2)
        check(
            new_page["query_id"] != job["query_id"] and new_page["results"] == rows[:2]
        )
        # Saturate only the lexical route, then explicitly include every scoped row.
        narrow = await expand(
            Pipe(),
            dict(request, lanes=["lexical"]),
            2,
            start=1,
            ceiling=64,
            complete=True,
            adaptive=True,
            dataset=name,
            profile=profile,
            expected_principal=env["SQ_PRINCIPAL"],
            paged_export=True,
        )
        quick = narrow["steps"][-2]
        check(quick["limit"] < 64 and quick["candidate_gaps"]["reason"] == "NO_ROUTE")
        check(
            quick["candidate_gaps"]["complete_only"]
            == narrow["steps"][-1]["expansion"]["added"]
        )
        check(
            narrow["export"]["complete"]
            and narrow["export"]["coverage"] == full["coverage"]
        )
        check(
            (await call("field_page", query_id=new_page["query_id"], size=2))["results"]
            == rows[:2]
        )
    check(sha256(db.read_bytes()).hexdigest() == stamp)
    proof = {}
    async def invoke(action, payload, *options, reject=False):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-B", str(app / "scripts/field_archive.py"), action,
            *options, cwd=root, env=admin_env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate(json.dumps(payload).encode())
        if reject:
            check(proc.returncode == 1 and not out and err.endswith(b"Offline field operation rejected\n"))
            return
        if proc.returncode:
            raise ValueError("archive process failed", action, err[-500:])
        return json.loads(out)

    if archive_check:
        for options in ([], ["--expand", "1", "2", "--finish-complete"]):
            generated = await invoke("query", request, "--page-size", "2", *options)
            archive = generated["archive"]
            check(archive["export"]["results"] == rows)
            check(archive["export"]["coverage"] == full["coverage"])
            check(generated["request_sha256"] == digest(request))
            check(generated["archive_sha256"] == digest(archive))
            body = dict(request=request, archive=archive)
            pins = ["--request-sha256", digest(request), "--archive-sha256", digest(archive)]
            proof = await invoke("audit", body, *pins)
            check(proof["receipt"]["export_sha256"] == digest(archive["export"]))
            check(proof["windows"] == (3 if options else 1))
        await invoke("audit", body, *pins[:-1], "0" * 64, reject=True)
        steps = archive["steps"]
        broken = dict(archive, steps=[dict(steps[0], candidates=False), *steps[1:]])
        await invoke("audit", dict(body, archive=broken), *pins[:-1], digest(broken), reject=True)
        source.write_text("".join(json.dumps(r) + "\n" for r in original))
        await invoke("audit", body, *pins, reject=True)
        source.write_bytes(before)
        check(sha256(db.read_bytes()).hexdigest() == stamp)
        proof = {"archive": {"windows": 3, "rows": len(rows), "sqlite_unchanged": True,
                             "source_change_rejected": True, "invalid_accounting_rejected": True,
                             "wrong_pin_rejected": True}}
    if pinned:
        # Only the disposable database is mutated, after the good reader exits.
        with closing(sqlite3.connect(db)) as connection, connection:
            check(
                connection.execute("delete from meta where k='recall:v1'").rowcount == 1
            )
        child = await asyncio.create_subprocess_exec(
            cfg["command"],
            *cfg["args"],
            cwd=root,
            env=admin_env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await child.communicate()
        check(child.returncode == 2 and not out and b"Field service unavailable" in err)
        if archive_check:
            await invoke("audit", body, *pins, reject=True)
            proof["archive"]["missing_probe_rejected"] = True
        proof = {
            **proof,
            "vector_chunks_replayed": vector_count,
            "vector_recall": promotion["vector_recall"],
            "missing_receipt_rejected": True,
        }
    return {
        **proof,
        **history,
        "tools": names,
        "pages": pages,
        "verified_groups": partitions,
        "first_page_rejected_before_continuation": ["changed_limit", "wrong_owner"],
        "counts": full["counts"],
        "rows_sha256": digest(rows),
        "claim_review": {
            "scope": initial["scope"],
            "page_rows": len(initial["records"]),
            "unmapped_passages": {
                "windows": len(pieces),
                "characters": start,
                "stale_rejected": True,
                "read_only": True,
            },
            "resumed_at": following_page["start"],
            "actions": [revisit["action"], following["action"]],
            "workload": {
                k: summary[k]
                for k in (
                    "counts",
                    "remaining",
                    "approved_claims",
                    "proposals",
                    "reviewed_empty",
                )
            },
            "pending_to_approved": True,
            "stale_page_rejected": True,
            "read_only_inspection": True,
        },
        "sqlite_unchanged": True,
        "background_matches": True,
        "expansion_steps": expanded["steps"],
        "adaptive_lexical": narrow["steps"],
        "paged_expansion_verified": True,
        "foreign_principal_rejected": True,
        "revoked_export_rejected": True,
        "sibling_expired_after_restore": True,
        "fresh_query_after_restore": True,
    }


async def run(app, *, pinned=False, archive_check=False):
    result = {"release_authorized": False}
    for name in ("service", "memory"):
        with tempfile.TemporaryDirectory() as tmp:
            result[name] = await asyncio.wait_for(
                exercise(Path(tmp).resolve(), name, app, pinned=pinned, archive_check=archive_check), 600 if archive_check else 300
            )
    return result


if __name__ == "__main__":
    asyncio.set_event_loop_policy(OfflinePolicy())
    parser = argparse.ArgumentParser()
    parser.add_argument("--pinned", action="store_true")
    parser.add_argument("--archive-check", action="store_true")
    args = parser.parse_args()
    result = asyncio.run(run(BASE, pinned=args.pinned, archive_check=args.archive_check))
    print(json.dumps(result, sort_keys=True, indent=2))
