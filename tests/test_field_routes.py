import unittest

from src.semantic_query.field_search import search
from tests.test_indexed_fields import Fixture


class Routes(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.profile.fields["description"].chunk = 2
        self.rows = [
            dict(self.rows[0], id=key, description=text)
            for key, text in [
                ("x", "前运转时有杂音。"),
                ("y", "前运转时无杂音。"),
                ("z", "前运转时有杂音。"),
            ]
        ]
        self.rows[2]["owner"] = "other"
        self.write()
        self.build()
        self.pred = self.request["plan"]["predicates"][0]
        self.request["plan"] = {
            "predicates": [self.pred],
            "expression": self.pred["id"],
        }

    def test_split_term_fast(self):
        result = search(self.s, **self.request, lanes=["term"], mode="fast", limit=1)
        self.assertEqual(result["coverage"]["candidate_ids"], ["x"])
        self.assertEqual(result["counts"]["MATCH"], 0)
        self.assertEqual(result["coverage"]["skipped_ids"], ["y"])

    def test_split_literal_exhaustive(self):
        self.pred["text"] = "运转时有杂音"
        result = search(self.s, **self.request, lanes=["lexical"])
        self.assertEqual(result["scope"], 2)
        self.assertEqual(
            next(r["routes"] for r in result["results"] if r["id"] == "x"),
            [["a", "description", "lexical"]],
        )

    def test_nonempty_split_term_source(self):
        api = self.api()
        request = dict(self.request, trace_routes=True)
        first = api.begin(request, 1)
        self.assertEqual(first["route_widths"], {"description": 2})
        export = api.page(first["query_id"], export=True)
        from scripts.field_audit import freeze

        freeze(export)
        row = next(r for r in export["results"] if r["id"] == "x")
        term = next(t for t in row["route_evidence"] if t["lane"] == "term")
        self.assertEqual(
            term["spans"],
            [
                {
                    "start": 1,
                    "end": 7,
                    "first_chunk": 0,
                    "last_chunk": 3,
                    "quote": "运转时有杂音",
                }
            ],
        )
        self.assertFalse(row["evidence"])
        self.assertEqual(row["execution"], "PENDING")
        term["spans"][0]["start"] = 0
        with self.assertRaises(ValueError):
            freeze(export)
        freeze(api.page(first["query_id"], export=True))

    def test_split_does_not_jump_separator(self):
        self.rows[0].update(rev=2, description="前运转  时有杂音。")
        self.write()
        self.s.run()
        self.s.verify(True)
        result = search(
            self.s, **self.request, mode="fast", lanes=["term"], trace_routes=True
        )
        self.assertEqual(result["candidates"], 0)

    def test_earliest_chunk_wins_tied_embedding(self):
        from unittest.mock import patch

        with patch.object(self.s.encoder, "encode", return_value=[[0.0] * 8]):
            result = search(self.s, **self.request, trace_routes=True, lanes=["embed"])
        for row in result["results"]:
            trace = row["route_evidence"][0]
            self.assertEqual(trace["score"], 0.0)
            self.assertEqual(trace["spans"][0]["start"], 0)


class TraceAudit(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()

    def test_trace_roundtrip_and_tampering(self):
        from copy import deepcopy

        from scripts.field_audit import freeze

        api = self.api()

        def export(req):
            return api.page(api.begin(req)["query_id"], export=True)

        before = export(self.request)
        traced = export(dict(self.request, trace_routes=True))
        self.assertNotEqual(before["query_sha256"], traced["query_sha256"])
        self.assertEqual(before["coverage"], traced["coverage"])
        self.assertEqual(
            before["results"],
            [
                {k: v for k, v in r.items() if k != "route_evidence"}
                for r in traced["results"]
            ],
        )
        self.assertEqual(
            {t["lane"] for r in traced["results"] for t in r["route_evidence"]},
            {"lexical", "term", "attribute", "embed"},
        )
        freeze(traced)
        for name, value in [
            ("record_id", "wrong"),
            ("rank", 99),
            ("revision", True),
            ("score", float("nan")),
            ("spans", []),
        ]:
            bad = deepcopy(traced)
            bad["results"][0]["route_evidence"][0][name] = value
            with self.assertRaises(ValueError):
                freeze(bad)
        with self.assertRaises(ValueError):
            api.begin(dict(self.request, trace_routes=1))

    def test_repeat_term_phrase_evidence_isolated(self):
        from scripts.field_audit import freeze

        self.rows[0].update(rev=2, description="转动有杂音，运转时有杂音。")
        self.write()
        self.s.run()
        self.s.verify(True)
        api = self.api()
        request = dict(self.request, trace_routes=True, lanes=["term"])
        data = api.page(api.begin(request)["query_id"], export=True)
        freeze(data)
        row = next(r for r in data["results"] if r["id"] == "a")
        self.assertEqual(
            {t["phrase"] for t in row["route_evidence"]},
            {"转动有杂音", "运转时有杂音", "拆查发现轴承磨耗"},
        )
        self.assertEqual(len(row["routes"]), 3)

    def test_case_and_null_preserve_original_characters(self):
        self.rows[0].update(rev=2, description="xxÄBC_İx🌍z\x00b")
        self.write()
        self.s.run()
        self.s.verify(True)
        pred = self.request["plan"]["predicates"][0]
        for phrase, quote in [
            ("äbc", "ÄBC"),
            ("ix", "İx"),
            ("x🌍", "x🌍"),
            ("z\x00b", "z\x00b"),
        ]:
            pred["text"] = phrase
            result = search(
                self.s, **self.request, lanes=["lexical"], trace_routes=True
            )
            row = next(r for r in result["results"] if r["id"] == "a")
            self.assertEqual(row["route_evidence"][0]["spans"][0]["quote"], quote)

    def test_damaged_lexical_body_never_reintroduced(self):
        self.rows[0].update(rev=2, description="前" * 63 + "运转时有杂音")
        self.write()
        self.s.run()
        self.s.verify(True)
        with self.s.db:
            self.s.db.execute(
                "delete from words where rowid in (select rowid from parts where id='a' and kind='lexical' and field='description' and part=1)"
            )
        result = search(
            self.s, **self.request, mode="fast", lanes=["term"], trace_routes=True
        )
        self.assertIn("a", result["coverage"]["failed_ids"])
        self.assertNotIn("a", result["coverage"]["candidate_ids"])
        self.assertEqual(
            next(r for r in result["results"] if r["id"] == "a")["route_evidence"], []
        )
