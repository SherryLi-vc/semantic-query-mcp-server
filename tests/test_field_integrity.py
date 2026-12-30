import unittest

from src.semantic_query.scope_proof import digest
from tests.test_indexed_fields import Fixture


class Integrity(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.build()
        self.original = self.profile.index_version
        self.profile.index_version = "shadow"
        self.assertEqual(self.s.run()["status"], "SUCCESS")

    def test_stale_postings_with_authentic_body_block_switch(self):
        db = self.s.db
        key, text = db.execute(
            "select words.rowid,body from words join parts p on words.rowid=p.rowid "
            "where p.v='shadow' and p.kind='lexical' limit 1"
        ).fetchone()
        with db:
            db.execute("update words set body='unrelated' where rowid=?", (key,))
            db.execute("update words_content set c0=? where id=?", (text, key))
        self.assertEqual(db.execute(
            "select body from words where rowid=?", (key,)
        ).fetchone()[0], text)
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.assertEqual(self.s.meta("active"), self.original)
        self.assertFalse(db.in_transaction)

    def test_valid_vector_for_wrong_text_blocks_deep_switch(self):
        db = self.s.db
        rows = db.execute(
            "select id,sig,payload from parts where v='shadow' and field='description' "
            "and kind='embed' and status='SUCCESS' order by id"
        ).fetchall()
        (_, _, payload), (rid, sig, other) = rows[0], next(r for r in rows if r[2] != rows[0][2])
        self.assertNotEqual(payload, other)
        with db:
            db.execute(
                "update parts set payload=?,checksum=? where v='shadow' and id=? "
                "and field='description' and kind='embed'",
                (payload, digest([sig, payload]), rid),
            )
        self.assertTrue(self.s.verify()["verified"])
        with self.assertRaises(ValueError):
            self.s.verify(True, all_vectors=True)
        self.assertEqual(self.s.meta("active"), self.original)

    def test_full_batches_resume_shrink_and_withdrawal(self):
        from unittest.mock import patch

        self.profile.index_version = "narrow"
        self.profile.fields["description"].chunk = 3
        self.profile.fields["description"].embed_context = 2
        self.rows[0].update(description="😀pq" * 70, rev=2)
        self.write()
        first = self.s.run(batch=3, stop_after=1)
        self.assertEqual(first["status"], "PAUSED")
        with self.assertRaises(ValueError):
            self.s.verify(True, all_vectors=True)
        self.assertEqual(self.s.run(job=first["job"])["status"], "SUCCESS")
        with patch.object(self.s.encoder, "encode", wraps=self.s.encoder.encode) as run:
            proof = self.s.verify(True, all_vectors=True)
        sizes = [len(call.args[0]) for call in run.call_args_list]
        self.assertGreater(sum(sizes), 70)
        self.assertEqual(max(sizes), 32)
        self.assertEqual(sum(sizes), proof["vector_probes"])
        self.assertEqual(proof["vector_chunks"], proof["vector_probes"])
        removed = self.s.db.execute(
            "select count(*) from parts where v='narrow' and kind='embed' "
            "and status='SUCCESS' and ((id='a' and field='description') or id='b')"
        ).fetchone()[0]
        self.assertGreater(removed, 70)
        self.rows[0].update(description="", rev=3)
        self.rows[1].update(deleted=True, rev=2)
        self.write()
        self.assertEqual(self.s.run()["status"], "SUCCESS")
        final = self.s.verify(True, all_vectors=True)
        self.assertEqual(final["vector_chunks"], sum(sizes) - removed)
        self.assertFalse(self.s.db.execute(
            "select 1 from parts where id='b'"
        ).fetchone())

    def test_all_vectors_requires_explicit_verify_or_switch(self):
        from src.semantic_query.field_options import control_flags

        for op in ("verify", "promote", "rollback"):
            self.assertEqual(control_flags(op, all_vectors=True), ("--all-vectors",))
        for op in ("backfill", "inspect", "status", "resume", "sync", "serve"):
            with self.assertRaises(ValueError):
                control_flags(op, all_vectors=True)
        with self.assertRaises(ValueError):
            self.s.verify(all_vectors=1)

    def test_reader_cannot_publish_after_mid_scan_ledger_edit(self):
        from contextlib import closing
        from unittest.mock import patch
        from src.semantic_query.vector_replay import verify_batch

        def race(*args):
            result = verify_batch(*args)
            with closing(self.s.file.connect()) as writer, writer:
                writer.execute(
                    "update parts set checksum='obsolete' where v='shadow' and id='a'"
                )
            return result

        with patch("src.semantic_query.vector_replay.verify_batch", side_effect=race):
            with self.assertRaises(ValueError):
                self.s.verify(True, all_vectors=True)
        self.assertEqual(self.s.meta("active"), self.original)
        self.assertFalse(self.s.db.in_transaction)

    def test_admin_verifies_current_job_and_rechecks_on_rollback(self):
        import io
        import json
        import os
        import sys
        from contextlib import redirect_stderr, redirect_stdout
        from unittest.mock import patch
        from scripts.sq import main

        def command(action, *args, expected=0):
            output = io.StringIO()
            error = io.StringIO()
            with (
                patch.dict(os.environ, SQ_PROFILES=str(self.tmp),
                           SQ_TABLES=str(self.data), SQ_INDEX_HOME=str(self.state),
                           SQ_PRINCIPAL="sample"),
                patch.object(sys, "argv", ["sq", action, "--profile", "service",
                                           *args, "--all-vectors"]),
                redirect_stdout(output),
                redirect_stderr(error),
            ):
                self.assertEqual(main(), expected, error.getvalue())
            if expected:
                self.assertEqual(output.getvalue(), "")
                self.assertEqual(json.loads(error.getvalue())["status"], "REJECTED")
                return None
            return json.loads(output.getvalue())

        profile = self.tmp / "service.json"
        profile.write_text(self.profile.model_dump_json())
        job = self.s.meta("last_job:shadow")
        proof = command("verify", "--job", job)
        # Verification covers authorized rows before query filters.
        self.assertEqual(proof["vector_probes"], sum(
            bool(row[name]) for row in self.rows for name in self.profile.fields
            if row["owner"] == "sample" and not row["deleted"]
        ))
        self.assertEqual(proof["active"], self.original)
        self.assertEqual(command("promote", "--index-version", "shadow")["active"], "shadow")
        command("rollback", "--index-version", self.original, expected=2)
        self.profile.index_version = self.original
        profile.write_text(self.profile.model_dump_json())
        self.assertEqual(command("rollback", "--index-version", self.original)["active"],
                         self.original)

    def test_matching_bodies_under_wrong_tokenizer_block_switch(self):
        db = self.s.db
        with db:
            entries = db.execute("select rowid,body from words").fetchall()
            db.execute("drop table words")
            db.execute("create virtual table words using fts5(body)")
            db.executemany("insert into words(rowid,body) values(?,?)", entries)
        with self.assertRaises(ValueError):
            self.s.verify(True)
        self.assertEqual(self.s.meta("active"), self.original)
