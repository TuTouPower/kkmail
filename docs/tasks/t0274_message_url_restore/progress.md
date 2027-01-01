---
tid: "t0274"
slug: "message_url_restore"
title: "打开邮件同步地址栏，刷新后恢复当前邮件"
kind: "bug"
created_at: "2026-12-30T18:14:59+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0274_message_url_restore"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
spec_source_sha: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T18:25:23+08:00 | promoted: draft -> todo (review_level=full)

- 先复现迟到定位、无效链接残留及批量删除未清空。阅读选择同步本站 UUID，右键菜单独立，恢复只读，批量删除按成功项清理。已同步两份规格。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T00:43:41+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0274_test_f0001|important|已修|按路径识别带 revision 的发送请求，登录恢复复用监听并增加正向校验|tests/e2e/mail_writes.ts:6|

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：Vitest MessageReader MessageList message_tools verification_codes mailStore use_selection 共 142 通过。npm run lint、构建通过。单独扫描全栈脚本有两处既有未使用变量。
- 黑盒：Chromium 定向 message_navigation.spec.ts 4 通过（含带 revision 发送请求监听校验），验证切信、搜索、勾选、菜单、键盘、验证码、跨账号恢复和删除竞态。真实 FastAPI + Worker + PostgreSQL + SPA 全栈 17 通过，复制链接后另一手机上下文登录、连续刷新两次、返回列表再刷新均正确。证据 .scratch/e2e_t0274/nav.log 和 .scratch/e2e_t0274/full.log。
- review：Round 2 代码与测试均 PASS，首轮测试问题已修复。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 打开邮件同步本站地址，登录或刷新恢复原信，右键和勾选不改变阅读目标，返回列表与成功删除清理定位。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
