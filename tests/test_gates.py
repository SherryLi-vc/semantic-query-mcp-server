"""Bounded exhaustive properties against SQLite's independent three-valued logic."""

import itertools, json, sqlite3, unittest
from src.semantic_query.gates import Scan, fingerprint
from src.semantic_query.engine import run_page
from src.semantic_query.logic import evaluate
from src.semantic_query.sources.records import Record
from src.semantic_query.partition import partition
from src.semantic_query.planner import analyze
from src.semantic_query.adapters.lotus_adapter import LocalModel


class Invariants(unittest.TestCase):
    def test_sql_oracle(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        labels = {1: "MATCH", 0: "CONFLICT", None: "UNKNOWN"}
        for a, b, c in itertools.product(labels, repeat=3):
            for op in ("and", "or"):
                expr = {op: ["a", "b", {"not": "c"}]}
                verdict = evaluate(expr, dict(zip("abc", map(labels.get, (a, b, c)))))
                sql = db.execute(f"select ? {op} ? {op} (NOT ?)", (a, b, c)).fetchone()[
                    0
                ]
                self.assertEqual(verdict, labels[sql])

    def test_partition_invariants(self):
        ids = ["x", "y", "z"]
        for statuses in itertools.product(
            ("ERROR", "CANCELLED", "NOT_EVALUATED", "MATCH", "CONFLICT", "UNKNOWN"),
            repeat=3,
        ):
            values = dict(zip(ids, statuses))
            canonical = partition(ids, ids, values)
            for order in itertools.permutations(ids):
                got = partition(list(order), list(order) * 2, values)
                self.assertEqual(got.pop("duplicate_candidate_ids"), ids)
                self.assertEqual(
                    got,
                    {
                        k: v
                        for k, v in canonical.items()
                        if k != "duplicate_candidate_ids"
                    },
                )
            self.assertEqual(
                canonical["complete"], set(statuses) <= {"MATCH", "UNKNOWN", "CONFLICT"}
            )
            self.assertEqual(
                canonical["matched_ids"], [i for i in ids if values[i] == "MATCH"]
            )
            self.assertEqual(
                canonical["conflicted_ids"], [i for i in ids if values[i] == "CONFLICT"]
            )

    def test_tamper_atomic(self):
        rows = [Record(i, "same text", "test") for i in "ab"]
        plan = analyze({"required_constraints": [{"id": "c", "definition": "fact"}]})
        scan = Scan(rows, fingerprint(rows), plan)

        def infer(batch, q):
            return [
                json.dumps(
                    dict(
                        record_id=r.id,
                        judgments=[
                            dict(
                                constraint_id="c",
                                status="MATCH",
                                reason="fixture",
                                evidence=[dict(source_id=r.id, quote="same")],
                            )
                        ],
                    )
                )
                for r in batch
            ]

        page = run_page(rows, plan, infer)
        for field, bad in [
            ("overall_status", "UNKNOWN"),
            ("original_text", "different"),
            ("evidence", []),
        ]:
            row = page["results"][0]
            prev = row[field]
            row[field] = bad
            with self.assertRaises(ValueError):
                scan.accept(rows, page, 20)
            row[field] = prev
        rows[0].metadata["new"] = 1
        with self.assertRaises(ValueError):
            scan.accept(rows, page, 20)
        rows[0].metadata.clear()
        with self.assertRaises(ValueError):
            scan.accept(rows, dict(page, results=page["results"][1:]), 20)
        self.assertEqual(
            scan.accept(rows, page, 20)["coverage"]["matched_ids"], ["a", "b"]
        )

    def test_injected_filter(self):
        class Model:
            def complete(self, messages):
                return '{"required_constraints":[{"id":"r","definition":"x"}],"metadata_filters":{"id":"secret"}}'

        with self.assertRaises(ValueError):
            analyze("find fruit", Model())

    def test_url(self):
        from unittest.mock import patch

        for host in ("localhost", "127.0.0.1@remote", "192.168.0.1", "127.0.0.1.evil"):
            with patch.dict(
                "os.environ",
                SQ_MODEL="test",
                SQ_ENDPOINT=f"http://{host}:88/v1/chat/completions",
            ):
                with self.assertRaises(ValueError):
                    LocalModel()
