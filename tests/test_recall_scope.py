from unittest import TestCase
from src.semantic_query.sources.records import Record
from src.semantic_query.supplement import combine, restore


class ScopedSupplement(TestCase):
    def test_literal_terms_and_scope(self):
        rows = [
            Record("a", "plain", "one"),
            Record("b", "disk_90%", "one"),
            Record("c", "disk_90%", "two"),
            Record("d", "diskX900", "one"),
        ]
        scope = ["a", "b", "d"]
        route = dict(
            candidate_limit=2,
            lexical_recall=dict(
                terms=["storage"], synonyms={"storage": ["disk_90%"]}, max_extra=2
            ),
        )
        order, info = combine(rows, scope, ["a"], route)
        self.assertEqual(order, ["a", "b"])
        self.assertEqual(info, restore(rows, scope, order, route, 1))
        for changed, boundary in [
            (["a", "c"], 1),
            (["a", "d"], 1),
            (["a"], 1),
            (["a", "b"], False),
        ]:
            with self.assertRaises(ValueError):
                restore(rows, scope, changed, route, boundary)
        with self.assertRaises(ValueError):
            combine(rows, scope, ["c"], route)

    def test_fts_literal_and_tied_text(self):
        rows = [Record(i, '雪 " OR *', "safe") for i in ["x", "z", "y"]]
        scope = [r.id for r in rows]
        route = dict(
            candidate_limit=1, lexical_recall=dict(terms=["雪", '" OR *'], max_extra=1)
        )
        ids, info = combine(rows, scope, ["z"], route)
        self.assertEqual(ids, ["z", "x"])
        self.assertEqual(info["omitted_ids"], ["y"])
        self.assertEqual(info["overlap_ids"], ["z"])

    def test_retrieval_envelope(self):
        from scripts.audit_pages import ranking_route

        route = dict(assets="f" * 64, candidate_limit=2, ranking_cache="HIT")
        page = dict(mode="hybrid", candidate_order=["a", "b"], retrieval=route)
        self.assertEqual(ranking_route(page)["candidate_limit"], 2)
        for change in [
            dict(candidate_limit=True),
            dict(candidate_limit=1),
            dict(assets="g" * 64),
            dict(ranking_cache=[]),
            dict(sql=""),
        ]:
            with self.assertRaises(ValueError):
                ranking_route(dict(page, retrieval=dict(route, **change)))
