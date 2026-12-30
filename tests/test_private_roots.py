import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError
from scripts.host_config import config
from src.semantic_query.mcp_server import create_server


class PrivateRoots(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root = base / "public"
        self.state = base / "state"
        self.vault = base / "vault"
        for directory in (self.root, self.state, self.vault):
            directory.mkdir(mode=0o700)
        (self.root / "sample.txt").write_text("fruit")
        (self.vault / "gold.txt").write_text("synthetic private label")
        self.env = dict(
            SQ_STATE_DIR=str(self.state),
            SQ_EVALUATION_DIR=str(self.vault),
            SQ_TENANT="fixture",
        )

    def test_private_overlap_before_writes(self):
        nested = self.vault / "nested"
        nested.mkdir(mode=0o700)
        alias = self.root.parent / "alias"
        alias.symlink_to(self.vault)
        for state, vault in (
            (nested, self.vault),
            (alias, nested),
            (alias, self.vault),
        ):
            with patch.dict(
                os.environ,
                dict(self.env, SQ_STATE_DIR=str(state), SQ_EVALUATION_DIR=str(vault)),
                clear=True,
            ):
                with self.assertRaises(ValueError):
                    create_server(self.root)
                self.assertFalse((state / "scans.sqlite").exists())

    def test_model_assets_are_not_dataset_files(self):
        with patch.dict(
            os.environ, dict(self.env, SQ_HYBRID_ROOT=str(self.root)), clear=True
        ):
            with self.assertRaises(ValueError):
                create_server(self.root)

    async def test_vault_move_stdio(self):
        spec = config(self.root)["mcpServers"]["semantic-query"]
        spec["env"].update(self.env)
        async with (
            stdio_client(StdioServerParameters(**spec)) as streams,
            ClientSession(*streams) as client,
        ):
            await client.initialize()
            initial = await client.call_tool("ingest_dataset", {"path": "sample.txt"})
            self.assertFalse(initial.isError)
            self.vault.rename(self.root / "moved")
            self.vault.mkdir(mode=0o700)
            denied = await client.call_tool(
                "ingest_dataset", {"path": "moved/gold.txt"}
            )
            self.assertTrue(denied.isError)
            self.assertNotIn("synthetic private label", str(denied))
            self.assertNotIn(str(self.vault), str(denied))
            existing = await client.call_tool(
                "keyword_search",
                dict(
                    dataset_id=initial.structuredContent["dataset_id"], terms=["fruit"]
                ),
            )
            self.assertEqual(len(existing.structuredContent["strict"]), 1)

    async def test_state_replaced_before_model(self):
        def forbidden():
            self.fail("model reached")

        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(self.root, forbidden)
        self.state.rename(self.root / "archived")
        self.state.mkdir(mode=0o700)
        with self.assertRaisesRegex(ToolError, "private storage"):
            await server.call_tool("analyze_query", dict(query="fruit"))
        self.assertFalse((self.state / "scans.sqlite").exists())

    async def test_permission_change(self):
        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(self.root)
        self.state.chmod(0o755)
        with self.assertRaisesRegex(ToolError, "private storage"):
            await server.call_tool("ingest_dataset", dict(path="sample.txt"))

    async def test_moved_during_read_not_published(self):
        from src.semantic_query.sources import snapshot

        read = snapshot._bounded_read

        def move(fd, size):
            raw = read(fd, size)
            self.vault.rename(self.root / "renamed")
            return raw

        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(self.root)
        with (
            patch.object(snapshot, "_bounded_read", move),
            self.assertRaisesRegex(ToolError, "private storage"),
        ):
            await server.call_tool("ingest_dataset", dict(path="sample.txt"))
        (self.root / "renamed").rename(self.vault)
        for _ in range(8):
            await server.call_tool("ingest_dataset", dict(path="sample.txt"))

    async def test_alias_target_replaced(self):
        alias = self.root.parent / "reference"
        alias.symlink_to(self.vault)
        with patch.dict(
            os.environ, dict(self.env, SQ_EVALUATION_DIR=str(alias)), clear=True
        ):
            server = create_server(self.root)
        alias.unlink()
        alias.symlink_to(self.root)
        with self.assertRaisesRegex(ToolError, "private storage"):
            await server.call_tool("ingest_dataset", dict(path="sample.txt"))

    async def test_move_before_child_open(self):
        from src.semantic_query.sources import snapshot

        with patch.dict(os.environ, self.env, clear=True):
            server = create_server(self.root)
        original = snapshot.os.open

        def open_child(name, *args, **kwargs):
            if name == "renamed":
                self.vault.rename(self.root / "renamed")
            return original(name, *args, **kwargs)

        with (
            patch.object(snapshot.os, "open", open_child),
            patch.object(
                snapshot, "_bounded_read", side_effect=AssertionError("unexpected read")
            ) as read,
        ):
            with self.assertRaises(ToolError):
                await server.call_tool("ingest_dataset", dict(path="renamed/gold.txt"))
            self.assertTrue((self.root / "renamed").is_dir())
            read.assert_not_called()
