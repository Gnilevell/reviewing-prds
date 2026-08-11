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


def report_matches_type(
    report: str,
    expected_mode: str,
    expected_h2_headings: tuple[str, ...],
) -> bool:
    modes = re.findall(r"(?m)^\| 审核模式 \|\s*([^|]+?)\s*\|$", report)
    headings = re.findall(r"(?m)^## [^\n]+$", report)
    return modes == [expected_mode] and headings == list(expected_h2_headings)


class ReportContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.templates = (ROOT / "references" / "report-templates.md").read_text(
            encoding="utf-8"
        )
        cls.writing_style = (
            ROOT / "references" / "review-writing-style.md"
        ).read_text(encoding="utf-8")
        cls.rubric = (
            ROOT / "references" / "evaluation-rubric.md"
        ).read_text(encoding="utf-8")
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.eval_scenarios = (ROOT / "tests" / "evals" / "scenarios.md").read_text(
            encoding="utf-8"
        )
        cls.forward_results = (
            ROOT / "tests" / "evals" / "forward-results.md"
        ).read_text(encoding="utf-8")
        cls.design = (
            ROOT
            / "docs"
            / "superpowers"
            / "specs"
            / "2026-08-11-report-readability-design.md"
        ).read_text(encoding="utf-8")

    def test_status_vocabulary_is_consistent_across_resources(self) -> None:
        status_rules = (
            "整体状态使用“健康、需关注、阻断、无法评估”",
            "正常模块或跨模块状态使用“健康、需关注、阻断、不适用”",
            "证据不可读时，受影响模块使用特殊状态“无法评估”，"
            "内容结论说明不可评估边界",
        )
        resources = {
            "skill": self.skill,
            "evaluation rubric": self.rubric,
            "report templates": self.templates,
            "writing style": self.writing_style,
            "README": self.readme,
            "eval scenarios": self.eval_scenarios,
            "design": self.design,
        }
        for resource_name, resource_text in resources.items():
            for rule in status_rules:
                with self.subTest(resource=resource_name, status_rule=rule):
                    self.assertIn(rule, resource_text)

        self.assertIn("| 无法评估（特殊） |", self.rubric)
        for resource_name, resource_text in resources.items():
            for legacy_rule in (
                "受影响模块不写状态",
                "不写模块状态",
            ):
                with self.subTest(resource=resource_name, legacy_rule=legacy_rule):
                    self.assertNotIn(legacy_rule, resource_text)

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
        report_with_instructions = section(direct, "# <PRD 名称>审核报告")
        report = report_with_instructions.split("\n```", 1)[0]

        assert_metadata_is_in_appendix(self, report, METADATA_FIELDS)

    def test_direct_summary_tables_cover_modules_pending_and_priorities(
        self,
    ) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        report_with_instructions = section(direct, "# <PRD 名称>审核报告")
        report = report_with_instructions.split("\n```", 1)[0]
        progressive = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )

        self.assertIn("| 优先级 | 问题 | 影响 | 下一步 |", report)
        self.assertIn("| 优先级 | 问题 | 影响 | 下一步 |", progressive)
        self.assertIn("| <1> |", report)
        self.assertIn("| <2> |", report)
        self.assertIn("| <1> |", progressive)
        for forbidden_priority_label in ("P0", "P1", "P2"):
            with self.subTest(forbidden_priority_label=forbidden_priority_label):
                self.assertNotIn(forbidden_priority_label, self.templates)
        self.assertIn(
            "优先级列只写顺序值 1、2、3……，不建立新的等级体系。",
            self.skill,
        )
        self.assertIn("| <M1-M8 中的适用模块> |", report)
        self.assertIn("| <X1-X6 中的适用跨模块维度> |", report)

        tracking_rule = (
            "每条发现按“跟踪信息”的模块只计入对应 M 行或 X 行，不重复计数。"
        )
        pending_summary_rule = (
            "待确认事项汇总判断含 [待确认] 或确认状态为“待确认”的发现，"
            "按 F-ID 去重列出。"
        )
        for rule in (tracking_rule, pending_summary_rule):
            self.assertIn(rule, direct)
            self.assertIn(rule, self.skill)
            self.assertIn(rule, self.writing_style)

        self.assertNotIn(
            "首屏依次给出决策摘要、风险计数、优先处理项和模块概览",
            self.eval_scenarios,
        )
        self.assertNotIn(
            "首屏依次呈现决策摘要、优先处理和模块概览",
            self.forward_results,
        )
        self.assertIn(
            "首屏只包括决策、一句话结论、风险计数和优先项",
            self.eval_scenarios,
        )
        self.assertIn("模块概览位于报告前部、首屏之后", self.forward_results)

    def test_direct_report_uses_decision_semantics_and_explicit_empty_states(
        self,
    ) -> None:
        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        report_with_instructions = section(direct, "# <PRD 名称>审核报告")
        report = report_with_instructions.split("\n```", 1)[0]

        self.assertIn(
            "**当前决策**：<可进入下一阶段/有条件进入/暂不进入/无法评估>",
            report,
        )
        self.assertNotIn(
            "**当前决策**：<健康/需关注/阻断/无法评估>",
            report,
        )
        pending_count_rule = (
            "待确认统计判断含 [待确认] 或确认状态为“待确认”的发现；"
            "可与严重度重叠，不参与严重度合计。"
        )
        self.assertIn(f"> 注：{pending_count_rule}", report)
        self.assertIn(pending_count_rule, self.skill)

        decision_semantics = (
            "当前决策只使用“可进入下一阶段、有条件进入、暂不进入、无法评估”"
        )
        self.assertIn(decision_semantics, self.skill)
        self.assertIn(decision_semantics, self.writing_style)

        priority_rules = (
            "列出全部阻断项",
            "影响范围→依赖阻塞程度→处理紧迫度",
            "符合优先范围（阻断+高）的发现不足 3 项时不凑数",
            "不补中、低风险",
            "不得隐藏任何阻断项",
        )
        for rule in priority_rules:
            with self.subTest(priority_rule=rule):
                self.assertIn(rule, direct)

        empty_state_rules = (
            "优先处理为空时写“无”",
            "详细问题为空时写“无”",
            "待确认事项为空时写“无”",
        )
        for rule in empty_state_rules:
            with self.subTest(empty_state=rule):
                self.assertIn(rule, direct)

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
        self.assertEqual(
            re.findall(r"(?m)^## [^\n]+$", summary),
            list(summary_headings),
            msg="summary must contain exactly the three reader-facing h2 sections",
        )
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

        initial_finding = "### F-001｜<严重度>｜<问题短标题>"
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

    def test_progressive_module_append_marker_preserves_confirmed_content(self) -> None:
        start_marker = "<!-- review-summary:start -->"
        end_marker = "<!-- review-summary:end -->"
        append_marker = "<!-- module-append-here -->"
        progressive_report = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )

        self.assertEqual(progressive_report.count(append_marker), 1)
        if progressive_report.count(append_marker) != 1:
            self.fail("progressive report must contain one module append marker")

        start_position = progressive_report.index(start_marker)
        end_position = progressive_report.index(end_marker)
        append_position = progressive_report.index(append_marker)
        appendix_position = progressive_report.index("## 审核附录")
        self.assertLess(start_position, end_position)
        self.assertLess(end_position, append_position)
        self.assertLess(append_position, appendix_position)

        summary = section(progressive_report, start_marker, end_marker)
        self.assertNotIn(append_marker, summary)
        self.assertIn(
            "把该单个标记替换为“一个新模块正文 + 原标记”",
            self.skill,
        )
        self.assertIn("已确认模块正文不变", self.skill)
        self.assertIn("审核附录始终在报告末尾", self.skill)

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
        finding_start = "### F-001｜<严重度>｜<问题短标题>"

        self.assertIn(finding_start, progressive_report)
        finding = section(progressive_report, finding_start, "### 下一步")
        title = finding.splitlines()[0]
        self.assertIn("F-001", title)
        self.assertIn("<严重度>", title)
        assert_readable_finding(self, finding)

    def test_progressive_priority_rule_matches_direct_report(self) -> None:
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        progressive_template = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        shared_priority_clauses = (
            "“优先处理”列出全部阻断发现",
            "高风险发现按“影响范围→依赖阻塞程度→处理紧迫度”排序",
            "补到至少 3 项",
            "不足 3 项时不凑数",
            "不补中、低风险",
            "阻断项都不得因条目限制被隐藏",
        )
        for target_name, target in (
            ("progressive rules", progressive_rules),
            ("progressive template", progressive_template),
        ):
            for clause in shared_priority_clauses:
                with self.subTest(target=target_name, clause=clause):
                    self.assertIn(clause, target)

    def test_progressive_completed_state_is_read_only_and_idempotent(self) -> None:
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        required_checklist_lines = (
            "| 完成态核对项 | 必须满足 |",
            "| `_review-plan.md` 适用模块 | 全部为“已完成” |",
            "| `_review-plan.md` 未完成状态 | 不存在“待确认”或“未开始” |",
            "| `_review-plan.md` 当前停顿点 | 恰为“全部适用模块审核完成” |",
            "| `PRD-review.md` 完成结论 | `## 审核完成结论` 恰好一次且位于 "
            "append marker 前 |",
            "| 主报告标记 | summary start、summary end、append marker 均唯一且顺序正确 |",
            "| 审核内容一致性 | summary、Findings Log 与正文全量核对一致 |",
        )
        required_decision_lines = (
            "| 计划状态 | 完成态校验 | 动作 |",
            "| 已完成 | 三份身份一致且完成态核对表全部满足 | 只读复用三份产物；"
            "不写文件；不寻找待确认模块 |",
            "| 已完成 | 任一完成态条件缺失或不一致 | 停止；不读取审核内容；"
            "不写文件 |",
        )
        for line in (*required_checklist_lines, *required_decision_lines):
            with self.subTest(table_line=line):
                self.assertIn(line, progressive_rules)

        checklist = section(
            progressive_rules,
            "| 完成态核对项 | 必须满足 |",
            "| 计划状态 | 完成态校验 | 动作 |",
        )
        self.assertEqual(
            [line for line in checklist.splitlines() if line.startswith("|")],
            [
                required_checklist_lines[0],
                "| --- | --- |",
                *required_checklist_lines[1:],
            ],
        )
        completed_table = section(
            progressive_rules,
            "| 计划状态 | 完成态校验 | 动作 |",
            "再按文件存在状态执行：",
        )
        self.assertEqual(
            [line for line in completed_table.splitlines() if line.startswith("|")],
            [
                required_decision_lines[0],
                "| --- | --- | --- |",
                required_decision_lines[1],
                required_decision_lines[2],
            ],
        )
        self.assertEqual(completed_table.count("| 已完成 |"), 2)

    def test_progressive_recomputes_summary_and_modules_from_full_log(self) -> None:
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        required_algorithm = (
            "首次三份文件写入后，以及每轮模块处理后",
            "有新发现时先追加到 `_findings-log.md`；无新发现也必须执行核对",
            "从头读取完整 `_findings-log.md`",
            "不得用本轮增量或对话记忆代替全量重算",
            "| 核对项 | 从 `_findings-log.md` 全量重算 | 必须一致的报告位置 |",
            "| 严重度计数 | 每个 F-ID 只计一次，按记录严重度统计阻断、高、中、低 "
            "| 决策摘要风险计数 |",
            "| 待确认计数 | 判断含 `[待确认]` 或当前确认状态为“待确认”的发现数 "
            "| 决策摘要待确认计数 |",
            "| 优先项 | 全部阻断；高风险按影响范围→依赖阻塞程度→处理紧迫度"
            "补到至少 3 项 | 决策摘要优先处理 |",
            "| M1-M8 模块发现数 | 每个 F-ID 只计一次，按记录中的 M1-M8 模块归组 "
            "| 模块概览对应 M 行的问题数及对应追加模块正文中跟踪信息模块为该 M# 的"
            "发现块数 |",
            "| X1-X6 跨模块发现数 | 每个 F-ID 只计一次，按记录中的 X1-X6 维度归组 "
            "| 模块概览对应 X 行的问题数；初始“整体问题”区 X 发现块数 + 后续各模块"
            "正文中跟踪信息模块为 X# 的发现块数 |",
            "任一数值、优先项或模块归组不一致时立即停止并报告漂移",
            "不得继续写下一轮",
        )
        for rule in required_algorithm:
            with self.subTest(rule=rule):
                self.assertIn(rule, progressive_rules)

        progressive_template = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        split_mapping_rules = (
            "M1-M8 发现数匹配模块概览对应 M 行的问题数及对应追加模块正文中 tracking "
            "模块为该 M# 的发现数",
            "初始化阶段发现的 X1-X6 写入“整体问题”区",
            "后续轮次新增的 X1-X6 随发现轮次写入当前模块的“详细问题”",
            "其“跟踪信息”的模块填写 X#",
            "X1-X6 总数等于初始“整体问题”区 X 发现数加后续各模块正文 tracking "
            "模块为 X# 的发现数",
            "模块概览对应 X 行的问题数匹配该总数",
        )
        for target_name, target in (
            ("progressive rules", progressive_rules),
            ("progressive template", progressive_template),
        ):
            for rule in split_mapping_rules:
                with self.subTest(target=target_name, split_rule=rule):
                    self.assertIn(rule, target)

        self.assertIn("| <M1-M8 中的适用模块> |", progressive_template)
        self.assertIn("| <X1-X6 中的适用跨模块维度> |", progressive_template)

    def test_progressive_two_round_transform_preserves_prior_module_bytes(self) -> None:
        start_marker = "<!-- review-summary:start -->"
        end_marker = "<!-- review-summary:end -->"
        append_marker = "<!-- module-append-here -->"
        progressive_template = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        report = section(
            progressive_template,
            "# <PRD 名称>审核报告",
            "```",
        )
        report = report.replace(
            "模块：<X 编号与跨模块维度>",
            "模块：X1｜初始跨模块发现",
        )
        initial_overall = section(report, "## 整体问题", "### 下一步").encode()

        def replace_summary(text: str, round_name: str, x_count: int) -> str:
            replacement = (
                f"\n## 决策摘要\n\n{round_name}\n\n"
                "## 优先处理\n\n无\n\n"
                f"## 模块概览\n\n| 维度 | 问题数 |\n| --- | --- |\n"
                f"| X1-X6 | {x_count} |\n"
            )
            start = text.index(start_marker) + len(start_marker)
            end = text.index(end_marker, start)
            return text[:start] + replacement + text[end:]

        module_a = "\n## 1. M1｜模块 A\n\nA-BYTE-SENTINEL\n"
        round_one = replace_summary(report, "round-one", 1)
        round_one = round_one.replace(
            append_marker,
            module_a + append_marker,
            1,
        )
        module_a_start = round_one.index(module_a)
        module_a_bytes = round_one[
            module_a_start : module_a_start + len(module_a)
        ].encode()

        module_b = (
            "\n## 2. M2｜模块 B\n\nB-BYTE-SENTINEL\n\n"
            "### 详细问题\n\n#### F-002｜高｜第二轮跨模块发现\n\n"
            "**跟踪信息**\n\n模块：X2｜跨模块一致性\n"
        )
        round_two = replace_summary(round_one, "round-two", 2)
        round_two = round_two.replace(
            append_marker,
            module_b + append_marker,
            1,
        )

        preserved_start = round_two.index(module_a)
        preserved_bytes = round_two[
            preserved_start : preserved_start + len(module_a)
        ].encode()
        self.assertEqual(preserved_bytes, module_a_bytes)
        self.assertEqual(
            section(round_two, "## 整体问题", "### 下一步").encode(),
            initial_overall,
        )
        module_region = round_two[
            round_two.index(module_a) : round_two.index(append_marker)
        ]
        x_tracking_pattern = r"(?m)^模块：X[1-6](?:｜|\s|$)"
        initial_x_count = len(re.findall(x_tracking_pattern, initial_overall.decode()))
        later_x_count = len(re.findall(x_tracking_pattern, module_region))
        self.assertEqual((initial_x_count, later_x_count), (1, 1))
        self.assertEqual(initial_x_count + later_x_count, 2)
        updated_summary = section(round_two, start_marker, end_marker)
        self.assertIn("| X1-X6 | 2 |", updated_summary)
        self.assertLess(round_two.index(module_a), round_two.index(module_b))
        self.assertEqual(round_two.count(start_marker), 1)
        self.assertEqual(round_two.count(end_marker), 1)
        self.assertEqual(round_two.count(append_marker), 1)
        self.assertLess(round_two.index(start_marker), round_two.index(end_marker))
        self.assertLess(round_two.index(end_marker), round_two.index(module_a))
        self.assertLess(round_two.index(module_b), round_two.index(append_marker))
        self.assertLess(round_two.index(append_marker), round_two.index("## 审核附录"))
        self.assertEqual(
            re.findall(r"(?m)^## [^\n]+$", round_two)[-1],
            "## 审核附录",
        )

    def test_progressive_module_finding_uses_readable_contract(self) -> None:
        module_template = section(
            self.templates,
            "## 3. 模块追加",
            "## 4. Findings Log：`_findings-log.md`",
        )
        module_body_start = module_template.index("## <顺序号>. <M 编号｜模块名>")
        module_body_end = module_template.index("```", module_body_start)
        rendered_module = module_template[module_body_start:module_body_end]
        expected_sections = (
            "### 模块结论",
            "### 证据覆盖",
            "### 详细问题",
            "### 本轮停顿",
        )
        self.assertEqual(
            re.findall(r"(?m)^### [^\n]+$", rendered_module),
            list(expected_sections),
            msg="each progressive round must contain exactly one ordered module body",
        )
        finding_start = "#### F-<连续编号>｜<严重度>｜<问题短标题>"

        self.assertIn(finding_start, module_template)
        finding = section(module_template, finding_start, "### 本轮停顿")
        title = finding.splitlines()[0]
        self.assertIn("F-<连续编号>", title)
        self.assertIn("<严重度>", title)
        assert_readable_finding(self, finding)

        completion_heading = "## 审核完成结论"
        append_marker = "<!-- module-append-here -->"
        self.assertEqual(module_template.count(completion_heading), 1)
        self.assertEqual(module_template.count(append_marker), 1)
        if completion_heading in module_template and append_marker in module_template:
            self.assertLess(
                module_template.index(completion_heading),
                module_template.index(append_marker),
                msg="the final-round conclusion must be inserted before the marker",
            )

    def test_report_reuse_validates_all_identity_fields_and_ignores_old_dirs(
        self,
    ) -> None:
        direct_rules = section(self.skill, "### 直接报告", "### 逐步审核")
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        isolation_action = r"(?:不读取|不得读取|忽略该目录|跳过该目录)"
        identity_header = "| 产物 | 原文哈希 | 规范化版本 | 报告版本 |"
        decision_header = "| 结果 | 条件 | 动作 |"
        direct_reuse_row = (
            "| 复用 | 三项身份与正常 direct 类型预检全部匹配 | 读取现有报告 |"
        )
        progressive_reuse_row = (
            "| 复用 | 三项全部匹配 | 读取三份状态并按计划状态分流 |"
        )
        invalid_row = "| 失效 | 任一字段缺失或不匹配 | 停止，不读取 |"
        direct_conflict_row = (
            "| 状态冲突 | 三项身份匹配，但审核模式或实际 H2 结构不符 | "
            "停止，不读取审核内容、不覆盖 |"
        )
        direct_identity_rows = (
            "| `PRD-review.md` | `manifest.sha256` | "
            "`manifest.normalization_schema` | `REPORT_SCHEMA` |",
        )
        progressive_identity_rows = (
            "| `PRD-review.md` | `manifest.sha256` | "
            "`manifest.normalization_schema` | `REPORT_SCHEMA` |",
            "| `_review-plan.md` | `manifest.sha256` | "
            "`manifest.normalization_schema` | `REPORT_SCHEMA` |",
            "| `_findings-log.md` | `manifest.sha256` | "
            "`manifest.normalization_schema` | `REPORT_SCHEMA` |",
        )

        def assert_reuse_tables(
            rules: str,
            mode: str,
            identity_rows: tuple[str, ...],
            reuse_row: str,
            extra_decision_rows: tuple[str, ...] = (),
        ) -> None:
            required_lines = (
                identity_header,
                *identity_rows,
                decision_header,
                reuse_row,
                invalid_row,
                *extra_decision_rows,
            )
            for line in required_lines:
                with self.subTest(mode=mode, table_line=line):
                    self.assertIn(line, rules)
            if not all(line in rules for line in required_lines):
                return

            identity_matrix = section(rules, identity_header, decision_header)
            for row in identity_rows:
                self.assertIn(row, identity_matrix)
            decision_table = section(rules, decision_header)
            self.assertIn(reuse_row, decision_table)
            self.assertIn(invalid_row, decision_table)
            for row in extra_decision_rows:
                self.assertIn(row, decision_table)

        assert_reuse_tables(
            direct_rules,
            "direct",
            direct_identity_rows,
            direct_reuse_row,
            (direct_conflict_row,),
        )
        assert_reuse_tables(
            progressive_rules,
            "progressive",
            progressive_identity_rows,
            progressive_reuse_row,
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

    def test_direct_and_stopped_reports_are_mutually_exclusive_on_reuse(self) -> None:
        direct_rules = section(self.skill, "### 直接报告", "### 逐步审核")
        unreadable_rules = section(
            self.skill,
            "五节不可读停止报告是输入不可审核的终态",
            "## 3. 选择审核范围与模式",
        )
        unreadable_template = section(
            self.templates,
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        direct_type_rules = (
            "审核模式恰为“直接报告”",
            "实际 H2 标题集合与顺序恰为“决策摘要、优先处理、模块概览、详细问题、"
            "待确认事项、审核附录”",
            "不得把五节不可读停止报告作为正常 direct 报告复用",
        )
        stopped_type_rules = (
            "审核模式恰为“停止检查”",
            "实际 H2 标题集合与顺序恰为“结论、可读性证据、结论边界、重新提交要求、"
            "审核附录”",
            "不得把正常 direct 报告作为停止报告复用",
        )
        conflict_rule = (
            "三项身份匹配但审核模式或实际 H2 结构不符时，判为状态冲突：停止，不读取"
            "审核内容、不覆盖"
        )
        for rule in direct_type_rules:
            with self.subTest(report_type="direct", rule=rule):
                self.assertIn(rule, direct_rules)
        for target_name, target in (
            ("skill", unreadable_rules),
            ("template", unreadable_template),
        ):
            for rule in stopped_type_rules:
                with self.subTest(target=target_name, report_type="stopped", rule=rule):
                    self.assertIn(rule, target)
        for target_name, target in (
            ("direct", direct_rules),
            ("stopped skill", unreadable_rules),
            ("stopped template", unreadable_template),
        ):
            with self.subTest(target=target_name, rule=conflict_rule):
                self.assertIn(conflict_rule, target)

        direct_template = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        direct_report = section(direct_template, "# <PRD 名称>审核报告", "```")
        stopped_report = section(
            unreadable_template,
            "# <PRD 名称>可读性检查",
            "```",
        )
        direct_h2 = (
            "## 决策摘要",
            "## 优先处理",
            "## 模块概览",
            "## 详细问题",
            "## 待确认事项",
            "## 审核附录",
        )
        stopped_h2 = (
            "## 结论",
            "## 可读性证据",
            "## 结论边界",
            "## 重新提交要求",
            "## 审核附录",
        )

        self.assertTrue(report_matches_type(direct_report, "直接报告", direct_h2))
        self.assertTrue(report_matches_type(stopped_report, "停止检查", stopped_h2))
        self.assertFalse(report_matches_type(direct_report, "停止检查", stopped_h2))
        self.assertFalse(report_matches_type(stopped_report, "直接报告", direct_h2))

        direct_with_stopped_mode = direct_report.replace(
            "| 审核模式 | 直接报告 |",
            "| 审核模式 | 停止检查 |",
        )
        stopped_with_direct_heading = stopped_report.replace(
            "## 结论",
            "## 决策摘要",
            1,
        )
        self.assertFalse(
            report_matches_type(direct_with_stopped_mode, "直接报告", direct_h2)
        )
        self.assertFalse(
            report_matches_type(stopped_with_direct_heading, "停止检查", stopped_h2)
        )

    def test_unreadable_report_puts_conclusion_before_versioned_appendix(self) -> None:
        unreadable = section(
            self.templates,
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        report = section(unreadable, "# <PRD 名称>可读性检查", "```")

        expected_order = (
            "## 结论",
            "## 可读性证据",
            "## 结论边界",
            "## 重新提交要求",
            "## 审核附录",
        )
        self.assertEqual(
            re.findall(r"(?m)^## [^\n]+$", report),
            list(expected_order),
            msg="unreadable report must contain only the five stop-report sections",
        )
        assert_metadata_is_in_appendix(
            self,
            report,
            UNREADABLE_METADATA_FIELDS,
        )
        appendix = section(report, "## 审核附录")

        def two_column_data_fields(table: str) -> list[str]:
            fields = []
            for line in table.splitlines():
                match = re.fullmatch(r"\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|", line)
                if match is None:
                    continue
                first_cell, second_cell = (cell.strip() for cell in match.groups())
                if (first_cell, second_cell) == ("字段", "内容"):
                    continue
                if all(re.fullmatch(r":?-+:?", cell) for cell in (first_cell, second_cell)):
                    continue
                fields.append(first_cell)
            return fields

        appendix_fields = two_column_data_fields(appendix)
        self.assertEqual(appendix_fields, list(UNREADABLE_METADATA_FIELDS))
        self.assertNotIn("| 复杂度 |", appendix)
        self.assertNotIn("| 审核范围 |", appendix)

        self.assertIn("| 审核模式 | 停止检查 |", appendix)
        self.assertNotIn("| 审核模式 | <直接报告/逐步审核> |", appendix)

        mutated_appendix = appendix.replace(
            "| 审核模式 | 停止检查 |",
            "| 审核模式 | 停止检查 |\n| 备注 | 任意附加字段 |",
        )
        self.assertEqual(
            two_column_data_fields(mutated_appendix),
            [*UNREADABLE_METADATA_FIELDS, "备注"],
            msg="parser must expose extra rows instead of ignoring non-placeholder values",
        )
        self.assertNotEqual(
            two_column_data_fields(mutated_appendix),
            list(UNREADABLE_METADATA_FIELDS),
        )

        self.assertNotRegex(report, r"(?m)^### F-")
        self.assertNotRegex(
            report,
            r"(?m)^#{2,3} (?:背景|用户与场景|目标、指标与范围|功能需求|"
            r"规则、状态与异常|数据、埋点、权限、运营与上线|风险与待决事项)$",
        )
        self.assertNotIn("**问题**", report)
        self.assertIn("不套用通用 PRD 清单", unreadable)
        self.assertRegex(
            unreadable,
            r"(?:不(?:得)?生成猜测性发现|不推测原文)",
        )

    def test_unreadable_visual_routing_distinguishes_pdf_and_docx_scope(self) -> None:
        unreadable = section(
            self.templates,
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        routing_rules = (
            "扫描 PDF 的必要视觉页不可读时，使用五节不可读停止报告",
            "DOCX 局部不可读时，使用正常审核报告",
            "受影响模块使用特殊状态“无法评估”",
            "其余明确不受影响的模块继续审核",
            "只有 DOCX 全部有效审核范围受影响时，才使用五节不可读停止报告",
            "DOCX 局部不可读仍按第 3 节复杂度选择模式：L1/L2 使用 `direct`，"
            "L3/L4 使用 `progressive`",
            "五节不可读停止报告固定写入 `<REPORT_ROOT>/direct/PRD-review.md`",
            "无论用户此前指定哪种互动模式",
            "审核模式恰为“停止检查”",
            "保留 direct 单文件的三项身份校验",
            "不创建 `_review-plan.md` 或 `_findings-log.md`",
            "不进入 progressive 三文件状态机",
            "输入不可审核的终态，不是正常审核模式覆盖",
        )
        for target_name, target in (("skill", self.skill), ("template", unreadable)):
            for rule in routing_rules:
                with self.subTest(target=target_name, rule=rule):
                    self.assertIn(rule, target)

        rule_six = re.search(r"(?m)^6\..*$", self.skill)
        self.assertIsNotNone(rule_six)
        self.assertNotRegex(rule_six.group(), r"未指定.*direct")

        mode_selection = section(
            self.skill,
            "## 3. 选择审核范围与模式",
            "## 4. 记录证据",
        )
        self.assertIn(
            "跳过本节的正常模式选择，不创建或检查 progressive 三文件状态",
            mode_selection,
        )

        public_stop_rules = (
            "五节不可读停止报告固定写入 `<REPORT_ROOT>/direct/PRD-review.md`",
            "审核模式写“停止检查”",
            "不创建 `_review-plan.md` 或 `_findings-log.md`",
            "输入不可审核的终态",
        )
        for resource_name, resource in (
            ("README", self.readme),
            ("eval scenarios", self.eval_scenarios),
        ):
            for rule in public_stop_rules:
                with self.subTest(resource=resource_name, public_stop_rule=rule):
                    self.assertIn(rule, resource)


if __name__ == "__main__":
    unittest.main()
