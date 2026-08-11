---
name: reviewing-prds
description: Use when users ask to review, audit, or evaluate a PRD, product requirements document, acceptance criteria, 产品需求文档、需求规格、功能方案或验收标准。
---

# Reviewing PRDs

基于原文证据审核逻辑、风险、可实现性与可测试性。保持输入只读；把原文事实与审核推断分开。

## 1. 确定输入与版本目录

单次审核只接受一个主 PRD 文件。用户提供多个 PRD 时，先停止并让用户选择当前文件，或要求逐份建立独立审核任务；不得循环写入同一审核目录，也不得暗中合并多个 PRD。参考附件只能作为当前主 PRD 的补充证据，不能作为第二个主 PRD 一并审核。

从输入文件所在目录逐级向上查找，最近一个包含以下任一项的祖先视为产品工作区：`prd/`、`shaping/`、`prototype/`、`00-intake.md`、`01-product-shaping.md`。当前规范化版本为整数 `2`，令 `NORMALIZATION_SCHEMA=2`；当前报告版本为整数 `2`，令 `REPORT_SCHEMA=2`。先计算输入文件的 SHA-256，再定义目录：

- 找到工作区：`REVIEW_ROOT=<workspace>/review`
- 未找到工作区：`REVIEW_ROOT=<input-parent>/<input-stem>-review`
- 将 `input-stem` 中的路径分隔符、控制字符、空白和字母、数字、中文、`.`、`_`、`-` 之外的字符替换为 `-`，去掉开头的点和连字符；结果为空时使用 `prd`
- `SOURCE_KEY=<安全化 input-stem>-<sha256 前 12 位>-n<NORMALIZATION_SCHEMA>`
- `SOURCE_DIR=<REVIEW_ROOT>/<SOURCE_KEY>`
- `NORMALIZED=<SOURCE_DIR>/_normalized`
- `REPORT_ROOT=<SOURCE_DIR>/reports-r<REPORT_SCHEMA>`

只在 `SOURCE_DIR` 内创建规范化内容和审核产物。输入 SHA-256 或规范化版本不同，都会进入新的 `SOURCE_DIR`；不得复用或覆盖旧版本目录。升级前生成的不带 `-n<版本>` 的目录继续保留，但不再读取。不得修改、覆盖、移动或格式化输入原文。

## 2. 提取并验证原文

先选择运行时：

1. 按输入格式设置模块要求：DOCX 令 `PRD_MODULE="docx"`，PDF 令 `PRD_MODULE="pypdf"`，Markdown 令 `PRD_MODULE=""`。
2. 在 Codex Desktop 中，只要当前环境提供 `load_workspace_dependencies`，就必须先调用它；令 `PRD_PYTHON="<返回的捆绑 Python 可执行文件绝对路径>"`。不得跳过 loader。
3. 只有 loader 不可用时，才运行下列命令。DOCX/PDF 会遍历与 `"$HOME"/.cache/codex-runtimes/*/dependencies/python/bin/python3` 匹配的可执行文件，并选择第一个通过所需模块导入的候选；Markdown 不需要模块，直接优先使用当前 `python3`。不得写死 runtime 版本或完整缓存路径。

   ```bash
   PRD_PYTHON=""
   if [ -z "$PRD_MODULE" ]; then
     PRD_PYTHON="python3"
   else
     RUNTIME_ROOT="$HOME/.cache/codex-runtimes"
     if [ -d "$RUNTIME_ROOT" ]; then
       while IFS= read -r candidate; do
         if [ -x "$candidate" ] && "$candidate" -c "import $PRD_MODULE" >/dev/null 2>&1; then
           PRD_PYTHON="$candidate"
           break
         fi
       done < <(
         find -L "$RUNTIME_ROOT" \
           -path "$RUNTIME_ROOT/*/dependencies/python/bin/python3" \
           -type f -perm -111 2>/dev/null | sort
       )
     fi
     if [ -z "$PRD_PYTHON" ]; then
       PRD_PYTHON="python3"
     fi
   fi
   ```

   这里用 `find` 而不是直接展开 glob，因此 zsh/bash 在无匹配候选时都会安全进入 `python3` 回退，不会因 glob 报错或把未展开的模式误判为成功。
