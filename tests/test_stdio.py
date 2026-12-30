"""Real MCP client and server over stdio, deterministic model double for transport checks."""

import json, os, sys, threading, tempfile, unittest
from pathlib import Path
from scripts.replay_http import reply as replay_reply
from http.server import BaseHTTPRequestHandler, HTTPServer
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from src.semantic_query.mcp_server import create_server

ROOT = Path(__file__).resolve().parents[1]


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        content = data["messages"][-1]["content"]
        if content.startswith("Context:"):
            doc = json.loads(content.splitlines()[1])
            obj = {
                "record_id": doc["id"],
                "judgments": [
                    {
                        "constraint_id": "c1",
                        "status": "UNKNOWN",
                        "reason": "transport fixture",
                        "evidence": [],
                    }
                ],
            }
        else:
            obj = {"required_constraints": [{"id": "c1", "definition": content}]}
        replay_reply(self, data["model"], json.dumps(obj))


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "src.semantic_query.mcp_server"],
            cwd=str(ROOT),
            env={
                "SQ_DATA_ROOT": str(ROOT / "examples"),
                "SQ_MODEL": "test-double",
                "SQ_CONTEXT_REVIEW": "1",
                "SQ_REVIEW_MODEL": "secondary",
                "SQ_ENDPOINT": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            },
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            names = {x.name for x in (await client.list_tools()).tools}
            self.assertEqual(
                names,
                set(
                    "inspect_scan cancel_scan filter_dataset inspect_dataset ingest_dataset analyze_query semantic_search keyword_search get_record get_context compare_results evaluate_results".split()
                ),
            )

            async def call(name, **kwargs):
                reply = await client.call_tool(name, kwargs)
                self.assertFalse(reply.isError, reply.content)
                return reply.structuredContent

            self.assertTrue(
                (
                    await client.call_tool("ingest_dataset", {"path": "../README.md"})
                ).isError
            )
            d = (await call("ingest_dataset", path="apples.jsonl"))["dataset_id"]
            self.assertEqual((await call("inspect_dataset", dataset_id=d))["count"], 5)
            sizes = (await call("ingest_dataset", path="weights.jsonl"))["dataset_id"]
            filtered = await call(
                "filter_dataset",
                dataset_id=sizes,
                quantity=dict(field="mass", op=">=", value="1", unit="kg"),
                time_range=dict(
                    start="2020-01-01T00:00:00Z", end="2020-01-02T00:00:00Z"
                ),
            )
            self.assertEqual(filtered["selected_ids"], ["at"])
            self.assertTrue(
                (
                    await client.call_tool(
                        "get_record",
                        dict(dataset_id=filtered["dataset_id"], record_id="late"),
                    )
                ).isError
            )
            self.assertTrue(
                (
                    await client.call_tool(
                        "filter_dataset",
                        dict(
                            dataset_id=d,
                            quantity=dict(field="mass", op=">=", value="1", unit="kg"),
                        ),
                    )
                ).isError
            )
            q = await call("analyze_query", query="the fruit is crisp")
            page = await call("semantic_search", dataset_id=d, query=q, limit=2)
            self.assertEqual(page["summary"]["unknown"], 2)
            self.assertFalse(page["summary"]["complete"])
            self.assertEqual(page["execution"], "PARTIAL")
            self.assertEqual(len(page["coverage"]["skipped_ids"]), 3)

            async def reject(offset):
                self.assertTrue(
                    (
                        await client.call_tool(
                            "semantic_search",
                            dict(
                                dataset_id=d,
                                query=page["query"],
                                offset=offset,
                                plan_hash=page["plan_hash"],
                            ),
                        )
                    ).isError
                )

            await reject(3)
            next_page = await call(
                "semantic_search",
                dataset_id=d,
                query=page["query"],
                offset=2,
                plan_hash=page["plan_hash"],
            )
            self.assertEqual(len(next_page["results"]), 3)
            self.assertTrue(
                (
                    await client.call_tool(
                        "semantic_search",
                        dict(dataset_id=d, query=q, offset=2, plan_hash="bad"),
                    )
                ).isError
            )
            self.assertEqual(next_page["execution"], "COMPLETE")
            self.assertEqual(len(next_page["coverage"]["unknown_ids"]), 5)
            self.assertEqual(next_page["coverage"]["matched_ids"], [])
            from scripts.blind import freeze, sha, source_rows

            rows = source_rows(ROOT / "examples", "apples.jsonl")
            frozen = page["query"]
            raw = b"".join((json.dumps(p) + "\n").encode() for p in (page, next_page))

            def collect(body, plan=frozen):
                return freeze(
                    rows,
                    plan,
                    body,
                    tail=next_page["audit_tail"],
                    pages_sha256=sha(body),
                )

            output = collect(raw)
            self.assertEqual(output["predictions"], {r.id: "UNKNOWN" for r in rows})
            self.assertNotIn("Honeycrisp", json.dumps(output))
            with self.assertRaises(ValueError):
                freeze(
                    rows,
                    frozen,
                    raw + b" ",
                    tail=next_page["audit_tail"],
                    pages_sha256=sha(raw),
                )
            with self.assertRaises(ValueError):
                collect(raw, dict(frozen, search_mode="auto"))
            for damaged in (
                raw.splitlines()[0],
                raw.replace(b"Honeycrisp", b"tampered"),
                raw.replace(b'"offset":', b'"offset":4,"offset":'),
            ):
                with self.assertRaises(ValueError):
                    collect(damaged)
            await reject(2)
            record = await call("get_record", dataset_id=d, record_id="orchard")
            self.assertIn("Honeycrisp", record["text"])
            k = await call("keyword_search", dataset_id=d, terms=["crisp"])
            self.assertIn("orchard", k["strict"])
            if k["fts"] is not None:
                self.assertNotIn("orchard", k["fts"])
            self.assertEqual(
                (
                    await call(
                        "compare_results", dataset_id=d, left=["hill"], right=["ridge"]
                    )
                )["both"],
                [],
            )
            self.assertEqual(
                (
                    await call(
                        "evaluate_results",
                        dataset_id=d,
                        gold=["hill"],
                        candidates=["hill"],
                        predicted=[],
                    )
                )["fn"],
                ["hill"],
            )
            logs = (await call("ingest_dataset", path="sample.log"))["dataset_id"]
            ids = (await call("keyword_search", dataset_id=logs, terms=["exhausted"]))[
                "strict"
            ]
            context = await call("get_context", dataset_id=logs, record_id=ids[0])
            self.assertEqual(context["total"], 1)
            self.assertIn("timeout", context["records"][0]["text"])
            advisory = await call(
                "get_context",
                review=True,
                dataset_id=logs,
                record_id=ids[0],
                query={
                    "required_constraints": [
                        {"id": "c1", "definition": "The pool caused the timeout."}
                    ]
                },
            )
            self.assertEqual(advisory["judgment"]["overall_status"], "UNKNOWN")
            self.assertEqual(advisory["review_status"], "REVIEW_REQUIRED")
            self.assertEqual(advisory["support"]["status"], "NOT_EVALUATED")
