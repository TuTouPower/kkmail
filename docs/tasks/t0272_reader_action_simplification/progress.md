---
tid: "t0272"
slug: "reader_action_simplification"
title: "集中阅读器原文状态与滑动布局判断"
kind: "entry"
created_at: "2026-12-30T13:59:56+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 操作区宽度收口至 `SwipeRow`：子内容 wrapper 在动作展开时以 `calc(100% - 78px)` 收缩，`MessageList` 行内删除重复解析 `swipe.slice(1)` 与 78px 硬编码，article 宽度恒 `100%`。
- 正文同步状态集中派生：`MessageReader` 将 `isPendingArchive`、归档错误/暂停/处理中与本地 `syncing/queued/error` 收为单一 `bodySyncView`，渲染分支、自动同步门禁 `canAutoSyncBody`、`MessageTools` 的 `syncing` 入参（`sourceSyncing`）共用同一派生；分支顺序与文案不变。
- 测试结构断言随实现同步：`MessageList.test` 改以 `.message-row-slot` 祖先断言槽高 100px；`swipe_row.test` 保留原滑动手势用例并新增宽度归属用例。
- 2026-12-30T17:35:39+08:00 | finished: draft -> done (delivery_mode=direct; base=b3f83868188b)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npx vitest run swipe_row/MessageReader/MessageList/message_tools` 128 passed（修复后含恢复的原滑动用例共 62 passed 子集复跑通过）；`npx tsc -b`、`npm run lint`、`npm run build` 全通过；`git diff --check` 通过
- 黑盒：真实 FastAPI + Worker + PostgreSQL + 生产 SPA 全栈 E2E（`scripts/run_full_stack_e2e.py`）16 passed，含「复制邮件链接、隔离原文、浏览器预览及另一设备登录后直达」；快速 stubApi E2E 33 passed（含 360px 阅读器几何门禁）；证据 `.scratch/e2e_t0272/full_stack.log`
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- `SwipeRow` 自持 78px 操作区宽度：内容 wrapper 在动作展开时收缩，列表行删除 `swipe.slice(1)` 解析与硬编码宽度。
- `MessageReader` 正文同步状态集中为 `bodySyncView`：渲染分支、自动同步门禁与原文工具入参共用派生，行为、顺序与文案不变。
- 新增 `SwipeRow` 宽度归属测试；原滑动手势与窗口化用例断言适配新结构（槽高经 `.message-row-slot` 祖先断言）。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
