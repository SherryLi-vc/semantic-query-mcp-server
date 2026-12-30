import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from semantic_query.coverage import summarize


class SummarizeTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(
            summarize([], [], {}),
            {
                "total": 0,
                "candidates": 0,
                "attempted": 0,
                "succeeded": 0,
                "failed": 0,
                "outside_candidates": 0,
                "pending": 0,
                "match": 0,
                "conflict": 0,
                "unknown": 0,
                "search_coverage": None,
                "unknown_rate": None,
                "complete": True,
            },
        )

    def test_partition_invariants_and_outside_candidates(self):
        result = summarize(
            ["a", "b", "c", "d"],
            ["a", "b", "c"],
            {"a": "MATCH", "b": "CONFLICT", "c": "UNKNOWN"},
        )
        self.assertEqual(result["attempted"], 3)
        self.assertEqual(result["succeeded"], 3)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["outside_candidates"], 1)
        self.assertEqual(result["pending"], 0)
        self.assertEqual(result["match"], 1)
        self.assertEqual(result["conflict"], 1)
        self.assertEqual(result["unknown"], 1)
        self.assertEqual(result["search_coverage"], 0.75)
        self.assertEqual(result["unknown_rate"], 1 / 3)
        self.assertFalse(result["complete"])
        self.assertEqual(
            result["attempted"], result["succeeded"] + result["failed"]
        )
        self.assertEqual(result["candidates"], result["attempted"] + result["pending"])
        self.assertEqual(
            result["succeeded"],
            result["match"] + result["conflict"] + result["unknown"],
        )
        self.assertEqual(
            result["total"],
            result["outside_candidates"]
            + result["pending"]
            + result["failed"]
            + result["succeeded"],
        )

    def test_partial_with_errors_and_pending(self):
        result = summarize(
            ["a", "b", "c", "d", "e"],
            ["a", "b", "c", "d"],
            {"a": "MATCH", "b": "ERROR", "c": "UNKNOWN"},
        )
        self.assertEqual(
            [result[key] for key in ("attempted", "succeeded", "failed", "pending")],
            [3, 2, 1, 1],
        )
        self.assertEqual(result["outside_candidates"], 1)
        self.assertEqual(result["search_coverage"], 0.4)
        self.assertEqual(result["unknown_rate"], 0.5)
        self.assertFalse(result["complete"])

    def test_complete_requires_every_scoped_id(self):
        complete = summarize(
            ["a", "b"], ["a", "b"], {"a": "MATCH", "b": "UNKNOWN"}
        )
        self.assertTrue(complete["complete"])
        self.assertEqual(complete["search_coverage"], 1.0)
        self.assertEqual(complete["unknown_rate"], 0.5)

        partial_scope = summarize(["a", "b"], ["a"], {"a": "MATCH"})
        self.assertFalse(partial_scope["complete"])
        self.assertEqual(partial_scope["outside_candidates"], 1)
        self.assertEqual(partial_scope["unknown_rate"], 0.0)

    def test_outcome_keys_must_be_candidates(self):
        invalid_calls = [
            (["a"], [], {"a": "MATCH"}),
            (["a", "b"], ["a"], {"a": "MATCH", "b": "ERROR"}),
            (["a"], ["a"], {"b": "MATCH"}),
        ]
        for args in invalid_calls:
            with self.subTest(args=args), self.assertRaises(ValueError):
                summarize(*args)

    def test_duplicates_and_invalid_subsets(self):
        invalid_calls = [
            (["a", "a"], ["a"], {}),
            (["a", "b"], ["a", "a"], {}),
            (["a"], ["a", "b"], {}),
            (["a"], ["b"], {}),
        ]
        for args in invalid_calls:
            with self.subTest(args=args), self.assertRaises(ValueError):
                summarize(*args)

    def test_invalid_ids_and_containers(self):
        invalid_calls = [
            (("a",), ["a"], {}),
            (["a"], ("a",), {}),
            (["a"], ["a"], []),
            ([""], [], {}),
            (["   "], [], {}),
            ([1], [], {}),
            (["a"], [None], {}),
        ]
        for args in invalid_calls:
            with self.subTest(args=args), self.assertRaises(ValueError):
                summarize(*args)

    def test_invalid_outcomes(self):
        invalid_outcomes = [
            {"a": "match"},
            {"a": "SUCCESS"},
            {"a": None},
            {"a": []},
            {"": "MATCH"},
            {"   ": "MATCH"},
            {1: "MATCH"},
        ]
        for outcomes in invalid_outcomes:
            with self.subTest(outcomes=outcomes), self.assertRaises(ValueError):
                summarize(["a"], ["a"], outcomes)


if __name__ == "__main__":
    unittest.main()
