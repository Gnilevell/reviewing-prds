# reviewing-prds

`reviewing-prds` 是一个用于审核产品需求文档的 Codex Skill。它根据 PRD 的实际复杂度裁剪审核范围，检查模块内问题和跨章节矛盾，并要求每条发现回到原文证据。

Skill 支持 Markdown、DOCX、文本 PDF 和扫描 PDF。原文件始终只读；规范化内容和报告写入独立审核目录。

## 审核方式

- **直接报告**：L1/L2 默认使用，一次生成完整报告。
- **逐步审核**：L3/L4 默认使用。先完成整体总检，再按模块追加；每轮只追加一个模块并停顿确认。
- 输入可审核并生成正常报告时，用户明确指定方式覆盖自动选择。
- **停止检查**：必要视觉证据导致输入不可审核时，五节不可读停止报告固定写入 `<REPORT_ROOT>/direct/PRD-review.md`，审核模式写“停止检查”，不创建 `_review-plan.md` 或 `_findings-log.md`。这是输入不可审核的终态，不受先前逐步审核选择影响。

审核不使用百分制。问题严重度分为“阻断、高、中、低”。整体状态使用“健康、需关注、阻断、无法评估”。正常模块或跨模块状态使用“健康、需关注、阻断、不适用”。证据不可读时，受影响模块使用特殊状态“无法评估”，内容结论说明不可评估边界。

## 安装

克隆到 Codex Skills 目录：

```bash
git clone https://github.com/Gnilevell/reviewing-prds.git \
  "${CODEX_HOME:-$HOME/.codex}/skills/reviewing-prds"
```

安装 DOCX 和 PDF 提取依赖：

```bash
python3 -m pip install -r \
  "${CODEX_HOME:-$HOME/.codex}/skills/reviewing-prds/requirements.txt"
```

PDF 视觉页依赖 `pdftoppm`。macOS 可通过 Poppler 安装：

```bash
brew install poppler
```

在 Codex Desktop 中，Skill 会优先使用应用提供的捆绑 Python；找不到所需模块时会停止并给出安装命令，不会自动修改 Python 环境。

## 使用

直接调用 Skill 并提供一个主 PRD 文件：

```text
Use $reviewing-prds to review this PRD and return evidence-backed findings.
```

也可以明确指定模式：

```text
使用 $reviewing-prds 直接审核这个 PRD。
```

```text
使用 $reviewing-prds 逐步审核这个 PRD，先做整体总检。
```

单次任务只审核一个主 PRD。参考附件可以作为补充证据，但不会与另一个主 PRD 合并审核。

## 输出

如果输入位于产品工作区，结果默认写入工作区的 `review/`；独立文件写入同级 `<原文件名（不含扩展名）>-review/`。每个文件版本使用“安全化文件名 + SHA-256 前 12 位 + 规范化版本”隔离；报告再按独立的报告版本隔离。升级后的 Skill 不会复用旧 schema 的规范化缓存或旧版报告。

```text
<review-root>/
└── <source-key>/
    ├── _normalized/
    │   ├── content.md
    │   ├── source-map.json
    │   ├── manifest.json
    │   ├── pages/              # 需要视觉读取的 PDF 页面
    │   └── media/              # DOCX 中的嵌入图片
    └── reports-r2/
        ├── direct/
        │   └── PRD-review.md
        └── progressive/
            ├── PRD-review.md
            ├── _review-plan.md
            └── _findings-log.md
```

直接模式和逐步模式共享只读的规范化结果，但报告互不覆盖。输入内容变化后，新的 SHA-256 会创建新的来源目录；报告格式变化后，新的报告版本会创建新的 `reports-r<版本>` 目录。

复用报告时先校验原文哈希、规范化版本和报告版本。`direct/PRD-review.md` 还必须通过类型预检：正常报告的审核模式为“直接报告”且使用六节正常报告结构，停止报告的审核模式为“停止检查”且使用五节停止结构。三项身份相同但类型不符时按状态冲突停止，不读取审核内容、不覆盖，也不让两类报告互相复用。任一身份字段缺失或不匹配同样停止。旧的 `<source-dir>/direct`、`<source-dir>/progressive` 和其他 `reports-r*` 目录只保留，不参与复用。

### 报告阅读顺序

