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


def markdown_control_lines(text: str) -> list[str]:
    lines: list[str] = []
    fence_character: str | None = None
    fence_length = 0
    for line in text.splitlines():
        fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence_match is not None:
            token = fence_match.group(1)
            if fence_character is None:
                fence_character = token[0]
                fence_length = len(token)
            elif token[0] == fence_character and len(token) >= fence_length:
                fence_character = None
                fence_length = 0
            continue
        if fence_character is not None or re.match(r"^ {0,3}>", line):
            continue
        lines.append(line)
    return lines


def top_level_h2_headings(report: str) -> list[str]:
    return [
        line
        for line in markdown_control_lines(report)
        if re.fullmatch(r"## (?!#).+", line)
    ]


def audit_information(report: str) -> dict[str, list[str]]:
    current_h2 = ""
    current_h3 = ""
    values: dict[str, list[str]] = {}
    for line in markdown_control_lines(report):
        h2_match = re.fullmatch(r"## (?!#)(.+)", line)
        if h2_match is not None:
            current_h2 = h2_match.group(1)
            current_h3 = ""
            continue
        h3_match = re.fullmatch(r"### (?!#)(.+)", line)
        if h3_match is not None:
            current_h3 = h3_match.group(1)
            continue
        if (current_h2, current_h3) != ("审核附录", "审核信息"):
            continue
        row_match = re.fullmatch(r"\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|", line)
        if row_match is None:
            continue
        field, value = (cell.strip() for cell in row_match.groups())
        if field in {"字段", "---"}:
            continue
        values.setdefault(field, []).append(value)
    return values


def report_matches_type(
    report: str,
    expected_mode: str,
    expected_h2_headings: tuple[str, ...],
) -> bool:
    audit = audit_information(report)
    identity_fields = ("原文哈希", "规范化版本", "报告版本")
    return (
        audit.get("审核模式") == [expected_mode]
        and all(len(audit.get(field, [])) == 1 for field in identity_fields)
        and top_level_h2_headings(report) == list(expected_h2_headings)
    )


def control_marker_count(report: str, marker: str) -> int:
    return sum(line == marker for line in markdown_control_lines(report))


def derive_decision(
    *,
    cannot_evaluate: bool,
    severities: tuple[str, ...],
    pending_count: int,
) -> tuple[str, str]:
    if cannot_evaluate:
        return "无法评估", "无法评估"
    if "阻断" in severities:
        return "暂不进入", "阻断"
    if "高" in severities or pending_count > 0:
        return "有条件进入", "需关注"
    if any(severity in {"中", "低"} for severity in severities):
        return "可进入下一阶段", "需关注"
    return "可进入下一阶段", "健康"


ALLOWED_REVISION_FIELDS = {
    "严重度",
    "模块",
    "问题类型",
    "来源定位",
    "原文/全文未见",
    "判断",
    "影响角色",
    "建议",
    "建议文本",
    "确认状态",
}
ENUMERATED_REVISION_VALUES = {
    "严重度": {"阻断", "高", "中", "低"},
    "问题类型": {
        "矛盾",
        "缺失",
        "歧义",
        "不可测试",
        "不可实现",
        "可读性",
        "范围待确认",
    },
    "确认状态": {"已确认", "待确认", "已解决", "不采纳"},
}
MODULE_VALUE_PATTERN = re.compile(
    r"^(?:M[1-8]|X[1-6])(?:(?:\s*[｜|]\s*|\s+)\S.*)?$"
)
JUDGMENT_PREFIXES = ("事实｜", "[待确认] 推断｜")
AMENDMENT_BASIS_PREFIXES = ("用户明确要求｜", "证据｜")
ACTIVE_FINDING_STATUSES = {"已确认", "待确认"}
REJECTION_INVALIDITY_MARKERS = (
    "不成立",
    "不适用",
    "不在当前范围",
    "不属于当前范围",
)
REJECTION_DEFERRAL_MARKERS = (
    "接受风险",
    "风险接受",
    "本期不处理",
    "暂不处理",
    "暂缓",
    "延期",
    "资源不足",
)


def valid_revision_value(field: str, value: str) -> bool:
    if not value or not value.strip():
        return False
    if field in ENUMERATED_REVISION_VALUES:
        return value in ENUMERATED_REVISION_VALUES[field]
    if field == "模块":
        return MODULE_VALUE_PATTERN.fullmatch(value) is not None
    if field == "判断":
        return any(
            value.startswith(prefix) and bool(value[len(prefix) :].strip())
            for prefix in JUDGMENT_PREFIXES
        )
    return True


def valid_amendment_audit(event: dict[str, str]) -> bool:
    basis = event.get("依据", "")
    effective_round = event.get("生效轮次", "")
    if not basis.strip() or not effective_round.strip():
        return False
    matching_prefix = next(
        (
            prefix
            for prefix in AMENDMENT_BASIS_PREFIXES
            if basis.startswith(prefix) and bool(basis[len(prefix) :].strip())
        ),
        None,
    )
    if matching_prefix is None:
        return False
    if event.get("变更字段") in {"来源定位", "原文/全文未见"}:
        return matching_prefix == "证据｜"
    if event.get("变更字段") == "确认状态" and event.get("变更后") == "不采纳":
        if matching_prefix != "用户明确要求｜":
            return False
        reason = basis[len(matching_prefix) :]
        return any(marker in reason for marker in REJECTION_INVALIDITY_MARKERS) and not any(
            marker in reason for marker in REJECTION_DEFERRAL_MARKERS
        )
    return True


