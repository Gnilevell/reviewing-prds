---
name: reviewing-prds
description: Use when users ask to review, audit, or evaluate a PRD, product requirements document, acceptance criteria, 产品需求文档、需求规格、功能方案或验收标准。
---

# Reviewing PRDs

基于原文证据审核逻辑、风险、可实现性与可测试性。保持输入只读；把原文事实与审核推断分开。

## 1. 确定输入与版本目录

单次审核只接受一个主 PRD 文件。用户提供多个 PRD 时，先停止并让用户选择当前文件，或要求逐份建立独立审核任务；不得循环写入同一审核目录，也不得暗中合并多个 PRD。参考附件只能作为当前主 PRD 的补充证据，不能作为第二个主 PRD 一并审核。

从输入文件所在目录逐级向上查找，最近一个包含以下任一项的祖先视为产品工作区：`prd/`、`shaping/`、`prototype/`、`00-intake.md`、`01-product-shaping.md`。先计算输入文件的 SHA-256，再定义目录：

- 找到工作区：`REVIEW_ROOT=<workspace>/review`
- 未找到工作区：`REVIEW_ROOT=<input-parent>/<input-stem>-review`
- 将 `input-stem` 中的路径分隔符、控制字符、空白和字母、数字、中文、`.`、`_`、`-` 之外的字符替换为 `-`，去掉开头的点和连字符；结果为空时使用 `prd`
- `SOURCE_KEY=<安全化 input-stem>-<sha256 前 12 位>`
- `SOURCE_DIR=<REVIEW_ROOT>/<SOURCE_KEY>`
- `NORMALIZED=<SOURCE_DIR>/_normalized`

只在 `SOURCE_DIR` 内创建规范化内容和审核产物。新版本的 SHA-256 不同，会自然进入新的 `SOURCE_DIR`；不得复用或覆盖旧版本目录。不得修改、覆盖、移动或格式化输入原文。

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

若 manifest 已存在则复用，不先重跑提取器。读取 `NORMALIZED/manifest.json`、`content.md` 和 `source-map.json`，并在写任何报告前确认 `manifest.sha256` 与第 1 节计算的完整 SHA-256 完全一致；不一致时停止，不覆盖该 `SOURCE_DIR`。

1. 提取失败、文件加密或格式不支持时停止，报告具体错误和重新提交要求。
2. `needs_visual_pages` 是 PDF 专用的视觉补读字段。只有 `manifest.format == "pdf"` 且该数组非空时，才用图像查看工具逐页打开数组明确列出的 `pages/page-NNN.png`；不得抽样、扩展到未列出的页面或额外渲染原文件。把这些页面读到的内容与 `source-map.json` 的页码定位合并使用。
3. `needs_visual_pages` 为空时，不得以视觉补读为由调用图像查看工具。Markdown/DOCX 提取成功时，以 `content.md` 和 `source-map.json` 作为源内容证据；不得额外渲染，再用渲染环境的字体缺失、缺字方框或版面差异覆盖可提取且可读的规范化正文。
4. “视觉页不可读即停止”只适用于 manifest 明确列出的 PDF 页面。若其中任一页面出现缺字方框、关键内容被裁切、严重模糊或其他不可读情况，立即停止内容审核。用户显式选择模式时按第 3 节映射设置 `REVIEW_DIR`；未指定时使用 `direct` 目录。只在对应的 `REVIEW_DIR/PRD-review.md` 报告可读性证据、受影响页码和重新提交清晰 PDF 的要求；不得补写通用 PRD 清单或推测原文。
5. 只有用户显式要求 DOCX 版式或视觉审查时，才另行渲染 DOCX；这是独立的版式检查，不是 `needs_visual_pages` 补读。渲染中的字体缺失、替换字体或缺字方框只作为“渲染环境/版式发现”。只要规范化正文可读，仍须继续内容审核，并在报告中把“源内容证据”（`content.md`、`source-map.json`）与“渲染环境/版式发现”明确分开，不得据此声称源 DOCX 内容不可读。

## 3. 选择审核范围与模式

读取 [评估量规](references/evaluation-rubric.md)，据此判定 L1–L4、适用模块、跨模块检查和严重度。

- 用户显式指定“直接报告”或“逐步审核”时，始终服从用户选择。
- 未指定时，L1/L2 使用直接报告；L3/L4 使用逐步审核。
- 模式选定后，直接报告令 `REVIEW_DIR=<SOURCE_DIR>/direct`；逐步审核令 `REVIEW_DIR=<SOURCE_DIR>/progressive`。同一版本共享父级 `NORMALIZED`，两个模式的报告不得互相读取或覆盖。
- 只审核量规判为“必需”或“建议”且与原文范围有关的内容。“不适用”不是缺陷。
- 不因产品属于平台、交易或企业场景，就自动要求原文范围外的治理、权限、埋点或上线能力。

