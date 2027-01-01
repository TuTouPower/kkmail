---
tid: "t0289"
slug: "account_disable_event_pg_test"
title: "补齐自动停用账号事件 PostgreSQL 生产分支测试"
kind: "bug"
created_at: "2027-01-01T20:57:38+08:00"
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
spec: ""
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02T07:33:09+08:00 | 补齐真实 PostgreSQL 会话用例：创建启用账号，调用 `mark_credential_invalid` 命中 `UPDATE ... RETURNING` 生产分支，断言停用状态与提交后 `account.updated`（`sync_enabled=false`）；随后 `reset_credential` 重新启用并断言 `account.updated`（`sync_enabled=true`）。生产实现无需修改，靶向测试通过。
- 2027-01-02T07:34:41+08:00 | finished: draft -> done (delivery_mode=direct; base=56839c288321)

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
- 测试：后端靶向 PG 套件 `scripts/run-mail-core-tests.sh run -k "test_account_health_state_machine"` 17 项通过（含新增真实 PostgreSQL 生产分支用例）；`git diff --check` 通过。证据见 `.scratch/e2e_t0289/backend_targeted.log`、`.scratch/e2e_t0289/backend_targeted_summary.json`。
- 黑盒：真实 FastAPI、Worker、PostgreSQL、IMAP 与 Chromium 执行 `scripts/run_full_stack_e2e.py`，17 项通过，确认补充测试未影响生产运行链；新增 PostgreSQL 生产分支用例在真实 PG 会话提交后验证事件分发。证据见 `.scratch/e2e_t0289/full_stack.log`、`.scratch/e2e_t0289/api.log`、`.scratch/e2e_t0289/worker.log`、`.scratch/e2e_t0289/backend_targeted.log`、`.scratch/e2e_t0289/backend_targeted_summary.json`、`.scratch/e2e_t0289/summary.md`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 新增真实 PostgreSQL 会话测试覆盖 `mark_credential_invalid` 与 `reset_credential` 两条路径的 `account.updated` 事件载荷与账号状态，补齐生产分支测试缺口；生产代码无需变更。

### 长期文档闭环

- 未触及长期需求规格，`spec` 保持为空。
