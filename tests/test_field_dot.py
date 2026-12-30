import math
import random
import unittest
from unittest.mock import patch

from src.semantic_query import field_search
from tests.test_indexed_fields import Fixture


class FieldDot(Fixture, unittest.TestCase):
    def test_reference(self):
        rng = random.Random(165)
        for dimension in (1, 8, 384, 4096):
            probes = [[rng.uniform(-1, 1) for _ in range(dimension)] for _ in range(3)]
            score = field_search._field_scores(probes)
            vectors = [
                tuple(rng.uniform(-1, 1) for _ in range(dimension)) for _ in range(19)
            ]
            for vector in vectors + vectors[::-1]:
                expected = tuple(
                    math.fsum(a * b for a, b in zip(query, vector, strict=True))
                    for query in probes
                )
                self.assertEqual(score(vector), expected)
            self.assertEqual(score.cache_info().currsize, 16)
            self.assertEqual(score.cache_info().hits, 16)

    def test_dimensions_and_nonfinite(self):
        score = field_search._field_scores([[1.0, 0.0]])
        for vector in [
            (1.0,),
            (1.0, 0.0, 1.0),
            (float("nan"), 0.0),
            (0.0, float("inf")),
        ]:
            with self.assertRaises(ValueError):
                score(vector)
        self.assertEqual(score.cache_info().currsize, 0)
        self.assertEqual(score((1.0, 0.0)), (1.0,))

    def test_reuse_preserves_validation_and_scope(self):
        self.prepare()
        self.rows = [dict(self.rows[0], id=str(i)) for i in range(5)]
        self.write()
        self.build()
        original = field_search._field_scores
        seen = []

        def track(probes):
            scorer = original(probes)
            seen.append(scorer)
            return scorer

        with patch.object(field_search, "_field_scores", track):
            first = field_search.search(self.s, **self.request, trace_routes=True)
            self.assertEqual(first["vector_counts"], {"a": 5, "b": 5})
            self.assertEqual([s.cache_info().hits for s in seen], [4, 4])
            self.assertEqual(len({r["id"] for r in first["results"]}), 5)
            with self.s.db:
                self.s.db.execute(
                    "update parts set checksum='invalid' where kind='embed' and id='3'"
                )
            second = field_search.search(self.s, **self.request, trace_routes=True)
            self.assertEqual(len(seen), 4)
            self.assertEqual([s.cache_info().misses for s in seen], [1] * 4)
            self.assertEqual([s.cache_info().hits for s in seen[2:]], [3, 3])
            self.assertEqual(second["coverage"]["failed_ids"], ["3"])
            self.assertEqual(second["scored"], 4)
