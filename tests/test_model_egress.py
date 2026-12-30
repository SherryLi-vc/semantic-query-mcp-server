"""All records, credential markers and local responses are synthetic."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json, os, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from scripts.host_config import config
from scripts.replay_http import reply
from src.semantic_query.adapters.lotus_adapter import LocalModel
from src.semantic_query.planner import analyze
from src.semantic_query.reviewer import review_page
from src.semantic_query.sources.logs import parse_log
from src.semantic_query.variants import with_variants

PLAN = {"required_constraints": [{"id": "c", "definition": "The request timed out."}]}
MARKER = "syntheticValue9"
INPUTS = (
    "X-API-Key: " + MARKER,
    "Cookie: sid=" + MARKER,
    "Set-Cookie: user=" + MARKER + "; HttpOnly",
    "X-Auth-Token=" + MARKER,
    "session_id=" + MARKER,
    "Authorization: custom " + MARKER,
    "db_password=" + MARKER,
    "密码：" + MARKER,
    "ａｐｉ＿ｋｅｙ＝" + MARKER,
    "access%5Ftoken%3D" + MARKER,
    r"embedded {\"password\":\"" + MARKER + r"\"}",
    r"to\u006ben=" + MARKER,
    "se\u200bcret=" + MARKER,
)


class Sink(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(req)
        if req["model"] == "primary" and req["messages"][-1]["content"].startswith(
            "Context:"
        ):
            row = json.loads(req["messages"][-1]["content"].splitlines()[1])
            answer = dict(
                record_id=row["id"],
                judgments=[
                    dict(
                        constraint_id="c",
                        status="MATCH",
                        reason="explicit",
                        evidence=[dict(source_id=row["id"], quote=row["text"])],
                    )
                ],
            )
        else:
            answer = {"c": "entailment"}
        reply(self, req["model"], json.dumps(answer))


class Egress(unittest.IsolatedAsyncioTestCase):
    def start(self):
        sink = HTTPServer(("127.0.0.1", 0), Sink)
        self.addCleanup(sink.server_close)
        self.addCleanup(sink.shutdown)
        sink.requests = []
        threading.Thread(target=sink.serve_forever, daemon=True).start()
        return sink, dict(
            SQ_ENDPOINT=f"http://127.0.0.1:{sink.server_port}/v1/chat/completions",
            SQ_MODEL="primary",
            SQ_REVIEW_MODEL="review",
            SQ_CONTEXT_REVIEW="1",
        )

    async def test_mixed_mcp_scan_and_context(self):
        sink, env = self.start()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log = (
                "2026-03-10T01:00:01Z trace_id=t1 request_id=r1 timed out\n2026-03-10T01:00:02Z trace_id=t1 request_id=r1 "
                + INPUTS[1]
                + "\n"
            )
            (root / "events.log").write_text(log)
            anchor = parse_log(log, "events.log")[0].id
            blocked = {str(i): text for i, text in enumerate(INPUTS)}
            rows = dict(blocked, ok="request timed out with token count = 10")
            (root / "events.jsonl").write_text(
                "".join(json.dumps(dict(id=k, text=v)) + "\n" for k, v in rows.items())
            )
            spec = config(root)["mcpServers"]["semantic-query"]
            spec["env"].update(env)
            async with (
                stdio_client(StdioServerParameters(**spec)) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()

                async def call(name, **args):
                    res = await client.call_tool(name, args)
                    self.assertFalse(res.isError, res.content)
                    return res.structuredContent

                dataset = (await call("ingest_dataset", path="events.jsonl"))[
                    "dataset_id"
                ]
                page = await call(
                    "semantic_search",
                    dataset_id=dataset,
                    query=PLAN,
                    limit=20,
                    review=True,
                )
                self.assertNotIn(MARKER, json.dumps(sink.requests))
                self.assertEqual(
                    [r["model"] for r in sink.requests], ["primary", "review"]
                )
                self.assertEqual(page["execution"], "PARTIAL")
                self.assertEqual(page["coverage"]["failed_ids"], sorted(blocked))
                self.assertEqual(page["coverage"]["matched_ids"], ["ok"])
                self.assertEqual(page["coverage"]["conflicted_ids"], [])
                self.assertEqual(
                    page["support"]["decisions"]["failed_ids"], sorted(blocked)
                )
                self.assertEqual(page["budget"]["spent"], 2)
                logs = (await call("ingest_dataset", path="events.log"))["dataset_id"]
                neighbors = await call("get_context", dataset_id=logs, record_id=anchor)
                self.assertEqual(neighbors["total"], 1)
                for name, args in [
                    ("analyze_query", dict(query=INPUTS[2])),
                    (
                        "get_context",
                        dict(
                            dataset_id=logs, record_id=anchor, query=PLAN, review=True
                        ),
                    ),
                ]:
                    rejected = await client.call_tool(name, args)
                    self.assertTrue(rejected.isError)
                    self.assertNotIn(MARKER, str(rejected.content))
                self.assertEqual(len(sink.requests), 2)

    def test_transport_checks_before_accounting(self):
        sink, env = self.start()
        with patch.dict(os.environ, env, clear=True):
            model = LocalModel()
            model.ticket = Mock()
            for messages in [
                [dict(role="user", content=INPUTS[0])],
                [dict(role="user", content="ok", extra=MARKER)],
                [dict(role="user", content={"text": MARKER})],
            ]:
                with self.subTest(messages=messages), self.assertRaises(ValueError):
                    model.complete(messages)
            model.ticket.consume.assert_not_called()
            self.assertEqual(sink.requests, [])

    def test_review_and_variant_before_serialization(self):
        stub = Mock(model="other")
        result = dict(
            record_id="r",
            execution_status="SUCCESS",
            judgment_model="primary",
            constraint_judgments=[
                dict(
                    constraint_id="c",
                    status="MATCH",
                    evidence=[dict(quote='{"password":"' + MARKER + '"}')],
                )
            ],
        )
        plan = analyze(PLAN)
        review = review_page({"results": [result]}, plan, stub)
        self.assertEqual(review["review_required_ids"], ["r"])
        stub.complete.assert_not_called()
        with self.assertRaises(ValueError):
            with_variants(INPUTS[2], plan, stub)
        stub.complete.assert_not_called()

    def test_encoded_assignments_and_benign_limits(self):
        from src.semantic_query.model_egress import guard_text

        for text in (
            "api%255fkey%253d" + MARKER,
            "token%EF%BC%9D" + MARKER,
            "session-id = " + MARKER,
            "proxy-authorization: " + MARKER,
        ):
            with self.assertRaises(ValueError) as error:
                guard_text(text)
            self.assertNotIn(MARKER, str(error.exception))
        for text in (
            "passwordless",
            "token_count=14",
            "session_id_count=10",
            "API key rotation",
            "Authorization:" + " " * 65000,
        ):
            guard_text(text)

    def test_benign_messages(self):
        sink, env = self.start()
        with patch.dict(os.environ, env, clear=True):
            model = LocalModel()
            text = "cookie recipe, session duration, token count = 10, passwordless login. 密码重置失败。"
            model.complete([dict(role="user", content=text)])
            self.assertEqual(sink.requests[0]["messages"][0]["content"], text)
