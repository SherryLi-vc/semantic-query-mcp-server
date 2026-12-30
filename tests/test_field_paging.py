import unittest
from threading import Event
from unittest.mock import patch

from scripts.field_capacity import page_proof
from src.semantic_query import field_search
from src.semantic_query.field_api import FieldService
from tests.test_indexed_fields import Fixture


class Paging(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()

    def test_byte_recheck_and_defensive_copy(self):
        api = self.api()
        with patch.object(self.s, "current", wraps=self.s.current) as scan:
            first = api.begin(self.request, 2)
            before = scan.call_count
            first["results"][0]["original"]["description"] = "modified"
            second = api.page(first["query_id"], first["cursor"], size=2)
            self.assertEqual(len(second["results"]), 2)
            full = api.page(first["query_id"], export=True)
            self.assertEqual(scan.call_count, before)
            self.assertNotEqual(
                full["results"][0]["original"]["description"], "modified"
            )
            self.rows[0]["owner"] = "else"
            self.write()
            with self.assertRaises(ValueError):
                api.page(first["query_id"], export=True)
            self.assertIsNone(api.image)
            self.assertFalse(api.tokens)

    def test_external_db_writes_invalidate_fast_path(self):
        api = self.api()
        other = self.open(self.profile)
        first = api.begin(self.request, size=1)
        with other.db:
            other.db.execute("update heads set blocked=1 where id='a'")
        with self.assertRaises(ValueError):
            api.page(first["query_id"], first["cursor"])

    def test_role_change_and_profile_change(self):
        api = self.api()
        key = api.begin(self.request)["query_id"]
        self.profile.pipeline.prompt = "drift"
        with self.assertRaises(ValueError):
            api.page(key)
        self.s.principal = "else"
        with self.assertRaises(ValueError):
            api.page(key)

    def test_pressure_evicts_only_whole_jobs(self):
        api = FieldService(self.s, max_rows=8, max_traces=1)
        self.addCleanup(api.close)
        first = api.begin(self.request, size=1)
        latest = api.begin(dict(self.request, trace_routes=True), size=2)
        with self.assertRaises(ValueError):
            api.page(first["query_id"])
        self.assertNotIn(first["cursor"], api.tokens)
        export = api.page(latest["query_id"], export=True)
        self.assertEqual(len(export["results"]), 8)
        self.assertEqual(page_proof(api, latest, export, 2)["pages"], 4)
        export["results"][2]["routes"].append(["broken"])
        with self.assertRaises(ValueError):
            page_proof(api, latest, export, 2)

    def test_live_and_queued_progress(self):
        api = self.api()
        entered, release = Event(), Event()
        old = field_search.fuse

        def slow(*args):
            entered.set()
            if not release.wait(timeout=10):
                raise ValueError("test timeout")
            return old(*args)

        with patch.object(field_search, "fuse", slow):
            try:
                first = api.begin(self.request, background=True)["query_id"]
                self.assertTrue(entered.wait(timeout=5))
                second = api.begin(self.request, background=True)["query_id"]
                self.assertEqual(api.page(second)["progress"]["phase"], "QUEUED")
                response = api.page(first)
                self.assertEqual(
                    response["progress"],
                    {"phase": "FUSION", "completed": 0, "total": None},
                )
                self.assertNotIn("results", response)
                response["progress"].clear()
                self.assertEqual(api.page(first)["progress"]["phase"], "FUSION")
            finally:
                release.set()
            api.jobs[second].result(timeout=5)
            self.assertEqual(api.page(first)["state"], "DONE")
            self.assertEqual(api.page(second)["state"], "DONE")

    def test_empty_scope(self):
        api = self.api()
        plan = dict(
            self.request, filters=[{"field": "region", "op": "eq", "value": "absent"}]
        )
        self.assertEqual(api.begin(plan)["scope"], 0)

    def test_same_size_same_timestamp_replacement_drops_previous_page(self):
        import os

        api = self.api()
        first = api.begin(self.request, size=1)
        path = self.data / self.profile.source
        original = path.stat()
        self.rows[0]["owner"] = "hidden"
        self.write()
        self.assertEqual(original.st_size, path.stat().st_size)
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        with self.assertRaises(ValueError):
            api.page(first["query_id"], first["cursor"])
        new = api.begin(self.request)
        self.assertEqual(new["scope"], 7)
        self.assertNotIn("a", {r["id"] for r in new["results"]})

    def test_queued_calls_never_evict_running_jobs(self):
        api = self.api()
        entered, release = Event(), Event()
        original = field_search.fuse

        def slow(*args):
            entered.set()
            if not release.wait(timeout=10):
                raise ValueError("test timeout")
            return original(*args)

        with patch.object(field_search, "fuse", slow):
            try:
                keys = [
                    api.begin(self.request, background=True)["query_id"]
                    for _ in range(8)
                ]
                self.assertTrue(entered.wait(timeout=5))
                with self.assertRaises(ValueError):
                    api.begin(self.request, background=True)
                self.assertEqual(list(api.jobs), keys)
            finally:
                release.set()
            api.jobs[keys[-1]].result(timeout=5)
            api.begin(self.request)
            self.assertNotIn(keys[0], api.jobs)
            self.assertEqual(len(api.jobs), 8)

    def test_two_background_readers_compare_all_pages(self):
        from scripts.field_capacity import paired_readers

        api = self.api()
        request = dict(self.request, trace_routes=True)
        full = api.page(api.begin(request)["query_id"], export=True)
        report = paired_readers(api, request, full, 3)
        self.assertEqual(report["page_readers"], 2)
        self.assertEqual([r["paged_rows"] for r in report["checks"]], [8, 8])
        self.assertEqual([r["pages"] for r in report["checks"]], [3, 3])

    def test_review_progress_uses_record_count(self):
        api = self.api()
        entered, release = Event(), Event()
        old = field_search.assess

        def hold(*args):
            entered.set()
            if not release.wait(timeout=10):
                raise ValueError("test timeout")
            return old(*args)

        request = dict(self.request, lanes=["lexical"])
        with patch.object(field_search, "assess", hold):
            key = api.begin(request, background=True)["query_id"]
            try:
                self.assertTrue(entered.wait(timeout=5))
                response = api.page(key)
                self.assertEqual(
                    response["progress"],
                    {"phase": "REVIEW", "completed": 0, "total": 8},
                )
            finally:
                release.set()
            api.jobs[key].result(timeout=5)
            self.assertEqual(api.page(key)["counts"]["PENDING"], 8)

    def test_mixed_load(self):
        from scripts.field_capacity import check_mixed, mixed_readers

        self.review()
        api = self.api()
        full = api.page(api.begin(self.request)["query_id"], export=True)
        report = mixed_readers(self.s, self.request, full, 3, 2)
        samples = report["samples"]
        self.assertEqual([r["mode"] for r in samples], ["complete", "fast"] * 2)
        self.assertEqual([r["pages"] for r in samples], [3] * 4)
        self.assertEqual([r["paged_rows"] for r in samples], [8] * 4)
        self.assertEqual(len({r["ordered_rows_sha256"] for r in samples}), 2)
        self.assertGreater(report["verified_queries_per_s"], 0)
        for row in samples:
            self.assertLessEqual(
                row["admission_and_queue_s"] + row["execution_s"], row["first_page_s"]
            )
            self.assertLessEqual(row["first_page_s"], row["end_to_end_s"])
        doc = {
            "mixed": report,
            "records": 8,
            "page_size": 3,
            "ordered_rows_sha256": samples[0]["ordered_rows_sha256"],
        }
        check_mixed(doc)
        with (
            patch.dict(report, verified_queries_per_s=0),
            self.assertRaises(ValueError),
        ):
            check_mixed(doc)
        with (
            patch.dict(
                samples[-1], ordered_rows_sha256=samples[0]["ordered_rows_sha256"]
            ),
            self.assertRaises(ValueError),
        ):
            check_mixed(doc)
        with patch.dict(samples[0], pages=2), self.assertRaises(ValueError):
            check_mixed(doc)
        for count in (0, False, 11):
            with self.assertRaises(ValueError):
                mixed_readers(self.s, self.request, full, 3, count)
        full["results"][-1]["original"].clear()
        with self.assertRaises(ValueError):
            mixed_readers(self.s, self.request, full, 3, 1)
