---
tid: "t0245"
slug: "frontend_search_rank_stats_and_popover"
title: "修复前端搜索排序与单请求统计预热并收口重复浮层状态机"
kind: "entry"
created_at: "2026-12-12T21:32:26+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0245_frontend_search_rank_stats_and_popover"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "24c1723f1e93d10d7ed2388396259da56ac3e431"
spec_source_sha: "ba69fead46354f0444273a013c00463443af6dcd"
depends_on: "t0243"
conflicts_with: "t0244"
spec: "inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 后端统计读模型扩展：`GET /api/mail/stats` 新增权威 `total_count` 与每账号 `fault_exempt`，API 响应透传 `base.total_count`；故障豁免只在服务端判定。
- 前端搜索：移除 `MessageList` 对搜索结果/常规列表的客户端日期二次排序，严格消费服务端相关度与 Keyset 顺序；新增跨页相关度顺序回归测试。
- 前端统计：侧栏与全部账号视图各自只发一次 `include_folders=true` 统计请求并预热 `['mail-core','account-folders',id]`；删除 N 账号 `folder-stats` 并发回退、`FOLDER_STATS_CONCURRENCY` 与 `lib/concurrency.ts`；分组/账号角标改用服务端 `fault_exempt`。
- 正文深浅色：前端亮度判定收敛为与 `src/mail_core/blobs/archive.py` 一致的 Rec.709 `0.2126/0.7152/0.0722`、阈值 `0.32`，删除 Rec.601 多分支公式。
- 弹层：新增 `design-system/useDismissLayer.ts` 统一外部点击与 Escape 层级栈；`usePopover` 支持受控 open、virtualAnchor、`align:'end'` 与自定义 portal target。邮件列表右键菜单、侧栏分组菜单改由 `PopoverSurface` 渲染；新建/重命名分组表单接入同一 dismiss 层。`useScopedSearchDismiss` 改为复用 `useDismissLayer`。
- 验证：前端全量 703 项 Vitest、tsc/build/oxlint/openapi/css、Playwright 33 项通过；后端全量 PG+Dovecot 套件 2216 passed / 1 skipped（运行 80e439d4368c4cc58573b34650b4a657）。
- 旧测试处置：删除仅验证客户端 N 账号扇出/并发池与客户端角色兜底的旧用例（含 A69 并发边界、部分请求求和、故障账号前端豁免、缺失角色替代），替换为单请求 `include_folders=true`、服务端 total、失败无扇出与 `fault_exempt` 语义用例；同步更新乐观统计缓存结构断言。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T09:37:40+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0245_gen_f0001|important|已修|右键时记录邮件行到 popover anchor，Escape/菜单项关闭后焦点回到该行，并补断言|src/frontend/src/components/MessageList.tsx:610 / MessageList.test.tsx:635|
|t0245_gen_f0002|minor|已修|删除无引用的 `fetchAccountFolders` 与 `compareMailDates` 及其专属测试|src/frontend/src/components/sidebar/sidebarUtils.ts / src/frontend/src/lib/mailDate.ts|
|t0245_gen_f0003|minor|已修|侧栏与全部账号列表共用 `globalFolderStatsQueryOptions` 原始缓存，只执行一次 include_folders 聚合|src/frontend/src/api/globalStats.ts|
|t0245_gen_f0004|minor|已修|pointerdown 不再受层级栈顶门控，所有非模态层各自判定外部点击；补多搜索框一次收起用例|src/frontend/src/design-system/useDismissLayer.ts / Sidebar.test.tsx|
|t0245_gen_f0005|minor|已修|SettingsModal 删除末账号时写入新的原始 GlobalStats 空结构|src/frontend/src/components/SettingsModal.tsx:331|
|t0245_gen_f0006|minor|已修|deferred click 监听句柄提升到 hook 作用域并在 effect cleanup 释放|src/frontend/src/components/sidebar/sidebarUtils.ts|

### Round 2 (2026-12-13T09:49:46+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0245_gen_f0007|minor|已修|virtualAnchor 弹层不再把来源邮件行当作 dismiss 豁免区；点击来源行先收起菜单，补 pointerdown+click 用例|src/frontend/src/design-system/usePopover.ts:224 / MessageList.test.tsx:662|
|t0245_gen_f0008|minor|已修|A19 用例补回新缓存形状下的 `unread_count` 数据断言|src/frontend/src/components/Sidebar.test.tsx:907|

### Round 3 (2026-12-13T09:52:27+08:00)

Round 3 零 finding；f0007 / f0008 复核已消除。

> 说明：Round 3 后仅将链式后续 `t0249` 草稿晋升为 todo（`docs/tasks/t0249_alias_account_flow_cc_split/` 文档），用于后续基于本分支启动；业务代码与测试未变化。

### Round 4 (2026-12-13T09:58:00+08:00)

Round 4 零 finding；确认 Round 3 后仅 `t0249` 契约晋升为 todo，业务代码/测试/OpenAPI/spec 未变化，前轮 PASS 依据仍有效。

### Round 5 (2026-12-13T10:02:00+08:00)

Round 5 零 finding；确认 t0249 晋升已从本分支回退，交付内容与 Round 3 完全一致，`reviewed_scope: 0092fdfcb4256fae` 对齐。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：前端 Vitest 62 文件 703 项通过；`tsc -b`、`vite build`、`oxlint --deny-warnings`、`openapi:check`、`css:check` 通过；后端全量 PG+Dovecot 2216 passed / 1 skipped（run `80e439d4368c4cc58573b34650b4a657`）。
- 黑盒：Playwright stubApi E2E 33 项全部通过（含 360px 几何门禁）。
- review：Round 1 FAIL（1 important + 5 minor）修复后 Round 2 PASS，Round 3/4 PASS，`review_scope=ok`、`ac_review=ok`。
- AC 判定：见 `task.md` 行内全部 `[x]`

### 结果摘要

- 完成搜索相关度保序、单请求统计预热与 `fault_exempt` 收敛、Rec.709 亮度统一、统一 dismiss/popover 弹层层级闭环；无遗留 finding。

### 长期文档闭环

- specs_index: docs/specs/inbox_ui_and_search.md（front matter tasks 已登记 t0245）
- 长期文档：已更新 `docs/specs/inbox_ui_and_search.md` 与 `docs/blueprint/conventions.md` 的搜索顺序、单请求统计、Rec.709 与统一弹层原语约定。
- 无 spike / finding 引用。
