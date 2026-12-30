"""A failed promotion must not change what already connected readers see."""

import json
import os
import unittest
from hashlib import sha256
from unittest.mock import patch

from src.semantic_query.dataset_profile import DatasetProfile
from src.semantic_query.field_search import search
from tests.test_indexed_fields import Fixture


class Promotion(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()
        self.reader = self.api()
        self.first = self.reader.begin(self.request, size=1)
        self.samples = [
            {"field": f, "text": self.rows[4][f], "expected_ids": ["e"], "limit": 1}
            for f in self.profile.fields
        ]

    def candidate(self, raw=None):
        if raw is None:
            raw = json.dumps(self.samples).encode()
        profile = self.profile.model_copy(deep=True)
        profile.index_version = "shadow"
        profile.recall_sha256 = sha256(raw).hexdigest()
        other = self.open(DatasetProfile.model_validate(profile.model_dump()))
        self.assertEqual(other.run()["computed"], 0)
        self.first = self.reader.begin(self.request, size=1)
        self.epoch = other.meta("epoch")
        return other, raw

    def original(self, other):
        self.assertEqual(other.meta("epoch"), self.epoch)
        self.assertEqual(other.meta("active"), self.profile.index_version)
        self.assertEqual(
            self.reader.page(self.first["query_id"], cursor=self.first["cursor"])[
                "state"
            ],
            "DONE",
        )

    def test_success_isolated_and_rechecked(self):
        other, raw = self.candidate()
        observations = []

        def observe(candidate, *args, **kwargs):
            observations.append(
                (candidate.meta("active"), self.s.meta("active"), other.meta("active"))
            )
            return search(candidate, *args, **kwargs)

        with patch("src.semantic_query.field_recall.search", side_effect=observe):
            report = other.verify(recall=raw)
            self.original(other)
            self.assertEqual(report["vector_recall"]["sha256"], sha256(raw).hexdigest())
            self.assertEqual(
                [p["worst_rank"] for p in report["vector_recall"]["probes"]], [1, 1]
            )
            self.assertNotIn(
                self.samples[0]["text"], json.dumps(report, ensure_ascii=False)
            )
            other.verify(True, recall=raw)
        self.assertEqual(observations, [("shadow", "v1", "v1")] * 4)
        self.assertEqual(other.meta("active"), "shadow")
        with self.assertRaises(ValueError):
            self.reader.page(self.first["query_id"], export=True)

    def test_actual_miss_rolls_back(self):
        self.samples[-1]["expected_ids"] = ["a"]
        other, raw = self.candidate()
        with self.assertRaises(ValueError):
            other.verify(True, recall=raw)
        self.original(other)
        self.assertIsNone(
            other.db.execute(
                "select verified from versions where v='shadow'"
            ).fetchone()[0]
        )

    def test_unauthorized_expected_id(self):
        self.samples[0]["expected_ids"] = ["other"]
        other, raw = self.candidate()
        with self.assertRaises(ValueError):
            other.verify(True, recall=raw)
        self.original(other)

    def test_binding_and_legacy(self):
        self.assertNotIn("recall_sha256", self.profile.model_dump())
        with self.assertRaises(ValueError):
            self.s.verify(True, recall=b"[]")
        other, raw = self.candidate()
        for data in [None, raw + b" ", raw.decode()]:
            with self.assertRaises(ValueError):
                other.verify(True, recall=data)
        other.p.recall_sha256 = ""
        with self.assertRaises(ValueError):
            other.verify(True)
        self.original(other)

    def test_missing_field(self):
        self.samples.pop()
        other, raw = self.candidate()
        with self.assertRaises(ValueError):
            other.verify(True, recall=raw)
        self.original(other)

    def test_duplicate_keys(self):
        other, raw = self.candidate(b'[{"limit":1,"limit":2}]')
        with self.assertRaises(ValueError):
            other.verify(True, recall=raw)
        self.original(other)

    def test_source_changes_at_last_probe(self):
        other, raw = self.candidate()

        def drift(candidate, plan, **kwargs):
            result = search(candidate, plan, **kwargs)
            if plan["predicates"][0]["field"] == self.samples[-1]["field"]:
                self.rows[4].update(rev=2, deleted=True)
                self.write()
            return result

        with (
            patch("src.semantic_query.field_recall.search", side_effect=drift),
            self.assertRaises(ValueError),
        ):
            other.verify(True, recall=raw)
        self.assertEqual(other.meta("active"), "v1")
        self.assertEqual(other.meta("epoch"), self.epoch)
        with self.assertRaises(ValueError):
            self.reader.page(self.first["query_id"], export=True)

    def test_operator_requires_pins_across_legacy_versions(self):
        other, raw = self.candidate()
        with patch.dict(os.environ, SQ_REQUIRE_RECALL="1"):
            other.verify(True, recall=raw)
            for promote in [True, False]:
                with self.assertRaises(ValueError):
                    self.s.verify(promote)
            self.assertEqual(self.s.meta("active"), "shadow")
        with (
            patch.dict(os.environ, SQ_REQUIRE_RECALL="false"),
            self.assertRaises(ValueError),
        ):
            other.verify(True, recall=raw)

    def test_readonly_cannot_reopen_as_writer(self):
        from src.semantic_query.field_store import Store

        other, raw = self.candidate()
        reader = Store(self.data, self.state, other.p, "sample", readonly=True)
        self.addCleanup(reader.close)
        with self.assertRaises(ValueError):
            reader.verify(True, recall=raw)
        self.original(other)

    def test_read_only_connection_flag_cannot_upgrade(self):
        from src.semantic_query.field_store import Store

        other, raw = self.candidate()
        reader = Store(self.data, self.state, other.p, "sample", readonly=True)
        self.addCleanup(reader.close)
        reader.db.execute("pragma query_only=off")
        with (
            patch.object(reader.file, "connect", side_effect=AssertionError),
            self.assertRaises(ValueError),
        ):
            reader.verify(True, recall=raw)
        self.original(other)

    def test_receipt_tampering_expires_all_pages(self):
        from scripts.field_audit import freeze
        from src.semantic_query.field_api import FieldService

        other, raw = self.candidate()
        other.verify(True, recall=raw)
        api = FieldService(other)
        self.addCleanup(api.close)
        first = api.begin(self.request, size=1)
        sibling = api.begin(self.request, size=1)
        out = api.page(first["query_id"], export=True)
        freeze(out, request=self.request, store=other)
        receipt = other.meta("recall:shadow")
        self.assertNotIn("expected_ids", receipt)
        with other.db:
            other.db.execute("update meta set v=v||' ' where k='recall:shadow'")
        with self.assertRaises(ValueError):
            freeze(out, request=self.request, store=other)
        with self.assertRaises(ValueError):
            api.page(first["query_id"], export=True)
        with self.assertRaises(ValueError):
            api.begin(self.request)
        other.verify(recall=raw)
        with self.assertRaises(ValueError):
            api.page(sibling["query_id"], export=True)
        self.assertEqual(api.begin(self.request)["scope"], 8)

    def test_runtime_and_snapshot_replay_rejected(self):
        from src.semantic_query.field_api import FieldService

        other, raw = self.candidate()
        other.verify(True, recall=raw)
        api = FieldService(other)
        self.addCleanup(api.close)
        old = other.meta("recall:shadow")
        with (
            patch("src.semantic_query.field_recall.RUNTIME_SOURCE_SHA256", "f" * 64),
            self.assertRaises(ValueError),
        ):
            api.begin(self.request)
        self.rows[0].update(rev=2)
        self.write()
        other.run()
        with self.assertRaises(ValueError):
            api.begin(self.request)
        other.verify(recall=raw)
        self.assertNotEqual(old, other.meta("recall:shadow"))
        with other.db:
            other.db.execute("update meta set v=? where k='recall:shadow'", (old,))
        with self.assertRaises(ValueError):
            api.begin(self.request)

    def test_operator_flag_rejects_unpinned_read_session(self):
        with (
            patch.dict(os.environ, SQ_REQUIRE_RECALL="1"),
            self.assertRaises(ValueError),
        ):
            self.api()

    def test_recall_revoked_at_planner_boundary(self):
        from unittest.mock import Mock

        from src.semantic_query.field_api import FieldService

        other, raw = self.candidate()
        other.verify(True, recall=raw)
        planner = Mock()
        api = FieldService(other, planner=planner)
        self.addCleanup(api.close)
        first = api.begin(self.request, size=1)
        req = dict(self.request, plan="sample intent")

        def revoke(messages):
            with other.db:
                other.db.execute("update meta set v=v||' ' where k='recall:shadow'")
            return json.dumps(self.request["plan"])

        planner.complete.side_effect = revoke
        with patch("src.semantic_query.field_search.lexical") as lexical:
            with self.assertRaises(ValueError):
                api.begin(req)
            lexical.assert_not_called()
            with self.assertRaises(ValueError):
                api.begin(req)
            planner.complete.assert_called_once()
        self.assertNotIn(first["query_id"], api.jobs)
        other.verify(recall=raw)
        with self.assertRaises(ValueError):
            api.page(first["query_id"], cursor=first["cursor"])
        self.assertEqual(api.begin(self.request)["scope"], 8)
