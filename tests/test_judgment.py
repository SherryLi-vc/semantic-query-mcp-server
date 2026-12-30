import unittest

from src.semantic_query.judgment import adjudicate


SOURCES = {
    "rec-1": "The sky is blue.",
    "s1": "Water is wet.",
}


def ev(source_id, quote, start, end):
    return {"source_id": source_id, "quote": quote, "start": start, "end": end}


def j(constraint_id, status, evidence, reason="looks right"):
    return {
        "constraint_id": constraint_id,
        "status": status,
        "evidence": evidence,
        "reason": reason,
    }


class HappyPathTests(unittest.TestCase):
    def test_single_match_returns_full_record(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        result = adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)
        self.assertEqual(
            result,
            {
                "record_id": "rec-1",
                "original_text": "The sky is blue.",
                "overall_status": "MATCH",
                "constraint_judgments": judgments,
                "execution_status": "SUCCESS",
            },
        )

    def test_unknown_allowed_with_empty_evidence(self):
        judgments = [j("c1", "UNKNOWN", [], "no signal")]
        result = adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "UNKNOWN")
        self.assertEqual(result["execution_status"], "SUCCESS")

    def test_conflict_propagates(self):
        judgments = [j("c1", "CONFLICT", [ev("rec-1", "blue", 11, 15)])]
        result = adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "CONFLICT")

    def test_exclusion_negated(self):
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "CONFLICT", [ev("s1", "wet", 9, 12)]),
        ]
        result = adjudicate("rec-1", "c1", ["c2"], ["c1", "c2"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "MATCH")

        judgments[1] = j("c2", "MATCH", [ev("s1", "wet", 9, 12)])
        result = adjudicate("rec-1", "c1", ["c2"], ["c1", "c2"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "CONFLICT")

    def test_nested_expression(self):
        expr = {"and": [{"or": ["c1", {"not": "c2"}]}, {"not": "c3"}]}
        judgments = [
            j("c1", "CONFLICT", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "CONFLICT", [ev("rec-1", "sky", 4, 7)]),
            j("c3", "CONFLICT", [ev("rec-1", "sky", 4, 7)]),
        ]
        result = adjudicate("rec-1", expr, [], ["c1", "c2", "c3"], judgments, SOURCES)
        # not c2 = MATCH, so or -> MATCH; not c3 = MATCH; and -> MATCH
        self.assertEqual(result["overall_status"], "MATCH")

    def test_optional_unreferenced_constraint_must_still_be_judged(self):
        # c2 is optional and unused by expr, but still needs exactly one judgment.
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "UNKNOWN", [], "n/a"),
        ]
        result = adjudicate("rec-1", "c1", [], ["c1", "c2"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "MATCH")

    def test_record_id_may_be_used_as_evidence_source(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "The sky", 0, 7)])]
        result = adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)
        self.assertEqual(result["overall_status"], "MATCH")


class EvidenceValidationTests(unittest.TestCase):
    def test_invalid_evidence_rejected_despite_decisive_conflict(self):
        # Logic is already decisive (CONFLICT), but forged evidence must still fail.
        judgments = [j("c1", "CONFLICT", [ev("rec-1", "green", 11, 16)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)

    def test_invalid_evidence_rejected_despite_decisive_and_conflict(self):
        judgments = [
            j("c1", "CONFLICT", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "MATCH", [ev("rec-1", "green", 11, 16)]),
        ]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", {"and": ["c1", "c2"]}, [], ["c1", "c2"], judgments, SOURCES)

    def test_invalid_evidence_on_unreferenced_constraint_rejected(self):
        # "all evidence": even optional/unused constraints must carry valid evidence.
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "MATCH", [ev("s1", "dry", 0, 3)]),
        ]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1", "c2"], judgments, SOURCES)

    def test_match_requires_evidence(self):
        judgments = [j("c1", "MATCH", [])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)

    def test_unauthorized_source_rejected(self):
        judgments = [j("c1", "MATCH", [ev("nope", "sky", 0, 3)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)

    def test_evidence_not_a_list_rejected(self):
        for bad in (None, "x", {"source_id": "rec-1"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate(
                    "rec-1", "c1", [], ["c1"], [j("c1", "MATCH", bad)], SOURCES
                )

    def test_invalid_evidence_item_rejected(self):
        for item in (
            None,
            "sky",
            {"source_id": "rec-1", "quote": "sky", "start": 4},  # missing end
            {"source_id": "rec-1", "quote": "sky", "start": 4, "end": 7, "x": 1},
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], ["c1"], [j("c1", "MATCH", [item])], SOURCES)


class JudgmentSetTests(unittest.TestCase):
    def test_duplicate_judgment_rejected(self):
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c1", "CONFLICT", [ev("rec-1", "sky", 4, 7)]),
        ]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)

    def test_missing_judgment_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1", "c2"], judgments, SOURCES)

    def test_extra_judgment_rejected(self):
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "MATCH", [ev("rec-1", "sky", 4, 7)]),
        ]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], judgments, SOURCES)

    def test_missing_judgment_not_masked_as_unknown(self):
        # Even though a naive evaluation might treat a missing id as UNKNOWN,
        # the call must raise instead.
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", {"or": ["c1", "c2"]}, [], ["c1"], judgments, SOURCES)


