"""Kill a disposable MCP process after SQLite COMMIT but before the response."""

import asyncio
import sqlite3
import tempfile
import threading
import unittest
import sys
import os
from pathlib import Path
from unittest.mock import patch
from test_stdio import (
    ROOT,
    Endpoint,
    HTTPServer,
    StdioServerParameters,
    stdio_client,
    ClientSession,
)
from test_scoped_search import scoped, Recorder, WEIGHT, PLAN, ToolError

CRASH = """
import os
from src.semantic_query.checkpoint import Checkpoints
from src.semantic_query.mcp_server import create_server
save=Checkpoints.save
def crash(self,key,signature,revision,state):
    result=save(self,key,signature,revision,state)
    if revision and 'inflight' not in state:
        os._exit(74)
    return result
Checkpoints.save=crash
create_server(os.environ['SQ_DATA_ROOT']).run(transport='stdio')
"""


def ack(page):
    return dict(
        offset=page["offset"] + len(page["results"]),
        audit_tail=page["audit_tail"],
        event_tail=page["event_tail"],
    )


class Probe(unittest.IsolatedAsyncioTestCase):
    async def test_lost_response(self):
        calls = []

        class Count(Endpoint):
            def do_POST(self):
                calls.append(1)
                super().do_POST()

        service = HTTPServer(("127.0.0.1", 0), Count)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as state:
            env = dict(
                SQ_TENANT="test",
                SQ_STATE_DIR=state,
                SQ_DATA_ROOT=str(ROOT / "examples"),
                SQ_MODEL="stub",
                SQ_ENDPOINT=f"http://127.0.0.1:{service.server_port}/v1/chat/completions",
            )

            async def invoke(previous=None, crash=False, probe=False):
                params = StdioServerParameters(
                    command=sys.executable,
                    cwd=str(ROOT),
                    args=["-B", "-c", CRASH]
                    if crash
                    else ["-B", "-m", "src.semantic_query.mcp_server"],
                    env=env,
                )
                async with (
                    stdio_client(params) as streams,
                    ClientSession(*streams) as client,
                ):
                    await client.initialize()
                    data = (
                        await client.call_tool(
                            "ingest_dataset", dict(path="apples.jsonl")
                        )
                    ).structuredContent
                    args = dict(
                        dataset_id=data["dataset_id"],
                        query={
                            "required_constraints": [dict(id="c1", definition="red")]
                        },
                    )
                    if previous:
                        args.update(
                            query=previous["query"], plan_hash=previous["plan_hash"]
                        )
                    if probe:
                        return await client.call_tool(
                            "inspect_scan", dict(args, acknowledged=ack(previous))
                        )
                    return await client.call_tool(
                        "semantic_search",
                        dict(
                            args,
                            limit=2,
                            offset=previous["next_offset"] if previous else 0,
                        ),
                    )

            page = (await invoke()).structuredContent
            with self.assertRaises(ExceptionGroup):
                await asyncio.wait_for(invoke(page, crash=True), 20)
            self.assertEqual(len(calls), 4)
            self.assertEqual(
                (await invoke(page, probe=True)).structuredContent,
                {"checkpoint": "GAP"},
            )
            self.assertTrue((await invoke(page)).isError)
            self.assertEqual(len(calls), 4)

    async def test_terminal_and_ownership(self):
        Recorder.seen.clear()
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(
                os.environ, dict(SQ_STATE_DIR=d, SQ_TENANT="owner", SQ_MAX_CALLS="20")
            ),
        ):
            call, data = await scoped(ROOT / "examples", [WEIGHT])
            start = dict(dataset_id=data["dataset_id"], query=PLAN, limit=1)
            first = await call("semantic_search", **start)
            args = dict(
                dataset_id=data["dataset_id"],
                query=first["query"],
                plan_hash=first["plan_hash"],
            )

            def snapshot():
                with sqlite3.connect(Path(d) / "scans.sqlite") as db:
                    return db.execute("SELECT * FROM _checkpoints").fetchall()

            saved = snapshot()
            for change, result in [
                ({}, "READY"),
                ({"event_tail": "1" * 64}, "DIVERGED"),
                ({"offset": 7}, "AHEAD"),
            ]:
                self.assertEqual(
                    await call(
                        "inspect_scan", **args, acknowledged=dict(ack(first), **change)
                    ),
                    dict(checkpoint=result),
                )
            with self.assertRaises(ToolError):
                await call(
                    "inspect_scan", **args, acknowledged=dict(ack(first), offset=True)
                )
            with patch.dict(os.environ, SQ_TENANT="other"):
                other, same = await scoped(ROOT / "examples", [WEIGHT])
                with self.assertRaises(ToolError):
                    await other(
                        "inspect_scan",
                        **dict(args, dataset_id=same["dataset_id"]),
                        acknowledged=ack(first),
                    )
            self.assertEqual(saved, snapshot())
            self.assertEqual(len(Recorder.seen), 1)
            await call("cancel_scan", **args, offset=1)
            self.assertEqual(
                await call("inspect_scan", **args, acknowledged=ack(first)),
                dict(checkpoint="CANCELLED"),
            )
            final = await call("semantic_search", **dict(start, limit=20))
            args.update(plan_hash=final["plan_hash"])
            self.assertEqual(
                await call("inspect_scan", **args, acknowledged=ack(final)),
                dict(checkpoint="CLOSED"),
            )
            self.assertEqual(
                await call("inspect_scan", **args, acknowledged=ack(first)),
                dict(checkpoint="GAP"),
            )
            with self.assertRaises(ToolError):
                await call("semantic_search", **args, offset=1)
