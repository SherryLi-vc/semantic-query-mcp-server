import unittest
from unittest.mock import patch

from src.semantic_query.field_store import inspect
from tests.test_indexed_fields import Fixture


class Preview(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()

    def preview(self, **kwargs):
        return inspect(self.profile, self.s.current()[2], **kwargs)

    def test_limits_shared(self):
        for kw in (
            {"batch": True},
            {"batch": 0},
            {"tokens": 0},
            {"tokens": 1000001},
            {"rate": -1},
            {"rate": float("nan")},
            {"stop_after": 0},
            {"stages": ["extract", "extract"]},
        ):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    self.preview(**kw)
                with self.assertRaises(ValueError):
                    self.s.run(**kw)

    def test_stage_selection_and_offline_only(self):
        self.profile.pipeline.extractor = "synthetic"
        with patch(
            "src.semantic_query.field_preview.preview_counter",
            side_effect=AssertionError,
        ):
            lexical = self.preview(stages=["lexical"], tokenize=True)
            self.assertEqual(lexical["model_calls"], [0, 0])
            self.assertEqual(lexical["embedding_batches"], [0, 0])
            self.assertEqual(lexical["embed"], 0)
            self.assertEqual(lexical["extract"], 0)
            self.assertTrue(lexical["lexical"])
            self.assertEqual(lexical["cost"], [0, 0])
            selected = self.preview(stages=["extract"])
            self.assertEqual(selected["model_calls"], [0, 3 * selected["extract"]])
            self.assertEqual(selected["cost"], [0, None])
            small = self.preview(stages=["extract"], tokens=1)
            self.assertEqual(small["model_calls"], [0, 0])
            self.assertEqual(
                sum(x["extract_over_budget"] for x in small["by_field"].values()),
                selected["extract"],
            )
            self.assertIsNone(self.preview()["cold_embedding"])

    def test_prefix_budget_and_whitespace_chunks(self):
        self.profile.pipeline.prefix = "变量"
        self.profile.fields["description"].chunk = 3
        self.rows[0].update(description="abc   def")
        self.write()
        preview = self.preview(tokens=10, tokenize=True, batch=5, stages=["embed"])
        cold = preview["cold_embedding"]
        self.assertGreater(cold["over_budget"], 0)
        self.assertLess(preview["embed"], preview["chunks"])
        job = self.s.run(tokens=10, batch=5, stages=["embed"])
        self.assertEqual(len(job["failed"]), cold["over_budget"])
        self.assertEqual(job["calls"], cold["batches"])

    def test_actual_calls_match_cold_plan(self):
        preview = self.preview(tokens=33, batch=7, tokenize=True)
        cold = preview["cold_embedding"]
        j = self.s.run(tokens=33, batch=7)
        self.assertEqual(j["calls"], cold["batches"])
        self.assertEqual(sum(j["counts"].values()), cold["slots"])
        self.assertGreater(cold["batches"], 0)
        self.assertLessEqual(cold["peak_batch_tokens"], 33)
        self.assertEqual(self.s.run(tokens=33, batch=7)["calls"], 0)

    def test_revoked_and_private_omitted(self):
        old = self.preview()
        self.rows[0].update(deleted=True)
        self.rows[1].update(owner="another")
        self.write()
        new = self.preview()
        self.assertEqual(old["records"] - new["records"], 2)
        for row in self.rows:
            self.assertNotIn(row["description"], str(new))

    def test_overflow_separate_from_batch_budget(self):
        with patch(
            "src.semantic_query.field_preview.preview_counter",
            return_value=lambda _: None,
        ):
            result = self.preview(tokenize=True)
        self.assertEqual(result["cold_embedding"]["context_overflow"], result["embed"])
        self.assertEqual(result["cold_embedding"]["over_budget"], 0)
        self.assertEqual(result["embedding_batches"], [0, 0])

    def test_unselected_stages_consume_window_slots_without_calls(self):
        preview = self.preview(stages=["embed"], batch=2, tokenize=True)
        result = self.s.run(stages=["embed"], batch=2)
        self.assertEqual(result["calls"], preview["cold_embedding"]["batches"])
        self.assertEqual(result["calls"], preview["embed"])
        self.assertEqual(preview["model_calls"], [0, 0])
        self.assertGreater(preview["cold_embedding"]["slots"], preview["embed"])

    def test_blank_scope(self):
        self.rows = []
        self.write()
        result = self.preview(tokenize=True)
        self.assertEqual(result["fields"], 0)
        self.assertEqual(result["cold_embedding"]["windows"], 0)
        self.assertEqual(result["embedding_batches"], [0, 0])

    def test_read_only_cli_rejects_bad_flags_before_opening_store(self):
        import io
        import os
        from contextlib import redirect_stderr

        from scripts.sq import main

        (self.tmp / "case.json").write_text(self.profile.model_dump_json())
        with (
            patch.dict(
                os.environ,
                SQ_PROFILES=str(self.tmp),
                SQ_TABLES=str(self.data),
                SQ_PRINCIPAL="sample",
            ),
            patch("scripts.sq.configured", side_effect=AssertionError),
        ):
            for args in (
                ["--dry-run", "--max-tokens", "0"],
                ["--dry-run", "--batch-size", "0"],
                ["--dry-run", "--stages", "extract,extract"],
                ["--tokenizer-preflight"],
            ):
                err = io.StringIO()
                with (
                    self.subTest(args=args),
                    patch("sys.argv", ["sq", "backfill", "--profile", "case", *args]),
                    redirect_stderr(err),
                ):
                    self.assertEqual(main(), 2)
                    self.assertIn("ValueError", err.getvalue())

    def test_no_unverified_tokenizer(self):
        self.profile.pipeline.encoder = "fastembed"
        self.profile.pipeline.dimension = 384
        self.profile.pipeline.version = "invalid"
        with (
            patch(
                "src.semantic_query.field_pipeline.verify_assets",
                side_effect=AssertionError,
            ),
            self.assertRaises(ValueError),
        ):
            self.preview(tokenize=True, assets="unused")

    def invoke(self, folder, *args, code):
        import io
        import json
        import os
        from contextlib import redirect_stderr, redirect_stdout

        from scripts import sq

        (self.tmp / "case.json").write_text(self.profile.model_dump_json())
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(
                os.environ,
                SQ_PROFILES=str(self.tmp),
                SQ_TABLES=str(self.data),
                SQ_PRINCIPAL="sample",
                SQ_INDEX_HOME=str(folder),
            ),
            patch("sys.argv", ["sq", *args, "--profile", "case"]),
            patch(
                "sys.stdin",
                io.TextIOWrapper(io.BytesIO(json.dumps(self.request).encode())),
            ),
            patch.object(sq, "load_profile", wraps=sq.load_profile) as loader,
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            self.assertEqual(sq.main(), code, err.getvalue())
        return out.getvalue(), loader.call_count

    def test_read_commands_do_not_initialize_missing_index(self):
        for op in (("status", "--job", "0" * 64), ("query", "--export")):
            with self.subTest(command=op[0]):
                empty = self.tmp / op[0]
                empty.mkdir(mode=0o700)
                out, calls = self.invoke(empty, *op, code=2)
                self.assertEqual(out, "")
                self.assertEqual(list(empty.iterdir()), [])
                self.assertEqual(calls, 1)

    def test_single_profile_read_no_index_repair(self):
        import json

        job = self.build()
        with self.s.db:
            self.s.db.execute("drop index by_field")
        for op in (("status", "--job", job["job"]), ("query", "--export")):
            with self.subTest(command=op[0]):
                out, calls = self.invoke(self.state, *op, code=0)
                result = json.loads(out)
                self.assertEqual(
                    result.get("status", result.get("state")),
                    "SUCCESS" if op[0] == "status" else "DONE",
                )
                self.assertIsNone(
                    self.s.db.execute(
                        "select 1 from sqlite_master where name='by_field'"
                    ).fetchone()
                )
                self.assertEqual(calls, 1)

    def test_reject_before_config(self):
        import io
        import sys
        from contextlib import redirect_stderr, redirect_stdout

        from scripts import sq

        job = "a" * 64
        for argv in [
            ["backfill", "--profile=second"],
            ["backfill", "--batch-size", "2", "--batch-size=64"],
            ["backfill", "--stages", "embed,embed"],
            ["backfill", "--stages", "embed", "--approved-gateway"],
            ["backfill", "--dry-run", "--approved-gateway"],
            ["backfill", "--snapshot", job],
            ["backfill", "--stop-after", "0"],
            ["backfill", "--rate=1e-999"],
            ["backfill", "--rate", "private-value"],
            ["query", "--approved-g"],
            ["query", "--judge-limit", "1"],
            ["query", "--judge-limit", "-1", "--approved-gateway"],
            ["query", "--max-tokens", "8192"],
            ["inspect", "--claims", "--batch-size", "64"],
            ["resume", "--job", job, "--stages", "embed"],
            ["retry-failed", "--job", job, "--stages", "extract"],
            ["reconcile"],
            ["sync", "--since", "private-value"],
            ["cancel", "--job", job, "--dry-run"],
            ["promote", "--index-version", "v2", "--job", job],
            ["amend", "--snapshot", job, "--export"],
            ["status", "--job", job, "--since", job],
            ["verify", "--job", job, "--approved-gateway"],
            ["status", "--job", job, "--coverage", "--failures"],
        ]:
            with (
                self.subTest(argv=argv),
                patch.object(sys, "argv", ["sq", "--profile", "case", *argv]),
                patch.object(sq, "settings", side_effect=AssertionError) as settings,
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
            ):
                self.assertEqual(sq.main(), 2)
                settings.assert_not_called()
                self.assertFalse(out.getvalue())
                self.assertNotIn("private-value", err.getvalue())

    def test_explicit_valid_options(self):
        import io
        import sys
        from contextlib import redirect_stdout

        from scripts import sq

        token = "a" * 64
        for argv in [
            ["query", "--approved-gateway", "--judge-limit=2", "--export"],
            ["query", "--judge-limit=0"],
            ["backfill", "--stages=extract", "--approved-gateway"],
            ["sync", "--since", token, "--approved-gateway", "--rate=1"],
            ["reconcile", "--snapshot", token, "--batch-size", "1"],
            ["amend", "--snapshot", token],
            ["status", "--job", token, "--failures"],
            ["resume", "--job", token, "--approved-gateway"],
            ["retry-failed", "--job", token, "--max-tokens", "34"],
            ["cancel", "--job", token],
            ["verify", "--job", token],
            ["rollback", "--index-version", "v1"],
            ["inspect", "--claims"],
        ]:
            with (
                self.subTest(argv=argv),
                patch.object(sys, "argv", ["sq", *argv, "--profile=case"]),
                patch.object(sq, "run", return_value={}) as dispatch,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(sq.main(), 0)
                dispatch.assert_called_once()
                self.assertEqual(dispatch.call_args.args[0].op, argv[0])
