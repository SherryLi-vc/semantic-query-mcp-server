import unittest
from unittest.mock import patch

from src.semantic_query.field_search import search
from src.semantic_query.scope_proof import digest
from tests.test_indexed_fields import Fixture, read


class Amendments(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()
        self.edits = read("service-review")
        self.pin = self.s.current()[1]

    def row(self, store=None):
        result = search(store or self.s, **self.request)
        return next(r for r in result["results"] if r["id"] == "a")

    def apply(self):
        self.s.amend_batch(self.edits, expected=self.pin)

    def test_same_text_new_revision_requires_review(self):
        self.apply()
        self.assertEqual(self.row()["status"], "MATCH")
        original = self.rows[0]["description"]
        for rev, description in [(2, "modified"), (3, original)]:
            self.rows[0].update(description=description, rev=rev)
            self.write()
            self.s.run()
            row = self.row()
            self.assertEqual(row["status"], "UNKNOWN")
            self.assertIn("REVIEW_REQUIRED", row["review"])
            self.assertFalse(any(e["review"] == "APPROVED" for e in row["evidence"]))
        with self.assertRaises(ValueError):
            self.apply()
        self.s.amend_batch(self.edits, expected=self.s.current()[1])
        self.assertEqual(self.row()["status"], "MATCH")

    def test_replacement_breaks_only_affected_record(self):
        self.apply()
        with self.s.db:
            self.s.db.execute(
                "update edits set items=replace(items,'confirmed','denied') where id='a'"
            )
        result = search(self.s, **self.request)
        self.assertEqual(result["coverage"]["failed_ids"], ["a"])
        self.assertFalse(result["complete"])
        self.assertIsNone(self.row()["status"])
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.apply()
        self.s.verify(True)

    def test_cross_id_on_identical_source(self):
        self.apply()
        with self.s.db:
            self.s.db.execute(
                "update edits set hash=(select hash from edits where id='h' and field='description') where id='a' and field='description'"
            )
        self.assertEqual(self.row()["execution"], "ERROR")

    def test_legacy_digest_not_reapproved(self):
        self.apply()
        with self.s.db:
            self.s.db.execute(
                "update edits set hash=? where id='a' and field='description'",
                (digest(self.rows[0]["description"]),),
            )
        self.assertIn("REVIEW_REQUIRED", self.row()["review"])
        self.apply()
        self.assertEqual(self.row()["status"], "MATCH")

    def test_schema_change_and_rollback(self):
        self.apply()
        shadow = self.profile.model_copy(deep=True)
        shadow.index_version = "v2"
        shadow.fields["description"].role = "altered"
        other = self.open(shadow)
        other.run()
        other.verify(True)
        self.assertIn("REVIEW_REQUIRED", self.row(other)["review"])
        self.s.verify(True)
        self.assertEqual(self.row()["status"], "MATCH")

    def test_idempotent_replay_and_real_update(self):
        self.apply()
        api = self.api()
        first = api.begin(self.request, 1)
        epoch = self.s.meta("epoch")
        self.apply()
        self.assertEqual(epoch, self.s.meta("epoch"))
        api.page(first["query_id"], first["cursor"])
        self.s.amend("a", "analysis", [])
        with self.assertRaises(ValueError):
            api.page(first["query_id"], first["cursor"])
        self.assertEqual(self.row()["status"], "UNKNOWN")

    def test_out_of_band_change_invalidates_page(self):
        self.apply()
        api = self.api()
        first = api.begin(self.request, 1)
        other = self.open(self.profile)
        with other.db:
            other.db.execute("delete from edits where id='a'")
        with self.assertRaises(ValueError):
            api.page(first["query_id"], first["cursor"])

    def test_duplicate_and_stale_declared_revision(self):
        first = self.edits[0]
        for data in (
            [first, first],
            [dict(first, revision=2)],
            [dict(first, revision=True)],
            [],
        ):
            with self.assertRaises(ValueError):
                self.s.amend_batch(data, expected=self.pin)
            self.assertFalse(self.s.db.execute("select 1 from edits").fetchone())
        self.assertEqual(
            self.s.amend_batch([dict(first, revision=1)], expected=self.pin), 1
        )

    def test_bad_second_claim_rolls_back(self):
        epoch = self.s.meta("epoch")
        self.edits[1]["items"][0]["quote"] = "invalid"
        with self.assertRaises(ValueError):
            self.apply()
        self.assertFalse(self.s.db.execute("select 1 from edits").fetchone())
        self.assertEqual(epoch, self.s.meta("epoch"))

    def test_source_drift_rolls_back(self):
        original = self.s._amend

        def change(*args):
            original(*args)
            self.rows[0].update(rev=2, deleted=True)
            self.write()

        with (
            patch.object(self.s, "_amend", side_effect=change),
            self.assertRaises(ValueError),
        ):
            self.apply()
        self.assertFalse(self.s.db.execute("select 1 from edits").fetchone())
