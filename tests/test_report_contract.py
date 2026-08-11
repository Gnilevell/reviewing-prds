from __future__ import annotations

import re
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
        field_token = f"| {field} |"
        with testcase.subTest(metadata_field=field):
            testcase.assertNotIn(field_token, before_appendix)
            testcase.assertIn(field_token, appendix_body)


def has_positive_match_rule(text: str) -> bool:
    negative_markers = (
        "不完全",
        "并非",
        "不能",
        "没有",
        "无法",
        "不",
        "未",
        "非",
    )
    positive_action = re.compile(r"(?:复用|读取已有报告|继续)")

    for match in re.finditer(r"(?:一致|匹配)", text):
        preceding_context = text[max(0, match.start() - 20) : match.start()]
        if any(marker in preceding_context for marker in negative_markers):
            continue
        following_context = text[match.end() : match.end() + 240]
        if positive_action.search(following_context):
            return True
    return False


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

        self.assertRegex(self.readme, r"(?m)^\s*[├└]── reports-r2/$")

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
        summary_headings = ("## 决策摘要", "## 优先处理", "## 模块概览")
        heading_matches = []
        for heading in summary_headings:
            match = re.search(rf"(?m)^{re.escape(heading)}$", summary)
            with self.subTest(summary_heading=heading):
                self.assertIsNotNone(match)
            if match is not None:
                heading_matches.append(match)
        if len(heading_matches) == len(summary_headings):
            self.assertEqual(
                [match.start() for match in heading_matches],
                sorted(match.start() for match in heading_matches),
            )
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
        problem_heading = re.search(
            r"(?m)^#{2,3} (?:整体|详细)问题$",
            report,
        )
        self.assertIsNotNone(problem_heading)
        self.assertLess(problem_heading.start(), report.index("## 审核附录"))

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

    def test_report_reuse_validates_all_identity_fields_and_ignores_old_dirs(
        self,
    ) -> None:
        direct_rules = section(self.skill, "### 直接报告", "### 逐步审核")
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        identity_baselines = (
            ("原文哈希", "manifest.sha256"),
            ("规范化版本", "manifest.normalization_schema"),
            ("报告版本", "REPORT_SCHEMA"),
        )
        invalid_condition = r"(?:缺失|不一致|不匹配)"
        invalid_action = r"(?:停止|不读取|不得读取|不得复用|不参与复用)"
        isolation_action = r"(?:不读取|不得读取|忽略该目录|跳过该目录)"
        invalid_reuse_pattern = (
            rf"(?s)(?:{invalid_condition}.{{0,240}}{invalid_action}|"
            rf"{invalid_action}.{{0,240}}{invalid_condition})"
        )
        for negative_rule in (
            "字段不完全一致时读取已有报告",
            "字段并非完全匹配时继续",
        ):
            with self.subTest(positive_match_guard=negative_rule):
                self.assertFalse(has_positive_match_rule(negative_rule))
        self.assertTrue(has_positive_match_rule("三个字段完全一致后读取已有报告"))

        for field, baseline in identity_baselines:
            field_pattern = re.escape(field)
            baseline_pattern = re.escape(baseline)
            with self.subTest(mode="direct", field=field):
                self.assertRegex(
                    direct_rules,
                    rf"(?s)(?:{field_pattern}.{{0,180}}{baseline_pattern}|"
                    rf"{baseline_pattern}.{{0,180}}{field_pattern})",
                )
        with self.subTest(mode="direct", condition="valid"):
            self.assertTrue(has_positive_match_rule(direct_rules))
        with self.subTest(mode="direct", condition="invalid"):
            self.assertRegex(direct_rules, invalid_reuse_pattern)

        for filename in ("_review-plan.md", "_findings-log.md", "PRD-review.md"):
            with self.subTest(mode="progressive", filename=filename):
                self.assertIn(filename, progressive_rules)
        for field, baseline in identity_baselines:
            field_pattern = re.escape(field)
            baseline_pattern = re.escape(baseline)
            with self.subTest(mode="progressive", field=field):
                self.assertRegex(
                    progressive_rules,
                    rf"(?s)(?:{field_pattern}.{{0,240}}{baseline_pattern}|"
                    rf"{baseline_pattern}.{{0,240}}{field_pattern})",
                )
        with self.subTest(mode="progressive", condition="valid"):
            self.assertTrue(has_positive_match_rule(progressive_rules))
        with self.subTest(mode="progressive", condition="invalid"):
            self.assertRegex(progressive_rules, invalid_reuse_pattern)

        progressive_rule_blocks = [
            block.strip()
            for block in re.split(r"\n\s*\n", progressive_rules)
            if block.strip()
        ]

        def block_has_identity_pair(
            block: str, field: str, baseline: str
        ) -> bool:
            field_pattern = re.escape(field)
            baseline_pattern = re.escape(baseline)
            return re.search(
                rf"(?s)(?:{field_pattern}.{{0,240}}{baseline_pattern}|"
                rf"{baseline_pattern}.{{0,240}}{field_pattern})",
                block,
            ) is not None

        progressive_filenames = (
            "_review-plan.md",
            "_findings-log.md",
            "PRD-review.md",
        )
        bound_identity_blocks = [
            block
            for block in progressive_rule_blocks
            if all(filename in block for filename in progressive_filenames)
            and all(
                block_has_identity_pair(block, field, baseline)
                for field, baseline in identity_baselines
            )
            and has_positive_match_rule(block)
        ]
        with self.subTest(mode="progressive", binding="single_rule_block"):
            self.assertTrue(
                bound_identity_blocks,
                msg="one progressive rule block must bind all files and identities",
            )

        isolation_rules = section(
            self.skill,
            "## 3. 选择审核范围与模式",
            "## 6. 交付前检查",
        )
        for legacy_dir in ("<SOURCE_DIR>/direct", "<SOURCE_DIR>/progressive"):
            legacy_pattern = re.escape(legacy_dir)
            with self.subTest(legacy_dir=legacy_dir):
                self.assertRegex(
                    isolation_rules,
                    rf"(?s)(?:{legacy_pattern}.{{0,240}}{isolation_action}|"
                    rf"{isolation_action}.{{0,240}}{legacy_pattern})",
                )
        other_report_versions = (
            r"(?:(?:旧版|其他版本).{0,160}reports-r\*|"
            r"reports-r\*.{0,160}(?:旧版|其他版本))"
        )
        self.assertRegex(
            isolation_rules,
            rf"(?s)(?:{other_report_versions}.{{0,240}}{isolation_action}|"
            rf"{isolation_action}.{{0,240}}{other_report_versions})",
        )

    def test_unreadable_report_puts_conclusion_before_versioned_appendix(self) -> None:
        unreadable = section(
            self.templates,
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )

        expected_order = (
            "## 结论",
            "## 可读性证据",
            "## 结论边界",
            "## 重新提交要求",
            "## 审核附录",
        )
        assert_ordered(self, unreadable, expected_order)
        report = section(unreadable, "# <PRD 名称>可读性检查")
        assert_metadata_is_in_appendix(
            self,
            report,
            UNREADABLE_METADATA_FIELDS,
        )


if __name__ == "__main__":
    unittest.main()
