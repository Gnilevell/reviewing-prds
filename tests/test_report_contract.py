from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NATURAL_LABELS = (
    "**问题**",
    "**证据**",
    "**影响**",
    "**修改建议**",
    "**可直接采用的修订文本**",
    "**跟踪信息**",
)
TRACEABILITY_FIELDS = (
    "来源定位：",
    "原文/全文未见：",
    "影响角色：",
    "模块：",
    "问题类型：",
    "判断：",
    "确认状态：",
)


def section(text: str, start: str, end: str | None = None) -> str:
    start_index = text.index(start)
    end_index = text.index(end, start_index) if end is not None else len(text)
    return text[start_index:end_index]


def assert_ordered(
    testcase: unittest.TestCase, text: str, values: tuple[str, ...]
) -> None:
    for value in values:
        testcase.assertIn(value, text)
    positions = [text.index(value) for value in values]
    testcase.assertEqual(positions, sorted(positions))


def assert_readable_finding(testcase: unittest.TestCase, finding: str) -> None:
    assert_ordered(testcase, finding, NATURAL_LABELS)
    for field in TRACEABILITY_FIELDS:
        testcase.assertIn(field, finding)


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

        progressive_start = "逐步模式初始化 `PRD-review.md`"
        unreadable_start = "## 不可读视觉证据的停止模板：`PRD-review.md`"
        identity_blocks = {
            "direct report": section(
                self.templates,
                "## 1. 直接报告：`PRD-review.md`",
                "## 2. 逐步审核计划：`_review-plan.md`",
            ),
            "progressive plan": section(
                self.templates,
                "## 2. 逐步审核计划：`_review-plan.md`",
                progressive_start,
            ),
            "progressive report": section(
                self.templates,
                progressive_start,
                "## 3. 模块追加",
            ),
            "findings log": section(
                self.templates,
                "## 4. Findings Log：`_findings-log.md`",
                unreadable_start,
            ),
            "unreadable report": section(self.templates, unreadable_start),
        }
        for name, identity_block in identity_blocks.items():
            self.assertIn(
                "| 报告版本 | <REPORT_SCHEMA> |",
                identity_block,
                msg=f"{name} must record the report schema",
            )

        findings_log = identity_blocks["findings log"]
        for field in (
            "- ID：",
            "- 严重度：",
            "- 模块：",
            "- 问题类型：",
            "- 来源定位：",
            "- 原文/全文未见：",
            "- 判断：",
            "- 影响角色：",
            "- 建议：",
            "- 建议文本：",
            "- 确认状态：",
        ):
            self.assertIn(field, findings_log)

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
        assert_ordered(self, direct, tuple(headings))
        self.assertIn("| 阻断 | 高 | 中 | 低 | 待确认 |", direct)
        self.assertNotIn("| 严重度 | 数量 |", direct)
        self.assertIn("| 模块 | 适用性 | 状态 | 问题数 | 结论 |", direct)

    def test_detailed_finding_uses_natural_labels_and_retains_traceability(self) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        finding_start = "### F-001｜<严重度>｜<问题短标题>"
        self.assertIn(finding_start, direct)
        finding = section(direct, finding_start, "## 待确认事项")
        title = finding.splitlines()[0]
        self.assertIn("F-001", title)
        self.assertIn("<严重度>", title)
        assert_readable_finding(self, finding)

    def test_progressive_summary_has_one_replaceable_marker_pair(self) -> None:
        start_marker = "<!-- review-summary:start -->"
        end_marker = "<!-- review-summary:end -->"
        progressive_report = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )

        self.assertEqual(progressive_report.count(start_marker), 1)
        self.assertEqual(progressive_report.count(end_marker), 1)
        self.assertLess(
            progressive_report.index(start_marker),
            progressive_report.index(end_marker),
        )
        self.assertIn("只允许替换两个标记之间的内容", self.skill)

    def test_progressive_initial_finding_uses_readable_contract(self) -> None:
        progressive_report = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        finding_start = "#### F-001｜<严重度>｜<问题短标题>"

        self.assertIn(finding_start, progressive_report)
        finding = section(progressive_report, finding_start, "### 下一步")
        title = finding.splitlines()[0]
        self.assertIn("F-001", title)
        self.assertIn("<严重度>", title)
        assert_readable_finding(self, finding)

    def test_progressive_module_finding_uses_readable_contract(self) -> None:
        module_appendix = section(
            self.templates,
            "## 3. 模块追加",
            "## 4. Findings Log：`_findings-log.md`",
        )
        finding_start = "#### F-<连续编号>｜<严重度>｜<问题短标题>"

        self.assertIn(finding_start, module_appendix)
        finding = section(module_appendix, finding_start, "### 本轮停顿")
        title = finding.splitlines()[0]
        self.assertIn("F-<连续编号>", title)
        self.assertIn("<严重度>", title)
        assert_readable_finding(self, finding)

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
