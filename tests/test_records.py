import json
import sys
import unittest
from itertools import islice
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from semantic_query.sources.records import Record, parse_jsonl  # noqa: E402


def line(obj):
    return json.dumps(obj, ensure_ascii=False)


def rows():
    return [
        {"id": "a", "text": "  héllo wörld \n", "timestamp": "2024-01-01"},
        {"id": "b", "text": "second", "source": "ignored", "metadata": {"k": "v"}},
        {"id": "c", "text": "  héllo wörld \n", "context": "ctx"},
        {"id": "d", "text": "tab\there"},
        {"id": "e", "text": "last"},
    ]


def records():
    return list(parse_jsonl([line(o) for o in rows()], "src"))


class RecordTests(unittest.TestCase):
    def test_defaults_and_frozen(self):
        r = Record("x", "t", "s")
        self.assertEqual(r.metadata, {})
        self.assertIsNone(r.timestamp)
        self.assertIsNone(r.context)
        with self.assertRaises(Exception):
            r.id = "y"

    def test_validation(self):
        bad = [
            ("", "t", "s", {}), (1, "t", "s", {}), ("  ", "t", "s", {}),
            ("x", None, "s", {}), ("x", "t", "", {}),
            ("x", "t", "s", None), ("x", "t", "s", []),
            ("x", "t", "s", {}, 5), ("x", "t", "s", {}, None, 7),
        ]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(ValueError):
                Record(*args)


class ParseTests(unittest.TestCase):
    def test_text_preserved_and_source_authoritative(self):
        rs = records()
        self.assertEqual([r.id for r in rs], ["a", "b", "c", "d", "e"])
        self.assertEqual(rs[0].text, "  héllo wörld \n")
        self.assertEqual(rs[3].text, "tab\there")
        self.assertTrue(all(r.source == "src" for r in rs))
        self.assertEqual(rs[0].timestamp, "2024-01-01")
        self.assertEqual(rs[1].metadata, {"k": "v"})
        self.assertEqual(rs[2].context, "ctx")
        self.assertEqual(rs[4].metadata, {})
        rs[0].metadata["added"] = 1
        self.assertEqual(rs[0].metadata, {"added": 1})  # shallow freeze

    def test_blank_lines_skipped_but_counted(self):
        text = "\n".join(["", " ", line({"id": "a", "text": "x"}), "",
                          "{bad", ""])
        with self.assertRaisesRegex(ValueError, r"line 5"):
            list(parse_jsonl(text.splitlines(), "src"))

    def test_lazy_pagination_with_islice(self):
        lines = [line(o) for o in rows()[:2]] + ["{bad"]
        first = list(islice(parse_jsonl(iter(lines), "src"), 2))
        self.assertEqual([r.id for r in first], ["a", "b"])

    def test_stable_under_reorder(self):
        rev = list(reversed(rows()))
        rs = parse_jsonl([line(o) for o in rev], "src")
        by_id = {r.id: (r.text, r.metadata, r.timestamp, r.context) for r in rs}
        self.assertEqual(by_id["a"], ("  héllo wörld \n", {}, "2024-01-01", None))
        self.assertEqual(by_id["e"], ("last", {}, None, None))

    def test_duplicate_text_distinct_ids(self):
        rs = records()
        self.assertEqual(rs[0].text, rs[2].text)
        self.assertNotEqual(rs[0].id, rs[2].id)

    def test_errors_have_line_number_and_no_data(self):
        cases = {
            "invalid": "{bad json",
            "dupkey": '{"id":"a","id":"b","text":"x"}',
            "nonobj": '[{"id":"a"}]',
            "noid": '{"text":"x"}',
            "blankid": '{"id":"  ","text":"x"}',
            "badtext": '{"id":"a","text":5}',
            "badmeta": '{"id":"a","text":"x","metadata":[1]}',
            "badts": '{"id":"a","text":"x","timestamp":5}',
            "badctx": '{"id":"a","text":"x","context":5}',
        }
        for name, body in cases.items():
            with self.subTest(name):
                lines = ["", line({"id": "z", "text": "ok"}), body]
                with self.assertRaises(ValueError) as cm:
                    list(parse_jsonl(lines, "src"))
                self.assertRegex(str(cm.exception), r"line 3")
                self.assertNotIn("bad json", str(cm.exception))
                self.assertNotIn("secre", str(cm.exception))

    def test_non_finite_constants_rejected(self):
        bodies = [
            '{"id":"a","text":"x","metadata":{"score":NaN}}',
            '{"id":"a","text":"x","extra":[Infinity,-Infinity]}',
            '{"id":"a","text":"x","timestamp":NaN}',
            '{"id":"a","text":"x","metadata":Infinity}',
        ]
        for body in bodies:
            with self.subTest(body):
                lines = [line({"id": "z", "text": "ok"}), body]
                with self.assertRaises(ValueError) as cm:
                    list(parse_jsonl(lines, "src"))
                self.assertRegex(str(cm.exception), r"line 2")
                self.assertNotIn("Infinity", str(cm.exception))

    def test_non_string_lines_raise_value_error(self):
        for raw in (5, None, b'{"id":"a","text":"x"}', ["x"], {"id": "a"}):
            with self.subTest(raw=raw):
                lines = [line({"id": "z", "text": "ok"}), raw]
                with self.assertRaises(ValueError) as cm:
                    list(parse_jsonl(lines, "src"))
                self.assertRegex(str(cm.exception), r"line 2")
                self.assertNotIn("ok", str(cm.exception))

    def test_duplicate_id(self):
        lines = [line({"id": "a", "text": "one"}), "", line({"id": "a", "text": "two"})]
        with self.assertRaisesRegex(ValueError, r"line 3"):
            list(parse_jsonl(lines, "src"))


if __name__ == "__main__":
    unittest.main()
