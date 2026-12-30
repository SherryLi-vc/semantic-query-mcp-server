import unittest
from copy import deepcopy

from scripts.field_audit import freeze
from src.semantic_query.dataset_profile import DatasetProfile, load_profile
from src.semantic_query.field_search import common_subject, search, verify_binding
from tests.test_indexed_fields import ROOT, Fixture, read


class Bound(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.state = self.tmp / "bound"
        self.state.mkdir(mode=0o700)
        self.profile = load_profile(ROOT / "profiles", "service_events")
        self.profile.pipeline.encoder = "fixture"
        self.profile.pipeline.dimension = 8
        self.rows = self.events()
        self.write()
        self.s = self.open(self.profile)
        self.build()
        self.review()
        self.service = self.api()

    def review(self):
        self.s.amend_batch(read("service-review"))

    def events(self):
        import json

        return [
            json.loads(line)
            for line in (ROOT / "data" / self.profile.source).read_bytes().splitlines()
        ]

    def export(self, request=None):
        first = self.service.begin(request or self.request, size=2)
        result = self.service.page(first["query_id"], export=True)
        freeze(result)
        freeze(result, request=request or self.request, store=self.s)
        return result

    def test_event_join_and_causal_predicate(self):
        full = self.export()
        by_id = {r["id"]: r for r in full["results"]}
        self.assertEqual(by_id["a"]["status"], "MATCH")
        self.assertEqual(by_id["h"]["status"], "UNKNOWN")
        self.assertIn("AMBIGUOUS_EVENT", by_id["h"]["review"])
        self.assertEqual(set(by_id["h"]["labels"].values()), {"MATCH"})
        self.assertEqual(len({e["event_id"] for e in by_id["h"]["evidence"]}), 2)
        self.assertEqual(by_id["c"]["status"], "UNKNOWN")
        self.assertEqual(by_id["b"]["status"], "CONFLICT")
        causal = self.export(read("cause"))
        self.assertEqual(causal["coverage"]["matched_ids"], ["e"])

    def test_missing_event_never_an_implicit_join(self):
        for blank in (None, ""):
            self.rows[0].update(analysis_event=blank)
            self.rows[0]["rev"] += 1
            self.write()
            self.s.run()
            self.review()
            r = next(r for r in self.export()["results"] if r["id"] == "a")
            self.assertEqual(r["status"], "UNKNOWN")
            self.assertIn("MISSING_EVENT", r["review"])

    def test_mixed_event_nested_proofs(self):
        for expr, expected in [
            ({"or": ["a", "b"]}, "MATCH"),
            ({"not": {"or": [{"not": "a"}, {"not": "b"}]}}, "UNKNOWN"),
            ({"and": [{"or": ["a", "b"]}, "a"]}, "MATCH"),
        ]:
            with self.subTest(expr=expr):
                self.request["plan"]["expression"] = expr
                r = next(r for r in self.export()["results"] if r["id"] == "h")
                self.assertEqual(r["status"], expected)

    def test_joint_witness_not_two_separate_intersections(self):
        plan = {
            "predicates": [{"id": k, "field": k} for k in "abc"],
            "expression": {"and": [{"or": ["a", "b"]}, "c"]},
        }
        labels = dict.fromkeys("abc", "MATCH")
        evidence = [
            {"predicate": p, "subject": s} for p, s in zip("abc", "xyy", strict=True)
        ]
        self.assertTrue(common_subject(plan, labels, evidence))
        self.assertFalse(
            common_subject(plan, labels, evidence, {"a": "1", "b": "2", "c": "1"})
        )
        self.assertTrue(
            common_subject(plan, labels, evidence, {"a": "1", "b": "2", "c": "2"})
        )

    def test_bad_config(self):
        for keys in (
            {"description": "analysis_event"},
            {"description": "model", "analysis": "owner"},
            {"description": "model", "analysis": "analysis"},
        ):
            with self.assertRaises(ValueError):
                DatasetProfile.model_validate(
                    dict(self.profile.model_dump(), event_keys=keys)
                )

    def test_foreign_key_rejected_only_in_scope(self):
        foreign = next(row for row in self.rows if row["owner"] == "else")
        foreign["analysis_event"] = True
        self.write()
        self.export()
        self.rows[0]["analysis_event"] = True
        self.write()
        with self.assertRaises(ValueError):
            self.s.current()

    def test_cross_event_forgery(self):
        result = self.export()
        for variant in ("swap", "status", "header"):
            bad = deepcopy(result)
            r = next(r for r in bad["results"] if r["id"] == "h")
            if variant == "swap":
                r["evidence"][0]["event_id"] = "other"
            elif variant == "status":
                r["status"] = "MATCH"
            else:
                bad.pop("event_binding")
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                verify_binding(bad)

    def test_model_is_not_event_authority(self):
        def proposal(row, pred):
            field = pred["field"]
            return "MATCH", [
                {
                    "field": field,
                    "event_id": "made-up",
                    "model": "probe",
                    "prompt": "probe",
                    "revision": row["rev"],
                    "quote": row[field],
                    "start": 0,
                    "end": len(row[field]),
                    "review": "MODEL_ONLY",
                }
            ]

        plan = deepcopy(self.request["plan"])
        for p in plan["predicates"]:
            p.pop("name")
            p.pop("value")
        r = next(
            r
            for r in search(self.s, plan, offline_review=proposal)["results"]
            if r["id"] == "h"
        )
        self.assertEqual(r["execution"], "ERROR")
        self.assertIsNone(r["status"])
        self.assertNotIn("made-up", [e["event_id"] for e in r["evidence"]])

    def test_verify_bound_plan_and_support(self):
        full = self.export()
        with self.assertRaises(ValueError):
            verify_binding(full, expected_columns={})
        with self.assertRaises(ValueError):
            verify_binding(full, requested_plan=read("cause")["plan"])
        for issue in ("subject", "missing"):
            bad = deepcopy(full)
            hits = next(r["evidence"] for r in bad["results"] if r["id"] == "a")
            if issue == "subject":
                hits[0]["subject"] = "other"
            else:
                hits.clear()
            with self.assertRaises(ValueError):
                verify_binding(bad)

    def test_exclusion_cannot_borrow_a_missing_event(self):
        self.rows[0]["analysis_event"] = None
        self.rows[0]["rev"] += 1
        self.write()
        self.build()
        self.review()
        self.request["plan"]["expression"] = {"and": ["a", {"exclude_present": "b"}]}
        r = next(r for r in self.export()["results"] if r["id"] == "a")
        self.assertEqual(r["status"], "UNKNOWN")

    def test_reassignment_expires_page_and_review(self):
        first = self.service.begin(self.request, size=1)
        self.rows[0]["analysis_event"] = "another"
        self.write()
        with self.assertRaises(ValueError):
            self.s.current()
        with self.assertRaises(ValueError):
            self.service.page(first["query_id"], cursor=first["cursor"])
        self.rows[0]["rev"] += 1
        self.write()
        self.build()
        for reason in ("REVIEW_REQUIRED", "AMBIGUOUS_EVENT"):
            a = next(r for r in self.export()["results"] if r["id"] == "a")
            self.assertEqual(a["status"], "UNKNOWN")
            self.assertIn(reason, a["review"])
            self.review()

    def test_bound_review_reason_must_identify_ambiguity(self):
        out = self.export()
        row = next(r for r in out["results"] if r["id"] == "h")
        self.assertEqual(row["review"], ["AMBIGUOUS_EVENT"])
        for bad in [[], ["AMBIGUOUS_SUBJECT"], ["AMBIGUOUS_EVENT"] * 2, ["invented"]]:
            row["review"] = bad
            with self.assertRaises(ValueError):
                freeze(out, request=self.request, store=self.s)

    def test_bound_missing_event_reason_order(self):
        self.rows[0].update(analysis_event=None)
        self.rows[0]["rev"] += 1
        self.write()
        self.s.run()
        self.review()
        out = self.export()
        row = next(r for r in out["results"] if r["id"] == "a")
        self.assertEqual(row["review"], ["b", "MISSING_EVENT"])
        row["review"].reverse()
        with self.assertRaises(ValueError):
            freeze(out, request=self.request, store=self.s)