4. DOCX/PDF 在最终选定运行时后做同样的导入预检；Markdown 跳过。预检失败时打印安装命令并以失败状态停止；不得自动安装，也不得跳过提取继续猜测内容：

   ```bash
   if [ -n "$PRD_MODULE" ] && ! "$PRD_PYTHON" -c "import $PRD_MODULE" >/dev/null 2>&1; then
     printf '依赖预检失败，请运行：\n"%s" -m pip install -r "<skill-dir>/requirements.txt"\n' "$PRD_PYTHON" >&2
     exit 1
   fi
   ```

PDF 的 `pdftoppm` 不属于运行时选择条件；提取器会自行定位它。

支持 Markdown（`.md`、`.markdown`）、DOCX、文本 PDF 和扫描 PDF。若 `NORMALIZED/manifest.json` 不存在，只对选定的主 PRD 运行：

```bash
"$PRD_PYTHON" "<skill-dir>/scripts/extract_prd.py" "<INPUT>" --out "<NORMALIZED>"
```

若 manifest 已存在则先验证，再决定是否复用，不先重跑提取器。读取 `NORMALIZED/manifest.json`、`content.md` 和 `source-map.json`，同时检查 `manifest.needs_visual_pages` 与 `manifest.needs_visual_assets`，并在写任何报告前确认 `manifest.sha256` 与第 1 节计算的完整 SHA-256 完全一致、`manifest.normalization_schema` 与 `NORMALIZATION_SCHEMA` 完全一致；任一项不一致或字段缺失时停止，不覆盖该 `SOURCE_DIR`，也不读取其中的旧报告。

1. 提取失败、文件加密或格式不支持时停止，报告具体错误和重新提交要求。
2. `needs_visual_pages` 只用于 PDF。`manifest.format == "pdf"` 时，用图像查看工具逐页打开数组列出的每个 `pages/page-NNN.png`；不得抽样、扩展到未列出的页面或另外提取图片。把页面内容与 `source-map.json` 的页码定位合并使用。数组为空时不查看 PDF 图片。
3. `needs_visual_assets` 只用于 DOCX。`manifest.format == "docx"` 时，用图像查看工具逐个打开数组列出的每个 `NORMALIZED/<asset 路径>`；不得抽样，也不得整页渲染 DOCX。对每个 asset，在 `source-map.json` 中找出所有 `type == "visual"` 且 `location.visual_path` 等于该 asset 路径的块，结合块 ID、`heading_path` 以及 `paragraph` 或 `table`/`row`/`column` 定位判断上下文。同一 asset 被多处引用时保留全部相关定位。
4. Markdown 没有视觉资产，`needs_visual_pages` 与 `needs_visual_assets` 均为空。两个数组都为空时，不得调用图像查看工具做视觉补读。Markdown 与 DOCX 的可提取正文仍以 `content.md` 和 `source-map.json` 为证据；不得用额外渲染结果覆盖它们。
5. 对两个数组中的每个视觉项都在报告的“视觉证据检查”中记录检查结果。明显是装饰图、logo 且不含需求信息时，记录“装饰项，已检查”并继续。视觉项包含规则、流程、状态、交互、数据或验收信息时，纳入相关模块证据，并在来源定位中引用 PDF 页码或 DOCX asset 路径及对应 visual block 位置。
6. 若视觉项可能含需求信息，但图片本身出现缺字方框、关键内容被裁切、严重模糊或其他不可读情况，先确定受影响范围；停止对可能受影响内容下结论，不把渲染环境问题泛化为正文不可读。不得对受影响范围写“全文未见”，也不得用通用清单补写结论。按报告模板记录受影响视觉证据、现象、检查方式和重新提交要求。
7. 按输入类型和影响范围选择报告：扫描 PDF 的必要视觉页不可读时，使用五节不可读停止报告，并立即停止全部内容审核。DOCX 局部不可读时，使用正常审核报告；受影响模块使用特殊状态“无法评估”，在内容结论中说明不可评估边界，其余明确不受影响的模块继续审核。只有 DOCX 全部有效审核范围受影响时，才使用五节不可读停止报告。DOCX 局部不可读仍按第 3 节复杂度选择模式：L1/L2 使用 `direct`，L3/L4 使用 `progressive`。

   五节不可读停止报告是输入不可审核的终态，不是正常审核模式覆盖。无论用户此前指定哪种互动模式，都令 `REVIEW_DIR=<REPORT_ROOT>/direct`，并将五节不可读停止报告固定写入 `<REPORT_ROOT>/direct/PRD-review.md`。复用时保留 direct 单文件的三项身份校验，并追加停止报告类型预检：审核模式恰为“停止检查”，实际 H2 标题集合与顺序恰为“结论、可读性证据、结论边界、重新提交要求、审核附录”。不得把正常 direct 报告作为停止报告复用。三项身份匹配但审核模式或实际 H2 结构不符时，判为状态冲突：停止，不读取审核内容、不覆盖。任一身份字段缺失或不匹配时仍按失效处理。停止报告不创建 `_review-plan.md` 或 `_findings-log.md`，不读取 `<REPORT_ROOT>/progressive`，不进入 progressive 三文件状态机，也不得因 progressive 文件缺失判为状态损坏。五节报告严格按上述 H2 顺序；前四节只写证据、边界和重新提交要求，不放身份元数据，不补写通用 PRD 清单或推测原文。审核附录只记录审核来源、原文哈希、规范化版本、报告版本、审核模式，不增加复杂度或审核范围。

