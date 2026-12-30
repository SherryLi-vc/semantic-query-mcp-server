"""Real local sockets, synthetic responses. A continuously active stream must still expire."""

import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch, MagicMock
from src.semantic_query.adapters import deadline

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from scripts.host_config import config
from scripts.audit_pages import check_pages
from src.semantic_query.adapters.lotus_adapter import LocalModel

PLAN = {"required_constraints": [{"id": "c", "definition": "ripe fruit"}]}


class SlowEndpoint(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.close_connection = True
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        content = req["messages"][-1]["content"]
        if content.startswith("Context:"):
            rid = json.loads(content.splitlines()[1])["id"]
            answer = dict(
                record_id=rid,
                judgments=[
                    dict(
                        constraint_id="c", status="UNKNOWN", reason="test", evidence=[]
                    )
                ],
            )
        else:
            rid = content
            answer = PLAN
        self.server.calls.append(rid)
        choice = dict(
            index=0,
            finish_reason="stop",
            message=dict(role="assistant", content=json.dumps(answer)),
        )
        body = json.dumps(dict(model=req["model"], choices=[choice])).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Connection", "close")
            if rid == "headers":
                self.flush_headers()
                for _ in range(40):
                    self.wfile.write(b"X-Progress: yes\r\n")
                    time.sleep(0.04)
            if rid == "chunked":
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for _ in range(40):
                    self.wfile.write(b"1\r\n \r\n")
                    time.sleep(0.04)
                self.wfile.write(b"%x\r\n" % len(body) + body + b"\r\n0\r\n\r\n")
                return
            if rid != "close":
                self.send_header(
                    "Content-Length", str(len(body) + (40 if rid == "fixed" else 0))
                )
            self.end_headers()
            self.wfile.write(body)
            if rid in ("fixed", "close"):
                # Even a complete-looking JSON prefix is not a successful response.
                for _ in range(40):
                    self.wfile.write(b" ")
                    time.sleep(0.04)
        except OSError:
            self.server.disconnected.set()


class Deadlines(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowEndpoint)
        server.calls = []
        server.disconnected = threading.Event()
        self.server = server
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        ).start()
        self.env = dict(
            SQ_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            SQ_MODEL="fixture",
            SQ_MODEL_TIMEOUT_MS="250",
        )

    async def test_stream_expiry_and_following_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            slow = ["headers", "fixed", "chunked", "close"]
            ids = slow + ["healthy"]
            (root / "fruit.jsonl").write_text(
                "".join(json.dumps(dict(id=k, text="fruit")) + "\n" for k in ids)
            )
            spec = config(root)["mcpServers"]["semantic-query"]
            spec["env"].update(self.env, SQ_MAX_CALLS="5")
            async with (
                stdio_client(StdioServerParameters(**spec)) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()

                async def call(name, **args):
                    reply = await client.call_tool(name, args)
                    self.assertFalse(reply.isError, reply.content)
                    return reply.structuredContent

                dataset = (await call("ingest_dataset", path="fruit.jsonl"))[
                    "dataset_id"
                ]
                started = time.monotonic()
                first = await call(
                    "semantic_search", dataset_id=dataset, query=PLAN, limit=3
                )
                last = await call(
                    "semantic_search",
                    dataset_id=dataset,
                    query=first["query"],
                    offset=first["next_offset"],
                    plan_hash=first["plan_hash"],
                    limit=2,
                )
                self.assertEqual(last["coverage"]["failed_ids"], sorted(slow))
                self.assertLess(time.monotonic() - started, 4)
                self.assertEqual(last["coverage"]["unknown_ids"], ["healthy"])
                self.assertEqual(last["execution"], "PARTIAL")
                self.assertEqual(last["budget"]["spent"], 5)
                self.assertEqual(last["budget"]["reserved"], 0)
                self.assertEqual(self.server.calls, ids)
                self.assertEqual(
                    check_pages([first, last], last["audit_tail"]),
                    dict(pages=2, expected=5, evaluated=1, failed=4, complete=False),
                )

    def test_direct_timeout(self):
        with patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(TimeoutError):
                LocalModel().complete([dict(role="user", content="close")])
            self.assertEqual(self.server.calls, ["close"])
            self.assertTrue(self.server.disconnected.wait(timeout=1))
            self.assertEqual(
                json.loads(LocalModel().complete([dict(role="user", content="fast")])),
                PLAN,
            )

    def test_limits(self):
        for bad in ("", "0", "-1", "150001", "2.5", "NaN", " 50", "５０", "1" * 1000):
            with (
                self.subTest(bad=bad),
                patch.dict(
                    os.environ, dict(self.env, SQ_MODEL_TIMEOUT_MS=bad), clear=True
                ),
                self.assertRaises(ValueError),
            ):
                LocalModel()
        self.assertEqual(self.server.calls, [])


class DeadlineLifecycle(unittest.TestCase):
    def test_connect_and_alarm_share_deadline(self):
        conn = MagicMock()
        with (
            patch.object(deadline, "monotonic", side_effect=[10, 11, 12, 13]),
            patch.object(deadline, "Timer") as timer,
        ):
            with deadline.exchange(conn, 5):
                timer.return_value.start.assert_called_once()
            self.assertEqual(timer.call_args.args[0], 4)
            timer.return_value.cancel.assert_called_once()
            timer.return_value.join.assert_called_once()
            conn.close.assert_called_once()
            conn.sock.dup.return_value.__exit__.assert_called_once()

    def test_expired_before_send(self):
        for times in ([0, 5, 6], [0, 1, 5, 6]):
            conn = MagicMock()
            with (
                patch.object(deadline, "monotonic", side_effect=times),
                patch.object(deadline, "Timer"),
                self.assertRaises(TimeoutError),
            ):
                with deadline.exchange(conn, 5):
                    self.fail("request should not be sent")
            conn.close.assert_called_once()

    def test_late_eof_and_error(self):
        for error in (None, ConnectionResetError("private detail")):
            conn = MagicMock()
            with (
                patch.object(deadline, "monotonic", side_effect=[0, 1, 2, 5, 6]),
                patch.object(deadline, "Timer") as timer,
                self.assertRaisesRegex(TimeoutError, "^local model deadline exceeded$"),
            ):
                with deadline.exchange(conn, 5):
                    if error:
                        raise error
            timer.return_value.join.assert_called_once()
            conn.close.assert_called_once()

    def test_early_failure_preserved(self):
        conn = MagicMock()
        with (
            patch.object(deadline, "Timer") as timer,
            self.assertRaisesRegex(ValueError, "invalid content"),
        ):
            with deadline.exchange(conn, 150):
                raise ValueError("invalid content")
        timer.return_value.cancel.assert_called_once()
        timer.return_value.join.assert_called_once()
        conn.close.assert_called_once()
