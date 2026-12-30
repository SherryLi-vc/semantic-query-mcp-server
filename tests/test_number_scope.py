import json
import tempfile
import unittest
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from scripts.host_config import config
from src.semantic_query.scope_proof import replay
from src.semantic_query.sources.records import Record


def number(op=">=", value="3"):
    return {"number": dict(field="score", op=op, value=value)}


def rows(values):
    return [
        Record(str(i), "same", "sample", dict(score=v, group=i % 2))
        for i, v in enumerate(values)
    ]


class NumberScope(unittest.IsolatedAsyncioTestCase):
    def test_exact_order_and_proof(self):
        data = rows(["-0.1", 2, "3.0", 3, "3.00000000000000000000001"])
        for op, ids in [
            ("<", "01"),
            ("<=", "0123"),
            ("==", "23"),
            (">=", "234"),
            (">", "4"),
        ]:
            selected, _ = replay(data, [number(op)])
            self.assertEqual([r.id for r in selected], list(ids))
        selected, p = replay(
            data, [dict(number(), metadata_equals={"group": 0}), number("<=")]
        )
        self.assertEqual([r.id for r in selected], ["2"])
        self.assertNotEqual(
            p,
            replay(
                data,
                [dict(number(value="3.0"), metadata_equals={"group": 0}), number("<=")],
            )[1],
        )

    def test_strict_even_when_empty_or_otherwise_excluded(self):
        for bad in [
            True,
            None,
            1.2,
            [],
            {},
            "1e4",
            "1/2",
            "1\n",
            "１",
            "01_0",
            "NaN",
            "9" * 25,
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replay(rows([3, bad]), [dict(number(), metadata_equals={"group": 0})])
        for spec in [
            number("!="),
            number([]),
            number(value=1),
            number(value="inf"),
            {"number": {}},
            number(),
        ]:
            if spec == number():
                spec["number"]["field"] = " "
            with self.assertRaises(ValueError):
                replay([], [spec])
        with self.assertRaises(ValueError):
            replay([Record("x", "same", "sample")], [number()])

    async def test_stdio_scalar(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            data = rows([1, 3, "3.01"])
            times = [("499.999999999999999999999", "ms"), ("0.5", "s"), ("501", "ms")]
            for row, (value, unit) in zip(data, times, strict=True):
                row.metadata["duration"] = dict(value=value, unit=unit)
            (root / "data.jsonl").write_text(
                "".join(
                    json.dumps(dict(id=r.id, text=r.text, metadata=r.metadata)) + "\n"
                    for r in data
                )
            )
            spec = config(root)["mcpServers"]["semantic-query"]
            async with (
                stdio_client(StdioServerParameters(**spec)) as streams,
                ClientSession(*streams) as client,
            ):
                await client.initialize()
                loaded = await client.call_tool(
                    "ingest_dataset", dict(path="data.jsonl")
                )
                key = loaded.structuredContent["dataset_id"]
                for name, args in [
                    ("analyze_query", {}),
                    ("semantic_search", dict(dataset_id=key)),
                ]:
                    for condition in (
                        "> 5",
                        "between 2 and 4",
                        "under half a second",
                        "耗时超过三秒",
                        "重试至少十次",
                        "within 300ms",
                        "３次以上",
                        "at le\u200bast 3",
                    ):
                        rejected = await client.call_tool(
                            name, dict(query="sensitive_field " + condition, **args)
                        )
                        self.assertTrue(rejected.isError)
                        self.assertIn("SQ_SCOPE", str(rejected))
                        self.assertNotIn("sensitive_field", str(rejected))
                duration = dict(
                    quantity=dict(field="duration", op="<", value="0.5", unit="s")
                )
                measured = await client.call_tool(
                    "filter_dataset", dict(dataset_id=key, **duration)
                )
                self.assertFalse(measured.isError)
                self.assertEqual(measured.structuredContent["selected_ids"], ["0"])
                self.assertEqual(
                    measured.structuredContent["scope_proof"]["steps"][0][
                        "parent_count"
                    ],
                    3,
                )
                for cond in [number(value=True), number(value=3.0), number("=>")]:
                    self.assertTrue(
                        (
                            await client.call_tool(
                                "filter_dataset", dict(dataset_id=key, **cond)
                            )
                        ).isError
                    )
                result = await client.call_tool(
                    "filter_dataset", dict(dataset_id=key, **number(">"))
                )
                self.assertFalse(result.isError)
                self.assertEqual(result.structuredContent["selected_ids"], ["2"])
                self.assertEqual(
                    result.structuredContent["scope_proof"]["steps"][0]["parent_count"],
                    3,
                )

                # Explicit inclusive bounds on the same field, preserving both proof steps.
                first = await client.call_tool(
                    "filter_dataset", dict(dataset_id=key, **number(">=", "2"))
                )
                second = await client.call_tool(
                    "filter_dataset",
                    dict(
                        dataset_id=first.structuredContent["dataset_id"],
                        **number("<=", "3"),
                    ),
                )
                self.assertEqual(second.structuredContent["selected_ids"], ["1"])
                self.assertEqual(
                    [
                        step["parent_count"]
                        for step in second.structuredContent["scope_proof"]["steps"]
                    ],
                    [3, 2],
                )


class SemanticBoundary(unittest.TestCase):
    def test_before_planning(self):
        from unittest.mock import Mock
        from src.semantic_query.planner import analyze

        model = Mock()
        for text in (
            "latency >= 300 ms",
            "score < -.1",
            "重试至少３次",
            "体重超过 2 kg",
            "created before 2026-01-02",
            "at least 1.5 kg",
            "price ≤ ２",
            "响应时间不超过10秒",
            "2024-01-01之后",
            "count = 2",
        ):
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(ValueError, "explicit scope"),
            ):
                analyze(text, model)
        model.complete.assert_not_called()

    def test_generated_or_structured(self):
        from unittest.mock import Mock
        from src.semantic_query.planner import analyze

        model = Mock()
        for group in (
            "required_constraints",
            "optional_constraints",
            "exclusion_constraints",
        ):
            plan = dict(
                required_constraints=[
                    dict(id="a", definition="HTTP 500 during IPv6 setup")
                ]
            )
            analyze(plan)
            plan[group] = [dict(id="b", definition="duration > 5 s")]
            for mode in ("exhaustive", "hybrid"):
                with self.assertRaisesRegex(ValueError, "explicit scope"):
                    analyze(dict(plan, search_mode=mode))
            model.complete.return_value = json.dumps(plan)
            with self.assertRaisesRegex(ValueError, "explicit scope"):
                analyze("slow requests", model)
        self.assertEqual(model.complete.call_count, 3)
