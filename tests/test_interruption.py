"""Crash a disposable stdio server after a real loopback response, before page commit."""

import asyncio, os, sys, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
from test_stdio import (
    Endpoint,
    HTTPServer,
    StdioServerParameters,
    stdio_client,
    ClientSession,
    ROOT,
)
from src.semantic_query.mcp_server import create_server

CRASH = """
import os
from src.semantic_query.mcp_server import LocalModel,create_server
class StopAfterResponse(LocalModel):
    def complete(self,messages):
        super().complete(messages)
        os._exit(73)
create_server(os.environ["SQ_DATA_ROOT"],StopAfterResponse).run(transport="stdio")
"""


class Interruption(unittest.IsolatedAsyncioTestCase):
    async def test_crash_no_automatic_retry(self):
        calls = []

        class Counting(Endpoint):
            def do_POST(self):
                calls.append(1)
                super().do_POST()

        service = HTTPServer(("127.0.0.1", 0), Counting)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as state:
            env = dict(
                SQ_TENANT="scope",
                SQ_STATE_DIR=state,
                SQ_DATA_ROOT=str(ROOT / "examples"),
                SQ_MODEL="test-double",
                SQ_ENDPOINT=f"http://127.0.0.1:{service.server_port}/v1/chat/completions",
                SQ_MAX_CALLS="10",
                SQ_BUDGET_WINDOW="pilot",
                SQ_TENANT_MAX_CALLS="9",
            )

            async def page(
                previous=None, *, crash=False, overrides=None, limit=2, inspect=False
            ):
                params = StdioServerParameters(
                    command=sys.executable,
                    args=["-B", "-c", CRASH]
                    if crash
                    else ["-B", "-m", "src.semantic_query.mcp_server"],
                    cwd=str(ROOT),
                    env={**env, **(overrides or {})},
                )
                async with (
                    stdio_client(params) as streams,
                    ClientSession(*streams) as client,
                ):
                    await client.initialize()
                    snap = (
                        await client.call_tool(
                            "ingest_dataset", {"path": "apples.jsonl"}
                        )
                    ).structuredContent
                    args = dict(
                        dataset_id=snap["dataset_id"],
                        query={
                            "required_constraints": [dict(id="c1", definition="red")]
                        },
                        limit=limit,
                    )
                    if previous:
                        args.update(
                            query=previous["query"],
                            plan_hash=previous["plan_hash"],
                            offset=previous["next_offset"],
                        )
                    if inspect:
                        return await client.call_tool(
                            "inspect_scan",
                            dict(
                                dataset_id=args["dataset_id"],
                                query=args["query"],
                                plan_hash=args["plan_hash"],
                                acknowledged=dict(
                                    offset=args["offset"],
                                    audit_tail=previous["audit_tail"],
                                    event_tail=previous["event_tail"],
                                ),
                            ),
                        )
                    return await client.call_tool("semantic_search", args)

            first = (await page()).structuredContent
            self.assertEqual(first["next_offset"], 2)
            self.assertEqual(len(calls), 2)
            with self.assertRaises(ExceptionGroup):
                await asyncio.wait_for(page(first, crash=True), 15)
            self.assertEqual(len(calls), 3)
            stopped = (await page(first)).structuredContent
            self.assertEqual(stopped["execution"], "PARTIAL")
            self.assertEqual(stopped["reason"], "INTERRUPTED_PAGE")
            self.assertEqual(stopped["next_offset"], 2)
            self.assertEqual(stopped["coverage"], first["coverage"])
            self.assertEqual(
                stopped["budget"]["tenant_budget"],
                dict(cap=9, spent=2, reserved=2, available=5),
            )
            self.assertEqual(stopped["results"], [])
            wrong = (
                await page(first, overrides={"SQ_RETRY_INTERRUPTED": "invalid"})
            ).structuredContent
            self.assertEqual(
                wrong["interrupted_attempt"], stopped["interrupted_attempt"]
            )
            self.assertTrue(
                (await page(first, overrides={"SQ_BUDGET_WINDOW": "other"})).isError
            )
            self.assertEqual(len(calls), 3)
            retry = {"SQ_RETRY_INTERRUPTED": stopped["interrupted_attempt"]}
            self.assertEqual(
                (await page(first, overrides=retry, inspect=True)).structuredContent,
                {"checkpoint": "INTERRUPTED"},
            )
            self.assertEqual(len(calls), 3)
            with self.assertRaises(ExceptionGroup):
                await asyncio.wait_for(page(first, crash=True, overrides=retry), 15)
            second_stop = (await page(first, overrides=retry)).structuredContent
            self.assertEqual(second_stop["reason"], "INTERRUPTED_PAGE")
            self.assertNotEqual(
                second_stop["interrupted_attempt"], stopped["interrupted_attempt"]
            )
            self.assertEqual(len(calls), 4)
            final = (
                await page(
                    first,
                    limit=5,
                    overrides={
                        "SQ_RETRY_INTERRUPTED": second_stop["interrupted_attempt"]
                    },
                )
            ).structuredContent
            self.assertTrue(final["coverage"]["complete"])
            from scripts.audit_pages import audit_against_source, source_rows

            audit = audit_against_source(
                source_rows(ROOT / "examples", "apples.jsonl"),
                first["query"],
                [first, final],
                final["audit_tail"],
            )
            self.assertEqual(audit["evaluated"], 5)
            self.assertTrue(audit["complete"])
            self.assertEqual(
                final["budget"]["tenant_budget"],
                dict(cap=9, spent=5, reserved=4, available=0),
            )
            self.assertEqual(len(calls), 7)
            self.assertTrue((await page(first)).isError)
            empty = (await page()).structuredContent
            self.assertEqual(empty["reason"], "CALL_BUDGET")
            self.assertIsNone(empty["plan_hash"])
            self.assertFalse(empty["persistent"])
            self.assertEqual(empty["budget"]["available"], 0)
            self.assertEqual(len(calls), 7)
            self.assertNotIn(b"Honeycrisp", (Path(state) / "scans.sqlite").read_bytes())

    def test_bad_quota_config(self):
        for env in (
            dict(SQ_BUDGET_WINDOW="weekly"),
            dict(SQ_TENANT_MAX_CALLS="1"),
            dict(SQ_TENANT_MAX_CALLS="1", SQ_BUDGET_WINDOW="pilot"),
        ):
            with patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
                create_server(ROOT / "examples")

    def test_simultaneous_processes(self):
        import subprocess
        from concurrent.futures import ThreadPoolExecutor
        from src.semantic_query.resume import Sessions
        from src.semantic_query.budget import CallBudget

        child = """
import sys
from pathlib import Path
from src.semantic_query.resume import Sessions
from src.semantic_query.budget import CallBudget
budget = Sessions(Path("examples").resolve()).configure_budget(CallBudget(10))
print("ready",flush=True)
input()
try:
    with budget.reserve(2) as ticket:
        ticket.consume()
        ticket.consume()
    print("used",flush=True)
except ValueError:
    print("rejected",flush=True)
"""
        with (
            tempfile.TemporaryDirectory() as state,
            patch.dict(
                os.environ,
                dict(
                    SQ_STATE_DIR=state,
                    SQ_TENANT="joint",
                    SQ_TENANT_MAX_CALLS="3",
                    SQ_BUDGET_WINDOW="release",
                ),
            ),
        ):

            def configured():
                return Sessions(ROOT / "examples").configure_budget(CallBudget(10))

            budget = configured()
            with (
                subprocess.Popen(
                    [sys.executable, "-B", "-c", child],
                    cwd=ROOT,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                ) as first,
                subprocess.Popen(
                    [sys.executable, "-B", "-c", child],
                    cwd=ROOT,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                ) as second,
            ):
                children = [first, second]
                try:
                    for c in children:
                        self.assertEqual(c.stdout.readline().strip(), "ready")
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        results = list(
                            pool.map(
                                lambda c: c.communicate("go\n", timeout=10)[0].strip(),
                                children,
                            )
                        )
                    self.assertEqual(sorted(results), ["rejected", "used"])
                    self.assertEqual([c.returncode for c in children], [0, 0])
                finally:
                    for c in children:
                        if c.poll() is None:
                            c.kill()
            self.assertEqual(
                budget.snapshot()["tenant_budget"],
                dict(cap=3, spent=2, reserved=0, available=1),
            )
            with patch.dict(os.environ, {"SQ_TENANT": "other"}):
                self.assertEqual(configured().snapshot()["available"], 3)
            with (
                patch.dict(os.environ, {"SQ_TENANT_MAX_CALLS": "4"}),
                self.assertRaises(ValueError),
            ):
                configured()

    async def test_planning_and_failed_request_debit(self):
        calls = []

        class Flaky(Endpoint):
            def do_POST(self):
                calls.append(1)
                if len(calls) == 2:
                    self.send_error(503)
                else:
                    super().do_POST()

        service = HTTPServer(("127.0.0.1", 0), Flaky)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        with (
            tempfile.TemporaryDirectory() as state,
            patch.dict(
                os.environ,
                dict(
                    SQ_TENANT="shared",
                    SQ_STATE_DIR=state,
                    SQ_MODEL="test-double",
                    SQ_ENDPOINT=f"http://127.0.0.1:{service.server_port}/v1/chat/completions",
                    SQ_MAX_CALLS="5",
                    SQ_BUDGET_WINDOW="bounded",
                    SQ_TENANT_MAX_CALLS="2",
                ),
                clear=True,
            ),
        ):
            first = create_server(ROOT / "examples")
            plan = (await first.call_tool("analyze_query", {"query": "red"}))[1]
            self.assertEqual(len(calls), 1)
            second = create_server(ROOT / "examples")
            snap = (await second.call_tool("ingest_dataset", {"path": "apples.jsonl"}))[
                1
            ]
            page = (
                await second.call_tool(
                    "semantic_search",
                    dict(dataset_id=snap["dataset_id"], query=plan, limit=5),
                )
            )[1]
            self.assertEqual(len(calls), 2)
            self.assertEqual(page["reason"], "CALL_BUDGET")
            self.assertEqual(
                page["budget"]["tenant_budget"],
                dict(cap=2, spent=2, reserved=0, available=0),
            )
            self.assertEqual(page["results"][0]["execution_status"], "ERROR")
            self.assertIsNone(page["results"][0]["overall_status"])
            self.assertFalse(page["coverage"]["conflicted_ids"])
            snap = (await first.call_tool("ingest_dataset", {"path": "apples.jsonl"}))[
                1
            ]
            empty = (
                await first.call_tool(
                    "semantic_search", dict(dataset_id=snap["dataset_id"], query=plan)
                )
            )[1]
            self.assertEqual(empty["reason"], "CALL_BUDGET")
            self.assertFalse(empty["results"])
            self.assertEqual(len(calls), 2)
