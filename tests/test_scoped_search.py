"""Scoped MCP restarts must retain the predicate, even if all selected IDs coincide."""

import json, os, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from src.semantic_query.mcp_server import create_server
from src.semantic_query.adapters.lotus_adapter import LocalModel
from scripts.audit_pages import audit_against_source, source_rows
from mcp.server.fastmcp.exceptions import ToolError

ROOT = Path(__file__).resolve().parents[1] / "examples"
PLAN = dict(
    required_constraints=[dict(id="c", definition="Fresh")], search_mode="exhaustive"
)
WEIGHT = dict(quantity=dict(field="mass", op=">=", value="1", unit="kg"))
TIME = dict(time_range=dict(start="2020-01-01T00:00:00Z", end="2020-01-02T00:00:00Z"))


class Recorder(LocalModel):
    seen = []

    def __init__(self):
        self.model = "test-model"

    def complete(self, messages):
        self.ticket.consume()
        record = json.loads(messages[-1]["content"].splitlines()[1])
        self.seen.append(record["id"])
        return json.dumps(
            dict(
                record_id=record["id"],
                judgments=[
                    dict(
                        constraint_id="c",
                        status="UNKNOWN",
                        reason="transport",
                        evidence=[],
                    )
                ],
            )
        )


async def scoped(root, steps):
    server = create_server(root, Recorder)

    async def call(name, **kwargs):
        return (await server.call_tool(name, kwargs))[1]

    data = await call("ingest_dataset", path="weights.jsonl")
    for item in steps:
        data = await call("filter_dataset", dataset_id=data["dataset_id"], **item)
    return call, data


class ScopeRestart(unittest.IsolatedAsyncioTestCase):
    async def test_same_subset_changed_filter(self):
        Recorder.seen.clear()
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(
                os.environ, dict(SQ_STATE_DIR=d, SQ_TENANT="test", SQ_MAX_CALLS="10")
            ),
        ):
            call, data = await scoped(ROOT, [WEIGHT])
            first = await call(
                "semantic_search", dataset_id=data["dataset_id"], query=PLAN, limit=1
            )
            args = dict(query=first["query"], offset=1, plan_hash=first["plan_hash"])
            other = dict(quantity=dict(WEIGHT["quantity"], value="1000", unit="g"))
            call, alt = await scoped(ROOT, [other])
            self.assertEqual(data["snapshot_sha256"], alt["snapshot_sha256"])
            with self.assertRaises(ToolError):
                await call("semantic_search", dataset_id=alt["dataset_id"], **args)
            with self.assertRaises(ToolError):
                await call("cancel_scan", dataset_id=alt["dataset_id"], **args)
            self.assertEqual(Recorder.seen, ["at"])
            call, same = await scoped(ROOT, [WEIGHT])
            last = await call("semantic_search", dataset_id=same["dataset_id"], **args)
            self.assertEqual(Recorder.seen, ["at", "late"])
            self.assertTrue(last["coverage"]["complete"])
            rows = source_rows(ROOT, "weights.jsonl")

            def audit(steps):
                return audit_against_source(
                    rows, PLAN, [first, last], last["audit_tail"], scope_steps=steps
                )

            self.assertEqual(audit([WEIGHT])["evaluated"], 2)
            for bad in (None, [], [other], [WEIGHT, WEIGHT]):
                with self.assertRaises(ValueError):
                    audit(bad)
            from src.semantic_query.scope_proof import replay

            for page in (first, last):
                page["scope_proof"] = replay(rows, [other])[1]
            with self.assertRaises(ValueError):
                audit([other])
            for page in (first, last):
                page.pop("scope_proof")
            with self.assertRaises(ValueError):
                audit_against_source(
                    replay(rows, [WEIGHT])[0], PLAN, [first, last], last["audit_tail"]
                )
            for page in (first, last):
                page["scope_proof"] = replay(rows, [WEIGHT])[1]
            last["scope_proof"]["steps"][0]["count"] = True
            with self.assertRaises(ValueError):
                audit([WEIGHT])

    async def test_parent_change_and_cancellation(self):
        with (
            tempfile.TemporaryDirectory() as d,
            tempfile.TemporaryDirectory() as state,
            patch.dict(
                os.environ, dict(SQ_STATE_DIR=state, SQ_TENANT="t", SQ_MAX_CALLS="10")
            ),
        ):
            path = Path(d) / "weights.jsonl"
            raw = (ROOT / path.name).read_text()
            path.write_text(raw)
            call, subset = await scoped(d, [WEIGHT])
            first = await call(
                "semantic_search", dataset_id=subset["dataset_id"], query=PLAN, limit=1
            )
            args = dict(query=first["query"], offset=1, plan_hash=first["plan_hash"])
            path.write_text(raw.replace('"999"', '"998"'))
            other, changed = await scoped(d, [WEIGHT])
            self.assertEqual(changed["snapshot_sha256"], subset["snapshot_sha256"])
            with self.assertRaises(ToolError):
                await other("semantic_search", dataset_id=changed["dataset_id"], **args)
            stopped = await call("cancel_scan", dataset_id=subset["dataset_id"], **args)
            self.assertEqual(stopped["scope_proof"], first["scope_proof"])
            with self.assertRaises(ToolError):
                await call("semantic_search", dataset_id=subset["dataset_id"], **args)

    async def test_only_matching_records_reach_model(self):
        Recorder.seen.clear()
        call, subset = await scoped(ROOT, [WEIGHT, TIME])
        p = await call("semantic_search", dataset_id=subset["dataset_id"], query=PLAN)
        self.assertEqual(Recorder.seen, ["at"])
        self.assertEqual(p["coverage"]["expected_ids"], ["at"])
        proof = p["scope_proof"]
        self.assertEqual([x["count"] for x in proof["steps"]], [2, 1])
        self.assertEqual(proof["steps"][0]["parent_count"], 3)
        self.assertNotIn("mass", json.dumps(proof))
        self.assertNotIn("2020-", json.dumps(proof))
        self.assertTrue(
            audit_against_source(
                source_rows(ROOT, "weights.jsonl"),
                PLAN,
                [p],
                p["audit_tail"],
                scope_steps=[WEIGHT, TIME],
            )["complete"]
        )

    async def test_invalid_or_empty(self):
        from src.semantic_query.scope_proof import replay

        rows = source_rows(ROOT, "weights.jsonl")
        for invalid in (
            None,
            [],
            [WEIGHT] * 8,
            [{}],
            [dict(WEIGHT, sql="unexpected")],
            [{"quantity": None}],
        ):
            with self.assertRaises(ValueError):
                replay(rows, invalid)
        Recorder.seen.clear()
        call, subset = await scoped(
            ROOT, [dict(quantity=dict(WEIGHT["quantity"], value="3"))]
        )
        page = await call(
            "semantic_search", dataset_id=subset["dataset_id"], query=PLAN
        )
        self.assertFalse(page["results"])
        self.assertEqual(page["scope_proof"]["steps"][0]["count"], 0)
        self.assertFalse(Recorder.seen)


