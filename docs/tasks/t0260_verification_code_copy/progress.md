---
tid: "t0260"
slug: "verification_code_copy"
title: "验证码本地提取、复制与跨账号集中查看"
kind: "entry"
created_at: "2026-12-30T10:38:24+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0260_verification_code_copy"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "eee1c77475c66c1c13c9d5e02348b08338be76ca"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: ""
conflicts_with: "t0250,t0253,t0257,t0259,t0264,t0268"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: "reopened from ed3692d8bb0c (onto=eee1c77475c6): 已批准修复验证码显隐偏好持久化门禁失败并重验后继; reopened from 6ad8af45a4b2 (onto=eee1c77475c6): 按用户批准修复验证码发布门禁及重验后继，补齐近期验证码分隔线主题变量"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T14:59:16+08:00 | reopened from ed3692d8bb0c (attempt 1, onto=eee1c77475c6): 已批准修复验证码显隐偏好持久化门禁失败并重验后继
- 2026-12-30T15:13:44+08:00 | reopened from 6ad8af45a4b2 (attempt 2, onto=eee1c77475c6): 按用户批准修复验证码发布门禁及重验后继，补齐近期验证码分隔线主题变量

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T13:24:56+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0260_code_f0001|important|已修|保留 HTML 段落边界以排除历史引用|html_text.py|
|t0260_code_f0002|important|已修|排除点分日期并验证普通句号|verification_codes.py|
|t0260_code_f0003|important|已修|错误区固定遮码，确认框遵循隐藏设置|MessageList.tsx|
|t0260_code_f0004|important|已修|逐次核验时长再合并重复候选|verification_codes.py|
|t0260_test_f0001|important|已修|原文加载后核对正文、主题及两处候选值|full_stack.spec.ts|

### Round 2 (2026-12-30T13:37:22+08:00)

Round 2 零 finding。

### Round 3 (2026-12-30T15:03:49+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0260_test_f0002|important|已修|补充真实 Chromium 显示后刷新，核对列表、开关与近期记录重新遮码|combined.log|

### Round 4 (2026-12-30T15:04:45+08:00)

Round 4 零 finding。

### Round 5 (2026-12-30T15:17:27+08:00)

Round 5 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：重开后复现样式变量未声明，替换为主题分隔线颜色。前端全量 734 项、lint、OpenAPI、样式检查、类型检查及生产构建通过。前轮 PostgreSQL 与接口 29 项通过。
- 黑盒：使用 scripts/run_full_stack_e2e.py 的临时副本追加 Chromium 显示核对，隔离 IMAP、PostgreSQL、FastAPI 和 Worker 全栈 13 项通过。打开近期验证码，验证浅色主题分隔线为 1px 实线且颜色正确，显示明文并刷新，确认列表与近期记录恢复遮码。 证据见 `.scratch/e2e_t0260/reload.log`。
- review：重开后第 5 轮 PASS
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 本地验证码识别、遮码、候选复制与跨账号最近 24 小时视图已交付。正文原样保留。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
