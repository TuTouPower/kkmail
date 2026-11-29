---
pid: "p115"
slug: "translate_button_toolbar_relocate"
status: "closed"
resolution: "transferred"
reason: "已核实 availability 死锁根因与用户裁决，转交 t105 修死锁、移除假绿、加设置入口与工具栏统一"
fix_ref: "t105"
---
# p115 翻译按钮移入右上角工具栏并统一样式

- 来源：用户提出（2026-11-30，随翻译报错一并反馈，附截图）。用户原话「然后这个翻译按钮移到右上角的深色、亮色、已读、未读，那些按钮的左边 统一一下样式」。
- 内容：把「翻译」入口从正文区邮件头移到阅读页右上角工具栏，置于深色/亮色切换（MR11）、已读/未读（MR02）等按钮左侧，并与它们统一为同一套图标按钮样式。
    1. 现状位置：`MessageReader.tsx:589-621`，在 `message-paper` 内发件人信息行 `detail-sender-line`（`:586`）中，主题/发件人/日期之后，`data-ui="MR14"` 的 `<span className="reader-translation-controls">`。
    2. 现状样式：翻译/重试按钮 `:592-604` 用 `.reader-inline-action`（`components.css:1505-1519`：24px 高、12px 文字、带边框/底色）；译文切换按钮 `:605-613` 同款；语言标签 `:614-619`（MR15）；错误行 `:623-625`。与工具栏 `.reader-action`（`components.css:1375-1395`：36×36 透明底灰图标）是两套控件。
    3. 目标位置：工具栏容器 `.reader-toolbar-actions`（`MessageReader.tsx:547-581`，`components.css:1288-1294`），现有 MR11（`:548-562`，条件渲染 `showDarkToggle`）、MR02（`:563-571`）、MR04（`:572`）、MR03（`:573-580`）。新按钮置于 MR11 之前（或按用户「左边」理解为最左），沿用 `.reader-action` 与 lucide 图标 + `title`/`aria-label`。
    4. 改造范围（未实施）：`MessageReader.tsx` 工具栏新增图标按钮、原文字按钮移除或保留为译文回切；MR14/MR15 标签与错误行去向需定；清理 `components.css:1497-1530` 不再使用的规则。翻译的 loading/disabled/错误态需在新图标按钮上用 `disabled` + `title` 表达，避免丢失现有状态语义。需与 p114 裁决（无可用路径时是否显示按钮）协同。
- 影响：阅读页顶部工具栏视觉与布局；窄屏可用宽度减少，可能影响 `reader_toolbar.spec.ts:32` 的 `assertNoOverlap('.reader-location','.reader-toolbar-actions')` 360px 断言；MR11 为条件渲染，需确认与翻译按钮同现时的窄屏降级。
- 测试缺口：`MessageReader.test.tsx:371-376` 工具栏契约断言、`:1233-1390+` 翻译用例统一用 `[data-ui=MR14] button` 与按钮 `textContent`（翻译中/重试/翻译）定位；改图标按钮后选择器与断言需重写。`tests/e2e/reader_toolbar.spec.ts:32` 窄屏不重叠断言需复核。建议新增：翻译图标按钮的 `title`/`aria-label`、disabled/loading/错误态的可访问性断言，以及 360px 视口下工具栏不重叠断言。
- 线索：代码 `MessageReader.tsx:547-581,589-625`、`components.css:1288-1294,1375-1395,1497-1530`；测试 `MessageReader.test.tsx:371-376,1233-1390+`、`tests/e2e/reader_toolbar.spec.ts:32`。本轮只读取证，未改代码。
- 处理：t105；resolution=transferred；reason=已核实 availability 死锁根因与用户裁决，转交 t105 修死锁、移除假绿、加设置入口与工具栏统一
