"""Ensure the public sample index stays in sync with the Python engine."""
import json
import unittest

from scripts.demo_index import FIX, OUT, build, render
from src.semantic_query.temporal_view import project


class BrowserExamples(unittest.TestCase):
    def test_current_index(self):
        self.assertEqual(OUT.read_text(encoding="utf-8"), render())

    def test_service_scope_and_verdicts(self):
        index = build()
        expected = json.loads((FIX / "requests/service-labels.json").read_bytes())
        actual = {}
        for ticket in index["tickets"]:
            facts = ticket["facts"]
            actual[ticket["id"]] = index["combine"][facts["异响"][0]][facts["轴承磨损"][0]]
        self.assertEqual(actual, expected)
        self.assertEqual([t["id"] for t in index["tickets"]
                          if t["facts"]["磨损导致异响"][0] == "MATCH"], ["e"])

    def test_each_pair_of_time_controls(self):
        data = build()
        events = [{k: v for k, v in row.items() if k != "utterance"} for row in data["memory"]]
        self.assertEqual({e["id"] for e in events}, {"m1", "m2", "m3", "m4", "m6"})
        history = data["history"]
        for at in range(51):
            recorded = history[max(t for t in history if t <= at)]
            for known in range(51):
                selected = recorded[max(k for k in recorded if k <= known)]
                self.assertEqual(selected, project(events, at=at, known_at=known, mode="history"))
