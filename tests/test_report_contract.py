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
METADATA_FIELDS = (
    "原文哈希",
    "规范化版本",
    "报告版本",
    "审核模式",
    "复杂度",
    "审核范围",
)
UNREADABLE_METADATA_FIELDS = (
    "审核来源",
    "原文哈希",
    "规范化版本",
    "报告版本",
    "审核模式",
)


def section(text: str, start: str, end: str | None = None) -> str:
    start_count = text.count(start)
    if start_count != 1:
        raise AssertionError(
            f"expected exactly one start boundary {start!r}, found {start_count}"
        )
    start_index = text.index(start)
    if end is None:
        return text[start_index:]

    remainder = text[start_index + len(start) :]
    end_count = remainder.count(end)
    if end_count != 1:
        raise AssertionError(
            f"expected exactly one end boundary {end!r} after {start!r}, "
            f"found {end_count}"
        )
    end_index = text.index(end, start_index + len(start))
    return text[start_index:end_index]


def assert_ordered(
    testcase: unittest.TestCase, text: str, values: tuple[str, ...]
) -> None:
    for value in values:
        with testcase.subTest(value=value):
            testcase.assertIn(value, text)
    if not all(value in text for value in values):
        return
    positions = [text.index(value) for value in values]
    testcase.assertEqual(positions, sorted(positions))


def assert_readable_finding(testcase: unittest.TestCase, finding: str) -> None:
    assert_ordered(testcase, finding, NATURAL_LABELS)
    if not all(label in finding for label in NATURAL_LABELS):
        return

    natural_sections = {}
    for index, label in enumerate(NATURAL_LABELS):
        start_index = finding.index(label) + len(label)
        if index + 1 < len(NATURAL_LABELS):
            end_index = finding.index(NATURAL_LABELS[index + 1], start_index)
        else:
            end_index = len(finding)
        body = finding[start_index:end_index].strip()
        natural_sections[label] = body
        with testcase.subTest(natural_section=label):
            testcase.assertTrue(body, msg=f"{label} must not be empty")
            testcase.assertRegex(
                body,
                r"<[^>\n]+>",
                msg=f"{label} must include non-empty placeholder content",
            )

    required_fields = {
        "**证据**": ("来源定位：", "原文/全文未见："),
        "**影响**": ("影响角色：",),
        "**跟踪信息**": ("模块：", "问题类型：", "判断：", "确认状态："),
    }
    for label, fields in required_fields.items():
        for field in fields:
            with testcase.subTest(natural_section=label, field=field):
                testcase.assertIn(field, natural_sections[label])

    for legacy_field in ("- ID：", "- 严重度：", "- 建议：", "- 建议文本："):
        with testcase.subTest(legacy_field=legacy_field):
            testcase.assertNotIn(legacy_field, finding)


def assert_metadata_is_in_appendix(
    testcase: unittest.TestCase,
    report: str,
    expected_fields: tuple[str, ...],
) -> None:
    appendix_heading = "## 审核附录"
    testcase.assertEqual(
        report.count(appendix_heading),
        1,
        msg="report must contain exactly one audit appendix",
    )
    before_appendix, appendix_body = report.split(appendix_heading, 1)
    for field in expected_fields:
        with testcase.subTest(metadata_field=field):
            testcase.assertNotIn(field, before_appendix)
            testcase.assertIn(f"| {field} |", appendix_body)


class ReportContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.templates = (ROOT / "references" / "report-templates.md").read_text(
            encoding="utf-8"
        )
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_report_schema_and_versioned_routing_are_documented(self) -> None:
        required_routing = (
            "NORMALIZATION_SCHEMA=2",
            "REPORT_SCHEMA=2",
            "REPORT_ROOT=<SOURCE_DIR>/reports-r<REPORT_SCHEMA>",
            "REVIEW_DIR=<REPORT_ROOT>/direct",
            "REVIEW_DIR=<REPORT_ROOT>/progressive",
        )
        legacy_routing = (
            "REVIEW_DIR=<SOURCE_DIR>/direct",
            "REVIEW_DIR=<SOURCE_DIR>/progressive",
        )
        for route in required_routing:
            with self.subTest(required_route=route):
                self.assertIn(route, self.skill)

        for legacy_route in legacy_routing:
            with self.subTest(legacy_route=legacy_route):
                self.assertNotIn(legacy_route, self.skill)
        with self.subTest(readme_route="reports-r2"):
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
            with self.subTest(identity_block=name):
                self.assertIn(
                    "| 报告版本 | <REPORT_SCHEMA> |",
                    identity_block,
                    msg=f"{name} must record the report schema",
                )

        findings_log = identity_blocks["findings log"]
        audit_fields = (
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
        )
        for field in audit_fields:
            with self.subTest(findings_log_field=field):
                self.assertIn(field, findings_log)

        routing_complete = (
            all(route in self.skill for route in required_routing)
            and all(legacy_route not in self.skill for legacy_route in legacy_routing)
            and "reports-r2" in self.readme
        )
        identity_blocks_complete = all(
            "| 报告版本 | <REPORT_SCHEMA> |" in identity_block
            for identity_block in identity_blocks.values()
        )
        self.assertTrue(
            routing_complete
            and identity_blocks_complete
            and all(field in findings_log for field in audit_fields),
            msg="report routing, identity blocks, and audit log contract is incomplete",
        )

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

    def test_direct_report_keeps_metadata_in_audit_appendix(self) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        report = section(direct, "# <PRD 名称>审核报告")

        assert_metadata_is_in_appendix(self, report, METADATA_FIELDS)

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

        marker_counts = {
            "start": progressive_report.count(start_marker),
            "end": progressive_report.count(end_marker),
        }
        for marker_name, count in marker_counts.items():
            with self.subTest(marker=marker_name):
                self.assertEqual(count, 1)
        if any(count != 1 for count in marker_counts.values()):
            self.fail("progressive summary must contain exactly one marker pair")
        self.assertLess(
            progressive_report.index(start_marker),
            progressive_report.index(end_marker),
        )
        summary = section(progressive_report, start_marker, end_marker)
        for heading in ("决策摘要", "优先处理", "模块概览"):
            with self.subTest(summary_heading=heading):
                self.assertIn(heading, summary)
        self.assertNotEqual(summary.removeprefix(start_marker).strip(), "")

        forbidden_summary_content = (
            "详细问题",
            "整体问题",
            "整体发现",
            *NATURAL_LABELS,
        )
        for forbidden_content in forbidden_summary_content:
            with self.subTest(forbidden_summary_content=forbidden_content):
                self.assertNotIn(forbidden_content, summary)
        self.assertNotRegex(
            summary,
            r"(?m)^#{3,4} F-(?:001|<[^>]+>)｜",
        )

        initial_finding = "#### F-001｜<严重度>｜<问题短标题>"
        after_summary = progressive_report[
            progressive_report.index(end_marker) + len(end_marker) :
        ]
        self.assertRegex(after_summary, r"(?m)^#{2,4} (?:整体|详细)问题$")
        self.assertIn(initial_finding, progressive_report)
        self.assertGreater(
            progressive_report.index(initial_finding),
            progressive_report.index(end_marker) + len(end_marker),
        )
        self.assertIn("只允许替换两个标记之间的内容", self.skill)

    def test_progressive_report_keeps_metadata_in_audit_appendix(self) -> None:
        progressive_report = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        report = section(progressive_report, "# <PRD 名称>审核报告")

        assert_metadata_is_in_appendix(self, report, METADATA_FIELDS)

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
        module_template = section(
            self.templates,
            "## 3. 模块追加",
            "## 4. Findings Log：`_findings-log.md`",
        )
        finding_start = "#### F-<连续编号>｜<严重度>｜<问题短标题>"

        self.assertIn(finding_start, module_template)
        finding = section(module_template, finding_start, "### 本轮停顿")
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
        report = section(unreadable, "# <PRD 名称>可读性检查")
        assert_metadata_is_in_appendix(
            self,
            report,
            UNREADABLE_METADATA_FIELDS,
        )


if __name__ == "__main__":
    unittest.main()
