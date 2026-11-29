---
pid: "p113"
slug: "remote_image_info_question_mark_removal"
status: "closed"
resolution: "transferred"
reason: "已核实范围与根因，转交 t104 建立统一菜单原语、箭头 toggle 收起与移除问号"
fix_ref: "t104"
---
# p113 远程图片拦截提示条的问号按钮是否必要

- 来源：用户提出（2026-11-30，随远程图片下拉菜单 bug 一并反馈，附截图）。用户原话「这远程图片已拦截，右边的这个问号是不是没有存在的必要？」。
- 内容：裁决是否移除「远程图片已拦截」文字右侧的 `?` 圆形按钮。
    1. 现状：`MessageReader.tsx:769-774` 渲染 `<button className="remote-image-info" title="为保护隐私（防追踪），远程图片默认不加载；它们可能包含追踪像素。" aria-label="查看远程图片拦截说明">?</button>`；无 `onClick`，点击无任何行为；作用仅是 hover 时浏览器原生 `title` 提示 + 无障碍 `aria-label`，CSS `components.css:1416-1429` 设 `cursor: help`。
    2. 规格依据：`docs/blueprint/conventions.md:286` 明确「防追踪说明仅由状态提示（`title` / `aria-label`）承载」。该 `?` 按钮正是这条约定的唯一 UI 载体；直接移除会让防追踪说明失去入口，与约定冲突。
    3. 用户质疑点：按钮点击无行为，仅承载 hover 提示；「远程图片已拦截」文案本身已表达拦截状态，`?` 显冗余。
    4. 裁决（2026-11-30 用户拍板）：移除 `?` 按钮。用户原话「这个问号都没有行为了 留着干嘛？」。`?` 仅承载 hover `title`、点击无任何行为，「远程图片已拦截」文案已表达状态，无保留价值。按方向 (b) 执行：移除 `?` 并同步修订 `conventions.md:286` 的「说明承载」约定，防追踪说明并入提示条自身 `title`/`aria-label`（保留可访问性，不丢说明）。
- 关联：与 p112 同属远程图片提示条交互，但根因不同（p112 是菜单状态逻辑，本条是说明入口的 UX 取舍），分开登记。
- 测试缺口：现有 `MessageReader.test.tsx`、`tests/e2e/smoke.spec.ts` 未断言 `?` 按钮的存在性/文案/可访问性。若裁决移除或改造，需补对应 DOM/无障碍断言（如提示条 `title`/`aria-label` 仍含防追踪说明）。
- 线索：代码 `MessageReader.tsx:769-774`、`components.css:1416-1429`；约定 `docs/blueprint/conventions.md:286`。本轮只读取证，未改代码。
- 处理：t104；resolution=transferred；reason=已核实范围与根因，转交 t104 建立统一菜单原语、箭头 toggle 收起与移除问号
