import unittest, tempfile, sys, sqlite3, threading
from pathlib import Path
from test_stdio import (
    Endpoint,
    HTTPServer,
    StdioServerParameters,
    stdio_client,
    ClientSession,
    ROOT,
)
from src.semantic_query.audit_chain import verify_chain
from scripts.audit_pages import check_pages


class Controlled(unittest.IsolatedAsyncioTestCase):
    async def test_bounds_cancel_chain(self):
        calls = []

        class Counting(Endpoint):
            def do_POST(self):
                calls.append(1)
                super().do_POST()

        server = HTTPServer(("127.0.0.1", 0), Counting)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE records(id TEXT,text TEXT)")
            db.executemany(
                "INSERT INTO records VALUES(?,?)",
                [(str(i), "sample") for i in range(7)],
            )
            db.commit()
            db.close()
            env = dict(
                SQ_DATA_ROOT=directory,
                SQ_MODEL="test-double",
                SQ_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                SQ_MAX_CALLS="3",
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
                d = (
                    await client.call_tool("ingest_dataset", {"path": "test.db"})
                ).structuredContent
                (Path(directory) / "test.db-wal").touch()
                self.assertTrue(
                    (
                        await client.call_tool("ingest_dataset", {"path": "test.db"})
                    ).isError
                )
                args = dict(
                    dataset_id=d["dataset_id"],
                    query={"required_constraints": [dict(id="c1", definition="red")]},
                )
                first = (
                    await client.call_tool("semantic_search", dict(args, limit=1))
                ).structuredContent
                self.assertEqual(first["budget"]["spent"], 1)
                args.update(offset=first["next_offset"], plan_hash=first["plan_hash"])
                second = (
                    await client.call_tool("semantic_search", dict(args, limit=7))
                ).structuredContent
                self.assertEqual(second["reason"], "CALL_BUDGET")
                self.assertEqual(second["next_offset"], 3)
                self.assertEqual(second["budget"]["available"], 0)
                checked = check_pages([first, second], second["audit_tail"])
                self.assertEqual(checked["evaluated"], 3)
                self.assertFalse(checked["complete"])
                with self.assertRaises(ValueError):
                    check_pages(
                        [first, dict(second, execution="COMPLETE")],
                        second["audit_tail"],
                    )
                events = [first["audit_event"], second["audit_event"]]
                self.assertEqual(len(verify_chain(events, second["event_tail"])), 2)
                with self.assertRaises(ValueError):
                    verify_chain(events[:1], second["event_tail"])
                with self.assertRaises(ValueError):
                    check_pages([first, second], second["event_tail"])
                args.update(offset=second["next_offset"])
                third = (
                    await client.call_tool("semantic_search", args)
                ).structuredContent
                self.assertEqual(third["reason"], "CALL_BUDGET")
                self.assertEqual(third["execution"], "PARTIAL")
                stopped = (
                    await client.call_tool("cancel_scan", args)
                ).structuredContent
                self.assertEqual(stopped["execution"], "CANCELLED")
                self.assertEqual(stopped["audit_tail"], second["audit_tail"])
                self.assertEqual(len(stopped["coverage"]["skipped_ids"]), 4)
                self.assertTrue(
                    (await client.call_tool("semantic_search", args)).isError
                )
                self.assertEqual(len(calls), 3)