def fold_findings(
    initial: dict[str, dict[str, str]],
    events: list[dict[str, str]],
) -> dict[str, dict[str, str]]:
    if any(
        fields.get("确认状态") not in ACTIVE_FINDING_STATUSES
        for fields in initial.values()
    ):
        raise ValueError("invalid initial finding status")
    effective = {
        finding_id: fields.copy() for finding_id, fields in initial.items()
    }
    for sequence, event in enumerate(events, start=1):
        if event.get("ID") != f"A-{sequence:03d}" or event.get("事件类型") != "修订":
            raise ValueError("invalid amendment sequence or type")
        if not valid_amendment_audit(event):
            raise ValueError("invalid amendment audit")
        finding_id = event.get("关联 F-ID", "")
        field = event.get("变更字段", "")
        before = event.get("变更前", "")
        after = event.get("变更后", "")
        if finding_id not in effective or field not in ALLOWED_REVISION_FIELDS:
            raise ValueError("invalid target")
        if effective[finding_id].get(field) != before or not valid_revision_value(
            field, after
        ):
            raise ValueError("invalid amendment value")
        effective[finding_id][field] = after
    return effective


def summarize_effective_findings(
    effective: dict[str, dict[str, str]],
    *,
    cannot_evaluate: bool = False,
) -> dict[str, object]:
    findings_for_summary = tuple(
        finding
        for finding in effective.values()
        if finding.get("确认状态") in ACTIVE_FINDING_STATUSES
    )
    severities = tuple(finding["严重度"] for finding in findings_for_summary)
    pending_count = sum(
        finding.get("确认状态") == "待确认"
        or finding.get("判断", "").startswith("[待确认]")
        for finding in findings_for_summary
    )
    risk_counts = {
        severity: severities.count(severity)
        for severity in ("阻断", "高", "中", "低")
    }
    module_counts: dict[str, int] = {}
    for finding in findings_for_summary:
        module = finding["模块"]
        module_counts[module] = module_counts.get(module, 0) + 1
    disposition_counts = {
        status: sum(
            finding.get("确认状态") == status for finding in effective.values()
        )
        for status in ("已解决", "不采纳")
    }
    return {
        "decision": derive_decision(
            cannot_evaluate=cannot_evaluate,
            severities=severities,
            pending_count=pending_count,
        ),
        "risk_counts": risk_counts,
        "pending_count": pending_count,
        "module_counts": module_counts,
        "disposition_counts": disposition_counts,
    }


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
        self.assertIn("| 模块 | 适用性 | 状态 | 活动问题数 | 结论 |", direct)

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
            "每条活动发现按“跟踪信息”的模块只计入对应 M 行或 X 行，不重复计数。"
        )
        pending_summary_rule = (
            "待确认事项只汇总活动发现中判断含 [待确认] 或确认状态为“待确认”的发现，"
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
        self.assertIn(
            "**整体状态**：<健康/需关注/阻断/无法评估>",
            report,
        )
        self.assertNotIn(
            "**当前决策**：<健康/需关注/阻断/无法评估>",
            report,
        )
        pending_count_rule = (
            "待确认统计仅统计活动发现中判断含 [待确认] 或确认状态为“待确认”的发现；"
            "可与严重度重叠，不参与严重度合计。"
        )
        self.assertIn(f"> 注：{pending_count_rule}", report)
        self.assertIn(pending_count_rule, self.skill)

        decision_semantics = (
            "当前决策只使用“可进入下一阶段、有条件进入、暂不进入、无法评估”"
        )
        self.assertIn(decision_semantics, self.skill)
        self.assertIn(decision_semantics, self.writing_style)
        self.assertIn(
            "优先项是否保留全部活动阻断且没有用中、低风险凑数",
            self.writing_style,
        )

        priority_rules = (
            "列出全部活动阻断项",
            "全部活动阻断项同样按影响范围、依赖阻塞程度和处理紧迫度排列",
            "影响范围→依赖阻塞程度→处理紧迫度",
            "符合优先范围（活动阻断+活动高）的发现不足 3 项时不凑数",
            "不补中、低风险",
            "不得隐藏任何活动阻断项",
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

    def test_shared_decision_table_covers_every_branch_in_priority_order(self) -> None:
        decision_table_lines = (
            "| 1 | 必要证据不可读，或必要输入缺失导致整体无法判断 | 无法评估 | 无法评估 |",
            "| 2 | 至少存在 1 个活动阻断发现 | 暂不进入 | 阻断 |",
            "| 3 | 至少存在 1 个活动高风险发现，或活动待确认数大于 0 | 有条件进入 | 需关注 |",
            "| 4 | 不满足以上条件，但至少存在 1 个活动中或低风险发现 | 可进入下一阶段 | 需关注 |",
            "| 5 | 完全没有活动发现 | 可进入下一阶段 | 健康 |",
        )
        shared_rules = (
            "按表格从上到下取首个命中分支",
            "活动阻断优先于活动高风险和活动待确认",
            "direct 报告和 progressive 初始化及每轮更新都按同一活动集口径重算",
        )
        for target_name, target in (("rubric", self.rubric), ("skill", self.skill)):
            for line in decision_table_lines:
                with self.subTest(target=target_name, decision_row=line):
                    self.assertIn(line, target)
            for rule in shared_rules:
                with self.subTest(target=target_name, decision_rule=rule):
                    self.assertIn(rule, target)

        cases = (
            (True, ("阻断", "高"), 2, ("无法评估", "无法评估")),
            (False, ("阻断", "高"), 2, ("暂不进入", "阻断")),
            (False, ("高",), 0, ("有条件进入", "需关注")),
            (False, (), 1, ("有条件进入", "需关注")),
            (False, ("中", "低"), 0, ("可进入下一阶段", "需关注")),
            (False, (), 0, ("可进入下一阶段", "健康")),
        )
        for cannot_evaluate, severities, pending_count, expected in cases:
            with self.subTest(
                cannot_evaluate=cannot_evaluate,
                severities=severities,
                pending_count=pending_count,
            ):
                self.assertEqual(
                    derive_decision(
                        cannot_evaluate=cannot_evaluate,
                        severities=severities,
                        pending_count=pending_count,
                    ),
                    expected,
                )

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

    def test_progressive_has_one_mutable_current_stop_point(self) -> None:
        start_marker = "<!-- review-summary:start -->"
        end_marker = "<!-- review-summary:end -->"
        progressive_template = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        report = section(progressive_template, "# <PRD 名称>审核报告", "```")
        summary = section(report, start_marker, end_marker)

        self.assertEqual(report.count("**当前停顿点**："), 1)
        self.assertIn("**当前停顿点**：<当前等待动作>", summary)
        self.assertNotIn("### 下一步", report)
        self.assertNotIn("等待确认后审核：<第一个适用模块>", report)
        self.assertIn("### 本轮停顿", section(self.templates, "## 3. 模块追加"))
        for rule in (
            "当前停顿点只存在于 summary marker 内的决策摘要",
            "每轮随摘要替换为最新值",
            "模块中的“本轮停顿”只保留历史轮次记录",
        ):
            with self.subTest(stop_point_rule=rule):
                self.assertIn(rule, self.skill)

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
        finding = section(
            progressive_report,
            finding_start,
            "<!-- module-append-here -->",
        )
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
            "“优先处理”列出全部活动阻断发现",
            "活动高风险发现按“影响范围→依赖阻塞程度→处理紧迫度”排序",
            "补到至少 3 项",
            "不足 3 项时不凑数",
            "不补中、低风险",
            "活动阻断项都不得因条目限制被隐藏",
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
            "首次三份文件写入后，以及每轮模块处理或修订事件后",
            "有新发现时先追加到 `_findings-log.md`；无新发现也必须执行核对",
            "从头读取完整 `_findings-log.md`",
            "不得用本轮增量或对话记忆代替全量重算",
            "| 核对项 | 从 `_findings-log.md` 全量重算 | 必须一致的报告位置 |",
            "| 活动严重度计数 | 每个活动 F-ID 只计一次，按有效严重度统计阻断、高、中、低 "
            "| 决策摘要风险计数 |",
            "| 活动待确认计数 | 活动发现中有效判断含 `[待确认]` 或有效确认状态为“待确认”的发现数 "
            "| 决策摘要待确认计数 |",
            "| 优先项 | 全部活动阻断；活动高风险按影响范围→依赖阻塞程度→处理紧迫度"
            "补到至少 3 项 | 决策摘要优先处理 |",
            "| M1-M8 活动问题数 | 每个活动 F-ID 只计一次，按有效 M1-M8 模块归组 "
            "| 模块概览对应 M 行的活动问题数；正文与修订记录可追溯该有效归组 |",
            "| X1-X6 活动问题数 | 每个活动 F-ID 只计一次，按有效 X1-X6 维度归组 "
            "| 模块概览对应 X 行的活动问题数；正文与修订记录可追溯该有效归组 |",
            "| 处置统计 | 全部有效发现中确认状态为“已解决”或“不采纳”的 F-ID 数 "
            "| 决策摘要已解决数与不采纳数 |",
            "| 当前决策与整体状态 | 用活动发现和不可评估条件执行第 4 节确定决策表 "
            "| 决策摘要当前决策与整体状态 |",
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
            "没有模块或确认状态修订事件时，M1-M8 与 X1-X6 活动问题数匹配正文 tracking 模块和模块概览",
            "初始化阶段发现的 X1-X6 写入“整体问题”区",
            "后续轮次新增的 X1-X6 随发现轮次写入当前模块的“详细问题”",
            "其“跟踪信息”的模块填写 X#",
            "存在模块或确认状态修订事件时，旧正文 tracking 保持不变",
            "模块概览按有效活动模块归组",
            "主报告修订记录解释旧值与新值",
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
        overall_start = report.index("## 整体问题")
        overall_end = report.index(append_marker, overall_start)
        initial_overall = report[overall_start:overall_end].encode()

        def replace_summary(
            text: str,
            round_name: str,
            x_count: int,
            current_stop: str,
        ) -> str:
            replacement = (
                f"\n## 决策摘要\n\n{round_name}\n\n"
                f"**当前停顿点**：{current_stop}\n\n"
                "## 优先处理\n\n无\n\n"
                f"## 模块概览\n\n| 维度 | 活动问题数 |\n| --- | --- |\n"
                f"| X1-X6 | {x_count} |\n"
            )
            start = text.index(start_marker) + len(start_marker)
            end = text.index(end_marker, start)
            return text[:start] + replacement + text[end:]

        module_a = "\n## 1. M1｜模块 A\n\nA-BYTE-SENTINEL\n"
        round_one = replace_summary(report, "round-one", 1, "等待确认 M2")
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
        round_two = replace_summary(
            round_one,
            "round-two",
            2,
            "全部适用模块审核完成",
        )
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
        initial_region_after_rounds = round_two[
            round_two.index("## 整体问题") : round_two.index(module_a)
        ].encode()
        self.assertEqual(initial_region_after_rounds, initial_overall)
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
        self.assertIn("**当前停顿点**：全部适用模块审核完成", updated_summary)
        self.assertEqual(round_two.count("**当前停顿点**："), 1)
        self.assertNotIn("等待确认后审核：<第一个适用模块>", round_two)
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
        completion_template = section(
            module_template,
            completion_heading,
            "计划进行中的独立修订动作",
        )
        self.assertEqual(completion_template.count(append_marker), 1)
        if completion_heading in completion_template and append_marker in completion_template:
            self.assertLess(
                completion_template.index(completion_heading),
                completion_template.index(append_marker),
                msg="the final-round conclusion must be inserted before the marker",
            )

    def test_findings_log_folds_append_only_general_revision_events(self) -> None:
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        event_fields = (
            "- ID：A-<连续编号>",
            "- 事件类型：修订",
            "- 关联 F-ID：F-<编号>",
            "- 变更字段：<允许字段>",
            "- 变更前：<当时有效值>",
            "- 变更后：<非空新值>",
            "- 依据：<用户明确要求｜非空摘要，或证据｜非空来源定位/引文摘要>",
            "- 生效轮次：<当前审核轮次或当前停顿点>",
        )
        self.assertIn("## 修订事件", findings_log)
        self.assertIn("### A-<连续编号>｜F-<编号>｜<变更字段>", findings_log)
        for field in event_fields:
            with self.subTest(event_field=field):
                self.assertIn(field, findings_log)
        self.assertNotIn("- 状态变更：", findings_log)

        revision_rules = (
            "每个修订事件使用连续 A-ID，且一次只修改一个字段",
            "允许字段为严重度、模块、问题类型、来源定位、原文/全文未见、判断、"
            "影响角色、建议、建议文本、确认状态",
            "从初始 F-ID 完整记录开始，按 A-ID 顺序覆盖得到有效发现",
            "关联 F-ID 必须存在",
            "变更字段必须属于允许字段",
            "变更前必须等于当时有效值",
            "变更后必须非空",
            "任一校验失败时停止且不写文件",
            "先确定每条有效发现的确认状态，再过滤活动集，最后计算风险、优先项、模块、待确认和决策",
            "先追加 `_findings-log.md` 修订事件",
            "再经 append marker 追加一个 `## 修订记录 A-<连续编号>` 主报告块",
            "不推进当前模块，不更改 plan 当前停顿点",
            "最后从全量有效发现更新 summary 并停顿",
            "计划已完成时保持只读；需要修改时要求基于更新后的 PRD 新 SHA 重新审核",
        )
        for rule in revision_rules:
            with self.subTest(revision_rule=rule):
                self.assertIn(rule, progressive_rules)

        amendment_block = section(
            self.templates,
            "## 修订记录 A-<连续编号>",
            "## 4. Findings Log：`_findings-log.md`",
        )
        for field in ("关联发现", "变更字段", "旧值", "新值", "依据"):
            self.assertIn(f"- {field}：", amendment_block)
        self.assertIn("<!-- module-append-here -->", amendment_block)

        initial = {
            "F-001": {
                "严重度": "高",
                "模块": "M1｜背景、目标与范围",
                "确认状态": "待确认",
            }
        }
        snapshot = {finding_id: fields.copy() for finding_id, fields in initial.items()}
        events = [
            {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": "严重度",
                "变更前": "高",
                "变更后": "阻断",
                "依据": "用户明确要求｜确认该问题阻断进入实现。",
                "生效轮次": "第 1 轮｜等待审核 M1",
            },
            {
                "ID": "A-002",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": "模块",
                "变更前": "M1｜背景、目标与范围",
                "变更后": "X2｜角色—权限一致性",
                "依据": "证据｜B-003；问题涉及角色与权限规则冲突。",
                "生效轮次": "第 1 轮｜等待审核 M1",
            },
            {
                "ID": "A-003",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": "确认状态",
                "变更前": "待确认",
                "变更后": "已确认",
                "依据": "用户明确要求｜已确认该发现成立。",
                "生效轮次": "第 1 轮｜等待审核 M1",
            },
        ]
        effective = fold_findings(initial, events)
        self.assertEqual(initial, snapshot, msg="folding must not rewrite initial records")
        self.assertEqual(
            effective["F-001"],
            {
                "严重度": "阻断",
                "模块": "X2｜角色—权限一致性",
                "确认状态": "已确认",
            },
        )
        self.assertEqual(
            derive_decision(
                cannot_evaluate=False,
                severities=(effective["F-001"]["严重度"],),
                pending_count=int(effective["F-001"]["确认状态"] == "待确认"),
            ),
            ("暂不进入", "阻断"),
        )

        invalid_events = (
            {**events[0], "关联 F-ID": "F-999"},
            {**events[0], "变更字段": "ID"},
            {**events[0], "变更前": "低"},
            {**events[0], "变更后": ""},
        )
        for event in invalid_events:
            with self.subTest(invalid_event=event):
                with self.assertRaises(ValueError):
                    fold_findings(initial, [event])

    def test_findings_log_rejects_invalid_field_level_amendments(self) -> None:
        initial = {
            "F-001": {
                "严重度": "高",
                "模块": "M1｜背景、目标与范围",
                "问题类型": "缺失",
                "来源定位": "B-001；第 8 行",
                "原文/全文未见": "全文未见：验收标准",
                "判断": "事实｜全文未定义验收标准。",
                "影响角色": "产品、研发、测试",
                "建议": "补充可验证的验收条件。",
                "建议文本": "验收条件：保存成功后展示成功提示。",
                "确认状态": "待确认",
            }
        }

        invalid_changes = (
            ("ID", "A-999"),
            ("关联 F-ID", "F-999"),
            ("严重度", "P0"),
            ("模块", "M9｜不存在的模块"),
            ("问题类型", "体验问题"),
            ("确认状态", "任意状态"),
            ("判断", "推断｜需要确认权限边界。"),
            ("判断", "事实｜"),
            ("判断", "[待确认] 推断｜"),
        )
        for field, after in invalid_changes:
            before = initial["F-001"].get(field, "")
            event = {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": field,
                "变更前": before,
                "变更后": after,
                "依据": "用户明确要求｜验证字段级修订约束。",
                "生效轮次": "第 2 轮｜等待审核 M3",
            }
            with self.subTest(field=field, after=after):
                with self.assertRaises(ValueError):
                    fold_findings(initial, [event])

        valid_changes = (
            ("严重度", "阻断"),
            ("模块", "X6｜可追溯性"),
            ("问题类型", "范围待确认"),
            ("确认状态", "已解决"),
            ("判断", "事实｜目标口径与指标定义矛盾。"),
            ("判断", "[待确认] 推断｜需要确认管理员的删除权限。"),
        )
        for field, after in valid_changes:
            event = {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": field,
                "变更前": initial["F-001"][field],
                "变更后": after,
                "依据": "证据｜B-001；支持本次字段修订。",
                "生效轮次": "第 2 轮｜等待审核 M3",
            }
            with self.subTest(valid_field=field, valid_after=after):
                effective = fold_findings(initial, [event])
                self.assertEqual(effective["F-001"][field], after)

        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        required_rules = (
            "不得修改 ID 或关联 F-ID 本身",
            "严重度只允许“阻断、高、中、低”",
            "模块编号只允许 M1-M8 或 X1-X6",
            "问题类型只允许“矛盾、缺失、歧义、不可测试、不可实现、可读性、范围待确认”",
            "A 事件的确认状态变更后只允许“已确认、待确认、已解决、不采纳”",
            "判断必须以 `事实｜` 或 `[待确认] 推断｜` 开头，且前缀后正文非空",
            "非法事件不得参与归并、摘要或决策重算",
        )
        for rule in required_rules:
            with self.subTest(skill_rule=rule):
                self.assertIn(rule, progressive_rules)
            with self.subTest(template_rule=rule):
                self.assertIn(rule, findings_log)

    def test_findings_log_requires_auditable_amendment_metadata(self) -> None:
        initial = {"F-001": {"严重度": "高", "确认状态": "已确认"}}
        valid_event = {
            "ID": "A-001",
            "事件类型": "修订",
            "关联 F-ID": "F-001",
            "变更字段": "严重度",
            "变更前": "高",
            "变更后": "阻断",
            "依据": "用户明确要求｜确认该问题阻断研发进入实现。",
            "生效轮次": "第 2 轮｜等待审核 M3",
        }
        invalid_events = (
            {key: value for key, value in valid_event.items() if key != "依据"},
            {**valid_event, "依据": ""},
            {**valid_event, "依据": "   "},
            {**valid_event, "依据": "用户反馈｜需要提高严重度"},
            {**valid_event, "依据": "用户明确要求｜"},
            {**valid_event, "依据": "证据｜"},
            {
                key: value
                for key, value in valid_event.items()
                if key != "生效轮次"
            },
            {**valid_event, "生效轮次": ""},
            {**valid_event, "生效轮次": "   "},
        )
        for event in invalid_events:
            with self.subTest(invalid_event=event):
                with self.assertRaises(ValueError):
                    fold_findings(initial, [event])

        valid_evidence_event = {
            **valid_event,
            "依据": "证据｜B-012；权限规则明确管理员不能删除已发布记录。",
            "生效轮次": "当前停顿点：等待审核 M3",
        }
        for event in (valid_event, valid_evidence_event):
            with self.subTest(valid_event=event):
                effective = fold_findings(initial, [event])
                self.assertEqual(effective["F-001"]["严重度"], "阻断")

        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        required_rules = (
            "每个 A 事件必须存在“依据”和“生效轮次”",
            "依据和生效轮次去除首尾空白后必须非空",
            "依据只允许 `用户明确要求｜<非空摘要>` 或 `证据｜<非空来源定位/引文摘要>`",
            "生效轮次记录当前审核轮次或当前停顿点",
            "缺失、空值或错误前缀均停止，事件不归并",
        )
        for rule in required_rules:
            with self.subTest(skill_rule=rule):
                self.assertIn(rule, progressive_rules)
            with self.subTest(template_rule=rule):
                self.assertIn(rule, findings_log)

    def test_evidence_amendments_require_verified_source_evidence(self) -> None:
        initial = {
            "F-001": {
                "严重度": "高",
                "模块": "X2｜角色—权限一致性",
                "来源定位": "B-007；第 2 页",
                "原文/全文未见": "管理员可以删除已发布记录。",
                "判断": "事实｜权限规则允许管理员删除已发布记录。",
                "确认状态": "已确认",
            }
        }
        user_requested_evidence_changes = (
            ("来源定位", "B-012；第 3 页"),
            ("原文/全文未见", "管理员不能删除已发布记录。"),
        )
        for field, after in user_requested_evidence_changes:
            event = {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": field,
                "变更前": initial["F-001"][field],
                "变更后": after,
                "依据": "用户明确要求｜把证据改成用户刚提供的内容。",
                "生效轮次": "当前停顿点：等待审核 M3",
            }
            with self.subTest(reject_user_evidence_change=field):
                with self.assertRaises(ValueError):
                    fold_findings(initial, [event])

        verified_event = {
            "ID": "A-001",
            "事件类型": "修订",
            "关联 F-ID": "F-001",
            "变更字段": "来源定位",
            "变更前": "B-007；第 2 页",
            "变更后": "B-012；第 3 页",
            "依据": (
                "证据｜已复核 _normalized/content.md 的 B-012、"
                "_normalized/source-map.json 与第 3 页；"
                "短引文“管理员不能删除已发布记录”。"
            ),
            "生效轮次": "当前停顿点：等待审核 M3",
        }
        effective = fold_findings(initial, [verified_event])
        self.assertEqual(effective["F-001"]["来源定位"], "B-012；第 3 页")

        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        required_rules = (
            "变更字段为“来源定位”或“原文/全文未见”时，依据只能使用 `证据｜...`",
            "用户明确要求只能触发复核，不能直接改写证据",
            "回读 `_normalized/content.md` 和 `_normalized/source-map.json`",
            "涉及视觉证据时，回读对应 `pages/page-NNN.png` 或 DOCX asset",
            "依据记录复核过的块 ID、页码或 asset 路径及短引文摘要",
            "无法验证时停止，不追加 A 事件",
        )
        for rule in required_rules:
            with self.subTest(skill_rule=rule):
                self.assertIn(rule, progressive_rules)
            with self.subTest(template_rule=rule):
                self.assertIn(rule, findings_log)

    def test_dispositions_filter_activity_but_preserve_audit_history(self) -> None:
        initial = {
            "F-001": {
                "严重度": "阻断",
                "模块": "M5｜业务规则、状态与异常",
                "判断": "[待确认] 推断｜需要确认恢复规则。",
                "确认状态": "待确认",
            }
        }
        resolved_event = {
            "ID": "A-001",
            "事件类型": "修订",
            "关联 F-ID": "F-001",
            "变更字段": "确认状态",
            "变更前": "待确认",
            "变更后": "已解决",
            "依据": "证据｜B-020；已补充失败恢复规则和验收条件。",
            "生效轮次": "第 3 轮｜等待审核 M6",
        }
        initial_snapshot = {
            finding_id: finding.copy() for finding_id, finding in initial.items()
        }
        resolved_effective = fold_findings(initial, [resolved_event])
        resolved_summary = summarize_effective_findings(resolved_effective)
        self.assertEqual(initial, initial_snapshot)
        self.assertEqual(resolved_event["ID"], "A-001")
        self.assertEqual(
            resolved_summary,
            {
                "decision": ("可进入下一阶段", "健康"),
                "risk_counts": {"阻断": 0, "高": 0, "中": 0, "低": 0},
                "pending_count": 0,
                "module_counts": {},
                "disposition_counts": {"已解决": 1, "不采纳": 0},
            },
        )

        rejected_event = {
            **resolved_event,
            "变更后": "不采纳",
            "依据": "用户明确要求｜该发现不成立，原文已经说明失败恢复规则。",
        }
        rejected_effective = fold_findings(initial, [rejected_event])
        rejected_summary = summarize_effective_findings(rejected_effective)
        self.assertEqual(
            rejected_summary["decision"],
            ("可进入下一阶段", "健康"),
        )
        self.assertEqual(rejected_summary["pending_count"], 0)
        self.assertEqual(rejected_summary["module_counts"], {})
        self.assertEqual(
            rejected_summary["disposition_counts"],
            {"已解决": 0, "不采纳": 1},
        )
        self.assertEqual(rejected_event["ID"], "A-001")

        rejected_without_user_authority = {
            **rejected_event,
            "依据": "证据｜B-020；Agent 判断该风险可以接受。",
        }
        with self.assertRaises(ValueError):
            fold_findings(initial, [rejected_without_user_authority])

        historical_initial = {
            "F-002": {
                "严重度": "高",
                "模块": "X6｜可实现、可测试与可追踪性",
                "判断": "[待确认] 推断｜仍保留历史待确认文本。",
                "确认状态": "待确认",
            },
            "F-003": {
                "严重度": "中",
                "模块": "M8｜验收、上线、运营与风险",
                "判断": "事实｜需要核对该发现是否属于当前范围。",
                "确认状态": "已确认",
            },
        }
        disposition_events = [
            {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-002",
                "变更字段": "确认状态",
                "变更前": "待确认",
                "变更后": "已解决",
                "依据": "证据｜B-030；已补充可追踪性规则与验收条件。",
                "生效轮次": "第 4 轮｜等待审核 M8",
            },
            {
                "ID": "A-002",
                "事件类型": "修订",
                "关联 F-ID": "F-003",
                "变更字段": "确认状态",
                "变更前": "已确认",
                "变更后": "不采纳",
                "依据": "用户明确要求｜该发现不适用，不属于当前版本范围。",
                "生效轮次": "第 4 轮｜等待审核 M8",
            },
        ]
        nonactive_effective = fold_findings(historical_initial, disposition_events)
        nonactive_summary = summarize_effective_findings(nonactive_effective)
        self.assertEqual(nonactive_summary["pending_count"], 0)
        self.assertEqual(
            nonactive_summary["decision"],
            ("可进入下一阶段", "健康"),
        )

    def test_rejected_status_requires_invalidity_not_accepted_risk(self) -> None:
        initial = {
            "F-001": {
                "严重度": "阻断",
                "模块": "M5｜业务规则、状态与异常",
                "判断": "事实｜失败恢复规则缺失，当前无法验收。",
                "确认状态": "已确认",
            }
        }
        rejected_reasons = (
            "用户明确要求｜接受风险，本期不处理。",
            "用户明确要求｜延期到下一期处理。",
            "用户明确要求｜不做。",
        )
        for basis in rejected_reasons:
            event = {
                "ID": "A-001",
                "事件类型": "修订",
                "关联 F-ID": "F-001",
                "变更字段": "确认状态",
                "变更前": "已确认",
                "变更后": "不采纳",
                "依据": basis,
                "生效轮次": "第 3 轮｜等待审核 M6",
            }
            with self.subTest(reject_reason=basis):
                with self.assertRaises(ValueError):
                    fold_findings(initial, [event])

        unchanged_summary = summarize_effective_findings(initial)
        self.assertEqual(unchanged_summary["decision"], ("暂不进入", "阻断"))
        self.assertEqual(unchanged_summary["risk_counts"]["阻断"], 1)

        explicit_invalidity = {
            "ID": "A-001",
            "事件类型": "修订",
            "关联 F-ID": "F-001",
            "变更字段": "确认状态",
            "变更前": "已确认",
            "变更后": "不采纳",
            "依据": "用户明确要求｜该发现不成立：原文已明确失败恢复规则。",
            "生效轮次": "第 3 轮｜等待审核 M6",
        }
        effective = fold_findings(initial, [explicit_invalidity])
        summary = summarize_effective_findings(effective)
        self.assertEqual(effective["F-001"]["确认状态"], "不采纳")
        self.assertEqual(summary["decision"], ("可进入下一阶段", "健康"))
        self.assertEqual(summary["disposition_counts"]["不采纳"], 1)
        self.assertEqual(explicit_invalidity["ID"], "A-001")

        required_runtime_rules = (
            "`不采纳` 只表示用户明确确认该发现不成立、不适用或不属于当前范围，因此退出活动集",
            "风险成立但用户接受、本期不处理、暂缓、延期或资源不足，都不得改为 `不采纳`",
            "不追加确认状态修订事件",
            "原确认状态保持“已确认”或“待确认”",
            "继续参与严重度、优先项、活动问题数和当前决策",
            "用户接受/延期，但风险仍活动",
            "模糊的“不做”不足以证明发现不成立",
        )
        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        for rule in required_runtime_rules:
            with self.subTest(skill_rule=rule):
                self.assertIn(rule, progressive_rules)
            with self.subTest(template_rule=rule):
                self.assertIn(rule, findings_log)

        self.assertIn("不采纳不表示接受成立风险", self.rubric)
        self.assertIn("接受或延期成立风险时仍保留为活动发现", self.readme)

    def test_initial_findings_must_be_active_and_dispositions_require_amendments(
        self,
    ) -> None:
        for initial_status in ("已解决", "不采纳"):
            invalid_initial = {
                "F-001": {
                    "严重度": "阻断",
                    "模块": "M5｜业务规则、状态与异常",
                    "判断": "事实｜核心失败恢复规则缺失。",
                    "确认状态": initial_status,
                }
            }
            with self.subTest(initial_status=initial_status):
                with self.assertRaises(ValueError):
                    fold_findings(invalid_initial, [])

        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        progressive_initial = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        progressive_module = section(
            self.templates,
            "## 3. 模块追加",
            "## 4. Findings Log：`_findings-log.md`",
        )
        findings_log = section(
            self.templates,
            "## 4. Findings Log：`_findings-log.md`",
            "## 不可读视觉证据的停止模板：`PRD-review.md`",
        )
        for template_name, template in (
            ("direct", direct),
            ("progressive_initial", progressive_initial),
            ("progressive_module", progressive_module),
            ("findings_log", findings_log),
        ):
            with self.subTest(template=template_name):
                self.assertIn("确认状态：<已确认/待确认>", template)
                self.assertNotIn(
                    "确认状态：<已确认/待确认/已解决/不采纳>", template
                )

        self.assertIn("**处置统计**：已解决 0；不采纳 0", direct)
        self.assertNotIn(
            "**处置统计**：已解决 <数量>；不采纳 <数量>", direct
        )

        runtime_rules = (
            "新建 F 记录的确认状态只允许“已确认”或“待确认”",
            "“已解决”和“不采纳”只能由通过全部校验的 A-ID 修订事件产生",
            "任何初始 F 记录的确认状态为“已解决”或“不采纳”",
            "视为状态损坏，立即停止，不归并、不读取审核内容且不写文件",
            "direct 没有 A-ID 日志，不得直接生成“已解决”或“不采纳”",
            "改用 progressive 记录处置，或更新 PRD 后按新 SHA 重新审核",
        )
        for rule in runtime_rules:
            with self.subTest(skill_rule=rule):
                self.assertIn(rule, self.skill)
            with self.subTest(template_rule=rule):
                self.assertIn(rule, self.templates)

        self.assertIn("初始发现只能是活动发现", self.rubric)
        self.assertIn("初始 F 记录只能是已确认或待确认", self.readme)
        self.assertIn("新建发现不得直接标为已解决或不采纳", self.writing_style)

    def test_activity_and_disposition_contract_is_visible_in_reports(self) -> None:
        activity_rows = (
            "| 已确认、待确认 | 活动 | 参与活动风险计数、优先项、活动问题数、待确认计数和当前决策 |",
            "| 已解决、不采纳 | 非活动 | 只能由有效 A-ID 修订事件产生；不参与上述计算，F 记录与 A 修订记录永久保留 |",
        )
        decision_rows = (
            "| 2 | 至少存在 1 个活动阻断发现 | 暂不进入 | 阻断 |",
            "| 3 | 至少存在 1 个活动高风险发现，或活动待确认数大于 0 | 有条件进入 | 需关注 |",
            "| 4 | 不满足以上条件，但至少存在 1 个活动中或低风险发现 | 可进入下一阶段 | 需关注 |",
            "| 5 | 完全没有活动发现 | 可进入下一阶段 | 健康 |",
        )
        for target_name, target in (("skill", self.skill), ("rubric", self.rubric)):
            for row in (*activity_rows, *decision_rows):
                with self.subTest(target=target_name, row=row):
                    self.assertIn(row, target)
            self.assertIn(
                "先确定每条有效发现的确认状态，再过滤活动集，最后计算风险、优先项、模块、待确认和决策",
                target,
            )

        direct = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        progressive = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        self.assertIn("**处置统计**：已解决 0；不采纳 0", direct)
        self.assertIn(
            "**处置统计**：已解决 <数量>；不采纳 <数量>", progressive
        )
        for target_name, target in (("direct", direct), ("progressive", progressive)):
            with self.subTest(report=target_name):
                self.assertIn(
                    "| 模块 | 适用性 | 状态 | 活动问题数 | 结论 |", target
                )
                self.assertIn("阻断、高、中、低均只统计活动发现", target)
                self.assertIn("待确认统计仅统计活动发现", target)

        self.assertIn("阻断、高、中、低均只统计活动发现", self.skill)
        self.assertIn("模块状态只由活动发现决定", self.rubric)

        for target_name, target in (
            ("style", self.writing_style),
            ("README", self.readme),
        ):
            with self.subTest(target=target_name):
                self.assertIn("已解决数和不采纳数", target)
                self.assertIn("活动发现", target)

        progressive_rules = section(
            self.skill,
            "### 逐步审核",
            "## 6. 交付前检查",
        )
        disposition_rules = (
            "`已解决` 的 A 事件依据只允许 `用户明确要求｜<解决说明>` 或 `证据｜<解决证据>`",
            "`不采纳` 只表示用户明确确认该发现不成立、不适用或不属于当前范围，因此退出活动集",
            "不得由 Agent 自行设置 `不采纳`",
            "处置统计记录已解决数和不采纳数",
            "模块概览的问题数是活动问题数",
            "direct 一次性报告也使用同一活动集口径",
        )
        for rule in disposition_rules:
            with self.subTest(disposition_rule=rule):
                self.assertIn(rule, progressive_rules if "A 事件" in rule or "Agent" in rule else self.skill)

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

    def test_control_syntax_ignores_quoted_and_fenced_user_content(self) -> None:
        direct_template = section(
            self.templates,
            "## 1. 直接报告：`PRD-review.md`",
            "## 2. 逐步审核计划：`_review-plan.md`",
        )
        direct_report = section(direct_template, "# <PRD 名称>审核报告", "```")
        direct_h2 = (
            "## 决策摘要",
            "## 优先处理",
            "## 模块概览",
            "## 详细问题",
            "## 待确认事项",
            "## 审核附录",
        )
        adversarial_quote = "\n".join(
            (
                "> ## 异常处理",
                "> <!-- review-summary:start -->",
                "> <!-- review-summary:end -->",
                "> <!-- module-append-here -->",
                "> | 审核模式 | 停止检查 |",
            )
        )
        adversarial_fence = "\n".join(
            (
                "```md",
                "## 异常处理",
                "<!-- review-summary:start -->",
                "<!-- review-summary:end -->",
                "<!-- module-append-here -->",
                "| 审核模式 | 停止检查 |",
                "```",
            )
        )
        direct_with_user_content = direct_report.replace(
            "## 审核附录",
            f"{adversarial_quote}\n\n{adversarial_fence}\n\n## 审核附录",
            1,
        )
        self.assertTrue(
            report_matches_type(direct_with_user_content, "直接报告", direct_h2)
        )
        self.assertEqual(audit_information(direct_with_user_content)["审核模式"], ["直接报告"])

        progressive_template = section(
            self.templates,
            "逐步模式初始化 `PRD-review.md`",
            "## 3. 模块追加",
        )
        progressive_report = section(
            progressive_template,
            "# <PRD 名称>审核报告",
            "```",
        )
        append_marker = "<!-- module-append-here -->"
        progressive_with_user_content = progressive_report.replace(
            append_marker,
            f"{adversarial_quote}\n\n{adversarial_fence}\n\n{append_marker}",
            1,
        )
        for marker in (
            "<!-- review-summary:start -->",
            "<!-- review-summary:end -->",
            append_marker,
        ):
            with self.subTest(marker=marker):
                self.assertGreater(progressive_with_user_content.count(marker), 1)
                self.assertEqual(control_marker_count(progressive_with_user_content, marker), 1)

        type_rules = (
            "只识别不在 fenced code 或 blockquote 中、从第 1 列开始的顶层 H2",
            "只从“## 审核附录 > ### 审核信息”表读取审核模式与三项身份",
        )
        marker_rule = (
            "summary/append marker 只识别不在 fenced code 或 blockquote 中、"
            "从第 1 列开始的独立完整行"
        )
        quote_rule = (
            "原文多行引文和“可直接采用的修订文本”的每一行都以“> ”开头"
        )
        for rule in type_rules:
            with self.subTest(resource="skill", type_rule=rule):
                self.assertIn(rule, self.skill)
            with self.subTest(resource="template", type_rule=rule):
                self.assertIn(rule, self.templates)
        for resource_name, resource in (
            ("skill", self.skill),
            ("template", self.templates),
            ("style", self.writing_style),
        ):
            with self.subTest(resource=resource_name, marker_rule=marker_rule):
                self.assertIn(marker_rule, resource)
            with self.subTest(resource=resource_name, quote_rule=quote_rule):
                self.assertIn(quote_rule, resource)

        finding_blocks = (
            section(direct_template, "### F-001｜<严重度>｜<问题短标题>", "## 待确认事项"),
            section(
                progressive_template,
                "### F-001｜<严重度>｜<问题短标题>",
                "<!-- module-append-here -->",
            ),
            section(
                self.templates,
                "#### F-<连续编号>｜<严重度>｜<问题短标题>",
                "### 本轮停顿",
            ),
        )
        for finding in finding_blocks:
            self.assertRegex(finding, r"原文/全文未见：\n\n> ")
            self.assertRegex(finding, r"\*\*可直接采用的修订文本\*\*\n\n> ")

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
