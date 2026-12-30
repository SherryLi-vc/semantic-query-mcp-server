import unittest, threading, tempfile, sys, os, json
from pathlib import Path
from test_stdio import (
    ROOT,
    Endpoint,
    HTTPServer,
    StdioServerParameters,
    stdio_client,
    ClientSession,
)
from src.semantic_query.planner import analyze
from src.semantic_query.adapters.lotus_adapter import map_records
from src.semantic_query.sources.records import Record
from unittest.mock import Mock


class Boundaries(unittest.TestCase):
    def test_no_secret_request(self):
        model = Mock()
        with self.assertRaises(ValueError):
            analyze("password=DemoOnlyValue123", model)
        model.complete.assert_not_called()
        query = analyze(
            {"required_constraints": [{"id": "r", "definition": "something"}]}
        )
        out = map_records(
            [Record("x", "Authorization: Bearer TESTTOKEN123", "log")], query, model
        )
        self.assertEqual(json.loads(out[0])["judgments"], [])
        model.assert_not_called()

    def test_invalid_repair_bound(self):
        m = Mock()
        m.complete.return_value = "not json"
        with self.assertRaises(ValueError):
            analyze("red fruit", m)
        self.assertEqual(m.complete.call_count, 2)
        m.complete.side_effect = [
            "{",
            json.dumps(
                {"required_constraints": [{"id": "c1", "definition": "red fruit"}]}
            ),
        ]
        self.assertEqual(analyze("red fruit", m)["logical_expression"], {"and": ["c1"]})


class Restart(unittest.IsolatedAsyncioTestCase):
    async def test_reopen_tenant_and_once(self):
        server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as directory:

            async def page(tenant, continuation=None):
                env = dict(
                    SQ_DATA_ROOT=str(ROOT / "examples"),
                    SQ_TENANT=tenant,
                    SQ_STATE_DIR=directory,
                    SQ_MODEL="test-double",
                    SQ_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                )
                params = StdioServerParameters(
                    command=sys.executable,
                    args=["-B", "-m", "src.semantic_query.mcp_server"],
                    cwd=str(ROOT),
                    env=env,
                )
                async with (
                    stdio_client(params) as streams,
                    ClientSession(*streams) as client,
                ):
                    await client.initialize()
                    data = (
                        await client.call_tool(
                            "ingest_dataset", {"path": "apples.jsonl"}
                        )
                    ).structuredContent
                    args = dict(
                        dataset_id=data["dataset_id"],
                        query={
                            "required_constraints": [dict(id="c1", definition="red")]
                        },
                        limit=3,
                    )
                    if continuation:
                        args.update(
                            offset=continuation["next_offset"],
                            plan_hash=continuation["plan_hash"],
                        )
                    return await client.call_tool("semantic_search", args)

            first = (await page("a")).structuredContent
            self.assertTrue(first["persistent"])
            self.assertTrue((await page("b", first)).isError)
            last = (await page("a", first)).structuredContent
            self.assertTrue(last["coverage"]["complete"])
            self.assertEqual(len(last["coverage"]["unknown_ids"]), 5)
            self.assertTrue((await page("a", first)).isError)
            self.assertNotIn(
                b"Honeycrisp", (Path(directory) / "scans.sqlite").read_bytes()
            )
