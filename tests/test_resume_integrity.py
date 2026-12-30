"""Exercise real session storage and lexical replay without a transport or a model."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from src.semantic_query.resume import Sessions
from src.semantic_query.gates import fingerprint
from src.semantic_query.sources.records import Record


class ResumeIntegrity(TestCase):
    def setUp(self):
        self.rows = [Record(k, "fruit", "review") for k in "abcd"]
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.route = dict(
            candidate_limit=1,
            lexical_recall=dict(terms=["fruit"], order="fts5_bm25", max_extra=2),
        )
        self.plan = dict(
            search_mode="hybrid",
            required_constraints=[dict(id="k", definition="fruit")],
        )

    def sessions(self):
        s = Sessions(self.root)
        if s.store:
            self.addCleanup(s.store._db.close)
        return s

    def start(self, s, key=None, offset=0, **kw):
        return s.start(
            "data",
            self.rows,
            fingerprint(self.rows),
            self.plan,
            SimpleNamespace(model="judge"),
            key,
            offset,
            reviewer="second",
            route=self.route,
            rank=(lambda: ["d"]) if key is None else lambda: self.fail("reranked"),
            **kw,
        )

    def save(self, s, outcome="UNKNOWN"):
        with self.start(s) as (scan, key, commit):
            self.assertEqual(scan.expected, ["d", "a", "b"])
            scan.next_offset = 1
            scan.tail = "1" * 64
            scan.event_tail = "2" * 64
            scan.outcomes = {"d": outcome}
            scan.review_states = {"d": {"status": "NOT_EVALUATED"}}
            commit()
        return scan, key

    def test_memory_is_detached(self):
        s = self.sessions()
        scan, key = self.save(s)
        scan.outcomes["d"] = "MATCH"
        scan.review_states["d"]["status"] = "AGREEMENT"
        scan.expected.reverse()
        with self.start(s, key, 1) as (loaded, _, __):
            self.assertEqual(loaded.expected, ["d", "a", "b"])
            self.assertEqual(loaded.outcomes, {"d": "UNKNOWN"})
            self.assertEqual(loaded.review_states["d"]["status"], "NOT_EVALUATED")
            loaded.outcomes.clear()
            loaded.review_states["d"].clear()
        with self.start(s, key, 1) as (loaded, _, __):
            self.assertEqual(loaded.outcomes, {"d": "UNKNOWN"})
            self.assertEqual(loaded.review_states["d"]["status"], "NOT_EVALUATED")

    def test_invalid_open_checkpoint(self):
        for change in (
            dict(tail="0" * 64),
            dict(event_tail="0" * 64),
            dict(outcomes={"d": "ERROR"}, reviews={"d": {"status": "AGREEMENT"}}),
            dict(
                outcomes={"d": "ERROR"},
                reviews={
                    "d": {"status": "NOT_EVALUATED", "execution_status": "SUCCESS"}
                },
            ),
        ):
            s = self.sessions()
            _, key = self.save(s)
            s.scans[key][1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                with self.start(s, key, 1):
                    pass

    def test_persistent_resume(self):
        os.environ.update(SQ_STATE_DIR=str(self.folder), SQ_TENANT="offline")
        _, key = self.save(self.sessions())
        probe = dict(offset=1, audit_tail="1" * 64, event_tail="2" * 64)
        with patch("src.semantic_query.supplement.sqlite3.sqlite_version", "changed"):
            with self.assertRaises(ValueError):
                with self.start(self.sessions(), key, 1, probe=probe):
                    pass
        with self.start(self.sessions(), key, 1) as (scan, _, commit):
            self.assertEqual(scan.expected[scan.next_offset :], ["a", "b"])
            commit(begin=True)
        with self.start(self.sessions(), key, 1, probe=probe) as status:
            self.assertEqual(status, "INTERRUPTED")
        with self.start(self.sessions(), key, 1) as (scan, _, commit):
            with self.assertRaises(ValueError):
                commit(begin=True)
            nonce = scan.interrupted
        os.environ["SQ_RETRY_INTERRUPTED"] = nonce
        with self.start(self.sessions(), key, 1) as (scan, _, commit):
            commit(begin=True)
            scan.outcomes.update(a="MATCH", b="ERROR")
            scan.review_states.update(
                a=dict(status="AGREEMENT"), b=dict(status="NOT_EVALUATED")
            )
            scan.next_offset = None
            scan.tail = "3" * 64
            scan.event_tail = "4" * 64
            coverage = scan.coverage(scan.outcomes)
            self.assertEqual(coverage["unknown_ids"], ["d"])
            self.assertEqual(coverage["failed_ids"], ["b"])
            self.assertEqual(coverage["outside_candidate_ids"], ["c"])
            self.assertFalse(coverage["complete"])
            self.assertFalse(coverage["candidates_complete"])
            commit()
        with self.start(
            self.sessions(),
            key,
            3,
            probe=dict(offset=3, audit_tail="3" * 64, event_tail="4" * 64),
        ) as status:
            self.assertEqual(status, "CLOSED")
        with self.assertRaises(ValueError):
            with self.start(self.sessions(), key, 1):
                pass

    def test_review_failures_survive_restart(self):
        os.environ.update(SQ_STATE_DIR=str(self.folder), SQ_TENANT="offline")
        _, key = self.save(self.sessions(), "ERROR")
        with self.start(self.sessions(), key, 1) as (scan, _, commit):
            scan.outcomes["a"] = "MATCH"
            scan.review_states["a"] = dict(
                status="REVIEW_REQUIRED", execution_status="ERROR"
            )
            scan.next_offset = 2
            scan.tail = "3" * 64
            scan.event_tail = "4" * 64
            commit()
        with self.start(self.sessions(), key, 2) as (scan, _, __):
            self.assertEqual(scan.review_states["d"], {"status": "NOT_EVALUATED"})
            self.assertEqual(scan.review_states["a"]["execution_status"], "ERROR")
            self.assertEqual(scan.coverage(scan.outcomes)["failed_ids"], ["d"])
            self.assertEqual(scan.expected[scan.next_offset :], ["b"])

    def test_same_order_different_boundary_rejected(self):
        self.rows[2] = Record("c", "other", "review")
        self.route["candidate_limit"] = 2
        s = self.sessions()
        _, key = self.save(s)
        # Treat the first lexical hit as an original rank. Order stays d,a,b.
        s.scans[key][1]["base_count"] = 2
        with self.assertRaisesRegex(ValueError, "changed lexical recall checkpoint"):
            with self.start(s, key, 1):
                pass
