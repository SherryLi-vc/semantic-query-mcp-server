import unittest
from copy import deepcopy

from scripts.field_audit import freeze
from src.semantic_query.field_search import search
from src.semantic_query.field_timeline import verify_timeline
from tests.test_indexed_fields import Fixture


class Timeline(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare("memory")
        self.build()
        self.review()
        self.service = self.api()

    def export(self, at=45, known=45, mode="history", **options):
        request = dict(
            self.request,
            time_view={"mode": mode, "at": at, "known_at": known},
            timeline=True,
        )
        request.update(options)
        first = self.service.begin(request, size=1)
        out = self.service.page(first["query_id"], export=True)
        self.assertNotIn("_visible_links", out)
        self.assertEqual(first.get("timeline"), out.get("timeline"))
        freeze(out)
        return out

    @staticmethod
    def refs(out):
        return {r["id"]: r["original"]["replaces"] for r in out["results"]}

    def test_retracted_target_disappears_everywhere(self):
        self.rows[0].update(deleted=True, rev=2)
        self.write()
        for traced in (False, True):
            refs = self.refs(self.export(timeline=traced))
            self.assertNotIn("m1", refs)
            self.assertIsNone(refs["m2"])
            self.assertIsNone(refs["m3"])

    def test_foreign_identity_and_absent(self):
        for target in ("other", "missing"):
            self.rows[2].update(replaces=target, rev=self.rows[2]["rev"] + 1)
            self.write()
            self.s.run()
            self.assertIsNone(self.refs(self.export())["m3"])

    def test_temporal_view_and_filter_isolation(self):
        self.assertIsNone(self.refs(self.export(mode="current"))["m3"])
        self.assertEqual(self.refs(self.export())["m3"], "m1")
        limited = self.export(filters=[{"field": "turn", "op": "eq", "value": "m3"}])
        self.assertEqual(self.refs(limited), {"m3": None})
        self.assertEqual(self.refs(self.export())["m3"], "m1")
        self.assertNotIn("m3", self.refs(self.export(known=40)))
        self.assertIn("m3", self.refs(self.export(known=41)))

    def test_hidden_target_cannot_be_probed_by_filter(self):
        self.profile.columns["replaces"] = ["eq"]
        self.profile.index_version = "changed"
        self.s = self.open(self.profile)
        self.build()
        self.service = self.api()
        f = [{"field": "replaces", "op": "eq", "value": "m1"}]
        self.assertEqual(self.refs(self.export(filters=f)), {"m2": None, "m3": None})
        self.rows[0].update(deleted=True, rev=2)
        self.write()
        self.assertEqual(self.refs(self.export(filters=f)), {})

    def test_review_callback_sees_only_visible_references(self):
        seen = {}

        def decision(row, pred):
            seen[row["id"]] = row["replaces"]
            return "UNKNOWN", []

        req = deepcopy(self.request)
        req["time_view"].update(at=45, known_at=45)
        req["plan"]["predicates"] = [
            {"id": "p", "field": "utterance", "text": "general"}
        ]
        search(self.s, offline_review=decision, **req)
        self.assertIsNone(seen["m3"])

    def test_history_and_active_separated(self):
        out = self.export()
        matrix = out["timeline"]["matrix"]
        self.assertEqual(matrix["SUPERSEDED"]["MATCH"], 1)
        self.assertEqual(matrix["ACTIVE"]["MATCH"], 0)
        self.assertEqual(sum(matrix["EXPIRED"].values()), 1)
        self.assertEqual(out["counts"], out["timeline"]["totals"])
        self.assertEqual(
            self.export(30, 30, "as_of")["timeline"]["matrix"]["ACTIVE"]["MATCH"], 1
        )
        self.assertNotEqual(
            out["query_sha256"], self.export(timeline=False)["query_sha256"]
        )

    def test_pending_and_empty_scope(self):
        out = self.export(
            mode="current", filters=[{"field": "turn", "op": "eq", "value": "absent"}]
        )
        self.assertEqual(sum(out["timeline"]["totals"].values()), 0)
        out = self.export(limit=1, lanes=["embed"], trace_routes=True)
        self.assertTrue(out["complete"])

    def test_corrupt_report_and_target(self):
        full = self.export()
        for key in ("target", "matrix", "time", "subject"):
            out = deepcopy(full)
            row = next(r for r in out["results"] if r["id"] == "m3")
            if key == "target":
                row["original"]["replaces"] = "foreign"
            if key == "matrix":
                out["timeline"]["matrix"]["SUPERSEDED"]["MATCH"] = True
            if key == "time":
                row["original"]["recorded"] = 46
            if key == "subject":
                row["original"]["subject"] = "third"
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_timeline(out)

    def test_ambiguous_slot_is_not_a_match(self):
        self.rows.append(
            dict(self.rows[2], id="additional", value="other", replaces=None)
        )
        self.write()
        self.s.run()
        self.s.amend("additional", "utterance", [])
        self.assertEqual(
            self.export()["timeline"]["matrix"]["REVIEW_REQUIRED"]["UNKNOWN"], 2
        )
