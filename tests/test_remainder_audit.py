"""Complement integrity on unseen scoped inputs, review failures and empty pages."""

import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from mcp.server.fastmcp.exceptions import ToolError
from scripts.complete_scan import complete, source_rows
from src.semantic_query.mcp_server import create_server
from src.semantic_query.adapters.lotus_adapter import LocalModel
from src.semantic_query.scope_proof import step


class Judge(LocalModel):
    def __init__(self):
        self.model = "judge"

    def complete(self, messages):
        self.ticket.consume()
        if self.model == "review":
            raise TimeoutError
        record = json.loads(messages[-1]["content"].splitlines()[1])
        if record["text"] == "fault":
            raise TimeoutError
        return json.dumps(
            dict(
                record_id=record["id"],
                judgments=[
                    dict(
                        constraint_id="a",
                        status="MATCH",
                        reason="quoted",
                        evidence=[dict(source_id=record["id"], quote=record["text"])],
                    )
                ],
            )
        )


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def run_case(self, ids):
        with (
            tempfile.TemporaryDirectory() as folder,
            tempfile.TemporaryDirectory() as assets,
            patch.dict(
                os.environ,
                dict(SQ_HYBRID_ROOT=assets, SQ_REVIEW_MODEL="review"),
                clear=True,
            ),
            patch("src.semantic_query.mcp_server.Embeddings") as encoder,
            patch(
                "src.semantic_query.mcp_server.Rankings.rank",
                return_value=(ids, "MISS"),
            ),
        ):
            encoder.return_value.version = "1" * 64
            records = [
                dict(id=k, text=v)
                for k, v in [("r", "stable"), ("s", "stable"), ("t", "fault")]
            ]
            root = Path(folder).resolve()
            (root / "sample.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in records)
            )
            rows = source_rows(root, "sample.jsonl")
            server = create_server(root, Judge)

            async def call(name, **args):
                return (await server.call_tool(name, args))[1]

            data = (await call("ingest_dataset", path="sample.jsonl"))["dataset_id"]
            plan = dict(
                search_mode="hybrid",
                required_constraints=[dict(id="a", definition="stable")],
            )
            if len(ids) == 1:
                plan.update(metadata_filters=dict(id=ids[0]))
            page = await call(
                "semantic_search",
                dataset_id=data,
                query=plan,
                review=True,
                candidate_limit=len(ids),
            )
            args = rows, plan, [page], page["audit_tail"]
            with self.assertRaises(ValueError):
                complete(*args)
            request = complete(*args, reviewer="review")
            change = request["filter_dataset"]["remaining_after"]
            for alteration in [
                dict(snapshot_sha256="a" * 64),
                dict(evaluated_ids=["foreign"]),
            ]:
                with self.assertRaises(ToolError):
                    await call(
                        "filter_dataset",
                        dataset_id=data,
                        remaining_after=dict(change, **alteration),
                    )
            with self.assertRaises(ValueError):
                step(
                    rows, dict(request["filter_dataset"], metadata_equals=dict(x=True))
                )

            async def finish(receipt):
                child = await call(
                    "filter_dataset", dataset_id=data, remaining_after=receipt
                )
                result = await call(
                    "semantic_search",
                    dataset_id=child["dataset_id"],
                    **request["semantic_search"],
                )
                return complete(
                    *args, reviewer="review", follow=([result], result["audit_tail"])
                )

            with self.assertRaises(ValueError):
                await finish(dict(change, audit_tail="1" * 64))
            return await finish(change)

    async def test_error_not_a_negative(self):
        report = await self.run_case(["s", "r"])
        self.assertFalse(report["complete"])
        self.assertEqual(report["coverage"]["failed_ids"], ["t"])
        self.assertEqual(report["coverage"]["conflicted_ids"], [])
        self.assertEqual(report["support"]["pending_review_ids"], ["r", "s"])
        self.assertEqual(report["support"]["failed_ids"], ["t"])

    async def test_empty_after_query_filter(self):
        report = await self.run_case(["r"])
        self.assertTrue(report["complete"])
        self.assertEqual(report["scope_total"], 1)
        self.assertEqual(report["remaining_count"], 0)
        self.assertEqual(report["support"]["pending_review_ids"], ["r"])
        self.assertEqual(report["support"]["agreed_match_ids"], [])
