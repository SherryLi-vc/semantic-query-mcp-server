import unittest

from src.semantic_query.logic import aggregate, evaluate


class EvaluateTests(unittest.TestCase):
    def test_atomic_judgments_and_unused_extra_judgment(self):
        for judgment in ("MATCH", "CONFLICT", "UNKNOWN"):
            with self.subTest(judgment=judgment):
                self.assertEqual(
                    evaluate("required", {"required": judgment, "unused": "MATCH"}),
                    judgment,
                )

    def test_exhaustive_and_truth_table(self):
        expected = {
            ("MATCH", "MATCH"): "MATCH",
            ("MATCH", "CONFLICT"): "CONFLICT",
            ("MATCH", "UNKNOWN"): "UNKNOWN",
            ("CONFLICT", "MATCH"): "CONFLICT",
            ("CONFLICT", "CONFLICT"): "CONFLICT",
            ("CONFLICT", "UNKNOWN"): "CONFLICT",
            ("UNKNOWN", "MATCH"): "UNKNOWN",
            ("UNKNOWN", "CONFLICT"): "CONFLICT",
            ("UNKNOWN", "UNKNOWN"): "UNKNOWN",
        }
        for (left, right), result in expected.items():
            with self.subTest(left=left, right=right):
                judgments = {"left": left, "right": right}
                self.assertEqual(
                    evaluate({"and": ["left", "right"]}, judgments), result
                )

    def test_exhaustive_or_truth_table(self):
        expected = {
            ("MATCH", "MATCH"): "MATCH",
            ("MATCH", "CONFLICT"): "MATCH",
            ("MATCH", "UNKNOWN"): "MATCH",
            ("CONFLICT", "MATCH"): "MATCH",
            ("CONFLICT", "CONFLICT"): "CONFLICT",
            ("CONFLICT", "UNKNOWN"): "UNKNOWN",
            ("UNKNOWN", "MATCH"): "MATCH",
            ("UNKNOWN", "CONFLICT"): "UNKNOWN",
            ("UNKNOWN", "UNKNOWN"): "UNKNOWN",
        }
        for (left, right), result in expected.items():
            with self.subTest(left=left, right=right):
                judgments = {"left": left, "right": right}
                self.assertEqual(
                    evaluate({"or": ["left", "right"]}, judgments), result
                )

    def test_exhaustive_negation_truth_table(self):
        expected = {
            "MATCH": "CONFLICT",
            "CONFLICT": "MATCH",
            "UNKNOWN": "UNKNOWN",
        }
        for judgment, result in expected.items():
            with self.subTest(judgment=judgment):
                self.assertEqual(evaluate({"not": "item"}, {"item": judgment}), result)

    def test_nested_logic(self):
        expression = {
            "and": [
                {"or": ["a", {"not": "b"}]},
                {"not": {"or": ["c", {"and": ["d", "e"]}]}},
            ]
        }
        judgments = {
            "a": "CONFLICT",
            "b": "MATCH",
            "c": "UNKNOWN",
            "d": "CONFLICT",
            "e": "UNKNOWN",
        }
        # The first operand is CONFLICT. The inner and is CONFLICT, making
        # the second or UNKNOWN and its negation UNKNOWN.
        self.assertEqual(evaluate(expression, judgments), "CONFLICT")

        judgments["b"] = "CONFLICT"
        judgments["c"] = "CONFLICT"
        self.assertEqual(evaluate(expression, judgments), "MATCH")

    def test_groups_with_more_than_two_operands(self):
        judgments = {"a": "UNKNOWN", "b": "MATCH", "c": "UNKNOWN"}
        self.assertEqual(evaluate({"and": ["a", "b", "c"]}, judgments), "UNKNOWN")
        self.assertEqual(evaluate({"or": ["a", "b", "c"]}, judgments), "MATCH")

    def test_missing_references_are_rejected_even_after_decisive_operand(self):
        cases = [
            ({"or": ["present", "missing"]}, {"present": "MATCH"}),
            ({"and": ["present", "missing"]}, {"present": "CONFLICT"}),
            ({"not": {"or": ["present", "missing"]}}, {"present": "MATCH"}),
        ]
        for expression, judgments in cases:
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    evaluate(expression, judgments)

    def test_later_malformed_nodes_are_rejected_even_after_decisive_operand(self):
        cases = [
            {"or": ["present", {"and": []}]},
            {"and": ["present", {"or": []}]},
            {"or": ["present", {"unknown": "other"}]},
        ]
        for expression in cases:
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    evaluate(expression, {"present": "MATCH"})

    def test_malformed_expressions(self):
        malformed = [
            "",
            None,
            1,
            [],
            {},
            {"and": []},
            {"or": []},
            {"and": "item"},
            {"or": ("item",)},
            {"and": [None]},
            {"and": [""]},
            {"not": None},
            {"not": []},
            {"AND": ["item"]},
            {"Not": "item"},
            {"xor": ["item"]},
            {"and": ["a"], "or": ["b"]},
            {"not": "a", "and": ["b"]},
        ]
        for expression in malformed:
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    evaluate(expression, {"item": "MATCH", "a": "MATCH", "b": "MATCH"})

    def test_invalid_judgments(self):
        malformed = [
            None,
            [],
            {"item": "match"},
            {"item": "MATCH "},
            {"item": None},
            {"item": True},
            {"item": []},
            {"item": {}},
            {"": "MATCH"},
            {1: "MATCH"},
            {"item": "MATCH", "unused": "INVALID"},
        ]
        for judgments in malformed:
            with self.subTest(judgments=judgments):
                with self.assertRaises(ValueError):
                    evaluate("item", judgments)


