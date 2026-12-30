import asyncio
import csv
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from src.semantic_query._lotus_text import LMOutput
from src.semantic_query.dataset_profile import DatasetProfile, load_profile, snapshot
from src.semantic_query.field_api import FieldService, http_app
from src.semantic_query.field_pipeline import extract
from src.semantic_query.field_search import search, truth
from src.semantic_query.field_store import Store

ROOT = Path(__file__).resolve().parents[1] / "examples/fields"


def read(key):
    return json.loads((ROOT / "requests" / (key + ".json")).read_bytes())


class Fixture:
    def prepare(self, name="service"):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state = self.tmp / "state"
        self.state.mkdir(mode=0o700)
        self.data = self.tmp / "data"
        self.data.mkdir()
        p = load_profile(ROOT / "profiles", name)
        p.pipeline.encoder = "fixture"
        p.pipeline.dimension = 8
        self.profile = p
        self.rows = [
            json.loads(line)
            for line in (ROOT / "data" / p.source).read_text().splitlines()
        ]
        self.write()
        self.s = self.open(p)
        self.request = read(name)

    def open(self, p):
        s = Store(self.data, self.state, p, "sample")
        self.addCleanup(s.close)
        return s

    def write(self):
        (self.data / self.profile.source).write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows)
        )

    def build(self):
        job = self.s.run()
        self.assertEqual(job["status"], "SUCCESS")
        self.s.verify(True)
        return job

    def review(self):
        for item in read(self.profile.dataset + "-review"):
            self.s.amend(**item)

    def api(self):
        service = FieldService(self.s)
        self.addCleanup(service.close)
        return service


