import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from scripts.host_config import field_config
from src.semantic_query.field_host import session
from src.semantic_query.field_store import Store
from tests.test_indexed_fields import Fixture


class Host(Fixture, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.enterContext(
            patch("src.semantic_query.field_search.fuse", return_value={})
        )
        self.profiles = self.tmp / "profiles"
        self.assets = self.tmp / "assets"
        self.profiles.mkdir()
        self.assets.mkdir()
        self.env = {
            "SQ_FIELD_PROFILE": "demo",
            "SQ_PROFILES": str(self.profiles),
            "SQ_INDEX_HOME": str(self.state),
            "SQ_FIELD_ASSETS": str(self.assets),
            "SQ_TABLES": str(self.data),
            "SQ_PRINCIPAL": "sample",
        }
        self.config = self.profiles / "demo.json"
        self.config.write_text(self.profile.model_dump_json())

    def test_no_creation(self):
        fresh = self.tmp / "new"
        fresh.mkdir(mode=0o700)
        with self.assertRaises(FileNotFoundError):
            Store(self.data, fresh, self.profile, "sample", readonly=True)
        self.assertEqual(list(fresh.iterdir()), [])

    def test_read_only(self):
        self.build()
        before = self.s.file.path.read_bytes()
        with closing(
            Store(self.data, self.state, self.profile, "sample", readonly=True)
        ) as reader:
            self.assertEqual(reader.current()[1], self.s.current()[1])
            with self.assertRaises(sqlite3.OperationalError):
                reader.db.execute("delete from parts")
            reader.db.execute("pragma query_only=off")
            with self.assertRaises(sqlite3.OperationalError):
                reader.db.execute("delete from parts")
        self.assertEqual(self.s.file.path.read_bytes(), before)

    def test_principal(self):
        with self.assertRaises(ValueError):
            Store(self.data, self.state, self.profile, "other", readonly=True)

    def test_config_has_no_credentials(self):
        spec = field_config(
            dict(self.env, SQ_LOCAL_TOKEN="hidden", SQ_GATEWAY_POLICY="secret")
        )["mcpServers"]["semantic-query-fields"]
        self.assertEqual(spec["env"], self.env)
        self.assertEqual(spec["args"][:2], ["-I", "-B"])

    def test_no_fixture_encoder(self):
        self.build()
        with self.assertRaises(ValueError), session(self.env):
            self.fail()

    def test_no_symlink(self):
        link = self.tmp / "alias"
        link.symlink_to(self.data)
        with (
            self.assertRaises(ValueError),
            session(dict(self.env, SQ_TABLES=str(link))),
        ):
            self.fail()

    def prepare_lexical(self):
        self.profile.pipeline.encoder = "fastembed"
        self.profile.pipeline.dimension = 384
        for spec in self.profile.fields.values():
            spec.stages = ["lexical", "extract"]
        self.config.write_text(self.profile.model_dump_json())
        self.build()
        self.review()

    def test_host_rejects_unfinished_receipt(self):
        self.prepare_lexical()
        with self.s.db:
            self.s.db.execute("update jobs set status='PAUSED'")
        with self.assertRaises(ValueError), session(self.env):
            self.fail()

    def test_drift(self):
        self.prepare_lexical()
        with (
            patch("src.semantic_query.field_host.register") as register,
            session(self.env),
        ):
            service = register.call_args.args[1]
            page = service.begin(self.request, 2)
            self.config.write_text(
                self.profile.model_copy(
                    update={"index_version": "other"}
                ).model_dump_json()
            )
            with self.assertRaises(ValueError):
                service.page(page["query_id"], export=True)

    def test_observed_revocation_invalidates_sibling_queries(self):
        self.prepare_lexical()
        with (
            patch("src.semantic_query.field_host.register") as register,
            session(self.env),
        ):
            service = register.call_args.args[1]
            page = service.begin(self.request, 1)
            self.rows[0]["owner"] = "other"
            self.write()
            with self.assertRaises(ValueError):
                service.begin(self.request, 1)
            self.rows[0]["owner"] = "sample"
            self.write()
            with self.assertRaises(ValueError):
                service.page(page["query_id"], export=True)

    def test_readonly_host_rechecks_derived_ownership(self):
        self.prepare_lexical()
        with self.s.db:
            self.s.db.execute("insert into words(rowid,body) values(50000,'orphan')")
        with self.assertRaises(ValueError), session(self.env):
            self.fail()

    def test_index_update_expires_host(self):
        self.prepare_lexical()
        with (
            patch("src.semantic_query.field_host.register") as register,
            session(self.env),
        ):
            service = register.call_args.args[1]
            page = service.begin(self.request, 2)
            with self.s.db:
                self.s.bump()
            with self.assertRaises(ValueError):
                service.page(page["query_id"], export=True)

    def test_unverified_cannot_start(self):
        self.prepare_lexical()
        with self.s.db:
            self.s.db.execute("update versions set verified=NULL")
        with self.assertRaises(ValueError), session(self.env):
            self.fail()

    def test_unindexed_change(self):
        self.prepare_lexical()
        self.rows[0].update(rev=2, deleted=True)
        self.write()
        with self.assertRaises(ValueError), session(self.env):
            self.fail()

    def test_policy_forwarded_to_host(self):
        strict = dict(self.env, SQ_REQUIRE_RECALL="1")
        output = field_config(dict(strict, EXTRA="ignored"))["mcpServers"][
            "semantic-query-fields"
        ]
        self.assertEqual(output["env"], strict)
        with self.assertRaises(ValueError):
            field_config(dict(strict, SQ_REQUIRE_RECALL="true"))
        self.profile.pipeline.encoder = "fastembed"
        self.config.write_text(self.profile.model_dump_json())
        with (
            patch("src.semantic_query.field_host.Store", side_effect=AssertionError),
            self.assertRaises(ValueError),
            session(strict),
        ):
            self.fail()

    def test_lexical_remains_valid_with_required_recall(self):
        self.prepare_lexical()
        with session(dict(self.env, SQ_REQUIRE_RECALL="1")) as host:
            self.assertIsNotNone(host)

    def test_final_policy_failure_invalidates_every_bound_handle(self):
        """A policy change after row projection must expire sibling cursors."""
        from src.semantic_query.field_api import FieldService

        self.prepare_lexical()
        with patch("src.semantic_query.field_host.register") as register, session(self.env):
            service = register.call_args.args[1]
            page = FieldService.page
            original = self.config.read_bytes()

            def change_after_projection(*args, **kwargs):
                result = page(*args, **kwargs)
                self.config.write_text(self.profile.model_copy(
                    update={"index_version": "withdrawn"}
                ).model_dump_json())
                return result

            for options in ({"export": True}, {"proof_only": True}, {"size": 1}):
                with self.subTest(options=options):
                    first = service.begin(self.request, 1)
                    sibling = service.begin(self.request, 1)
                    self.assertIsNotNone(sibling["cursor"])
                    with patch.object(FieldService, "page", change_after_projection):
                        with self.assertRaises(ValueError):
                            service.page(first["query_id"], **options)
                    self.config.write_bytes(original)
                    with self.assertRaises(ValueError):
                        service.page(sibling["query_id"], cursor=sibling["cursor"])
                    self.assertFalse(service.tokens)
                    self.assertFalse(service.scopes)
                    self.assertIsNone(service.image)

    def test_final_source_withdrawal_discards_projected_page(self):
        from src.semantic_query.field_api import FieldService

        self.prepare_lexical()
        with patch("src.semantic_query.field_host.register") as register, session(self.env):
            service = register.call_args.args[1]
            first = service.begin(self.request, 1)
            sibling = service.begin(self.request, 1)
            page = FieldService.page

            def withdraw_after_projection(*args, **kwargs):
                response = page(*args, **kwargs)
                self.rows[0]["owner"] = "other"
                self.write()
                return response

            with patch.object(FieldService, "page", withdraw_after_projection):
                with self.assertRaises(ValueError):
                    service.page(first["query_id"], export=True)
            self.rows[0]["owner"] = "sample"
            self.write()
            with self.assertRaises(ValueError):
                service.page(sibling["query_id"], proof_only=True)
            self.assertEqual(service.begin(self.request, 1)["scope"], first["scope"])
