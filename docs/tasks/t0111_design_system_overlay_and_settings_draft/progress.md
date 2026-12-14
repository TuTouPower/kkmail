---
tid: "t0111"
slug: "design_system_overlay_and_settings_draft"
title: "前端设计系统弹层原语与设置草稿收口"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0111_design_system_overlay_and_settings_draft"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
spec_source_sha: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
depends_on: "t0110"
conflicts_with: "t0110"
spec: "inbox_ui_and_search"
note: "来源：2026-11-30 十天累计改动审阅；原生 select 遗留选择器、弹层裁剪、菜单双状态机、设置共享草稿与进度丢失"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。本 task 无后端 PG 变更，但全仓门禁需 t110 修复翻译 API 红项；t111 依赖 t110 作为共享门禁基线，t110 合入后再执行。
- X02：采纳。t111 与 t110 登记冲突。
- X03：采纳。测试策略写明 test_cmd 与 blackbox_verify 的命令与取证口径。
- 111-01：采纳。补宽屏滚动容器与 360px 的底行弹层 E2E，覆盖翻转、命中、滚动跟随、选项点击、外部点击与关闭；复用改为结构约束，行为 AC 分别验证各调用方与嵌套 Escape。
- 111-02：采纳。草稿验收断言 PUT 字段集合、服务端未提前持久化、刷新后继续保存、失败保留；迟到 progress 不覆盖终态。
- 111-03：采纳。门禁扫描全部 design-system CSS，覆盖 @media/@container min/max/range；CSS 原生选择器与 TSX 原生控件分开验证。
- 未采纳项：无。

### 实施（2026-11-30）

- 新增 `src/frontend/src/design-system/usePopover.ts`：单一弹层状态机（open、外部 pointer、Escape capture、焦点恢复）与 `PopoverSurface` portal；fixed 定位按视口钳制、空间不足向上翻转，监听 window scroll/resize 跟随锚点；portal 目标为最近的打开 dialog，其次 body。`Select`、`Combobox`、阅读页图片菜单全部迁移，删除 `useMenu.ts` / `useMenu.test.tsx`。
- `Select` / `Combobox` 保留 listbox、`aria-activedescendant`、方向键/Enter 与焦点恢复；图片菜单打开后聚焦首个 menuitem，Escape 恢复箭头焦点；弹层 Escape 在 document capture 阶段 `stopPropagation`，嵌套 dialog 首次 Escape 只关弹层。
- `.ds-select-popover` 与 `.remote-image-menu` 改为 `position: fixed` + JS 定位；删除 `.settings-account-row > select` / `.settings-toolbar select`，统一 `.ds-select`，容器断点 700 登记为 `breakpoints.settingsAccountRow`。
- `check_layout_contracts.mjs` 扫描全部 design-system CSS 的 `@media`/`@container`，覆盖 min/max 与 range 宽度并绑定 `breakpoints.ts`；`check_native_select.mjs` 增加 CSS 原生 `select`/`datalist` 元素选择器扫描，与 TSX 原生控件分开报错；两脚本新增 node-test 正反例并挂入 `css:check`。
- 设置草稿拆为 `generalDraft` 与 `translationDraft`：通用保存只清通用草稿，翻译保存只清翻译草稿，跨 section 草稿不被提交或提前持久化。
- 翻译自测首次点击写入进度占位态；`downloadprogress` 经 generation + terminal 保护更新实时百分比，迟到 progress 不覆盖终态。
- 测试：`usePopover.test.tsx`（toggle/焦点/outside/Escape 阻止外层/dialog portal/翻转钳制）；`Select.test.tsx`（fixed portal、Select 与 Combobox 的 listbox/activedescendant/键盘选择、Combobox 无匹配不渲染空表面）；`MessageReader.test.tsx`（菜单焦点进入/恢复）；`SettingsModal.test.tsx`（草稿隔离、失败保留、进度占位与迟到事件）；`settings_workspace.spec.ts`（360px 网格几何、宽屏/360px 底行翻转、命中、滚动跟随、外部点击、嵌套 Escape）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-30T22:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0111_gen_f0001|important|已修|Combobox 补充 listbox、aria-activedescendant、ArrowDown+Enter 键盘选择、Escape 关闭与焦点恢复测试|src/frontend/src/design-system/Select.test.tsx|
|t0111_gen_f0002|minor|已修|Combobox 无匹配时关闭弹层并补回归断言，不再渲染空 listbox|src/frontend/src/design-system/Select.tsx|
|t0111_gen_f0003|minor|已修|finalization 文档路径由 usePopover.tsx 更正为 usePopover.ts|docs/blueprint/conventions.md / progress.md|

Round 1 verdict：FAIL（t0111_gen_f0001）。全部 finding 已修，待 Round 2 复审。

### Round 2 (2026-11-30T22:45:00+08:00)

Round 2 零 finding。前轮 t0111_gen_f0001/f002/f003 均复核为已消除；AC 7/7 TICK-VALID，verdict PASS。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest .repo_template/tests -q -m contract` 389 passed/1 skipped；`src/frontend npm test` 60 files/669 passed（含 openapi:check、css:check）；`npx tsc -b`、`npm run lint`、`npm run build` 通过；`src/desktop npm test` 通过；`check_doc_sensitive.py docs --check` 0 违规。
- 黑盒：`npm --prefix src/frontend run test:e2e` 31 passed（含 settings_workspace 4 例：360px 几何、宽屏/360px 底行翻转命中、滚动跟随、嵌套 Escape）。
- review：Round 2 PASS（review_general.md，coverage 7/7 TICK-VALID；Round 1 的 1 important + 2 minor 均闭环）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 弹层状态机收敛为 `usePopover` + `PopoverSurface`，Select/Combobox/图片菜单共用；fixed portal 定位消除滚动容器裁剪并支持翻转/滚动跟随，嵌套 dialog Escape 分层关闭。
- 设置草稿按 section 隔离，翻译自测进度占位与终态防护补齐；CSS 门禁覆盖全部 design-system CSS 的 media/container 宽度和原生选择器。
- 遗留：无。

### 长期文档闭环

- `docs/blueprint/conventions.md`：更新断点单一来源、弹层原语、设置草稿 section 隔离与翻译自测进度规则。
- `docs/specs/inbox_ui_and_search.md`：front matter tasks 登记 t111，更新下拉控件与设置草稿/自测进度契约。
- `docs/blueprint/testing.md`：更新 CSS 门禁覆盖范围与 settings_workspace E2E 场景。
- specs_index: docs/specs/inbox_ui_and_search.md 的 tasks 已登记 t111。
