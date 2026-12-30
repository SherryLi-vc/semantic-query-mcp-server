import json, sqlite3, tempfile, unittest
from pathlib import Path
from src.semantic_query.sources.data_source import DataSource
from src.semantic_query.sources.records import Record
from src.semantic_query.mcp_server import create_server
from src.semantic_query.scope_proof import replay
from scripts.audit_pages import source_rows


class Sources(unittest.TestCase):
    def test_six_formats_and_pagination(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for extension in ("md", "txt"):
                (root / ("notes." + extension)).write_text("first\nsecond\n")
            (root / "a.csv").write_text("id,text\na,same\nb,same\n")
            (root / "a.jsonl").write_text(
                '{"id":"a","text":"same"}\n{"id":"b","text":"same"}\n'
            )
            (root / "a.log").write_text(
                "2020-01-01T00:00:00Z trace_id=t request_id=r event\n  stack\n2020-01-01T00:00:02Z trace_id=t request_id=r timeout\n"
            )
            db = sqlite3.connect(root / "a.db")
            try:
                db.execute(
                    "CREATE TABLE records (id TEXT PRIMARY KEY, text TEXT NOT NULL)"
                )
                db.executemany(
                    "INSERT INTO records VALUES (?,?)", [("b", "same"), ("a", "same")]
                )
                db.commit()
            finally:
                db.close()
            for path in sorted(root.iterdir()):
                with self.subTest(path=path.name):
                    src = DataSource.open(root, path.name)
                    self.assertEqual(
                        src.count(), 1 if path.suffix in (".md", ".txt") else 2
                    )
                    rows = [src.scan(i, 1)[0] for i in range(src.count())]
                    self.assertEqual(rows, source_rows(root, path.name))
                    self.assertEqual(rows, [src.fetch_by_id(r.id) for r in rows])
                    self.assertEqual(len({r.id for r in rows}), len(rows))
                    self.assertEqual(src.scan(src.count(), 1), [])
                    if path.suffix == ".log":
                        self.assertIn("  stack\n", rows[0].text)
                        self.assertEqual(src.fetch_context(rows[0].id)["total"], 1)
                    elif path.suffix in (".md", ".txt"):
                        self.assertEqual(rows[0].text, "first\nsecond\n")
                    else:
                        self.assertEqual([r.id for r in rows], ["a", "b"])

    def test_immutable_and_typed(self):
        records = [
            Record(
                str(i), "same", "x", metadata=dict(value=v, nested={"msg": "original"})
            )
            for i, v in enumerate((True, 1, "1"))
        ]
        src = DataSource(records)
        for row in (records[0], src.fetch_by_id("0"), src.scan()[0]):
            row.metadata["nested"]["msg"] = "changed"
        self.assertEqual(src.fetch_by_id("0").metadata["nested"]["msg"], "original")
        for i, v in enumerate((True, 1, "1")):
            selected = src.filter_by_metadata(metadata_equals={"value": v})
            self.assertEqual([r.id for r in selected.scan()], [str(i)])
            proof = selected.proof
            proof["steps"].clear()
            self.assertEqual(len(selected.proof["steps"]), 1)
            with self.assertRaises(ValueError):
                selected.fetch_by_id(str((i + 1) % 3))
        for opts in (
            {},
            {"missing": 1},
            {"value": 1.0},
            {"value": None},
            {"value": []},
            {"nested": "x"},
        ):
            with self.assertRaises(ValueError):
                src.filter_by_metadata(metadata_equals=opts)
        for args in [(True, 1), (-1, 2), (0, False), (4, 2), (0, 10001)]:
            with self.assertRaises(ValueError):
                src.scan(*args)
        with self.assertRaises(ValueError):
            DataSource(records + records[:1])


class ScopedMCP(unittest.IsolatedAsyncioTestCase):
    async def test_exact_filter(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [
                dict(id=str(i), text="sample", metadata={"enabled": v})
                for i, v in enumerate((True, 1, "1"))
            ]
            path = Path(d) / "data.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            server = create_server(d)

            async def call(name, **kwargs):
                return (await server.call_tool(name, kwargs))[1]

            source = await call("ingest_dataset", path=path.name)
            operation = {"metadata_equals": {"enabled": True}}
            scoped = await call(
                "filter_dataset", dataset_id=source["dataset_id"], **operation
            )
            self.assertEqual(scoped["selected_ids"], ["0"])
            original = source_rows(Path(d), path.name)
            self.assertEqual(scoped["scope_proof"], replay(original, [operation])[1])
            found = await call(
                "keyword_search", dataset_id=scoped["dataset_id"], terms=["sample"]
            )
            self.assertEqual(found["strict"], ["0"])

    async def test_restrict_context_and_no_model(self):
        root = Path(__file__).resolve().parents[1] / "examples"
        server = create_server(
            root, lambda: self.fail("unexpected model initialization")
        )

        async def call(name, **kwargs):
            return (await server.call_tool(name, kwargs))[1]

        base = await call("ingest_dataset", path="context.log")
        data = await call(
            "filter_dataset",
            dataset_id=base["dataset_id"],
            metadata_equals=dict(trace_id="t1", request_id="reqA"),
        )
        self.assertEqual(data["count"], 2)
        result = await call(
            "get_context",
            dataset_id=data["dataset_id"],
            record_id=data["selected_ids"][0],
        )
        self.assertEqual(result["total"], 1)
        self.assertEqual(set(result["source_sha256"]), set(data["selected_ids"]))
        self.assertNotIn("reqB", json.dumps(result))
        self.assertEqual(
            (await call("inspect_dataset", dataset_id=base["dataset_id"]))["count"], 7
        )

    async def test_cli_types(self):
        import os, sys, subprocess

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "data.jsonl").write_text(
                "".join(
                    json.dumps(dict(id=str(i), text="same", metadata={"tag": v})) + "\n"
                    for i, v in enumerate((True, 1, "1"))
                )
            )
            path = folder / "scope.json"
            env = {k: v for k, v in os.environ.items() if not k.startswith("SQ_")}
            env["SQ_DATA_ROOT"] = d
            for i, v in enumerate((True, 1, "1")):
                path.write_text(json.dumps([{"metadata_equals": {"tag": v}}]))
                reply = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "scripts.client",
                        "data.jsonl",
                        "--scope",
                        str(path),
                        "--scope-only",
                    ],
                    env=env,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(reply.returncode, 0, reply.stderr)
                self.assertEqual(json.loads(reply.stdout)["selected_ids"], [str(i)])