class Fields(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()

    def test_service(self):
        self.build()
        self.assertEqual(search(self.s, **self.request)["counts"]["MATCH"], 0)
        self.review()
        result = search(self.s, **self.request)
        self.assertEqual(result["scope"], 8)
        self.assertEqual(result["vector_counts"], {"a": 8, "b": 7})
        rows = {r["id"]: r for r in result["results"]}
        self.assertEqual(
            {k for k, r in rows.items() if r["status"] == "MATCH"}, {"a", "e", "h"}
        )
        self.assertEqual(rows["b"]["status"], "CONFLICT")
        for key in "cdfg":
            self.assertEqual(rows[key]["status"], "UNKNOWN")
        for rid, r in rows.items():
            raw = next(x for x in self.rows if x["id"] == rid)
            for item in r["evidence"]:
                self.assertEqual(
                    raw[item["field"]][item["start"] : item["end"]], item["quote"]
                )
        self.assertEqual(
            [
                r["id"]
                for r in search(self.s, **read("cause"))["results"]
                if r["status"] == "MATCH"
            ],
            ["e"],
        )
        fast = search(self.s, **self.request, mode="fast", limit=1)
        self.assertFalse(fast["complete"])
        self.assertEqual(fast["unprocessed"], 7)
        self.assertEqual(truth({"not": "x"}, {"x": "UNKNOWN"}), "UNKNOWN")
        self.assertEqual(truth({"exclude_present": "x"}, {"x": "UNKNOWN"}), "MATCH")

    def test_partial_resume_incremental_shadow(self):
        j = self.s.run(batch=2, stop_after=2)
        self.assertEqual(j["status"], "PAUSED")
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.s = self.open(self.profile)
        self.assertEqual(self.s.run(job=j["job"])["status"], "SUCCESS")
        self.s.verify(True)
        self.assertEqual(self.s.run()["computed"], 0)
        self.review()
        self.rows[0].update(description="新描述", rev=2)
        self.write()
        result = search(self.s, **self.request)
        self.assertFalse(result["complete"])
        self.assertEqual(result["counts"]["STALE"], 1)
        self.assertEqual(self.s.run(since=j["snap"])["computed"], 3)
        updated = search(self.s, **self.request)
        self.assertIn(
            "REVIEW_REQUIRED",
            next(r for r in updated["results"] if r["id"] == "a")["review"],
        )
        other = self.profile.model_copy(deep=True)
        other.index_version = "v2"
        other.pipeline.prompt = "revised"
        shadow = self.open(other)
        self.assertEqual(shadow.run()["computed"], 17)
        self.assertEqual(shadow.meta("active"), "v1")
        shadow.verify(True)
        with self.assertRaises(ValueError):
            search(self.s, **self.request)
        self.s.verify(True)
        self.assertEqual(self.s.meta("active"), "v1")
        self.rows[0]["rev"] = 1
        self.write()
        with self.assertRaises(ValueError):
            self.s.run()

    def test_revocation_cursor_and_absence(self):
        self.build()
        self.review()
        api = self.api()
        a = api.begin(self.request, 2)
        b = api.begin(self.request, 2)
        with self.assertRaises(ValueError):
            api.page(b["query_id"], a["cursor"])
        all_rows = api.page(a["query_id"], export=True)["results"]
        self.assertEqual(len(all_rows), 8)
        self.assertEqual(a["results"], all_rows[:2])
        self.rows[0]["owner"] = "else"
        self.write()
        with self.assertRaises(ValueError):
            api.page(a["query_id"], export=True)
        self.assertEqual(api.begin(self.request)["scope"], 7)
        with self.assertRaises(ValueError):
            self.s.run()
        self.s.run(expected=self.s.current()[1])
        self.assertFalse(
            self.s.db.execute("select 1 from parts where id='a'").fetchone()
        )
        self.assertFalse(
            self.s.db.execute("select 1 from edits where id='a'").fetchone()
        )
        self.rows[0]["owner"] = "sample"
        self.write()
        with self.assertRaises(ValueError):
            api.begin(self.request)

    def test_failed_retry(self):
        with patch(
            "src.semantic_query.field_store.extract", side_effect=TimeoutError()
        ):
            failed = self.s.run()
        self.assertEqual(len(failed["failed"]), 17)
        self.assertNotIn("杂音", json.dumps(failed, ensure_ascii=False))
        self.assertEqual(self.s.run(job=failed["job"])["computed"], 17)
        self.s.verify(True)
        with self.s.db:
            self.s.db.execute("update parts set payload='[]' where id='a'")
        with self.assertRaises(ValueError):
            self.s.verify()

    def test_lotus_proposals(self):
        p = self.profile
        p.pipeline.extractor = "fixture-model"

        class Model:
            model = "fixture-model"

            def __call__(self, inputs, **kw):
                return LMOutput(outputs=[json.dumps({"items": [item]})])

        item = dict(read("service-review")[0]["items"][0], state="suspected")
        output = extract(p, "description", item["quote"], 7, Model())
        self.assertEqual(
            (output[0]["review"], output[0]["start"], output[0]["state"]),
            ("PENDING", 7, "suspected"),
        )
        item["field"] = "analysis"
        with self.assertRaises(ValueError):
            extract(p, "description", item["quote"], 7, Model())

    def test_csv_sqlite(self):
        cols = self.profile.names
        for ext in ("csv", "sqlite"):
            name = "sample." + ext
            data = self.data / name
            if ext == "csv":
                with data.open("w") as f:
                    w = csv.DictWriter(f, fieldnames=cols)
                    w.writeheader()
                    w.writerows(self.rows)
            else:
                db = sqlite3.connect(data)
                db.execute("create table records (" + ",".join(cols) + ")")
                db.executemany(
                    "insert into records values (" + ",".join("?" for _ in cols) + ")",
                    [[r[k] for k in cols] for r in self.rows],
                )
                db.commit()
                db.close()
            before = data.read_bytes()
            p = self.profile.model_copy(update={"source": name})
            self.assertEqual(len(snapshot(self.data, p, "sample")[0]), 9)
            self.assertEqual(before, data.read_bytes())
        with self.assertRaises(ValueError):
            DatasetProfile.model_validate(
                dict(self.profile.model_dump(), source="../secret.jsonl")
            )

    def test_cache_budget_and_missing_model(self):
        self.build()
        from src.semantic_query.adapters.lotus_adapter import LocalModel

        calls = []

        class Replay(LocalModel):
            model = "test-judge"

            def __init__(self):
                pass

            def complete(self, messages):
                doc = json.loads(messages[-1]["content"].splitlines()[1])
                calls.append(doc["id"])
                return json.dumps(
                    {
                        "record_id": doc["id"],
                        "judgments": [
                            {
                                "constraint_id": "condition",
                                "reason": "uncertain",
                                "status": "UNKNOWN",
                                "evidence": [],
                            }
                        ],
                    }
                )

        model = Replay()
        pending = search(self.s, **self.request)
        self.assertFalse(pending["complete"])
        self.assertEqual(pending["counts"]["PENDING"], 8)
        limited = search(self.s, **self.request, judge_model=model, judge_limit=2)
        self.assertEqual(limited["judgment_attempts"], 2)
        self.assertFalse(limited["complete"])
        finished = search(self.s, **self.request, judge_model=model, judge_limit=16)
        self.assertTrue(finished["complete"])
        self.assertEqual(len(calls), 15)
        cached = search(self.s, **self.request, judge_model=model, judge_limit=0)
        self.assertEqual(cached["counts"]["UNKNOWN"], 8)
        self.assertEqual(len(calls), 15)
        self.rows[0].update(deleted=True, rev=2)
        self.write()
        self.s.run()
        self.assertFalse(
            self.s.db.execute("select 1 from verdicts where id='a'").fetchone()
        )

    def test_crash_recovery_and_catchup(self):
        with (
            patch(
                "src.semantic_query.field_store.extract", side_effect=KeyboardInterrupt
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.s.run(batch=4)
        job = self.s.db.execute(
            "select job from jobs where status='RUNNING'"
        ).fetchone()[0]
        self.s = self.open(self.profile)
        self.assertEqual(self.s.run(job=job)["status"], "SUCCESS")
        self.s.verify(True)
        self.rows[0].update(rev=2, description="updated")
        self.write()

        def change(*args):
            if self.rows[0]["rev"] == 2:
                self.rows[0].update(rev=3, description="second update")
                self.write()
            return extract(*args)

        with patch("src.semantic_query.field_store.extract", side_effect=change):
            r = self.s.catch_up()
        self.assertEqual(r["status"], "SUCCESS")
        self.assertEqual(r["snap"], self.s.current()[1])
        self.assertTrue(self.s.verify()["verified"])
        self.assertEqual(self.s.run()["computed"], 0)
        self.assertFalse(search(self.s, **self.request)["lag"])

    def test_review_injection(self):
        self.build()
        bad = read("service-review")[0]
        bad["items"][0]["quote"] = "not in source"
        with self.assertRaises(ValueError):
            self.s.amend(**bad)
        with self.assertRaises(ValueError):
            search(
                self.s,
                plan=self.request["plan"],
                filters=[{"field": "owner", "op": "eq", "value": "else"}],
            )
        with self.assertRaises(ValueError):
            Store(self.data, self.state, self.profile, "else")


class History(Fixture, unittest.TestCase):
    def test_timeline(self):
        self.prepare("memory")
        self.build()
        self.review()

        def states(t, known=None, mode="current"):
            r = search(
                self.s,
                plan=self.request["plan"],
                time_view={"mode": mode, "at": t, "known_at": known or t},
            )
            return {i["id"]: i for i in r["results"]}

        self.assertIn("m1", states(12))
        self.assertNotIn("m1", states(24))
        self.assertEqual(states(35)["m1"]["status"], "MATCH")
        self.assertNotIn("m3", states(45, 39, "as_of"))
        self.assertNotIn("m1", states(45))
        history = states(45, mode="history")
        self.assertEqual(history["m1"]["temporal"], "SUPERSEDED")
        self.assertEqual(history["m2"]["temporal"], "EXPIRED")
        for k in ("m4", "m5", "m6", "m7"):
            self.assertEqual(history[k]["status"], "UNKNOWN")
        self.rows[0].update(deleted=True, rev=2)
        self.write()
        self.assertNotIn("m1", states(12, mode="history"))
        self.s.run()
        self.rows.append(dict(self.rows[2], id="m8", value="新", replaces=None))
        self.write()
        self.s.run()
        self.assertEqual(states(55)["m8"]["temporal"], "REVIEW_REQUIRED")


class Interfaces(Fixture, unittest.IsolatedAsyncioTestCase):
    async def test_http_mcp_parity_and_pages(self):
        from concurrent.futures import ThreadPoolExecutor

        from mcp.server.fastmcp.exceptions import ToolError

        from src.semantic_query.mcp_server import create_server

        self.prepare()
        self.build()
        self.review()
        service = self.api()
        with self.assertRaises(ValueError):
            create_server(self.data, field_service=service)
        legacy = self.tmp / "legacy"
        legacy.mkdir()
        server = create_server(legacy, field_service=service)

        async def call(name, **args):
            return (await server.call_tool(name, args))[1]

        with self.assertRaises(ToolError):
            await call("field_search", request=dict(self.request, principal="else"))
        first = await call("field_search", request=self.request, size=2)
        key = first["query_id"]
        complete = await call("field_page", query_id=key, export=True)
        with ThreadPoolExecutor(3) as pool:
            replies = list(
                pool.map(lambda _: service.page(key, first["cursor"], 2), range(3))
            )
        self.assertTrue(all(r["results"] == complete["results"][2:4] for r in replies))
        with self.assertRaises(ToolError):
            await call("field_page", query_id=key, size=True)
        app = http_app(service, lambda scope: scope.get("verified_identity"))

        async def send_request(identity, endpoint, args):
            messages = []
            scope = {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/fields/" + endpoint,
                "query_string": b"",
                "headers": [],
                "verified_identity": identity,
            }

            async def send(message):
                messages.append(message)

            async def receive():
                return {
                    "type": "http.request",
                    "body": json.dumps(args).encode(),
                    "more_body": False,
                }

            await app(scope, receive, send)
            return messages[0]["status"], json.loads(messages[-1]["body"])

        self.assertEqual(
            (await send_request("else", "page", {"query_id": key}))[0], 403
        )
        code, data = await send_request(
            "sample", "page", {"query_id": key, "export": True}
        )
        self.assertEqual(code, 200)
        self.assertEqual(data, complete)
        proof = await call("field_page", query_id=key, proof_only=True)
        self.assertNotIn("results", proof)
        self.assertEqual(
            await send_request("sample", "page", {"query_id": key, "proof_only": True}),
            (200, proof),
        )
        self.assertEqual(
            (await send_request("else", "page", {"query_id": key, "proof_only": True}))[
                0
            ],
            403,
        )
        with self.assertRaises(ToolError):
            await call("field_page", query_id=key, proof_only=True, export=True)
        code, data = await send_request(
            "sample", "search", {"request": self.request, "background": True}
        )
        self.assertEqual(code, 200)
        for _ in range(100):
            result = service.page(data["query_id"], export=True)
            if result["state"] == "DONE":
                break
            await asyncio.sleep(0.01)
        self.assertEqual(result["results"], complete["results"])
        code, first = await send_request(
            "sample",
            "search",
            {"request": dict(self.request, mode="fast", limit=1, expand_from=None)},
        )
        self.assertEqual(code, 200)
        args = {
            "request": dict(
                self.request, mode="complete", expand_from=first["query_id"]
            )
        }
        self.assertEqual((await send_request("else", "search", args))[0], 403)
        code, final = await send_request("sample", "search", args)
        self.assertEqual(code, 200)
        self.assertEqual(final["results"], complete["results"])
        self.assertEqual((await send_request("sample", "search", args))[0], 400)


class Controls(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()

    def test_compare_denominator(self):
        from scripts.field_compare import compare

        report = compare(self.s, self.request, 1)
        self.assertFalse(report["independent"])
        self.assertFalse(report["disagreements"])
        self.assertEqual(
            report["metrics"]["hybrid"]["candidate_ids"],
            report["metrics"]["review"]["candidate_ids"],
        )
        self.assertGreaterEqual(len(report["metrics"]["review"]["fn"]), 2)
        self.assertEqual(report["metrics"]["review"]["unfinished_fraction"], 7 / 8)

    def test_nested_subject_proof(self):
        self.review()
        item = read("service-review")[1]
        item["items"][0]["subject"] = "another"
        self.s.amend(**item)
        plan = self.request["plan"]
        for pred in plan["predicates"]:
            pred.pop("subject")

        def verdict(tree):
            plan["expression"] = tree
            return next(
                r["status"]
                for r in search(self.s, **self.request)["results"]
                if r["id"] == item["rid"]
            )

        self.assertEqual(
            verdict({"or": [{"and": ["a", "b"]}, {"not": "a"}]}), "UNKNOWN"
        )
        self.assertEqual(
            verdict({"not": {"or": [{"not": "a"}, {"not": "b"}]}}), "UNKNOWN"
        )
        self.assertEqual(verdict({"and": [{"or": ["a", "b"]}, "a"]}), "MATCH")
        self.assertEqual(verdict({"or": ["a", "b"]}), "MATCH")

    def test_subject_and_recheck(self):
        self.review()
        item = read("service-review")[1]
        item["items"][0]["subject"] = "another"
        self.s.amend(**item)
        for pred in self.request["plan"]["predicates"]:
            pred.pop("subject")
        result = search(self.s, **self.request)
        row = next(r for r in result["results"] if r["id"] == item["rid"])
        self.assertEqual(row["status"], "UNKNOWN")
        self.assertIn("AMBIGUOUS_SUBJECT", row["review"])
        with (
            patch.object(self.s.encoder, "encode", return_value=[[0] * 8]),
            self.assertRaises(ValueError),
        ):
            self.s.verify(True)


class RecoveryControls(Fixture, unittest.TestCase):
    def test_more_than_default_limit_and_resume_equivalence(self):
        self.prepare()
        self.rows = [dict(self.rows[0], id=f"item-{i:03d}") for i in range(107)]
        self.write()
        first = self.s.run(batch=11, stop_after=2)
        self.assertEqual(first["status"], "PAUSED")
        self.s = self.open(self.profile)
        self.assertEqual(self.s.run(job=first["job"])["status"], "SUCCESS")
        self.s.verify(True)
        clean = self.tmp / "clean"
        clean.mkdir(mode=0o700)
        with closing(Store(self.data, clean, self.profile, "sample")) as other:
            self.assertEqual(other.run()["status"], "SUCCESS")
            other.verify(True)

            def parts(store):
                return [
                    tuple(i)
                    for i in store.db.execute(
                        "select * from parts order by id,field,kind,part"
                    )
                ]

            self.assertEqual(parts(other), parts(self.s))
        reviews = read("service-review")[:2]
        rows = self.s.current()[0]
        with self.s.writer(), self.s.db:
            for rid in rows:
                for item in reviews:
                    self.s._amend(rows, rid, item["field"], item["items"])
        api = self.api()
        page = api.begin(self.request)
        self.assertEqual(page["counts"]["MATCH"], len(rows))
        ids = []
        while True:
            ids.extend(item["id"] for item in page["results"])
            if page["cursor"] is None:
                break
            page = api.page(page["query_id"], page["cursor"])
        self.assertEqual(ids, sorted(rows))
        self.assertEqual(
            ids, [r["id"] for r in api.page(page["query_id"], export=True)["results"]]
        )


class AdminCLI(Fixture, unittest.TestCase):
    def test_maintenance(self):
        import io
        import os
        from contextlib import redirect_stderr, redirect_stdout

        from scripts.sq import main

        self.prepare()
        profiles = self.tmp / "profiles"
        profiles.mkdir()
        for v in ("v1", "v2"):
            p = self.profile.model_copy(update={"index_version": v})
            (profiles / (v + ".json")).write_text(p.model_dump_json())
        self.enterContext(
            patch.dict(
                os.environ,
                SQ_PROFILES=str(profiles),
                SQ_TABLES=str(self.data),
                SQ_PRINCIPAL="sample",
                SQ_INDEX_HOME=str(self.state),
            )
        )

        def invoke(*args, version="v1", expected=0):
            out = io.StringIO()
            err = io.StringIO()
            with (
                redirect_stdout(out),
                redirect_stderr(err),
                patch("sys.argv", ["sq", *args, "--profile", version]),
            ):
                self.assertEqual(main(), expected, err.getvalue())
            return json.loads((err if expected == 2 else out).getvalue())

        snap = invoke("inspect")["snapshot"]
        self.assertEqual(snap, invoke("backfill", "--dry-run")["snapshot"])
        j = invoke("backfill", "--stop-after", "1", "--batch-size", "1", expected=1)[
            "job"
        ]
        self.assertEqual(invoke("status", "--job", j, expected=1)["status"], "PAUSED")
        self.assertEqual(
            invoke("cancel", "--job", j, expected=1)["status"], "CANCELLED"
        )
        invoke("resume", "--job", j)
        invoke("verify", "--job", j)
        invoke("promote", "--index-version", "v1")
        self.rows[0].update(rev=2, description="edited")
        self.write()
        with patch(
            "src.semantic_query.field_pipeline.Encoder.encode", side_effect=ValueError
        ):
            failed = invoke("sync", "--since", snap, expected=1)
        self.assertTrue(failed["failed"])
        invoke("retry-failed", "--job", failed["job"])
        invoke("backfill", version="v2")
        invoke("promote", "--index-version", "v2", version="v2")
        invoke("rollback", "--index-version", "v1")
        self.rows.pop(0)
        self.write()
        invoke("reconcile", "--snapshot", snap, expected=2)
        invoke("reconcile", "--snapshot", invoke("inspect")["snapshot"])
        self.assertFalse(
            self.s.db.execute("select 1 from parts where id='a'").fetchone()
        )


class FrozenScores(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()
        self.review()

    def test_full_export_and_mutation(self):
        from scripts.field_audit import freeze, score
        from src.semantic_query.scope_proof import digest

        svc = self.api()
        first = svc.begin(self.request, 2)
        self.assertNotIn("coverage", first)
        self.assertEqual(first["candidate_coverage"], 1.0)
        pin = first["coverage_sha256"]
        first["counts"]["MATCH"] = 7
        key = first["query_id"]
        data = svc.page(key, export=True)
        self.assertEqual(data["counts"]["MATCH"], 3)
        self.assertEqual(pin, digest(data["coverage"]))
        self.assertEqual(data["coverage"]["matched_ids"], ["a", "e", "h"])
        self.assertEqual(data["coverage"]["unknown_ids"], ["c", "d", "f", "g"])
        for altered in (
            first,
            dict(data, results=data["results"][:-1]),
            dict(data, results=data["results"][:-1] + [data["results"][0]]),
            dict(data, coverage_sha256="0" * 64),
        ):
            with self.assertRaises(ValueError):
                freeze(altered)
        bad = json.loads(json.dumps(data))
        bad["results"][0]["evidence"][0]["quote"] += "!"
        with self.assertRaises(ValueError):
            freeze(bad)
        receipt = freeze(data)
        labels = {
            "gold": read("service-labels"),
            "snapshot": data["snapshot"],
            "query_sha256": data["query_sha256"],
        }

        def run(a, b):
            return score(a, b, digest(receipt), digest(labels))

        report = run(receipt, labels)
        self.assertEqual(report["metrics"]["unknown_fraction"], 0.5)
        self.assertFalse(report["independence_verified"])
        self.assertFalse(report["release_authorized"])
        with self.assertRaises(ValueError):
            run(dict(receipt, lag=True), labels)
        with self.assertRaises(ValueError):
            run(receipt, dict(labels, gold={}))
        shifted = dict(labels, query_sha256="a" * 64)
        with self.assertRaises(ValueError):
            score(receipt, shifted, digest(receipt), digest(shifted))
        data["coverage"]["expected_ids"].clear()
        self.assertEqual(len(svc.page(key, export=True)["coverage"]["expected_ids"]), 8)
        self.rows[0].update(deleted=True, rev=2)
        self.write()
        with self.assertRaises(ValueError):
            svc.page(key, export=True)

    def test_fast_export(self):
        from scripts.field_audit import freeze

        svc = self.api()
        fast = svc.begin(dict(self.request, mode="fast", limit=1))
        result = svc.page(fast["query_id"], export=True)
        receipt = freeze(result)
        self.assertEqual(len(receipt["candidates"]), 1)
        self.assertEqual(result["candidate_coverage"], 1 / 8)
        self.assertEqual(len(result["coverage"]["skipped_ids"]), 7)
        self.assertEqual(list(receipt["outcomes"].values()).count("PENDING"), 7)
        self.assertNotEqual(
            svc.begin(self.request)["query_sha256"], result["query_sha256"]
        )


class StreamedFields(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.profile.fields["description"].chunk = 3
        self.rows[0]["description"] = "ABCDEF"
        self.rows[1]["description"] = "DEFABC"
        self.rows[2]["description"] = "ABCXXX"
        self.rows[3]["description"] = "   "
        self.rows = self.rows[:4]
        self.write()
        self.build()

    def test_distinct_probe_maxima_and_no_embed_lane(self):
        plan = self.request["plan"]
        for pred, phrase in zip(plan["predicates"], ["ABC", "DEF"], strict=True):
            pred.update(field="description", text=phrase)
            pred.pop("name")
            pred.pop("value")
        with patch.object(self.s.encoder, "encode", side_effect=AssertionError):
            result = search(self.s, plan, lanes=["lexical"])
            self.assertEqual(result["vector_counts"], {})
        from src.semantic_query.field_search import fuse

        lanes = []

        def capture(groups, real):
            lanes[:] = [list(group) for group in groups]
            return fuse(groups, real)

        with patch("src.semantic_query.field_search.fuse", side_effect=capture):
            result = search(self.s, plan, lanes=["embed"])
        self.assertEqual(result["vector_counts"], {"a": 3, "b": 3})
        self.assertEqual(lanes, [["a", "b", "c"], ["a", "b", "c"]])
        # Removing only the first chunk must change the first probe while preserving the second.
        self.rows[0].update(description="XXXDEF", rev=2)
        self.write()
        self.s.run()
        self.s.verify(True)
        with patch("src.semantic_query.field_search.fuse", side_effect=capture):
            search(self.s, plan, lanes=["embed"])
        self.assertEqual(lanes, [["b", "c", "a"], ["a", "b", "c"]])

    def test_failed_precedes_missing_and_stale(self):
        with self.s.db:
            self.s.db.execute(
                "update parts set status='FAILED' where field='description' and id='a' and kind='lexical'"
            )
            self.s.db.execute("delete from parts where field='analysis' and id='a'")
            self.s.db.execute(
                "update parts set rev=0 where field='description' and id='a' and kind='embed'"
            )
        result = search(self.s, **self.request)
        self.assertEqual(result["coverage"]["failed_ids"], ["a"])
        self.assertNotIn("a", result["coverage"]["pending_ids"])
        self.assertFalse(result["complete"])

    def test_export_isolation(self):
        api = self.api()
        key = api.begin(self.request)["query_id"]
        exported = api.page(key, export=True)
        exported["results"][0]["original"].clear()
        exported["results"][0]["routes"].clear()
        fresh = api.page(key, export=True)
        self.assertTrue(fresh["results"][0]["original"])
        self.assertTrue(fresh["results"][0]["routes"])


class StreamingClient(Fixture, unittest.IsolatedAsyncioTestCase):
    async def test_authentic_pages_and_invalid_replays(self):
        from scripts.field_client import pages

        self.prepare()
        self.build()
        self.review()
        svc = self.api()

        class Reader:
            def __init__(self, change):
                self.change = change

            async def call_tool(self, name, args):
                if name == "field_search":
                    if self.change == "short":
                        args["size"] = 1
                    response = svc.begin(**args)
                else:
                    response = svc.page(**args)
                    if args.get("export"):
                        if self.change == "order":
                            response["results"].reverse()
                        if self.change == "coverage":
                            response["coverage"]["candidate_ids"].clear()
                        if self.change == "quote":
                            response["results"][0]["evidence"][0]["quote"] += "!"
                    else:
                        if self.change == "judged":
                            response["judged"] = False
                        if self.change == "scope":
                            response["query_sha256"] = "other"
                        if self.change == "cursor":
                            response["cursor"] = args["cursor"]
                return None, response

        self.assertEqual(
            len((await pages(Reader(None), self.request, 2))["results"]), 8
        )
        for change in (
            "scope",
            "cursor",
            "order",
            "quote",
            "coverage",
            "short",
            "judged",
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                await pages(Reader(change), self.request, 2)


class ResultIntegrity(unittest.TestCase):
    def test_capacity_comparison_rejects_fingerprint_drift(self):
        from scripts.field_capacity import verify_pair

        sample = {
            "records": 2,
            "controlled_hits": 2,
            "export_records": 2,
            "scored": 2,
            "columns": 2,
            "batch": 512,
            "dimension": 384,
            "encoder": "synthetic",
            "concurrency": 1,
            "distinct_texts": 2,
            "embedding_batches": 1,
            "query_embeddings": 14,
            "incremental_parts": 3,
            "failed": 0,
            "external_calls": 0,
            "rows_sha256": "a" * 64,
            "coverage_sha256": "b" * 64,
            "export_sha256": "c" * 64,
        }
        verify_pair(sample, dict(sample, p50_s=18))
        for key, value in (
            ("failed", 1),
            ("export_records", 1),
            ("encoder", "other"),
            ("rows_sha256", "0" * 64),
            ("coverage_sha256", "0" * 64),
            ("export_sha256", "0" * 64),
        ):
            with self.assertRaises(ValueError):
                verify_pair(sample, {**sample, key: value})


class DamagedIndex(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()
        self.review()

    def test_status_swapped_on_real_or_absent_content(self):
        for rid, status in (("a", "EMPTY"), ("f", "SUCCESS")):
            with self.s.db:
                self.s.db.execute(
                    "update parts set status=? where id=? and field='analysis' and kind='extract'",
                    (status, rid),
                )
            with self.assertRaises(ValueError):
                self.s.verify()
            result = search(self.s, **self.request)
            self.assertEqual(result["coverage"]["failed_ids"], [rid])
            self.assertFalse(result["complete"])
            self.s.run()
            self.s.verify()
            self.assertTrue(search(self.s, **self.request)["complete"])

    def test_missing_fts_body_repairs_and_invalidates_cursor(self):
        api = self.api()
        old = api.begin(self.request, size=1)
        with self.s.db:
            self.s.db.execute(
                "delete from words where rowid in (select rowid from parts where kind='lexical' and id='a')"
            )
        result = search(self.s, **self.request)
        self.assertEqual(result["coverage"]["failed_ids"], ["a"])
        with self.assertRaises(ValueError):
            self.s.verify()
        job = self.s.run()
        self.assertEqual(job["computed"], 0)
        with self.assertRaises(ValueError):
            api.page(old["query_id"], old["cursor"])
        self.s.verify()
        self.assertTrue(search(self.s, **self.request)["complete"])

    def test_incomplete_payload_cannot_be_reused_as_success(self):
        # Simulate a torn state transition where RUNNING lost its status,
        # leaving its original null payload and valid payload checksum.
        first = self.s.db.execute(
            "select rowid,sig from parts where id='a' and kind='embed' and field='description'"
        ).fetchone()
        from src.semantic_query.scope_proof import digest

        with self.s.db:
            self.s.db.execute(
                "update parts set payload='null',checksum=? where rowid=?",
                (digest([first["sig"], "null"]), first["rowid"]),
            )
        self.assertEqual(
            search(self.s, **self.request)["coverage"]["failed_ids"], ["a"]
        )
        job = self.s.run()
        self.assertEqual(job["computed"], 1)
        self.s.verify()
        self.assertTrue(search(self.s, **self.request)["complete"])