正常报告按“决策摘要 → 优先处理 → 模块概览 → 详细问题 → 待确认事项 → 审核附录”组织。首屏显式给出当前决策、整体状态、活动发现的风险数量、已解决数和不采纳数及优先动作；模块概览展示活动问题数。原文哈希、schema、审核模式等技术信息集中放在末尾附录。每条详细问题依次呈现问题、证据、影响、修改建议、可直接采用的修订文本和跟踪信息。

逐步模式用唯一的 summary marker 标记可更新摘要，并用唯一的 append marker 标记模块或修订记录的插入位置。当前停顿点只出现在可更新摘要内；模块“本轮停顿”保留历史。每轮先归并 Findings Log，再以“已确认、待确认”为活动发现重算风险、优先项、活动问题数、待确认和决策；“已解决、不采纳”退出活动集，但处置统计和 F/A 审计记录永久保留。不采纳只用于用户确认发现不成立、不适用或不在当前范围；接受或延期成立风险时仍保留为活动发现，不得借不采纳把风险移出决策。用户在进行中要求修订前文时，以 append-only A-ID 事件记录变更，不改旧发现或旧模块；完成态需要修订时，应更新 PRD 并以新 SHA 重新审核。

初始 F 记录只能是已确认或待确认；已解决和不采纳只能通过逐步模式中经过校验的 A-ID 事件产生。direct 不生成处置状态，处置需求应切换到逐步模式，或在更新 PRD 后以新 SHA 重新审核。

来源定位或原文引文不能按用户口头要求直接改写。Skill 必须回读规范化正文、source map 和相关视觉页面或 asset，验证后才能用 `证据｜...` 依据追加 A-ID；无法验证时停止。

结构识别会忽略 fenced code 和 Markdown 引用中的同名 H2、marker 或审核信息表行。原文多行引文和可直接采用的修订文本逐行使用 `> `，避免用户内容被当作报告控制语法。

## 提取器

提取器也可以单独运行：

```bash
python3 scripts/extract_prd.py <input-file> --out <output-directory>
```

输出包括：

- `content.md`：带稳定块编号的规范化文本。
- `source-map.json`：块编号到标题、行号、段落、表格单元格、页码或视觉资产的映射。
- `manifest.json`：来源、格式、SHA-256、规范化版本、警告和待视觉读取项；PDF 另含 `page_count`。
- `pages/page-NNN.png`：PDF 中文本不足或含图片证据的页面，180 DPI。
- `media/asset-NNN.*`：DOCX 中需要单独读取的嵌入图片。

写入采用临时目录和替换提交。提取失败时，已有的完整输出会保留。

## 审核规则

量规覆盖以下内容：

- 背景、目标与范围
- 用户、角色与场景
- 方案概述与主流程
- 功能需求与交互
- 业务规则、状态与异常
- 数据、指标与埋点
- 权限、非功能与依赖
- 验收、上线、运营与风险

同时检查目标、角色、权限、流程、状态、规则、数据、异常和验收之间的一致性。每条发现必须包含来源定位、原文或“全文未见”、判断、影响、建议和可直接采用的建议文本。原文外推断统一标记为 `[待确认]`。

## 限制

- 不支持损坏、加密或格式不受支持的文件；遇到这些情况会停止审核。
- 扫描 PDF 不在提取脚本内执行 OCR。脚本生成页面图片，由具备视觉能力的宿主读取。
- 页面图片本身缺字、裁切或严重模糊时，Skill 会把整体状态和受影响模块的特殊状态写为“无法评估”，并说明不可评估边界；不会用通用清单猜测原文。
- DOCX 的复杂绘图、SmartArt 或第三方嵌入对象不一定能转换为结构化文本；可提取的图片会保留为视觉资产。
- Skill 给出产品评审意见，不替代安全、法律、财务或合规专项评审。

## 测试

安装测试依赖后运行：

```bash
python3 -m pip install -r requirements-test.txt
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

`tests/evals/` 记录了 Skill 启用前后的行为场景，包括 L1 文案变更、L3 多角色流程、扫描 PDF 和 DOCX 视觉证据。

## 贡献

后续改动请使用 `agent/<description>` 分支并提交 Draft PR。行为变更需要补充单测或 `tests/evals/` 场景，并确保原文件只读、结论可追溯。

## License

[MIT](LICENSE)