## 4. 记录证据

每条发现必须包含：ID、严重度、模块、问题类型、来源定位、原文/全文未见、判断、影响角色、建议、建议文本、确认状态。使用 `source-map.json` 的块 ID、标题路径、段落、表格单元格、行号或页码定位。

- 直接矛盾、明确缺失和已写规则属于事实判断。
- 原文未给出的业务范围、风险或行业惯例属于推断；在“判断”开头标记 `[待确认]`。
- 行业惯例不能写成原文事实，不能仅凭惯例给出“阻断”或“高”。
- 原文没有对应信息时写“全文未见”，不得伪造引文或位置。
- 不输出百分制、总分或伪精确评分。

## 5. 写入审核结果

写报告前读取 [报告模板](references/report-templates.md)；准备中文结论和建议文本时读取 [审核写作风格](references/review-writing-style.md)。

### 直接报告

只使用 `REVIEW_DIR=<SOURCE_DIR>/direct`。直接模式不得创建或读取 `_review-plan.md`、`_findings-log.md`；若该目录存在这两个文件，停止并报告目录污染，不把它们用于审核。

- `REVIEW_DIR/PRD-review.md` 已存在且记录哈希与 `manifest.sha256` 一致：默认读取并返回现有报告，不覆盖。
- 报告已存在但记录哈希不一致：默认停止并报告状态异常；只有用户显式要求重新审核时，才重新生成该模式的 `PRD-review.md`。
- 报告不存在时，一次性写入；包含结论、复杂度与范围、模块状态、全部证据化发现和待确认项。

### 逐步审核

只使用 `REVIEW_DIR=<SOURCE_DIR>/progressive`。在该目录内检查 `_review-plan.md`、`_findings-log.md`、`PRD-review.md` 的状态；不得读取 `direct` 目录判断逐步进度：

- **首次审核**：三个文件均不存在。创建三份文件；`PRD-review.md` 只写整体总检，`_findings-log.md` 记录整体发现。然后停止，等待用户确认计划与第一个模块。
- **续审**：三个文件均存在。仅当第 1 节计算的输入哈希、`manifest.sha256` 和三处记录哈希全部一致时继续；先完整读取 plan、log、report，再由计划状态确定当前模块，不凭对话记忆猜测进度。
- **状态不完整**：三个文件仅存在一部分，或缺少 `NORMALIZED/manifest.json`。立即停止，报告缺失文件；不得自动补建、覆盖或从残留内容猜测状态。
- **同版本状态异常**：任一记录哈希与输入哈希或 `manifest.sha256` 不一致。立即停止并报告状态损坏；不得覆盖报告、日志或规范化结果。真正的新版本应由新的 `SOURCE_KEY` 进入新的 `SOURCE_DIR`。

续审时，计划中唯一“待确认”的模块是当前模块。用户确认后，每轮只审核该模块：把完整模块章节追加到 `PRD-review.md`，把新发现追加到 `_findings-log.md`，并把该模块状态更新为“已完成”。每轮只允许更新 `_review-plan.md` 的模块状态、计划状态和“当前停顿点”。

- 仍有下一个适用模块：把下一模块标为“待确认”，将当前停顿点更新为等待该模块；说明本轮新增发现后停顿。
- 没有下一个适用模块：把计划状态标为“已完成”，将当前停顿点更新为“全部适用模块审核完成”，在报告末尾追加完成结论；不再生成下一模块，也不再等待下一模块确认。

不得重写、重排或顺手润色已经确认的模块。用户要求修改前文时，只改其明确指定的小节，并在日志中记录状态变化。

## 6. 交付前检查

- 输入文件未变更；所有内容均位于对应 `SOURCE_DIR`，规范化内容在 `_normalized`，模式产物在 `REVIEW_DIR`。
- 若 `manifest.format == "pdf"` 且 `needs_visual_pages` 非空，数组列出的所有 PDF 页面均已逐页读取，或已因这些页面不可读按规则停止；数组为空时没有调用图像查看工具做视觉补读。
- 每条发现字段齐全、可回到原文证据；事实和 `[待确认]` 推断已分开。
- L1/L2 没有被平台级清单误伤，严重度符合量规。
- 逐步模式没有跨模块追加或重写已确认内容。
- 语言直接、具体、短句，没有宣传式开场、通用积极结论或风格分数。