## 3. 选择审核范围与模式

读取 [评估量规](references/evaluation-rubric.md)，据此判定 L1–L4、适用模块、跨模块检查和严重度。

第 2 节判定为五节不可读停止报告时，审核已经进入固定 direct 单文件终态，跳过本节的正常模式选择，不创建或检查 progressive 三文件状态。

- 用户显式指定“直接报告”或“逐步审核”时，始终服从用户选择。
- 未指定时，L1/L2 使用直接报告；L3/L4 使用逐步审核。
- 模式选定后，直接报告令 `REVIEW_DIR=<REPORT_ROOT>/direct`；逐步审核令 `REVIEW_DIR=<REPORT_ROOT>/progressive`。同一版本共享父级 `NORMALIZED`，两个模式的报告不得互相读取或覆盖。
- 升级前的 `<SOURCE_DIR>/direct`、`<SOURCE_DIR>/progressive` 只保留，不读取，也不参与复用。旧版或其他版本的 `reports-r*` 同样只保留，不读取，也不参与复用。
- 只审核量规判为“必需”或“建议”且与原文范围有关的内容。“不适用”不是缺陷。
- 不因产品属于平台、交易或企业场景，就自动要求原文范围外的治理、权限、埋点或上线能力。

## 4. 记录证据

每条发现必须包含：ID、严重度、模块、问题类型、来源定位、原文/全文未见、判断、影响角色、建议、建议文本、确认状态。使用 `source-map.json` 的块 ID、标题路径、段落、表格单元格、行号、页码或 visual block 的 asset 路径定位。

- 直接矛盾、明确缺失和已写规则属于事实判断。
- 原文未给出的业务范围、风险或行业惯例属于推断；在“判断”开头标记 `[待确认]`。
- 行业惯例不能写成原文事实，不能仅凭惯例给出“阻断”或“高”。
- 原文没有对应信息且相关视觉证据均可读时才写“全文未见”，不得伪造引文或位置；可能相关的视觉项不可读时改标“无法评估”。
- 当前决策只使用“可进入下一阶段、有条件进入、暂不进入、无法评估”；整体状态使用“健康、需关注、阻断、无法评估”。正常模块或跨模块状态使用“健康、需关注、阻断、不适用”。证据不可读时，受影响模块使用特殊状态“无法评估”，内容结论说明不可评估边界。“待确认”只属于发现的判断、确认状态或逐步审核的计划状态，不得作为模块状态。
- 不输出百分制、总分或伪精确评分。

## 5. 写入审核结果

写报告前读取 [报告模板](references/report-templates.md)；准备中文结论和建议文本时读取 [审核写作风格](references/review-writing-style.md)。

