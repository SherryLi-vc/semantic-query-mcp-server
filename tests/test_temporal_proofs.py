import itertools
import unittest
from copy import deepcopy
from random import Random

from scripts.field_audit import freeze, verify_sources
from src.semantic_query.field_timeline import summarize, verify_timeline
from src.semantic_query.temporal_view import project
from tests.test_indexed_fields import Fixture


class TemporalProofs(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare("memory")
        self.build()
        self.review()
        self.service = self.api()

    def history(self, **options):
        req = dict(
            self.request,
            time_view={"mode": "history", "at": 45, "known_at": 45},
            timeline=True,
        )
        req.update(options)
        first = self.service.begin(req, 1)
        out = self.service.page(first["query_id"], export=True)
        verify_timeline(out, profile=self.profile, request=req)
        return req, out

    def test_source_identity(self):
        req, base = self.history()
        verify_sources(base, self.profile, req)
        for key, value in [
            ("owner", "foreign"),
            ("id", "other"),
            ("rev", True),
            ("rev", 2),
            ("deleted", True),
        ]:
            out = deepcopy(base)
            out["results"][0]["original"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_sources(out, self.profile, req)

    def test_recounted_status_tampering(self):
        req, base = self.history()
        for rid, wrong in [
            ("m1", "ACTIVE"),
            ("m3", "SUPERSEDED"),
            ("m2", "SUPERSEDED"),
            ("m4", "REVIEW_REQUIRED"),
        ]:
            with self.subTest(rid=rid):
                out = deepcopy(base)
                next(r for r in out["results"] if r["id"] == rid)["temporal"] = wrong
                out["timeline"] = summarize(
                    out["results"], req["time_view"], self.profile.temporal.model_dump()
                )
                with self.assertRaises(ValueError):
                    freeze(out)

    def test_hit_time_and_subject(self):
        for flag in (True, False):
            req, base = self.history(timeline=flag)
            for attr in ["subject", "absent", "until", "occurred", "recorded"]:
                out = deepcopy(base)
                hit = next(r for r in out["results"] if r["id"] == "m1")["evidence"][0]
                if attr == "subject":
                    hit["subject"] = "peer"
                elif attr == "absent":
                    del hit["time"]
                else:
                    hit["time"][attr] = 777
                with (
                    self.subTest(attr=attr, timeline=flag),
                    self.assertRaises(ValueError),
                ):
                    verify_timeline(out, profile=self.profile, request=req)

    def test_only_target_survives_filter(self):
        req, out = self.history(filters=[{"field": "turn", "op": "eq", "value": "m1"}])
        self.assertEqual([r["temporal"] for r in out["results"]], ["SUPERSEDED"])
        self.assertIs(out["timeline"]["filtered"], True)
        freeze(out)
        for value in ("", None, " "):
            changed = dict(req, filters=[{"field": "turn", "op": "eq", "value": value}])
            with self.assertRaises(ValueError):
                verify_timeline(out, profile=self.profile, request=changed)

    def test_request_clock_and_time_are_bound(self):
        req, out = self.history()
        wrong = deepcopy(out)
        wrong["timeline"]["clock"]["recorded"] = "occurred"
        with self.assertRaises(ValueError):
            verify_timeline(wrong, profile=self.profile, request=req)
        out["timeline"]["time_view"]["known_at"] += 1
        with self.assertRaises(ValueError):
            verify_timeline(out, profile=self.profile, request=req)

    def test_reject_future_and_falsely_visible_predecessor_without_summary(self):
        req, base = self.history(timeline=False)
        for name, val in [("recorded", 99), ("occurred", 99), ("replaces", "absent")]:
            out = deepcopy(base)
            next(r for r in out["results"] if r["id"] == "m3")["original"][name] = val
            with self.assertRaises(ValueError):
                verify_timeline(out, profile=self.profile, request=req)

    def test_invalid_current_state_even_when_filtered(self):
        req, out = self.history(
            time_view={"mode": "current", "at": 45, "known_at": 45},
            filters=[{"field": "turn", "op": "eq", "value": "m3"}],
        )
        out["results"][0]["temporal"] = "SUPERSEDED"
        out["timeline"] = summarize(
            out["results"],
            req["time_view"],
            self.profile.temporal.model_dump(),
            filtered=True,
        )
        with self.assertRaises(ValueError):
            verify_timeline(out, profile=self.profile, request=req)

    def test_projection_subsets(self):
        # Filter after resolving supersession, just like the search engine.
        rng = Random(33205)
        clock = self.profile.temporal.model_dump()
        for index in range(10):
            events = [
                {
                    "id": str(i),
                    "subject": "q",
                    "slot": "x",
                    "value": str(rng.randrange(3)),
                    "occurred": i,
                    "recorded": i + rng.randrange(3),
                    "until": rng.choice([None, i + 2]),
                    "replaces": rng.choice([None, *map(str, range(i))]),
                }
                for i in range(5)
            ]
            for mode in ["history", "current", "as_of"]:
                view = {"mode": mode, "at": 5, "known_at": 5}
                states = project(events, **view)
                for mask in itertools.product((False, True), repeat=len(states)):
                    visible = {k for k, ok in zip(states, mask, strict=True) if ok}
                    rows = []
                    for e in events:
                        if e["id"] not in visible:
                            continue
                        source = dict(e)
                        if source["replaces"] not in visible:
                            source["replaces"] = None
                        rows.append(
                            {
                                "id": e["id"],
                                "original": source,
                                "temporal": states[e["id"]],
                                "execution": "PENDING",
                                "status": None,
                                "evidence": [],
                            }
                        )
                    summary = summarize(rows, view, clock, filtered=True)
                    verify_timeline(
                        {
                            "timeline": summary,
                            "results": rows,
                            "counts": summary["totals"],
                        }
                    )
