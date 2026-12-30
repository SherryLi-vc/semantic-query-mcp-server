"""Thresholds are neither sent for semantic judgment nor silently interpreted as filters."""

import json
import unittest
from unittest.mock import Mock

from src.semantic_query.adapters.lotus_adapter import map_records
from src.semantic_query.planner import analyze
from src.semantic_query.sources.records import Record


class ThresholdBoundary(unittest.TestCase):
    def test_mixed_and_invisible(self):
        model = Mock()
        for text in (
            "at le\u200bast 5 retries",
            "重试３次以\u2060上",
            "重试 3 次以\ufe0f上",
            "one file between 2.5 kg and 3 kg",
            "延迟介于１０毫秒和２０毫秒之间",
            "耗时 3 到 6 分钟",
            "between 5ms and 7ms",
            "under .5 kg",
            "低于二点五公斤",
            "超过三\u200b秒且连接中断",
            "不到半小时",
            "不到3秒",
            "不到0.5秒",
            "3秒内",
            "三到5分钟",
            "介于五秒与8秒之间",
            "一到两分钟",
            "between five and eight minutes",
            "within ３００ms",
            "under 5 g",
            "at least zero retries",
            "介于五秒和八秒之间",
            "连接延时within 300ms",
            "重试at least 5次",
            "耗时under 5ms且重试",
            "at least three re\u2060tries",
            "under half a second",
            "below -2.5kg",
            "over 8ms",
            "2026年1月1日之前",
            "\u200d",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                analyze(text, model)
        model.complete.assert_not_called()

    def test_non_thresholds_preserve_original_request(self):
        model = Mock()
        model.complete.return_value = json.dumps(
            {"required_constraints": [{"id": "a", "definition": "HTTP 500"}]}
        )
        for text in (
            "IPv6 and HTTP 500",
            "over 5G networks",
            "今天以前",
            "至少一个苹果是红色的",
            "连接三次握手失败",
            "over one secondhand watch",
            "at least one apple is red",
            "between two cities",
            "通过5G网络连接到IPv6",
            "over 4G connections",
            "stone seconds or more",
            "two seconds or moreover",
            "从 HTTP 500 到 200",
            "ＡＢＣ 3 retries",
        ):
            with self.subTest(text=text):
                analyze(text, model)
                self.assertEqual(model.complete.call_args.args[0][-1]["content"], text)

    def test_no_lotus_bypass(self):
        model = Mock()
        for group in (
            "required_constraints",
            "optional_constraints",
            "exclusion_constraints",
        ):
            plan = analyze(
                {"required_constraints": [{"id": "a", "definition": "通信中断"}]}
            )
            plan[group] = [
                dict(
                    id="a" if group == "required_constraints" else "b",
                    definition="over 3 seconds",
                )
            ]
            with (
                self.subTest(group=group),
                self.assertRaisesRegex(ValueError, "explicit scope"),
            ):
                map_records([Record("id", "payload", "src")], plan, model)
            model.complete.return_value = json.dumps(
                {
                    k: v
                    for k, v in plan.items()
                    if k.endswith("_constraints") or k == "logical_expression"
                }
            )
            with self.assertRaisesRegex(ValueError, "explicit scope"):
                analyze("查找通信中断", model)
        model.assert_not_called()
        self.assertEqual(model.complete.call_count, 3)

    def test_measures_generated_or_sent_directly(self):
        for text in ("超过三秒", "at least three retries"):
            for group in (
                "required_constraints",
                "optional_constraints",
                "exclusion_constraints",
            ):
                plan = analyze(
                    {"required_constraints": [dict(id="a", definition="重试失败")]}
                )
                plan[group] = [
                    dict(
                        id="a" if group == "required_constraints" else "b",
                        definition=text,
                    )
                ]
                model = Mock()
                with self.assertRaisesRegex(ValueError, "explicit scope"):
                    map_records([Record("id", "payload", "src")], plan, model)
                model.complete.assert_not_called()
                for mode in ("hybrid", "exhaustive"):
                    with self.assertRaisesRegex(ValueError, "explicit scope"):
                        analyze(dict(plan, search_mode=mode))
                model.complete.return_value = json.dumps(
                    {
                        k: v
                        for k, v in plan.items()
                        if k.endswith("_constraints") or k == "logical_expression"
                    }
                )
                with self.assertRaisesRegex(ValueError, "explicit scope"):
                    analyze("find failed retries", model)
                model.complete.assert_called_once()
