"""Race two stdio servers against one persisted cursor and count actual HTTP calls."""

import asyncio
import sys
import tempfile
import threading
import unittest
from contextlib import AsyncExitStack
from test_stdio import (
    ROOT,
    Endpoint,
    ClientSession,
    StdioServerParameters,
    stdio_client,
)
from http.server import ThreadingHTTPServer


class Collision(unittest.IsolatedAsyncioTestCase):
    async def test_resume_and_cancel_while_page_in_flight(self):
        entered, release = threading.Event(), threading.Event()
        requests = []

        class Blocking(Endpoint):
            def do_POST(self):
                requests.append(self.path)
                if len(requests) == 2:
                    entered.set()
                    release.wait(12)
                super().do_POST()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Blocking)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        async with AsyncExitStack() as stack:
            directory = stack.enter_context(tempfile.TemporaryDirectory())
            params = StdioServerParameters(
                command=sys.executable,
                args=["-B", "-m", "src.semantic_query.mcp_server"],
                cwd=str(ROOT),
                env=dict(
                    SQ_STATE_DIR=directory,
                    SQ_DATA_ROOT=str(ROOT / "examples"),
                    SQ_TENANT="alpha",
                    SQ_MODEL="test-double",
                    SQ_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                ),
            )

            async def connect():
                streams = await stack.enter_async_context(stdio_client(params))
                client = await stack.enter_async_context(ClientSession(*streams))
                await client.initialize()
                info = await client.call_tool(
                    "ingest_dataset", {"path": "apples.jsonl"}
                )
                return client, info.structuredContent["dataset_id"]

            a, aid = await connect()
            b, bid = await connect()
            query = {"required_constraints": [dict(id="c1", definition="red")]}
            page = (
                await a.call_tool(
                    "semantic_search", dict(dataset_id=aid, query=query, limit=1)
                )
            ).structuredContent
            args = dict(query=page["query"], offset=1, plan_hash=page["plan_hash"])
            task = asyncio.create_task(
                a.call_tool("semantic_search", dict(args, dataset_id=aid, limit=1))
            )
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 6))
                duplicate = await b.call_tool(
                    "semantic_search", dict(args, dataset_id=bid, limit=1)
                )
                cancel = await b.call_tool("cancel_scan", dict(args, dataset_id=bid))
            finally:
                release.set()
                winner = await task
            self.assertEqual(len(requests), 2)
            self.assertTrue(duplicate.isError and cancel.isError)
            self.assertFalse(winner.isError)
            self.assertEqual(winner.structuredContent["next_offset"], 2)
            self.assertTrue(
                (
                    await b.call_tool(
                        "semantic_search", dict(args, dataset_id=bid, limit=1)
                    )
                ).isError
            )
            args["offset"] = 2
            self.assertFalse(
                (await b.call_tool("cancel_scan", dict(args, dataset_id=bid))).isError
            )
            self.assertEqual(len(requests), 2)
