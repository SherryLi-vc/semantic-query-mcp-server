import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from semantic_query.adapters.sqlite_adapter import search_keywords


class SearchKeywordsTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE TABLE records (id TEXT PRIMARY KEY, text TEXT, source TEXT)"
        )
        self.conn.executemany(
            "INSERT INTO records VALUES (?, ?, ?)",
            [
                ("01", "Honeycrisp apple", "orchard"),
                ("02", "crisp apple", "orchard"),
                ("03", "Honeycrisp tart", "market"),
                ("04", "100% fresh_under\\tree", "market"),
                ("05", "りんご 🍎 蜜", "市場"),
                ("06", "same text", "a"),
                ("07", "same text", "b"),
            ],
        )

    def tearDown(self):
        self.conn.close()

    def test_and_or_substrings_and_stable_order(self):
        self.assertEqual(
            search_keywords(self.conn, ["crisp", "apple"]), ["01", "02"]
        )
        self.assertEqual(
            search_keywords(self.conn, ["tart", "蜜"], operator="OR"), ["03", "05"]
        )
        self.assertEqual(search_keywords(self.conn, ["same text"]), ["06", "07"])

    def test_exact_filters(self):
        self.assertEqual(
            search_keywords(self.conn, ["crisp"], filters={"source": "orchard"}),
            ["01", "02"],
        )
        self.assertEqual(
            search_keywords(self.conn, ["crisp"], filters={"id": "03"}), ["03"]
        )
        self.assertEqual(
            search_keywords(self.conn, ["crisp"], filters={"source": "orch"}), []
        )

    def test_like_wildcards_and_escape_are_literal(self):
        for term in ("%", "_", "\\", "100% fresh_under\\tree"):
            with self.subTest(term=term):
                self.assertEqual(search_keywords(self.conn, [term]), ["04"])
        self.assertEqual(search_keywords(self.conn, ["%apple"]), [])

    def test_terms_and_filters_do_not_inject_sql(self):
        injected = "' OR 1=1 --"
        self.assertEqual(search_keywords(self.conn, [injected]), [])
        self.assertEqual(
            search_keywords(self.conn, ["crisp"], filters={"source": injected}), []
        )

    def test_multilingual_text_and_filter(self):
        self.assertEqual(
            search_keywords(self.conn, ["りんご", "蜜"], filters={"source": "市場"}),
            ["05"],
        )

    def test_invalid_inputs(self):
        invalid_calls = [
            ([], "AND", None),
            (("crisp",), "AND", None),
            ("crisp", "AND", None),
            ([""], "AND", None),
            (["  "], "AND", None),
            (["crisp", 1], "AND", None),
            (["a\0b"], "AND", None),
            (["crisp"], "and", None),
            (["crisp"], "XOR", None),
            (["crisp"], "AND", []),
            (["crisp"], "AND", {"text": "crisp"}),
            (["crisp"], "AND", {"id": 1}),
            (["crisp"], "AND", {"source": "a\0b"}),
        ]
        for terms, operator, filters in invalid_calls:
            with self.subTest(terms=terms, operator=operator, filters=filters):
                with self.assertRaises(ValueError):
                    search_keywords(
                        self.conn, terms, operator=operator, filters=filters
                    )


if __name__ == "__main__":
    unittest.main()
