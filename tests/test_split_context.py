import json, unittest
from scripts.complete_scan import split_context, fingerprint
from src.semantic_query.context_review import collect
from src.semantic_query.sources.logs import parse_log


class ContextSplit(unittest.TestCase):
    def test_boundaries_trust_and_original_scope(self):
        rows = parse_log(
            """2026-01-01T00:00:00Z trace_id=private request_id=one primary
2026-01-01T08:00:01+08:00 request_id=one trace_id=private boundary
2026-01-01T00:00:01.000001Z trace_id=private request_id=one outside
2026-01-01T00:00:00Z msg trace_id=private request_id=one decoy
2026-01-01T00:00:00 trace_id=private request_id=one naive
2026-01-01T00:00:00Z trace_id=private request_id=two separate
""",
            "a.log",
        )
        rows += parse_log(rows[0].text, "b.log")
        child = rows[1:]
        rest = {r.id: "UNKNOWN" for r in child}
        result = split_context(rows, {rows[0].id: "MATCH"}, rest, 1)
        self.assertEqual(result["follow_up_ids"], [rows[1].id])
        self.assertEqual(result["untrusted_ids"], sorted(r.id for r in rows[3:5]))
        self.assertNotIn("private", json.dumps(result))
        for row in child:

            def total(scope):
                return collect(scope, fingerprint(scope), row.id, 1)[0]["total"]

            self.assertEqual(
                total(rows) - total(child), int(row.id in result["follow_up_ids"])
            )
        with self.assertRaises(ValueError):
            split_context(child, {rows[0].id: "MATCH"}, rest, 1)
        with self.assertRaises(ValueError):
            split_context(rows, {rows[0].id: "MATCH"}, rest, 0)

    def test_truncation(self):
        rows = parse_log(
            "2026-01-01T00:00:00Z trace_id=a request_id=b duplicate\n" * 22, "a.log"
        )
        for n in (21, 22):
            selected = rows[:n]
            anchor = selected[-1].id
            report = split_context(
                selected, {r.id: "MATCH" for r in selected[:-1]}, {anchor: "ERROR"}, 1
            )
            self.assertEqual(report["missing_links"], n - 1)
            self.assertEqual(report["truncated_ids"], [anchor] if n == 22 else [])
            self.assertEqual(report["follow_up_ids"], [anchor] if n == 21 else [])
            self.assertEqual(
                collect(selected, fingerprint(selected), anchor, 1)[0]["truncated"],
                n == 22,
            )
