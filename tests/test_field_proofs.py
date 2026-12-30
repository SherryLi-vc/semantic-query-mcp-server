import io
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import patch

from scripts.field_audit import freeze, main
from src.semantic_query.adapters.lotus_adapter import LocalModel
from src.semantic_query.field_search import search
from src.semantic_query.field_store import pack
from src.semantic_query.scope_proof import digest
from tests.test_indexed_fields import Fixture


def proposal(row, pred):
    f = pred["field"]
    text = row[f]
    return "MATCH", [
        {
            "field": f,
            "revision": row["rev"],
            "quote": text,
            "start": 0,
            "end": len(text),
            "review": "MODEL_ONLY",
            "model": "probe",
            "prompt": "v1",
        }
    ]


class Proofs(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()

    def test_copy_and_isolation(self):
        for change in [
            {"quote": "fake"},
            {"field": "other"},
            {"revision": True},
            {"source_id": "other"},
            {"review": "APPROVED"},
            {"start": 2},
        ]:

            def bad(row, pred, change=change):
                status, hits = proposal(row, pred)
                if row["id"] == "a":
                    hits[0].update(change)
                    row[pred["field"]] = "fake"
                    pred["field"] = "other"
                return status, hits

            result = search(self.s, **self.request, offline_review=bad)
            self.assertEqual(result["counts"]["ERROR"], 1)
            a = next(r for r in result["results"] if r["id"] == "a")
            self.assertIsNone(a["status"])
            self.assertEqual(
                self.request["plan"]["predicates"][0]["field"], "description"
            )
            self.assertFalse(result["complete"])

    def test_empty_decisions(self):
        for status in ("MATCH", "CONFLICT", "UNKNOWN"):
            result = search(
                self.s,
                **self.request,
                offline_review=lambda *args, status=status: (status, []),
            )
            self.assertEqual(
                result["counts"]["UNKNOWN" if status == "UNKNOWN" else "ERROR"], 8
            )

    def test_recomputed_checksum(self):
        class Replay(LocalModel):
            model = "probe"

            def __init__(self):
                pass

            def complete(self, messages):
                doc = json.loads(messages[-1]["content"].splitlines()[1])
                return json.dumps(
                    {
                        "record_id": doc["id"],
                        "judgments": [
                            {
                                "constraint_id": "condition",
                                "reason": "fixture",
                                "status": "MATCH",
                                "evidence": [
                                    {"source_id": doc["id"], "quote": doc["text"]}
                                ],
                            }
                        ],
                    }
                )

        def run(limit):
            return search(
                self.s, **self.request, judge_model=Replay(), judge_limit=limit
            )

        first = run(30)
        self.assertEqual(first["counts"]["MATCH"], 7)
        self.assertEqual(run(0)["counts"], first["counts"])
        db = self.s.db
        key, old = db.execute(
            "select k,payload from verdicts where id='a' limit 1"
        ).fetchone()
        forged = json.loads(old)
        forged[1][0]["model"] = "different"
        for payload in [forged, ["MATCH", []]]:
            raw = pack(payload)
            with db:
                db.execute(
                    "update verdicts set payload=?,checksum=? where k=?",
                    (raw, digest([key, raw]), key),
                )
            self.assertEqual(run(0)["counts"]["ERROR"], 1)

    def test_export_and_bound_plan(self):
        self.review()
        service = self.api()
        first = service.begin(self.request)
        full = service.page(first["query_id"], export=True)
        plan = self.request["plan"]
        self.assertEqual(freeze(full), freeze(full, plan=plan, dataset="service"))
        with self.assertRaises(ValueError):
            freeze(full, plan=plan, dataset="other")
        for key, value in [
            ("state", "denied"),
            ("revision", True),
            ("review_revision", 2),
            ("source_id", "other"),
            ("record_id", "other"),
            ("value", "other"),
            ("model", "probe"),
            ("quote", "fake"),
        ]:
            altered = deepcopy(full)
            a = next(r for r in altered["results"] if r["id"] == "a")
            a["evidence"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                freeze(altered, plan=plan, dataset="service")
        for dataset, code in [("service", 0), ("other", 2), (None, 2)]:
            raw = json.dumps(
                {"dataset": dataset, "plan": plan, "export": full}
            ).encode()
            with (
                patch.object(sys, "argv", ["field_audit", "freeze-bound"]),
                patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
                patch.object(sys, "stdout", io.StringIO()) as out,
                patch.object(sys, "stderr", io.StringIO()),
            ):
                self.assertEqual(main(), code)
                if not code:
                    self.assertEqual(
                        json.loads(out.getvalue())["receipt"], freeze(full)
                    )
        wrong = deepcopy(plan)
        wrong["expression"] = {"or": ["a", "b"]}
        with self.assertRaises(ValueError):
            freeze(full, plan=wrong, dataset="service")
        b = next(r for r in full["results"] if r["id"] == "b")
        b["labels"]["b"] = "MATCH"
        with self.assertRaises(ValueError):
            freeze(full)
