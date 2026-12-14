---
tid: "t0249"
slug: "alias_account_flow_cc_split"
title: "拆分收件别名校验与账户 OAuth 入口高分支函数"
kind: "entry"
created_at: "2026-12-13T09:09:02+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0249_alias_account_flow_cc_split"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a7640db56f12dd755f8d434c1d7240b9bc771293"
spec_source_sha: "a7640db56f12dd755f8d434c1d7240b9bc771293"
depends_on: ""
conflicts_with: ""
spec: "account_connection"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T09:56:22+08:00 | promoted: draft -> todo (review_level=single)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T10:36:10+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0249_gen_f0001|minor|已修|helper 更名为 `_assert_create_flow_not_expired`，docstring 声明只做拒绝判定、不写流程状态，状态型过期仍指 `_expire_flow_if_needed`|src/mail_core/accounts/oauth_flow.py:685|

### Round 2 (2026-12-13T10:41:00+08:00)

Round 2 零 finding；f0001 已消除。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：定向别名/OAuth/锁序 97 passed；后端全量 PG 套件 2227 passed / 1 skipped；OpenAPI 无漂移。
- 黑盒：纯内部重构，无用户可见行为变化；沿用 t0245 的 Playwright 33 项通过结果。
- review：Round 1 PASS（1 minor）→ Round 2 PASS（0 finding），`review_scope=ok`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 收件别名校验与 OAuth/账户入口高分支函数拆分完成，行为与公开契约不变；无遗留。

### 长期文档闭环

- specs_index: not_applicable: 纯内部复杂度收敛，不改变对外契约。
