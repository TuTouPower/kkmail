---
tid: "t0259"
slug: "search_result_tools"
title: "普通搜索体验与选中邮件批量操作"
kind: "entry"
created_at: "2026-12-30T10:38:23+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0259_search_result_tools"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "18d61c4c3bbd68ccee5d8f1304ff5aa3583991e5"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: ""
conflicts_with: "t0250,t0253,t0257,t0260,t0264,t0268"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

已补齐混合缓存用例中缺失的邮件详情响应，避免无关的 404 与缓存渲染竞争。原测试断言不变。首次全栈回归在另一构建同时进行时登录检查超时，固定产物后完整复跑通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T12:59:59+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0259_code_f0001|important|已修|仅对摘录高亮|search_tools.tsx|
|t0259_code_f0002|important|已修|恢复筛选排序及原位置|MessageList.tsx|
|t0259_code_f0003|important|已修|监听同源变化，写入前读取最新开关|search_tools.tsx|
|t0259_code_f0004|important|已修|核验账号与目录可选性|search_tools.tsx|
|t0259_code_f0005|important|已修|按选中快照派发|use_selection.ts|
|t0259_code_f0006|important|已修|点击时即登记全部操作顺序|use_selection.ts|
|t0259_code_f0007|important|已修|失败结果独立保留并可直接重试|use_selection.ts|
|t0259_code_f0008|minor|已修|抽出多选执行，搜索上下文独立查询|use_selection.ts|

### Round 2 (2026-12-30T13:04:46+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0259_code_f0008|minor|遗留|进一步整理导航和刷新分支|t0271|
|t0259_code_f0009|important|已修|删除与清空只取消待记录计时|search_tools.tsx|
|t0259_code_f0010|minor|遗留|测量大批量更新开销并合并缓存更新|t0271|

### Round 3 (2026-12-30T13:07:12+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：PostgreSQL 搜索 35 项、Vitest 列表、阅读器、搜索与缓存 146 项通过。构建、lint、OpenAPI 检查和 Chromium 冒烟 12 项通过。
- 黑盒：隔离 PostgreSQL、FastAPI、Worker 和 Chromium 上执行 scripts/run_full_stack_e2e.py，搜索真实收件主题并核对高亮、命名收藏、恢复、快筛、返回、全选及取消，共 12 项通过。 证据见 `.scratch/e2e_t0259/round_three.log`。
- review：第 3 轮 PASS
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 已交付普通搜索命中片段、快筛及返回、历史与手动收藏、多选状态操作和失败重试。遗留见 t0271。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
