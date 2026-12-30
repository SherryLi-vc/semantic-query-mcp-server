import unittest
from copy import deepcopy
from unittest.mock import patch

from src.semantic_query.field_review import review_page
from src.semantic_query.field_store import Store
from src.semantic_query.scope_proof import digest
from tests.test_indexed_fields import Fixture, read


class OfflineReview(Fixture, unittest.TestCase):
    def setup_data(self, name="service"):
        self.prepare(name)
        self.snap = self.build()["snap"]
        self.reader = Store(
            self.data, self.state, self.profile, "sample", readonly=True
        )
        self.addCleanup(self.reader.close)
        self.req = {"field": "description", "size": 1}

    def packet(self):
        page = review_page(self.reader, self.req)
        return {
            "request": self.req,
            "page_sha256": page["page_sha256"],
            "changes": [dict(read("service-review")[0], revision=1)],
        }

    def test_traversal(self):
        self.setup_data()
        req = self.req.copy()
        ids = []
        before = self.reader.db.total_changes
        with patch(
            "src.semantic_query.field_pipeline.Encoder.encode",
            side_effect=AssertionError,
        ):
            while True:
                page = review_page(self.reader, req)
                self.assertEqual(page.pop("page_sha256"), digest(page))
                self.assertFalse(page["release_authorized"])
                ids.extend(r["rid"] for r in page["records"])
                if not page["cursor"]:
                    break
                req["cursor"] = page["cursor"]
        self.assertEqual(ids, sorted(self.s.current()[0]))
        self.assertNotIn("other", ids)
        self.assertEqual(before, self.reader.db.total_changes)

    def test_page_scoped_review(self):
        self.setup_data()
        before = review_page(self.reader, self.req)
        first = before["records"][0]
        self.assertEqual(first["state"], "PENDING")
        self.assertEqual(first["contexts"][0]["excerpt"], self.rows[0]["description"])
        self.assertEqual(first["proposals"][0]["review"], "PENDING")
        packet = self.packet()
        self.assertEqual(self.s.amend_batch(packet, expected=self.snap), 1)
        after = review_page(self.reader, self.req)["records"][0]
        self.assertEqual(after["state"], "APPROVED")
        self.assertEqual(after["approved"], packet["changes"][0]["items"])
        self.assertEqual(after["proposals"], first["proposals"])
        packet["changes"][0]["items"] = []
        with self.assertRaises(ValueError):
            self.s.amend_batch(packet, expected=self.snap)
        with self.assertRaises(ValueError):
            review_page(self.reader, dict(self.req, cursor=before["cursor"]))

    def test_tamper(self):
        self.setup_data()
        base = self.packet()
        for change in (
            {"rid": "b", "items": []},
            {"field": "analysis", "items": []},
            {"revision": True},
            {"revision": 2},
        ):
            packet = deepcopy(base)
            packet["changes"][0].update(change)
            with self.assertRaises(ValueError):
                self.s.amend_batch(packet, expected=self.snap)
        for packet in (
            dict(base, page_sha256="0" * 64),
            dict(base, request=dict(self.req, radius=1)),
        ):
            with self.assertRaises(ValueError):
                self.s.amend_batch(packet, expected=self.snap)
        self.assertEqual(
            self.s.db.execute("select count(*) from edits").fetchone()[0], 0
        )

    def test_stale(self):
        self.setup_data()
        self.s.amend_batch(self.packet(), expected=self.snap)
        self.rows[0].update(rev=2, description="新的描述")
        self.write()
        with self.assertRaises(ValueError):
            review_page(self.reader, self.req)
        self.build()
        record = review_page(self.reader, self.req)["records"][0]
        self.assertEqual(record["state"], "STALE")
        self.assertIsNone(record["approved"])
        self.assertNotIn("运转时有杂音", str(record))

    def test_memory(self):
        self.setup_data("memory")
        req = {
            "field": "utterance",
            "time_view": {"mode": "history", "at": 45, "known_at": 40},
        }
        result = review_page(self.reader, req)
        ids = {r["rid"] for r in result["records"]}
        self.assertNotIn("other", ids)
        self.assertNotIn("m3", ids)
        self.assertIn("m1", ids)
        with self.assertRaises(ValueError):
            review_page(self.reader, {"field": "utterance"})

    def test_corrupt_part(self):
        self.setup_data()
        with self.s.db:
            self.s.db.execute(
                "update parts set payload='[]' where id='a' and kind='extract'"
            )
        with self.assertRaises(ValueError):
            review_page(self.reader, self.req)

    def test_no_scope_override(self):
        self.setup_data()
        for change in (
            {"principal": "else"},
            {"field": "owner"},
            {"size": True},
            {"radius": -1},
            {"time_view": {}},
        ):
            with self.assertRaises(ValueError):
                review_page(self.reader, {**self.req, **change})

    def test_revoked_during_inspection(self):
        self.setup_data()
        current = self.reader.current

        def withdraw():
            value = current()
            self.rows[0].update(deleted=True, rev=2)
            self.write()
            return value

        with (
            patch.object(self.reader, "current", side_effect=withdraw),
            self.assertRaises(ValueError),
        ):
            review_page(self.reader, self.req)

    def apply_page(self, req, positions):
        page = review_page(self.reader, req)
        changes = [
            {
                "rid": page["records"][i]["rid"],
                "revision": page["records"][i]["revision"],
                "field": req["field"],
                "items": [],
            }
            for i in positions
        ]
        packet = {
            "request": req,
            "page_sha256": page["page_sha256"],
            "changes": changes,
        }
        return self.s.amend_page(packet, expected=self.snap)["continuation"]

    def test_continue_without_skips(self):
        self.setup_data()
        req = dict(self.req, size=2)
        ids = []
        while req is not None:
            first = review_page(self.reader, req)
            result = self.apply_page(req, [0])
            if len(first["records"]) > 1:
                self.assertEqual(result["action"], "REVISIT")
                req = result["request"]
                same = review_page(self.reader, req)
                self.assertEqual(same["page_sha256"], result["page_sha256"])
                self.assertEqual(first["start"], same["start"])
                result = self.apply_page(req, [1])
            self.assertEqual(result["remaining"], 0)
            ids.extend(r["rid"] for r in first["records"])
            req = result["request"]
            if req is not None:
                self.assertEqual(result["action"], "NEXT")
                self.assertEqual(result["offset"], len(ids))
        self.assertEqual(result["action"], "END")
        self.assertEqual(ids, sorted(self.s.current()[0]))
        summary = review_page(self.reader, {"field": "description", "summary": True})
        self.assertEqual(summary["reviewed_empty"], len(ids))
        self.assertEqual(summary["remaining"], 0)
        self.assertEqual(summary["approved_claims"], 0)

    def test_summary_matches_visible_page(self):
        self.setup_data("memory")
        req = {
            "field": "utterance",
            "time_view": {"mode": "history", "at": 45, "known_at": 40},
        }
        page = review_page(self.reader, req)
        self.assertEqual(len(page["records"]), page["scope"])
        summary = review_page(self.reader, dict(req, summary=True))
        self.assertEqual(summary["total"], page["scope"])
        self.assertEqual(
            summary["proposals"], sum(len(r["proposals"]) for r in page["records"])
        )
        self.assertNotIn("records", summary)
        self.assertNotIn("cursor", summary)
        for r in page["records"]:
            self.assertNotIn(r["rid"], str(summary["counts"]))
        for bad in ({"size": 1}, {"radius": 0}, {"cursor": None}, {"summary": 1}):
            with self.assertRaises(ValueError):
                review_page(self.reader, {**req, "summary": True, **bad})

    def test_continuation_invalidation(self):
        self.setup_data()
        following = self.apply_page(self.req, [0])["request"]
        self.s.amend_batch([read("service-review")[0]], expected=self.snap)
        with self.assertRaises(ValueError):
            review_page(self.reader, following)

    def test_reconcile_failure_rolls_back(self):
        self.setup_data()
        before = review_page(self.reader, self.req)
        with (
            patch("src.semantic_query.field_review.reconcile", side_effect=ValueError),
            self.assertRaises(ValueError),
        ):
            self.apply_page(self.req, [0])
        self.assertEqual(review_page(self.reader, self.req), before)

    def test_summary_stale_and_corruption(self):
        self.setup_data()
        self.s.amend_batch(self.packet(), expected=self.snap)
        self.rows[0].update(rev=2, description="未映射的新陈述")
        self.write()
        self.build()
        req = {"field": "description", "summary": True}
        summary = review_page(self.reader, req)
        self.assertEqual(summary["counts"]["STALE"], 1)
        self.assertEqual(
            summary["remaining"], summary["total"] - summary["counts"]["EMPTY"]
        )
        with self.s.db:
            self.s.db.execute(
                "delete from parts where kind='extract' and id='b' and field='description'"
            )
        with self.assertRaises(ValueError):
            review_page(self.reader, req)
