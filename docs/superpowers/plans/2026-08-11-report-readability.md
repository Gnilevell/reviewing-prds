# PRD Review Report Readability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 PRD 审核报告改为决策优先、自然可读且保留完整证据的分层格式，并让新版报告与旧格式安全隔离。

**Architecture:** 保留 `extract_prd.py` 和 `NORMALIZATION_SCHEMA=2`，新增独立的 `REPORT_SCHEMA=2`。报告写入 `<SOURCE_DIR>/reports-r2/<mode>/`；模板把决策摘要放在顶部、详细问题放在中部、视觉证据和技术信息放在附录。逐步模式通过唯一 Markdown 标记限定可更新摘要区，模块正文继续只追加。

**Tech Stack:** Markdown Skill instructions、Python `unittest` 静态契约测试、官方 `quick_validate.py`、Git/GitHub Draft PR。

---

### Task 1: 建立报告格式契约的 RED 测试

**Files:**
- Create: `tests/test_report_contract.py`
- Read: `SKILL.md`
- Read: `references/report-templates.md`
- Read: `README.md`

- [ ] **Step 1: 写入失败测试**

创建 `ReportContractTests`，在 `setUpClass` 中读取三个目标文件，并加入以下断言：

```python
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReportContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.templates = (
            ROOT / "references" / "report-templates.md"
        ).read_text(encoding="utf-8")
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_report_schema_routes_reports_without_invalidating_normalized_cache(self):
        self.assertIn("REPORT_SCHEMA=2", self.skill)
        self.assertIn("reports-r<REPORT_SCHEMA>", self.skill)
        self.assertIn("报告版本 | <REPORT_SCHEMA>", self.templates)
        self.assertIn("reports-r2", self.readme)

    def test_direct_report_orders_decision_content_before_audit_appendix(self):
        direct = self.templates.split(
            "## 1. 直接报告：`PRD-review.md`", 1
        )[1].split("## 2. 逐步审核计划", 1)[0]
        headings = [
            "## 决策摘要",
            "## 优先处理",
            "## 模块概览",
            "## 详细问题",
            "## 待确认事项",
            "## 审核附录",
        ]
        positions = [direct.index(heading) for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("| 阻断 | 高 | 中 | 低 | 待确认 |", direct)
        self.assertIn("| 模块 | 适用性 | 状态 | 问题数 | 结论 |", direct)

    def test_detailed_finding_keeps_all_evidence_and_tracking_fields(self):
        for label in (
            "**问题**",
            "**证据**",
            "来源定位：",
            "原文/全文未见：",
            "**影响**",
            "影响角色：",
            "**修改建议**",
            "**可直接采用的修订文本**",
            "**跟踪信息**",
            "模块：",
            "问题类型：",
            "判断：",
            "确认状态：",
        ):
            self.assertIn(label, self.templates)

    def test_progressive_summary_has_one_replaceable_region(self):
        progressive = self.templates.split(
            "逐步模式初始化 `PRD-review.md`", 1
        )[1].split("## 3. 模块追加", 1)[0]
        self.assertEqual(progressive.count("<!-- review-summary:start -->"), 1)
        self.assertEqual(progressive.count("<!-- review-summary:end -->"), 1)
        self.assertIn("只允许替换两个标记之间的内容", self.skill)

    def test_unreadable_report_puts_identity_fields_in_audit_appendix(self):
        unreadable = self.templates.split(
            "## 不可读视觉证据的停止模板", 1
        )[1]
        self.assertLess(unreadable.index("## 结论"), unreadable.index("## 审核附录"))
        self.assertIn("| 报告版本 | <REPORT_SCHEMA> |", unreadable)
```

- [ ] **Step 2: 运行测试并确认 RED**

Run:

```bash
python3 -m unittest tests.test_report_contract -v
```

Expected: 5 tests fail because the old template has no report schema, decision-first headings, issue-count column, natural finding labels, summary markers, or audit appendix.

- [ ] **Step 3: 提交 RED 测试**

```bash
git add tests/test_report_contract.py
git commit -m "test: define readable PRD report contract"
```

### Task 2: 版本化报告目录与复用规则

**Files:**
- Modify: `SKILL.md:14-128`
- Modify: `README.md:58-83`
- Modify: `references/report-templates.md`
- Test: `tests/test_report_contract.py`