class ExclusionTests(unittest.TestCase):
    def test_unknown_exclusion_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", ["cx"], ["c1"], judgments, SOURCES)

    def test_duplicate_exclusion_rejected(self):
        judgments = [
            j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)]),
            j("c2", "MATCH", [ev("rec-1", "sky", 4, 7)]),
        ]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", ["c2", "c2"], ["c1", "c2"], judgments, SOURCES)

    def test_exclusions_not_a_list_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        for bad in (None, "c2", ("c2",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", bad, ["c1"], judgments, SOURCES)

    def test_empty_exclusion_id_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [""], ["c1"], judgments, SOURCES)


class LogicTests(unittest.TestCase):
    def test_missing_reference_rejected_despite_decisive_operand(self):
        judgments = [j("c1", "CONFLICT", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", {"or": ["c1", "missing"]}, [], ["c1"], judgments, SOURCES)

    def test_malformed_expression_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        for expr in ({}, [], None, {"and": []}, {"xor": ["c1"]}):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                adjudicate("rec-1", expr, [], ["c1"], judgments, SOURCES)

    def test_expression_referencing_unknown_constraint_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "nope", [], ["c1"], judgments, SOURCES)


class InputShapeTests(unittest.TestCase):
    def test_judgments_not_a_list_rejected(self):
        for bad in (None, "x", {"c1": "MATCH"}, ("c1",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], ["c1"], bad, SOURCES)

    def test_judgment_not_a_dict_rejected(self):
        for bad in (None, "x", 42, ["c1"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], ["c1"], [bad], SOURCES)

    def test_judgment_missing_key_rejected(self):
        judgment = j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])
        for key in ("constraint_id", "status", "evidence", "reason"):
            broken = dict(judgment)
            del broken[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], ["c1"], [broken], SOURCES)

    def test_judgment_extra_key_rejected(self):
        judgment = j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])
        judgment["note"] = "x"
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1"], [judgment], SOURCES)

    def test_blank_reason_rejected(self):
        for reason in ("", "   ", "\t\n"):
            with self.subTest(reason=repr(reason)), self.assertRaises(ValueError):
                adjudicate(
                    "rec-1",
                    "c1",
                    [],
                    ["c1"],
                    [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)], reason)],
                    SOURCES,
                )

    def test_non_string_reason_rejected(self):
        for reason in (None, 42, True, []):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                adjudicate(
                    "rec-1",
                    "c1",
                    [],
                    ["c1"],
                    [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)], reason)],
                    SOURCES,
                )

    def test_invalid_status_rejected(self):
        for status in ("match", "PARTIAL", "", None, True):
            with self.subTest(status=status), self.assertRaises(ValueError):
                adjudicate(
                    "rec-1",
                    "c1",
                    [],
                    ["c1"],
                    [j("c1", status, [ev("rec-1", "sky", 4, 7)])],
                    SOURCES,
                )

    def test_empty_judgment_constraint_id_rejected(self):
        with self.assertRaises(ValueError):
            adjudicate(
                "rec-1",
                "c1",
                [],
                ["c1"],
                [j("", "MATCH", [ev("rec-1", "sky", 4, 7)])],
                SOURCES,
            )


class ConstraintIdsTests(unittest.TestCase):
    def test_constraint_ids_not_a_list_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        for bad in (None, "c1", {"c1"}, ("c1",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], bad, judgments, SOURCES)

    def test_duplicate_constraint_ids_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], ["c1", "c1"], judgments, SOURCES)

    def test_empty_constraint_id_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], [""], judgments, SOURCES)

    def test_non_string_constraint_id_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-1", "c1", [], [1], judgments, SOURCES)


class RecordAndSourceTests(unittest.TestCase):
    def test_record_id_not_in_sources_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("rec-2", "c1", [], ["c1"], judgments, SOURCES)

    def test_empty_record_id_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        with self.assertRaises(ValueError):
            adjudicate("", "c1", [], ["c1"], judgments, SOURCES)

    def test_non_string_record_id_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        for bad in (None, 42, True, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate(bad, "c1", [], ["c1"], judgments, SOURCES)

    def test_invalid_sources_rejected(self):
        judgments = [j("c1", "MATCH", [ev("rec-1", "sky", 4, 7)])]
        for bad in (None, [], "rec-1", {"": "x"}, {"rec-1": 42}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                adjudicate("rec-1", "c1", [], ["c1"], judgments, bad)


if __name__ == "__main__":
    unittest.main()
