"""Inspect wire errors and stderr from the real pinned SDK, with synthetic markers."""

import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError

from scripts.host_config import ROOT, config
from src.semantic_query.mcp_server import create_server

MARKER = "private-fixture-9384"


class Boundary(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_does_not_return_invalid_inputs(self):
        spec = StdioServerParameters(
            **config(ROOT / "examples")["mcpServers"]["semantic-query"]
        )
        with tempfile.TemporaryFile(mode="w+") as log:
            async with (
                stdio_client(spec, errlog=log) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()
                tools = (await client.list_tools()).tools
                dataset = (
                    await client.call_tool("ingest_dataset", {"path": "apples.jsonl"})
                ).structuredContent["dataset_id"]
                calls = [
                    ("inspect_dataset", dict(dataset_id=[MARKER])),
                    ("get_record", dict(dataset_id=dataset, record_id=MARKER)),
                    (
                        "analyze_query",
                        dict(query={"required_constraints": [{"id": MARKER}]}),
                    ),
                    ("filter_dataset", dict(dataset_id=dataset, quantity=MARKER)),
                    (
                        "compare_results",
                        dict(dataset_id=dataset, left=[MARKER], right=[]),
                    ),
                    ("ingest_dataset", dict(path=MARKER + ".txt")),
                    (MARKER, {}),
                ]
                results = [await client.call_tool(name, args) for name, args in calls]
                good = await client.call_tool(
                    "inspect_dataset", dict(dataset_id=dataset)
                )
            log.seek(0)
            self.assertNotIn(MARKER, log.read())
            self.assertFalse(good.isError)
            for r in results:
                self.assertTrue(r.isError)
                self.assertIsNone(r.structuredContent)
                self.assertNotIn(MARKER, str(r.content))
            for t in tools:
                self.assertIs(t.inputSchema.get("additionalProperties"), False)

    async def test_argument_shape_cannot_change_scope(self):
        server = create_server(ROOT / "examples")
        args = {"path": "apples.jsonl", "unrecognized_scope": MARKER}
        for _ in range(9):
            with self.assertRaises(ToolError):
                await server.call_tool("ingest_dataset", args)
        snap = (await server.call_tool("ingest_dataset", {"path": "apples.jsonl"}))[1]
        for name, values in [
            ("inspect_dataset", dict(dataset_id=None)),
            (
                "inspect_dataset",
                dict(dataset_id=snap["dataset_id"], filters={"tenant": MARKER}),
            ),
            ("keyword_search", dict(dataset_id=snap["dataset_id"], terms='["crisp"]')),
            (
                "analyze_query",
                dict(
                    query={"required_constraints": [{"id": "q", "definition": "red"}]},
                    expand_retrieval="false",
                ),
            ),
        ]:
            with self.subTest(name=name), self.assertRaises(ToolError):
                await server.call_tool(name, values)

    async def test_text_query_not_reinterpreted_as_a_plan(self):
        model = Mock()
        model.complete.return_value = (
            '{"required_constraints":[{"id":"c","definition":"literal"}]}'
        )
        server = create_server(ROOT / "examples", lambda: model)
        for text in (
            "null",
            '{"required_constraints":[{"id":"a","definition":"other"}]}',
        ):
            with self.subTest(text=text):
                result = (await server.call_tool("analyze_query", dict(query=text)))[1]
                self.assertEqual(result["required_constraints"][0]["id"], "c")
                self.assertEqual(model.complete.call_args.args[0][-1]["content"], text)

    async def test_handler_failure_cannot_echo_secrets(self):
        server = create_server(
            ROOT / "examples", Mock(side_effect=RuntimeError(MARKER))
        )
        with self.assertRaises(ToolError) as caught:
            await server.call_tool("analyze_query", dict(query="red fruit"))
        self.assertNotIn(MARKER, str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    async def test_direct_validation_error(self):
        with self.assertRaises(ToolError) as caught:
            await create_server(ROOT / "examples").call_tool(
                "get_record", dict(dataset_id="x", record_id=[MARKER])
            )
        self.assertNotIn(MARKER, str(caught.exception))

    def test_invalid_envelope_does_not_echo_to_stdio(self):
        import json, subprocess

        cfg = config(ROOT / "examples")["mcpServers"]["semantic-query"]
        messages = [
            dict(
                jsonrpc="2.0",
                id=1,
                method="initialize",
                params=dict(
                    protocolVersion="2025-06-18",
                    capabilities={},
                    clientInfo=dict(name="tester", version="1"),
                ),
            ),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(
                jsonrpc="2.0",
                id=2,
                method="tools/call",
                params=dict(name="get_record", arguments=MARKER),
            ),
            dict(jsonrpc="2.0", id=3, method="tools/list"),
        ]
        r = subprocess.run(
            [cfg["command"], *cfg["args"]],
            env=cfg["env"],
            input="".join(json.dumps(x) + "\n" for x in messages),
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertNotIn(MARKER, r.stdout + r.stderr)
        reply = {x["id"]: x for x in map(json.loads, r.stdout.splitlines())}
        self.assertEqual(reply[2]["error"]["code"], -32602)
        self.assertIn("SQ_PROTOCOL", r.stderr)

    async def test_error_categories_without_payload(self):
        server = create_server(ROOT / "examples", lambda: Mock())
        for name, values, code in [
            ("analyze_query", dict(query="Cookie: session=" + MARKER), "SQ_PRIVACY"),
            ("inspect_dataset", dict(dataset_id=MARKER), "SQ_DATASET"),
            ("get_record", dict(dataset_id=MARKER, record_id=[MARKER]), "SQ_ARGUMENT"),
        ]:
            with self.assertRaisesRegex(ToolError, "^" + code) as caught:
                await server.call_tool(name, values)
            self.assertNotIn(MARKER, str(caught.exception))