class ScopeClient(unittest.TestCase):
    def test_no_model(self):
        import sys, subprocess

        env = {k: v for k, v in os.environ.items() if not k.startswith("SQ_")}
        env["SQ_DATA_ROOT"] = str(ROOT)
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "scripts.client",
            "weights.jsonl",
            "--scope",
            str(ROOT / "weight-scope.json"),
        ]

        def execute(*args):
            return subprocess.run(
                cmd + list(args),
                capture_output=True,
                env=env,
                cwd=ROOT.parent,
                timeout=15,
            )

        only = execute("--scope-only")
        self.assertEqual(only.returncode, 0, only.stderr)
        self.assertEqual(json.loads(only.stdout)["selected_ids"], ["at"])
        lexical = execute("--terms", "sample")
        self.assertEqual(lexical.returncode, 0, lexical.stderr)
        self.assertEqual(json.loads(lexical.stdout)["strict"], ["at"])
        invalid = execute("--scope-only", "--review")
        self.assertEqual(invalid.returncode, 2)

    def test_stdio_archive(self):
        import sys, subprocess, threading
        from http.server import HTTPServer
        from tests.test_stdio import Endpoint

        server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {k: v for k, v in os.environ.items() if not k.startswith("SQ_")}
        env.update(
            SQ_MODEL="fixture",
            SQ_MAX_CALLS="1",
            SQ_DATA_ROOT=str(ROOT),
            SQ_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
        )

        def execute(module, *args):
            return subprocess.run(
                [sys.executable, "-B", "-m", module, *args],
                env=env,
                cwd=ROOT.parent,
                capture_output=True,
                timeout=20,
            )

        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "plan.json"
            plan.write_text(
                json.dumps(
                    dict(PLAN, required_constraints=[dict(id="c1", definition="Fresh")])
                )
            )
            scope = ROOT / "weight-scope.json"
            output = execute(
                "scripts.client", "weights.jsonl", "--plan", plan, "--scope", scope
            )
            self.assertEqual(output.returncode, 0, output.stderr)
            page = json.loads(output.stdout)
            self.assertEqual(page["budget"]["spent"], 1)
            archive = Path(d) / "pages.jsonl"
            archive.write_bytes(output.stdout)
            args = [
                archive,
                "--tail",
                page["audit_tail"],
                "--root",
                ROOT,
                "--dataset",
                "weights.jsonl",
                "--plan",
                plan,
            ]
            checked = execute("scripts.audit_pages", *args, "--scope", scope)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertEqual(json.loads(checked.stdout)["evaluated"], 1)
            self.assertNotEqual(execute("scripts.audit_pages", *args).returncode, 0)
