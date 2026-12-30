import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from semantic_query.evaluation import evaluate_results  # noqa: E402


class EvaluateResultsTests(unittest.TestCase):
    def test_perfect_prediction(self):
        result = evaluate_results({"a", "b"}, {"a", "b", "c"}, {"a", "b"})
        self.assertEqual(result["tp"], ["a", "b"])
        self.assertEqual(result["fp"], [])
        self.assertEqual(result["fn"], [])
        self.assertEqual(result["retrieval_misses"], [])
        self.assertEqual(result["judgment_misses"], [])
        self.assertEqual(result["precision"], 1.0)
        self.assertEqual(result["recall"], 1.0)
        self.assertEqual(result["f1"], 1.0)
        self.assertEqual(result["candidate_recall"], 1.0)

    def test_mixed_outcome(self):
        gold = {"g1", "g2", "g3", "g4"}
        candidates = {"g1", "g2", "c1", "c2", "c3"}
        predicted = {"g1", "c1", "c2"}
        result = evaluate_results(gold, candidates, predicted)
        self.assertEqual(result["tp"], ["g1"])
        self.assertEqual(result["fp"], ["c1", "c2"])
        self.assertEqual(result["fn"], ["g2", "g3", "g4"])
        self.assertEqual(result["retrieval_misses"], ["g3", "g4"])
        self.assertEqual(result["judgment_misses"], ["g2"])
        self.assertAlmostEqual(result["precision"], 1 / 3)
        self.assertAlmostEqual(result["recall"], 1 / 4)
        self.assertAlmostEqual(result["f1"], 2 / 7)
        self.assertAlmostEqual(result["candidate_recall"], 2 / 4)

    def test_equal_counts_different_ids(self):
        result = evaluate_results({"a", "b"}, {"a", "b", "x", "y"}, {"x", "y"})
        self.assertEqual(result["tp"], [])
        self.assertEqual(result["fp"], ["x", "y"])
        self.assertEqual(result["fn"], ["a", "b"])
        self.assertEqual(result["retrieval_misses"], [])
        self.assertEqual(result["judgment_misses"], ["a", "b"])
        self.assertEqual(result["precision"], 0.0)
        self.assertEqual(result["recall"], 0.0)
        self.assertEqual(result["f1"], 0.0)
        self.assertEqual(result["candidate_recall"], 1.0)

    def test_empty_gold(self):
        result = evaluate_results(set(), {"a"}, {"a"})
        self.assertEqual(result["tp"], [])
        self.assertEqual(result["fp"], ["a"])
        self.assertEqual(result["fn"], [])
        self.assertEqual(result["precision"], 0.0)
        self.assertIsNone(result["recall"])
        self.assertEqual(result["f1"], 0.0)
        self.assertIsNone(result["candidate_recall"])

    def test_all_empty(self):
        result = evaluate_results(set(), set(), set())
        self.assertEqual(
            result,
            {
                "tp": [],
                "fp": [],
                "fn": [],
                "retrieval_misses": [],
                "judgment_misses": [],
                "precision": None,
                "recall": None,
                "f1": None,
                "candidate_recall": None,
            },
        )

    def test_empty_prediction_with_gold(self):
        result = evaluate_results({"a"}, {"a", "b"}, set())
        self.assertEqual(result["tp"], [])
        self.assertIsNone(result["precision"])
        self.assertEqual(result["recall"], 0.0)
        self.assertEqual(result["f1"], 0.0)
        self.assertEqual(result["candidate_recall"], 1.0)
        self.assertEqual(result["judgment_misses"], ["a"])

    def test_invalid_types(self):
        with self.assertRaises(ValueError):
            evaluate_results(["a"], {"a"}, {"a"})
        with self.assertRaises(ValueError):
            evaluate_results({"a"}, ("a",), {"a"})
        with self.assertRaises(TypeError):
            evaluate_results({"a"}, {"a"}, {"a"}, None)
        with self.assertRaises(ValueError):
            evaluate_results({1}, {"a"}, set())
        with self.assertRaises(ValueError):
            evaluate_results({""}, {"a"}, set())
        with self.assertRaises(ValueError):
            evaluate_results({"a"}, {None}, set())
        with self.assertRaises(ValueError):
            evaluate_results({"a"}, {"a"}, {3})

    def test_predicted_not_subset_of_candidates(self):
        with self.assertRaises(ValueError):
            evaluate_results({"a"}, {"a"}, {"b"})

    def test_partition_invariants(self):
        gold = {"a", "b", "c", "d", "e"}
        candidates = {"a", "b", "d", "x", "y"}
        predicted = {"a", "x"}
        result = evaluate_results(gold, candidates, predicted)
        tp, fp, fn = map(set, (result["tp"], result["fp"], result["fn"]))
        self.assertEqual(tp | fp, predicted)
        self.assertEqual(tp | fn, gold)
        self.assertFalse(tp & fp)
        self.assertFalse(tp & fn)
        self.assertFalse(fp & fn)
        self.assertEqual(
            fn,
            set(result["retrieval_misses"]) | set(result["judgment_misses"]),
        )
        self.assertFalse(set(result["retrieval_misses"]) & set(result["judgment_misses"]))
        self.assertEqual(set(result["retrieval_misses"]), gold - candidates)
        for key in ("tp", "fp", "fn", "retrieval_misses", "judgment_misses"):
            self.assertEqual(result[key], sorted(result[key]))
        # Consistency between counts and ratios.
        self.assertAlmostEqual(result["f1"], 2 * result["precision"] * result["recall"] / (result["precision"] + result["recall"]))


if __name__ == "__main__":
    unittest.main()
