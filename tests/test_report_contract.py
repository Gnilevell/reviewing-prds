from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def section(text: str, start: str, end: str | None = None) -> str:
    start_index = text.index(start)
    end_index = text.index(end, start_index) if end is not None else len(text)
    return text[start_index:end_index]


class ReportContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.templates = (ROOT / "references" / "report-templates.md").read_text(
            encoding="utf-8"
        )
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_report_schema_and_versioned_routing_are_documented(self) -> None:
        self.assertIn("REPORT_SCHEMA=2", self.skill)
        self.assertIn("reports-r<REPORT_SCHEMA>", self.skill)
        self.assertIn("reports-r2", self.readme)

    def test_direct_report_orders_reader_first_sections_and_counts_risks(self) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        headings = [
            "## 决策摘要",
            "## 优先处理",
            "## 模块概览",
            "## 详细问题",
            "## 待确认事项",
            "## 审核附录",
        ]
        for heading in headings:
            self.assertIn(heading, direct)
        positions = [direct.index(heading) for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("| 严重度 | 数量 |", direct)
        for severity in ("阻断", "高", "中", "低"):
            self.assertRegex(direct, rf"(?m)^\| {severity} \| <[^|\n]+> \|$")
        self.assertIn("| 模块 | 适用性 | 状态 | 问题数 | 结论 |", direct)

    def test_detailed_finding_uses_natural_labels_and_retains_traceability(self) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        finding_start = "### F-001｜<问题短标题>"
        self.assertIn(finding_start, direct)
        finding_end = (
            "## 待确认事项" if "## 待确认事项" in direct else "## 待确认汇总"
        )
        finding = section(direct, finding_start, finding_end)

        for label in (
            "**问题**",
            "**证据**",
            "**影响**",
            "**修改建议**",
            "**可直接采用的修订文本**",
            "**跟踪信息**",
        ):
            self.assertIn(label, finding)

        for field in (
            "来源定位：",
            "原文/全文未见：",
            "影响角色：",
            "模块：",
            "问题类型：",
            "判断：",
            "确认状态：",
        ):
            self.assertIn(field, finding)

    def test_progressive_summary_has_one_replaceable_marker_pair(self) -> None:
        start_marker = "<!-- review-summary:start -->"
        end_marker = "<!-- review-summary:end -->"

        self.assertEqual(self.templates.count(start_marker), 1)
        self.assertEqual(self.templates.count(end_marker), 1)
        self.assertLess(
            self.templates.index(start_marker), self.templates.index(end_marker)
        )
        self.assertIn("只允许替换两个标记之间的内容", self.skill)

    def test_unreadable_report_puts_conclusion_before_versioned_appendix(self) -> None:
        unreadable = section(
            self.templates,
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )

        self.assertIn("## 结论", unreadable)
        self.assertIn("## 审核附录", unreadable)
        self.assertLess(unreadable.index("## 结论"), unreadable.index("## 审核附录"))
        appendix = unreadable[unreadable.index("## 审核附录") :]
        self.assertIn("| 报告版本 | <REPORT_SCHEMA> |", appendix)


if __name__ == "__main__":
    unittest.main()