### 直接报告

只使用 `REVIEW_DIR=<REPORT_ROOT>/direct`。直接模式不得创建或读取 `_review-plan.md`、`_findings-log.md`；若该目录存在这两个文件，停止并报告目录污染，不把它们用于审核。

按以下身份矩阵校验现有产物，不接受其他权威值：

| 产物 | 原文哈希 | 规范化版本 | 报告版本 |
| --- | --- | --- | --- |
| `PRD-review.md` | `manifest.sha256` | `manifest.normalization_schema` | `REPORT_SCHEMA` |

三项身份通过后执行正常 direct 类型预检：审核模式恰为“直接报告”，实际 H2 标题集合与顺序恰为“决策摘要、优先处理、模块概览、详细问题、待确认事项、审核附录”。不得把五节不可读停止报告作为正常 direct 报告复用。三项身份匹配但审核模式或实际 H2 结构不符时，判为状态冲突：停止，不读取审核内容、不覆盖。

| 结果 | 条件 | 动作 |
| --- | --- | --- |
| 复用 | 三项身份与正常 direct 类型预检全部匹配 | 读取现有报告 |
| 状态冲突 | 三项身份匹配，但审核模式或实际 H2 结构不符 | 停止，不读取审核内容、不覆盖 |
| 失效 | 任一字段缺失或不匹配 | 停止，不读取 |

失效时报告状态异常，不得把旧报告当作当前审核结果。只有用户显式要求重新审核时，才重新生成该模式的 `PRD-review.md`。
- 报告不存在时一次性写入，严格使用“决策摘要、优先处理、模块概览、详细问题、待确认事项、审核附录”的顺序。第一屏先给当前决策、一句话结论和风险计数，不在第一屏展示哈希、规范化版本或报告版本。当前决策只使用“可进入下一阶段、有条件进入、暂不进入、无法评估”；整体状态使用“健康、需关注、阻断、无法评估”。正常模块或跨模块状态使用“健康、需关注、阻断、不适用”。证据不可读时，受影响模块使用特殊状态“无法评估”，内容结论说明不可评估边界。
- “优先处理”使用“优先级、问题、影响、下一步”四列，列出全部阻断发现；高风险发现按“影响范围→依赖阻塞程度→处理紧迫度”排序，补到至少 3 项。符合优先范围（阻断+高）的发现不足 3 项时不凑数，不补中、低风险，任何阻断项都不得因条目限制被隐藏。
- 风险计数表下必须保留模板中的可见注释：“待确认统计判断含 [待确认] 或确认状态为“待确认”的发现；可与严重度重叠，不参与严重度合计。”
- 模块概览同时生成 M1-M8 适用模块行和 X1-X6 适用跨模块维度行。每条发现按“跟踪信息”的模块只计入对应 M 行或 X 行，不重复计数。
- 待确认事项汇总判断含 [待确认] 或确认状态为“待确认”的发现，按 F-ID 去重列出。
- 详细问题使用模板规定的自然问题块，按“问题、证据、影响、修改建议、可直接采用的修订文本、跟踪信息”组织；ID 与严重度进入标题，其余追溯字段保留在对应小节。
- 视觉证据检查和审核身份信息统一放入“审核附录”。复杂度、审核范围等技术信息也只在附录展示，不打断决策阅读。
- “优先处理”“详细问题”或“待确认事项”没有内容时，均保留对应标题并写“无”。详细问题为空时不得生成空发现块或保留示例占位块。

### 逐步审核

只使用 `REVIEW_DIR=<REPORT_ROOT>/progressive`。在该目录内检查 `_review-plan.md`、`_findings-log.md`、`PRD-review.md` 的状态；不得读取 `direct` 目录判断逐步进度。

逐步摘要与直接报告共享同一优先级规则：“优先处理”列出全部阻断发现；高风险发现按“影响范围→依赖阻塞程度→处理紧迫度”排序，补到至少 3 项。符合优先范围（阻断+高）的发现不足 3 项时不凑数，不补中、低风险，任何阻断项都不得因条目限制被隐藏。

三个文件均存在时，按以下身份矩阵逐一校验，不接受其他权威值：

