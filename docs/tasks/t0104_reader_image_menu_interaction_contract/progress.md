---
tid: "t0104"
slug: "reader_image_menu_interaction_contract"
title: "阅读器图片提示条交互契约与菜单原语"
kind: "entry"
created_at: "2026-11-30T04:31:10+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0104_reader_image_menu_interaction_contract"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "730382c9a3c9d8e27b59c546aee727697e84a307"
spec_source_sha: "730382c9a3c9d8e27b59c546aee727697e84a307"
depends_on: ""
conflicts_with: "t0105"
spec: "inbox_ui_and_search"
note: "来源 p112、p113；箭头 toggle 收起、移除问号、统一菜单原语、修订 conventions.md:286"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 建立设计系统共享交互原语 `src/frontend/src/design-system/useMenu.ts`（toggle、Escape、外部指针关闭、焦点恢复；外部守卫同时含 menu 与 trigger）。MessageReader 图片菜单迁移至该原语，删除本地 imageMenuOpen/ref/openImageMenu 与旧 useEffect，消除二次点击「关闭→重开」闪烁。
- `?` 按钮移除，防追踪说明并入提示条 `title`/`aria-label`；清理 `.remote-image-info` CSS。
- 新增 `useMenu.test.tsx`（3 用例）与 MessageReader.test.tsx toggle/外部点击/Escape/焦点断言；E2E smoke 补二次点击收起断言。
- 更新 `conventions.md` 第十六节第 3 条与 spec 索引 t104。
- 环境：worktree 手工软链 `src/frontend/node_modules`、`src/desktop/node_modules` 回主仓，并在共享 `info/exclude` 追加锚定忽略规则，未作为交付物暂存。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-30T04:42:16+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0104_gen_f0001|important|已修|`useMenu` 改 `useMemo` 返回稳定对象，MessageReader 解构稳定 `close`，effect 依赖补 `[selectedKey, closeImageMenu]`；测试探针改为直接解构 ref，`npm run lint`（--deny-warnings）由红转绿|`src/frontend/src/design-system/useMenu.ts` / `MessageReader.tsx` / `useMenu.test.tsx`|
|t0104_gen_f0002|important|已修|按 testability 声明补 360px 窄屏 E2E（light/dark 两遍）：label 与 split 不相交、提示条无横向溢出、菜单在视口内可悬停可点；重跑 29 passed|`tests/e2e/reader_toolbar.spec.ts`|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm test`（vitest，含 useMenu 3 用例与 MessageReader toggle/外部点击/Escape 断言）全绿；`npx tsc -b`、`npm run build` 通过；模板 contract 389 passed/1 skipped；desktop `npm test` 通过；`check_doc_sensitive.py --check` 0 违规。
- 黑盒：`npm run test:e2e` 27 passed，含 smoke 新增「二次点击箭头收起 + aria-expanded=false」断言与 360px 工具栏几何门禁。
- review：Round 1 FAIL（f001 lint 门禁、f002 AC-005 窄屏证据），两条 important 已修；Round 2 PASS，0 新 finding，reviewed_scope=e2c9b80f657e16ce，AC 全部 TICK-VALID。
- AC 判定：见 `task.md` 行内打勾（AC-001 ~ AC-007 全勾）

### 结果摘要

- 建立共享 `useMenu` 原语并从根因修复图片菜单二次点击不收起与闪烁；移除无行为 `?` 按钮；约定与 spec 同步更新。

### 长期文档闭环

- specs_index: docs/specs/inbox_ui_and_search.md 的 tasks 清单已登记 t104。
- blueprint: `docs/blueprint/conventions.md` 第十六节第 3 条已更新为 toggle + 共享原语交互契约。
