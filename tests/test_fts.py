import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from semantic_query.adapters.fts import fts5_available, search_fts
from semantic_query.adapters.sqlite_adapter import search_keywords


class FtsSearchTests(unittest.TestCase):
    def setUp(self):
        if not fts5_available():
            self.skipTest("SQLite FTS5 is unavailable")
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(
            "CREATE TABLE records (id TEXT PRIMARY KEY, text TEXT, source TEXT)"
        )

    def tearDown(self):
        self.conn.close()

    def add(self, *rows):
        self.conn.executemany("INSERT INTO records VALUES (?, ?, ?)", rows)

    def test_validation_matches_substring_search(self):
        cases = [
            (None, "AND", None),
            ([], "AND", None),
            (("crisp",), "AND", None),
            ([""], "AND", None),
            (["\0"], "AND", None),
            ([1], "AND", None),
            (["crisp"], "and", None),
            (["crisp"], "XOR", None),
            (["crisp"], "AND", []),
            (["crisp"], "AND", {"text": "crisp"}),
            (["crisp"], "AND", {"source": 1}),
            (["crisp"], "AND", {"id": "\0"}),
        ]
        for terms, operator, filters in cases:
            with self.subTest(terms=terms, operator=operator, filters=filters):
                with self.assertRaises(ValueError) as expected:
                    search_keywords(
                        self.conn, terms, operator=operator, filters=filters
                    )
                with self.assertRaises(ValueError) as actual:
                    search_fts(self.conn, terms, operator=operator, filters=filters)
                self.assertEqual(str(actual.exception), str(expected.exception))

    def test_and_or_and_id_order(self):
        self.add(
            ("z", "red apple", "s"),
            ("a", "red fruit", "s"),
            ("m", "apple fruit", "s"),
        )
        self.assertEqual(search_fts(self.conn, ["red", "apple"]), ["z"])
        self.assertEqual(
            search_fts(self.conn, ["red", "apple"], operator="OR"), ["a", "m", "z"]
        )

    def test_filters_are_exact_and_combined(self):
        self.add(
            ("b", "red apple", "one"),
            ("a", "red apple", "two"),
            ("c", "red apple", ""),
        )
        self.assertEqual(
            search_fts(self.conn, ["red"], filters={"source": "one"}), ["b"]
        )
        self.assertEqual(
            search_fts(
                self.conn, ["red"], filters={"id": "a", "source": "two"}
            ),
            ["a"],
        )
        self.assertEqual(search_fts(self.conn, ["red"], filters={"source": ""}), ["c"])

    def test_identical_text_keeps_distinct_ids(self):
        self.add(("b", "same words", "s"), ("a", "same words", "s"))
        self.assertEqual(search_fts(self.conn, ["same words"]), ["a", "b"])

    def test_operators_and_quotes_are_literal_phrase_content(self):
        self.add(
            ("and", "rock AND roll", "s"),
            ("or", "this OR that", "s"),
            ("quoted", 'say "hello" now', "s"),
            ("phrase", "apple OR banana", "s"),
            ("apple", "apple only", "s"),
            ("banana", "banana only", "s"),
        )
        self.assertEqual(search_fts(self.conn, ["AND"]), ["and"])
        self.assertEqual(search_fts(self.conn, ["OR"]), ["or", "phrase"])
        self.assertEqual(search_fts(self.conn, ['"hello"']), ["quoted"])
        self.assertEqual(search_fts(self.conn, ["apple OR banana"]), ["phrase"])
        self.assertEqual(search_fts(self.conn, ['red" OR "banana']), [])

    def test_whole_token_differs_from_substring_control(self):
        self.add(("a", "Honeycrisp apple", "s"), ("b", "crisp apple", "s"))
        self.assertEqual(search_keywords(self.conn, ["crisp"]), ["a", "b"])
        self.assertEqual(search_fts(self.conn, ["crisp"]), ["b"])
        self.assertEqual(search_fts(self.conn, ["honeycrisp"]), ["a"])

    def test_caller_connection_is_unchanged(self):
        self.add(("b", "same words", "s"), ("a", "other words", "t"))
        before = self.conn.execute("SELECT * FROM records ORDER BY id").fetchall()
        changes = self.conn.total_changes
        self.assertEqual(search_fts(self.conn, ["words"]), ["a", "b"])
        self.assertEqual(
            self.conn.execute("SELECT * FROM records ORDER BY id").fetchall(), before
        )
        self.assertEqual(self.conn.total_changes, changes)

    def test_unavailable_probe_raises_runtime_error(self):
        with patch(
            "semantic_query.adapters.fts.sqlite3.connect",
            side_effect=sqlite3.OperationalError("no fts5"),
        ):
            self.assertFalse(fts5_available())
            with self.assertRaisesRegex(RuntimeError, "FTS5"):
                search_fts(self.conn, ["words"])


if __name__ == "__main__":
    unittest.main()
