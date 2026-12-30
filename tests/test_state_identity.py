"""Private storage changes must stop model calls and continuation writes."""

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from src.semantic_query.budget import CallBudget
from src.semantic_query.resume import Sessions
from test_stdio import (
    ClientSession,
    Endpoint,
    HTTPServer,
    ROOT,
    StdioServerParameters,
    create_server,
    stdio_client,
)


class StateIdentity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name).resolve()
        self.db = self.state / "scans.sqlite"
        self.env = dict(SQ_STATE_DIR=str(self.state), SQ_TENANT="synthetic")
        self.shared = dict(self.env, SQ_BUDGET_WINDOW="test", SQ_TENANT_MAX_CALLS="10")

    async def test_replaced_database_before_planning(self):
        from unittest.mock import Mock

        model = Mock(side_effect=ValueError("unexpected model construction"))
        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(ROOT / "examples", model)
        self.db.rename(self.state / "previous")
        self.db.touch(mode=0o600)
        with self.assertRaisesRegex(ToolError, "SQ_STORAGE"):
            await server.call_tool("analyze_query", dict(query="fruit"))
        model.assert_not_called()
        self.assertEqual(self.db.stat().st_size, 0)

    def test_replacement_between_checkpoint_and_ledger(self):
        with patch.dict(os.environ, self.shared, clear=True):
            session = Sessions(ROOT / "examples")
            self.db.rename(self.state / "previous")
            with self.assertRaises(ValueError):
                session.configure_budget(CallBudget(5))
            self.assertFalse(self.db.exists())

    def test_existing_reservation_cannot_use_changed_file(self):
        with patch.dict(os.environ, self.shared, clear=True):
            budget = Sessions(ROOT / "examples").configure_budget(CallBudget(5))
        with self.assertRaises(ValueError):
            with budget.reserve(2) as ticket:
                ticket.consume()
                self.db.chmod(0o644)
                ticket.consume()
        self.db.chmod(0o600)
        with patch.dict(os.environ, self.shared, clear=True):
            current = Sessions(ROOT / "examples").configure_budget(CallBudget(5))
        self.assertEqual(current.snapshot()["tenant_budget"]["reserved"], 2)

    def test_sidecar_aliases_before_connection(self):
        target = self.state / "other"
        target.write_bytes(b"not state")
        with patch.dict(os.environ, self.env, clear=True):
            for suffix in ("-journal", "-wal", "-shm"):
                alias = self.db.with_name(self.db.name + suffix)
                alias.symlink_to(target)
                with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                    Sessions(ROOT / "examples")
                alias.unlink()
        self.assertEqual(target.read_bytes(), b"not state")

    def test_changed_during_open(self):
        from src.semantic_query import state_binding

        connect = state_binding.sqlite3.connect

        def change(*args, **kwargs):
            conn = connect(*args, **kwargs)
            self.db.rename(self.state / "previous")
            self.db.touch(mode=0o600)
            return conn

        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(state_binding.sqlite3, "connect", change),
            self.assertRaises(ValueError),
        ):
            Sessions(ROOT / "examples")
        self.assertEqual(self.db.stat().st_size, 0)
        self.assertEqual((self.state / "previous").stat().st_size, 0)

    def test_private_path_escaped_in_sqlite_uri(self):
        path = self.state / "账本 #1?mode=ro"
        path.mkdir(mode=0o700)
        with patch.dict(
            os.environ, dict(self.shared, SQ_STATE_DIR=str(path)), clear=True
        ):
            for i in range(2):
                budget = Sessions(ROOT / "examples").configure_budget(CallBudget(5))
                self.assertEqual(budget.snapshot()["tenant_budget"]["spent"], i)
                with budget.reserve(1) as ticket:
                    ticket.consume()
        self.assertEqual(list(self.state.iterdir()), [path])
        self.assertTrue((path / "scans.sqlite").is_file())

    async def test_hardlink_before_ingest(self):
        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(ROOT / "examples")
        os.link(self.db, self.state / "alias")
        with self.assertRaisesRegex(ToolError, "SQ_STORAGE"):
            await server.call_tool("ingest_dataset", dict(path="apples.jsonl"))

    async def test_mid_page_drift_stops_http_and_keeps_interruption(self):
        calls = []
        database = self.db

        class Change(Endpoint):
            def do_POST(self):
                calls.append(1)
                if len(calls) == 2:
                    database.chmod(0o644)
                super().do_POST()

        service = HTTPServer(("127.0.0.1", 0), Change)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "src.semantic_query.mcp_server"],
            cwd=str(ROOT),
            env=dict(
                self.env,
                SQ_DATA_ROOT=str(ROOT / "examples"),
                SQ_MODEL="test-double",
                SQ_ENDPOINT=f"http://127.0.0.1:{service.server_port}/v1/chat/completions",
            ),
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            snap = (
                await client.call_tool("ingest_dataset", {"path": "apples.jsonl"})
            ).structuredContent
            args = dict(
                dataset_id=snap["dataset_id"],
                query={"required_constraints": [dict(id="c1", definition="red")]},
                limit=1,
            )
            first = (await client.call_tool("semantic_search", args)).structuredContent
            args.update(
                plan_hash=first["plan_hash"],
                offset=first["next_offset"],
                query=first["query"],
                limit=3,
            )
            response = await client.call_tool("semantic_search", args)
            self.assertTrue(response.isError)
            self.assertIn("SQ_STORAGE", str(response))
            self.assertNotIn(str(self.state), str(response))
            self.assertEqual(len(calls), 2)
            database.chmod(0o600)
            resumed = await client.call_tool("semantic_search", args)
            self.assertEqual(resumed.structuredContent["reason"], "INTERRUPTED_PAGE")
            self.assertEqual(len(calls), 2)