- [ ] **Step 1: 在 `SKILL.md` 定义独立报告版本**

保留 `NORMALIZATION_SCHEMA=2`，新增：

```md
当前报告版本为整数 `2`，令 `REPORT_SCHEMA=2`。
REPORT_ROOT=<SOURCE_DIR>/reports-r<REPORT_SCHEMA>
```

模式目录改为：

```md
直接报告：REVIEW_DIR=<REPORT_ROOT>/direct
逐步审核：REVIEW_DIR=<REPORT_ROOT>/progressive
```

要求 `PRD-review.md`、`_review-plan.md`、`_findings-log.md` 同时记录并校验原文哈希、规范化版本和报告版本。旧版 `direct/`、`progressive/` 和其他 `reports-r*` 目录保持只读且不参与复用。

- [ ] **Step 2: 更新模板元数据**

在所有报告、计划、日志和不可读停止报告的“审核信息”中加入：

```md
| 报告版本 | <REPORT_SCHEMA> |
```

- [ ] **Step 3: 更新 README 目录树**

将示例改为 `_normalized/` 与 `reports-r2/direct|progressive` 并列，说明排版升级不重复提取原文。

- [ ] **Step 4: 运行版本契约测试**

```bash
python3 -m unittest tests.test_report_contract.ReportContractTests.test_report_schema_routes_reports_without_invalidating_normalized_cache -v
```

Expected: PASS。

- [ ] **Step 5: 提交版本路由修改**

```bash
git add SKILL.md README.md references/report-templates.md
git commit -m "fix: version PRD review report layouts"
```

### Task 3: 重排直接报告与详细问题

**Files:**
- Modify: `references/report-templates.md:13-63`
- Modify: `SKILL.md:96-116`
- Modify: `references/review-writing-style.md`
- Test: `tests/test_report_contract.py`

- [ ] **Step 1: 用决策优先结构替换直接报告模板**

按以下顺序编写：

```md
# <PRD 名称>审核报告

## 决策摘要
> 当前决策：<可进入下一阶段/有条件进入/暂不进入/无法评估>
> 结论：<一句话结论>

| 阻断 | 高 | 中 | 低 | 待确认 |

## 优先处理
| 优先级 | 问题 | 影响 | 下一步 |

## 模块概览
| 模块 | 适用性 | 状态 | 问题数 | 结论 |

## 详细问题
## 待确认事项
## 审核附录
### 视觉证据检查
### 审核信息
```

优先处理列出全部阻断项，再补充高风险项直到至少三项；不足三项时不凑数。待确认数量允许和严重度计数重叠，并在模板注释中说明。

- [ ] **Step 2: 用自然结构替换报告中的发现块**

每条发现使用：

```md
### F-001｜<严重度>｜<问题短标题>

**问题**
<事实问题或待确认范围。>

**证据**
- 来源定位：<...>
- 原文/全文未见：<...>

**影响**
- 影响角色：<...>
- 具体影响：<...>

**修改建议**
<修改动作。>

**可直接采用的修订文本**
> <沿用原文术语的文本。>

**跟踪信息**
- 模块：<...>
- 问题类型：<...>
- 判断：<事实｜...；或 [待确认] 推断｜...>
- 确认状态：<已确认/待确认/已解决/不采纳>
```

- [ ] **Step 3: 更新写作风格**

加入“先写问题，再写证据、影响和动作；技术定位不放在问题标题前；第一屏不得出现原文哈希或规范化版本”的规则。

- [ ] **Step 4: 运行直接报告与字段契约测试**

```bash
python3 -m unittest \
  tests.test_report_contract.ReportContractTests.test_direct_report_orders_decision_content_before_audit_appendix \
  tests.test_report_contract.ReportContractTests.test_detailed_finding_keeps_all_evidence_and_tracking_fields -v
```

Expected: PASS。

- [ ] **Step 5: 提交直接报告改版**

```bash
git add SKILL.md references/report-templates.md references/review-writing-style.md
git commit -m "feat: make PRD reports decision-first"
```

### Task 4: 重排逐步审核和不可读停止报告

**Files:**
- Modify: `references/report-templates.md:64-279`
- Modify: `SKILL.md:117-141`
- Test: `tests/test_report_contract.py`