class AggregateTests(unittest.TestCase):
    def test_no_exclusions_is_required_expression(self):
        for judgment in ("MATCH", "CONFLICT", "UNKNOWN"):
            with self.subTest(judgment=judgment):
                self.assertEqual(
                    aggregate("required", [], {"required": judgment}), judgment
                )

    def test_exhaustive_single_exclusion_truth_table(self):
        expected = {
            ("MATCH", "MATCH"): "CONFLICT",
            ("MATCH", "CONFLICT"): "MATCH",
            ("MATCH", "UNKNOWN"): "UNKNOWN",
            ("CONFLICT", "MATCH"): "CONFLICT",
            ("CONFLICT", "CONFLICT"): "CONFLICT",
            ("CONFLICT", "UNKNOWN"): "CONFLICT",
            ("UNKNOWN", "MATCH"): "CONFLICT",
            ("UNKNOWN", "CONFLICT"): "UNKNOWN",
            ("UNKNOWN", "UNKNOWN"): "UNKNOWN",
        }
        for (required, exclusion), result in expected.items():
            with self.subTest(required=required, exclusion=exclusion):
                judgments = {"required": required, "excluded": exclusion}
                self.assertEqual(
                    aggregate("required", ["excluded"], judgments), result
                )

    def test_multiple_exclusions(self):
        judgments = {
            "required": "MATCH",
            "first": "CONFLICT",
            "second": "UNKNOWN",
        }
        self.assertEqual(
            aggregate("required", ["first", "second"], judgments), "UNKNOWN"
        )
        judgments["second"] = "CONFLICT"
        self.assertEqual(
            aggregate("required", ["first", "second"], judgments), "MATCH"
        )
        judgments["first"] = "MATCH"
        self.assertEqual(
            aggregate("required", ["first", "second"], judgments), "CONFLICT"
        )

    def test_required_may_be_nested_expression(self):
        required = {"or": ["a", {"and": ["b", {"not": "c"}]}]}
        judgments = {
            "a": "CONFLICT",
            "b": "MATCH",
            "c": "CONFLICT",
            "excluded": "CONFLICT",
        }
        self.assertEqual(aggregate(required, ["excluded"], judgments), "MATCH")

    def test_extra_judgments_do_not_affect_result(self):
        judgments = {"required": "MATCH", "excluded": "CONFLICT"}
        baseline = aggregate("required", ["excluded"], judgments)
        judgments.update({"extra": "MATCH", "another": "UNKNOWN"})
        self.assertEqual(aggregate("required", ["excluded"], judgments), baseline)

    def test_missing_exclusion_is_rejected_even_with_conflicting_required(self):
        with self.assertRaises(ValueError):
            aggregate("required", ["missing"], {"required": "CONFLICT"})

    def test_missing_required_reference_is_rejected(self):
        with self.assertRaises(ValueError):
            aggregate(
                {"or": ["present", "missing"]},
                ["excluded"],
                {"present": "MATCH", "excluded": "CONFLICT"},
            )

    def test_invalid_exclusions(self):
        malformed = [
            None,
            "excluded",
            ("excluded",),
            [""],
            [1],
            [{"not": "excluded"}],
            ["excluded", "excluded"],
        ]
        for exclusions in malformed:
            with self.subTest(exclusions=exclusions):
                with self.assertRaises(ValueError):
                    aggregate(
                        "required",
                        exclusions,
                        {"required": "MATCH", "excluded": "CONFLICT"},
                    )

    def test_malformed_required_expression(self):
        with self.assertRaises(ValueError):
            aggregate(
                {"or": ["required", {"and": []}]},
                ["excluded"],
                {"required": "MATCH", "excluded": "CONFLICT"},
            )


if __name__ == "__main__":
    unittest.main()