| 产物 | 原文哈希 | 规范化版本 | 报告版本 |
| --- | --- | --- | --- |
| `PRD-review.md` | `manifest.sha256` | `manifest.normalization_schema` | `REPORT_SCHEMA` |
| `_review-plan.md` | `manifest.sha256` | `manifest.normalization_schema` | `REPORT_SCHEMA` |
| `_findings-log.md` | `manifest.sha256` | `manifest.normalization_schema` | `REPORT_SCHEMA` |

| 结果 | 条件 | 动作 |
| --- | --- | --- |
| 复用 | 三项全部匹配 | 读取三份状态并按计划状态分流 |
| 失效 | 任一字段缺失或不匹配 | 停止，不读取 |

首次三份文件写入后，以及每轮模块处理后，都从头读取完整 `_findings-log.md`；有新发现时先追加到 `_findings-log.md`；无新发现也必须执行核对。不得用本轮增量或对话记忆代替全量重算。以每个 F-ID 的完整发现记录为一条发现，后续状态变更只决定当前确认状态，不重复计数。按下表核对：

| 核对项 | 从 `_findings-log.md` 全量重算 | 必须一致的报告位置 |
| --- | --- | --- |
| 严重度计数 | 每个 F-ID 只计一次，按记录严重度统计阻断、高、中、低 | 决策摘要风险计数 |
| 待确认计数 | 判断含 `[待确认]` 或当前确认状态为“待确认”的发现数 | 决策摘要待确认计数 |
| 优先项 | 全部阻断；高风险按影响范围→依赖阻塞程度→处理紧迫度补到至少 3 项 | 决策摘要优先处理 |
| M1-M8 模块发现数 | 每个 F-ID 只计一次，按记录中的 M1-M8 模块归组 | 模块概览对应 M 行的问题数及对应追加模块正文中跟踪信息模块为该 M# 的发现块数 |
| X1-X6 跨模块发现数 | 每个 F-ID 只计一次，按记录中的 X1-X6 维度归组 | 模块概览对应 X 行的问题数；初始“整体问题”区 X 发现块数 + 后续各模块正文中跟踪信息模块为 X# 的发现块数 |

M1-M8 发现数匹配模块概览对应 M 行的问题数及对应追加模块正文中 tracking 模块为该 M# 的发现数。初始化阶段发现的 X1-X6 写入“整体问题”区；后续轮次新增的 X1-X6 随发现轮次写入当前模块的“详细问题”，其“跟踪信息”的模块填写 X#。X1-X6 总数等于初始“整体问题”区 X 发现数加后续各模块正文 tracking 模块为 X# 的发现数；模块概览对应 X 行的问题数匹配该总数。摘要、整体问题、各模块正文和 Findings Log 必须能按上述 F-ID 映射相互追溯。任一数值、优先项或模块归组不一致时立即停止并报告漂移；不修补、不覆盖，不得继续写下一轮。

计划状态为“已完成”时，在寻找“待确认”模块前按下表处理：

| 完成态核对项 | 必须满足 |
| --- | --- |
| `_review-plan.md` 适用模块 | 全部为“已完成” |
| `_review-plan.md` 未完成状态 | 不存在“待确认”或“未开始” |
| `_review-plan.md` 当前停顿点 | 恰为“全部适用模块审核完成” |
| `PRD-review.md` 完成结论 | `## 审核完成结论` 恰好一次且位于 append marker 前 |
| 主报告标记 | summary start、summary end、append marker 均唯一且顺序正确 |
| 审核内容一致性 | summary、Findings Log 与正文全量核对一致 |

| 计划状态 | 完成态校验 | 动作 |
| --- | --- | --- |
| 已完成 | 三份身份一致且完成态核对表全部满足 | 只读复用三份产物；不写文件；不寻找待确认模块 |
| 已完成 | 任一完成态条件缺失或不一致 | 停止；不读取审核内容；不写文件 |

再按文件存在状态执行：

