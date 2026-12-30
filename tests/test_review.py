import unittest, json
from unittest.mock import Mock
from src.semantic_query.reviewer import review_page, support_for


class Support(unittest.TestCase):
    def setUp(self):
        self.plan = dict(
            required_constraints=[{"id": "color", "definition": "red"}],
            optional_constraints=[],
            exclusion_constraints=[],
        )
        self.result = dict(
            record_id="one",
            judgment_model="primary",
            execution_status="SUCCESS",
            constraint_judgments=[
                dict(
                    constraint_id="color",
                    reason="private-primary-explanation",
                    status="MATCH",
                    evidence=[dict(quote="yellow", source_id="one", start=0, end=6)],
                )
            ],
        )
        self.reviewer = Mock(model="second")

    def test_disagreement(self):
        self.reviewer.complete.return_value = '{"color":"contradiction"}'
        reply = review_page({"results": [self.result]}, self.plan, self.reviewer)
        self.assertEqual(reply["review_required_ids"], ["one"])
        sent = self.reviewer.complete.call_args.args[0][0]["content"]
        self.assertNotIn("private-primary-explanation", sent)
        self.assertNotIn("MATCH", sent)
        self.assertIn("yellow", sent)

    def test_invalid(self):
        self.reviewer.complete.return_value = '{"color":"neutral","color":"entailment"}'
        reply = review_page({"results": [self.result]}, self.plan, self.reviewer)
        self.assertEqual(reply["records"]["one"]["execution_status"], "ERROR")
        self.assertEqual(reply["review_required_ids"], ["one"])

    def test_self_review(self):
        with self.assertRaises(ValueError):
            support_for(self.result, self.plan, Mock(model="PRIMARY"))
