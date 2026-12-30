import json
import unittest
from unittest.mock import patch

from src.semantic_query.field_pipeline import extract, packed
from src.semantic_query.field_search import search
from src.semantic_query.field_store import pack
from src.semantic_query.scope_proof import digest
from tests.test_indexed_fields import Fixture


class Recovery(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()

    def corrupt(self, kind, modify):
        row = self.s.db.execute(
            "select rowid,* from parts where id='a' and field='description' and kind=? and part=0",
            (kind,),
        ).fetchone()
        value = pack(modify(json.loads(row["payload"])))
        with self.s.db:
            self.s.db.execute(
                "update parts set payload=?,checksum=? where rowid=?",
                (value, digest([row["sig"], value]), row["rowid"]),
            )

    def test_bad_review_cannot_enter_shadow(self):
        self.build()
        self.corrupt("extract", lambda data: [dict(data[0], review="APPROVED")])
        with self.assertRaises(ValueError):
            self.s.verify(True)
        other = self.profile.model_copy(deep=True)
        other.index_version = "shadow"
        shadow = self.open(other)
        self.assertEqual(shadow.run()["computed"], 1)
        shadow.verify(True)
        self.assertEqual(search(shadow, **self.request)["counts"]["MATCH"], 0)

    def test_fault_isolated_then_repaired(self):
        self.build()
        for kind, modify in [
            ("extract", lambda data: [dict(data[0], quote="错")]),
            ("extract", lambda data: [dict(data[0], model="other")]),
            ("embed", lambda data: packed([3.0] + [0.0] * 7)),
            ("embed", lambda data: "AA=="),
            ("lexical", lambda data: 1),
        ]:
            with self.subTest(kind=kind):
                self.corrupt(kind, modify)
                result = search(self.s, **self.request)
                self.assertEqual(result["coverage"]["failed_ids"], ["a"])
                self.assertFalse(result["complete"])
                with self.assertRaises(ValueError):
                    self.s.verify()
                self.assertEqual(self.s.run()["computed"], 1)
                self.s.verify()

    def test_cancel_inside_last_batch_discards_uncommitted_outputs(self):
        other = self.open(self.profile)
        calls = []

        def interrupt(*args):
            calls.append(True)
            with other.db:
                other.db.execute(
                    "update jobs set status='CANCELLED' where status='RUNNING'"
                )
            return extract(*args)

        with patch("src.semantic_query.field_store.extract", interrupt):
            result = self.s.run(batch=128)
        self.assertEqual(result["status"], "CANCELLED")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["counts"].get("SUCCESS", 0), 0)
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.assertEqual(self.s.run(job=result["job"])["status"], "SUCCESS")
        self.s.verify(True)

    def test_cancel_during_rate_wait_stops_first_request(self):
        other = self.open(self.profile)
        sleeps = []

        def interrupt(seconds):
            sleeps.append(seconds)
            with other.db:
                other.db.execute(
                    "update jobs set status='CANCELLED' where status='RUNNING'"
                )

        with patch("src.semantic_query.field_store.time.sleep", interrupt):
            result = self.s.run(rate=0.01, batch=128)
        self.assertEqual(result["status"], "CANCELLED")
        self.assertEqual(result["calls"], 0)
        self.assertLessEqual(sum(sleeps), 0.25)

    def test_non_text_payload_repairs_with_old_checksum(self):
        self.build()
        with self.s.db:
            self.s.db.execute(
                "update parts set payload=cast(payload as blob) where id='a' and field='description' and kind='extract'"
            )
        self.assertEqual(
            search(self.s, **self.request)["coverage"]["failed_ids"], ["a"]
        )
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.assertEqual(self.s.run()["computed"], 1)
        self.s.verify()

    def test_later_chunk_evidence_rebased_once(self):
        self.profile.fields["description"].chunk = 8
        self.rows[0]["description"] = "12345678异响"
        self.write()
        self.build()
        self.assertEqual(self.s.run()["computed"], 0)
        row = next(
            r for r in search(self.s, **self.request)["results"] if r["id"] == "a"
        )
        claim = next(e for e in row["evidence"] if e["field"] == "description")
        self.assertEqual((claim["start"], claim["end"]), (8, 10))

    def test_fully_written_paused_batch_requires_success_before_switch(self):
        job = self.s.run(batch=128, stop_after=1)
        self.assertEqual(job["status"], "PAUSED")
        self.assertNotIn("RUNNING", job["counts"])
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.assertIsNone(self.s.meta("active"))
        self.assertEqual(self.s.run(job=job["job"])["computed"], 0)
        self.assertTrue(self.s.verify(True)["verified"])

    def test_cancellation_preserves_committed_batch_across_reopen(self):
        other = self.open(self.profile)
        seen = []

        def interrupt(*args):
            seen.append(True)
            if len(seen) == 2:
                with other.db:
                    other.db.execute(
                        "update jobs set status='CANCELLED' where status='RUNNING'"
                    )
            return extract(*args)

        with patch("src.semantic_query.field_store.extract", interrupt):
            receipt = self.s.run(batch=3)
        self.assertEqual(receipt["status"], "CANCELLED")
        self.assertEqual(receipt["counts"]["SUCCESS"], 3)
        self.assertNotIn("RUNNING", receipt["counts"])
        reopened = self.open(self.profile)
        done = reopened.run(job=receipt["job"], batch=4)
        self.assertEqual(done["status"], "SUCCESS")
        self.assertEqual(done["reused"], 3)
        self.assertTrue(reopened.verify(True)["verified"])
        self.assertEqual(search(reopened, **self.request)["scope"], 8)

    def test_unverified_shadow_does_not_disable_verified_source(self):
        self.build()
        other = self.profile.model_copy(deep=True)
        other.index_version = "other"
        other.pipeline.prompt = "changed"
        shadow = self.open(other)
        receipt = shadow.run(stop_after=1, batch=128)
        self.assertEqual(receipt["status"], "PAUSED")
        with self.assertRaises(ValueError):
            shadow.verify(True)
        self.assertEqual(self.s.meta("active"), "v1")
        self.assertFalse(search(self.s, **self.request)["lag"])
        shadow.run(job=receipt["job"])
        shadow.verify(True)
        self.assertEqual(self.s.verify(True)["active"], "v1")

    def test_duplicate_content_cannot_share_record_decisions(self):
        self.rows = [dict(self.rows[0], id=f"id-{n}") for n in range(5)]
        self.write()
        self.build()
        before = search(self.s, **self.request)
        self.assertEqual(before["counts"]["PENDING"], 5)
        for row in before["results"]:
            self.assertTrue(row["evidence"])
            self.assertEqual({e["record_id"] for e in row["evidence"]}, {row["id"]})
        with self.s.db:
            self.s.db.execute(
                "update parts set checksum='broken' where id='id-2' and kind='embed'"
            )
        result = search(self.s, **self.request)
        self.assertEqual(result["coverage"]["failed_ids"], ["id-2"])
        self.assertEqual(result["counts"]["PENDING"], 4)
        self.assertEqual(self.s.run()["computed"], 2)
        self.s.verify()

    def test_cached_validation_scope(self):
        from src.semantic_query.field_pipeline import checked_payload, scan_validator

        text = self.rows[0]["description"]
        raw = pack(extract(self.profile, "description", text, 0, None))
        with patch(
            "src.semantic_query.field_pipeline.checked_payload", wraps=checked_payload
        ) as validate:
            read = scan_validator(self.profile)
            args = ("description", "extract", raw, 0, text)
            for _ in range(2):
                read(*args)
            self.assertEqual(validate.call_count, 1)
            for field, offset, chunk in (
                ("analysis", 0, text),
                ("description", 0, "改"),
                ("description", 1, text),
            ):
                with self.assertRaises(ValueError):
                    read(field, "extract", raw, offset, chunk)
            self.assertEqual(validate.call_count, 4)
            scan_validator(self.profile)(*args)
            self.assertEqual(validate.call_count, 5)
            new = self.profile.model_copy(deep=True)
            new.pipeline.prompt = "new"
            with self.assertRaises(ValueError):
                scan_validator(new)(*args)