- **首次审核**：三个文件均不存在。创建三份文件；`PRD-review.md` 只写整体总检，`_findings-log.md` 记录整体发现。主报告中恰好创建一对 `<!-- review-summary:start -->` 与 `<!-- review-summary:end -->`，并恰好创建一个位于摘要 end 标记之后、`## 审核附录` 之前的 `<!-- module-append-here -->`。然后停止，等待用户确认计划与第一个模块。
- **续审**：三个文件均存在。仅当第 1 节计算的输入哈希与 `manifest.sha256` 一致，且三份产物的身份矩阵校验结果均为“复用”时继续；先读取身份字段与计划状态。计划已完成时只执行完成态决策表；计划进行中时才完整读取 plan、log、report 并确定当前模块，不凭对话记忆猜测进度。每轮继续前校验摘要 start、摘要 end 和模块追加标记均恰好出现一次，且顺序为 start、end、append marker、审核附录；任一标记缺失、重复或顺序异常时立即停止，不改写文件。
- **状态不完整**：三个文件仅存在一部分，或缺少 `NORMALIZED/manifest.json`。立即停止，报告缺失文件；不得自动补建、覆盖或从残留内容猜测状态。
- **同版本状态异常**：输入哈希与 `manifest.sha256` 不一致，或任一产物身份字段失效。立即停止并报告状态损坏；不得覆盖报告、日志或规范化结果。真正的新输入版本或规范化版本应由新的 `SOURCE_KEY` 进入新的 `SOURCE_DIR`；报告版本变化则进入新的 `REPORT_ROOT`。

计划状态为“进行中”时，计划中唯一“待确认”的模块才是当前模块。用户确认后，每轮只审核该模块：把新发现追加到 `_findings-log.md`，并把该模块状态更新为“已完成”。每轮只允许更新 `_review-plan.md` 的模块状态、计划状态和“当前停顿点”。

每轮按两个互不重叠的原子步骤更新主报告：

1. 重新计算累计风险数量、优先处理项和模块状态，只允许替换两个标记之间的内容，即 `<!-- review-summary:start -->` 与 `<!-- review-summary:end -->` 之间的“决策摘要、优先处理、模块概览”。不得把整体问题、详细问题、发现块、模块追加标记或审核元数据移入摘要区，不得顺手修改摘要区外的发现。
2. 把该单个标记替换为“一个新模块正文 + 原标记”，这里的单个标记是 `<!-- module-append-here -->`。新模块正文包含模块结论、证据覆盖、详细问题和本轮停顿；发现标题使用 `F-<连续编号>｜<严重度>｜<问题短标题>`。本轮发现的 X1-X6 也写入当前模块的详细问题，仅在跟踪信息中把模块填写为对应 X#。没有发现时写“无”且不生成空块。替换后原标记仍只出现一次，已确认模块正文不变，审核附录始终在报告末尾。

- 仍有下一个适用模块：把下一模块标为“待确认”，将当前停顿点更新为等待该模块；说明本轮新增发现后停顿。
- 没有下一个适用模块：把计划状态标为“已完成”，将当前停顿点更新为“全部适用模块审核完成”，把“审核完成结论”与最后一个模块一起插入 `<!-- module-append-here -->` 之前并保留原标记；不再生成下一模块，也不再等待下一模块确认。

不得重写、重排或顺手润色已经确认的模块。用户要求修改前文时，只改其明确指定的小节，并在日志中记录状态变化。

## 6. 交付前检查

- 输入文件未变更；所有内容均位于对应 `SOURCE_DIR`，规范化内容在 `_normalized`，模式产物在 `REVIEW_DIR`。
- `needs_visual_pages` 与 `needs_visual_assets` 已同时检查：PDF 数组列出的每页均已逐页查看，DOCX 数组列出的每个 asset 均已逐个查看，均无抽样；Markdown 两数组为空。每个视觉项均已记录为需求证据、装饰项或不可读证据，并按规则处理状态与结论范围。
- 每条发现字段齐全、可回到原文证据；事实和 `[待确认]` 推断已分开。
- L1/L2 没有被平台级清单误伤，严重度符合量规。
- 逐步模式没有跨模块追加或重写已确认内容。
- 语言直接、具体、短句，没有宣传式开场、通用积极结论或风格分数。