- [ ] **Step 1: 为逐步报告加入唯一摘要边界**

在初始报告的决策摘要和模块概览外包裹：

```md
<!-- review-summary:start -->
<决策摘要、优先处理、模块概览>
<!-- review-summary:end -->
```

在 `SKILL.md` 规定续审前标记必须各出现一次且顺序正确；每轮只替换标记内内容，然后在末尾追加一个模块。

- [ ] **Step 2: 重排模块追加模板**

模块章节保留“模块结论、证据覆盖、详细问题、本轮停顿”，发现块使用 Task 3 的自然结构。最后一轮追加完成结论。

- [ ] **Step 3: 重排不可读停止报告**

顺序改为“结论、可读性证据、结论边界、重新提交要求、审核附录”。附录记录来源、哈希、规范化版本、报告版本和审核模式。

- [ ] **Step 4: 运行逐步与停止报告契约测试**

```bash
python3 -m unittest \
  tests.test_report_contract.ReportContractTests.test_progressive_summary_has_one_replaceable_region \
  tests.test_report_contract.ReportContractTests.test_unreadable_report_puts_identity_fields_in_audit_appendix -v
```

Expected: PASS。

- [ ] **Step 5: 运行全部契约测试并提交**

```bash
python3 -m unittest tests.test_report_contract -v
git add SKILL.md references/report-templates.md
git commit -m "feat: keep progressive PRD summaries current"
```

### Task 5: 更新评估场景并完成验证

**Files:**
- Modify: `tests/evals/scenarios.md`
- Modify: `tests/evals/forward-results.md`
- Modify: `README.md`
- Verify: all repository files

- [ ] **Step 1: 更新行为验收场景**

在 `tests/evals/scenarios.md` 增加：

```md
- 第一屏必须给出当前决策、严重度数量和优先处理项；不得先展示哈希或视觉检查表。
- 详细问题按问题、证据、影响、修改建议、修订文本和跟踪信息排列，字段不得丢失。
- 逐步审核每轮只更新摘要标记区并追加一个模块。
```

- [ ] **Step 2: 前向测试 L1 直接报告**

让新代理仅获得 Skill 路径和一个全新的 L1 Markdown PRD。检查第一屏顺序、问题计数、修订文本、附录元数据和原文件哈希不变；把结果追加到 `tests/evals/forward-results.md`。

- [ ] **Step 3: 前向测试 L3 逐步审核**

让另一新代理仅获得 Skill 路径和一个全新的 L3 DOCX。完成整体总检与一个模块；比较两轮文件，确认只有摘要标记区被替换且正文只追加一个模块。把结果追加到 `tests/evals/forward-results.md`。

- [ ] **Step 4: 运行完整自动验证**

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m py_compile scripts/extract_prd.py
python3 "${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-creator/scripts/quick_validate.py" .
git diff --check origin/main...HEAD
```

Expected: 全部测试通过，官方校验输出 `Skill is valid!`，差异检查无输出。

- [ ] **Step 5: 独立规格与质量复审**

让独立审阅者分别检查设计符合性以及模板一致性、版本失效、逐步状态和可读性。修复所有 Critical/Important 后重跑 Step 4。

- [ ] **Step 6: 提交评估记录**

```bash
git add README.md tests/evals/scenarios.md tests/evals/forward-results.md
git commit -m "test: evaluate readable PRD reports"
```

### Task 6: 发布 Draft PR

**Files:**
- Verify: Git history and remote state

- [ ] **Step 1: 检查发布范围**

```bash
git status -sb
git diff --stat origin/main...HEAD
git log --oneline origin/main..HEAD
```

Expected: 只有设计、计划、报告模板、Skill 指令、README 和评估测试相关文件。

- [ ] **Step 2: 推送分支**

```bash
git push -u origin agent/report-readability
```

- [ ] **Step 3: 创建 Draft PR**

PR 标题：`Improve PRD review report readability`

PR 正文说明：决策优先排版、报告独立版本、逐步摘要边界、字段无损保留、测试和前向评估结果。

- [ ] **Step 4: 核对 PR**

```bash
gh pr view --json url,isDraft,baseRefName,headRefName,statusCheckRollup
```

Expected: Draft PR，base 为 `main`，head 为 `agent/report-readability`。
