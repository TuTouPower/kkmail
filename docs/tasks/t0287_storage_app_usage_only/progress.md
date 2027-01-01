---
tid: "t0287"
slug: "storage_app_usage_only"
title: "存储页只统计 kkmail 文件用量，移除整盘容量与使用情况"
kind: "entry"
created_at: "2027-01-01T18:52:54+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0287_storage_app_usage_only"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "9363ff58dd2fd6f474b3641c6eda6c508bcfdcd5"
spec_source_sha: "8dddfcf819c9700e9b3307533d58aec16b935420"
depends_on: ""
conflicts_with: ""
spec: "mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-01T19:04:17+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-02T00:40:00+08:00 | t0287 实施完成：存储统计模型与接口移除 disk/DiskUsage 和文件系统容量探测，改动前 API 不再依赖 blob_root；存储页移除整盘卡片、进度条与磁盘未知提示，去重后用量作为首要数值，保留按引用合计、去重节省、草稿、本地发件箱附件、账号明细与说明文案；后端测试以禁用文件系统访问与配额保持不变验证只读和配额边界，OpenAPI/生成类型同步收窄；组件测试覆盖加载、成功、空数据、初始失败与刷新失败重试，全栈验证初始与刷新响应、失败隐藏旧值和重试恢复且无写请求。证据 `.scratch/e2e_t0287/`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T00:38:39+08:00)

Round 1 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端靶向 PG 套件 `scripts/run-mail-core-tests.sh run -k "storage_overview or openapi_contract or quota"` 27 项通过；前端 `npm test` 78 文件 783 项通过（含 OpenAPI 漂移与 CSS/布局检查），`npx tsc -b`、`npm run lint`、`npm run build` 通过；`md_format.py --changed --check`、`git diff --check`、`check_doc_sensitive.py --check` 通过。证据见 `.scratch/e2e_t0287/backend_targeted.log`、`.scratch/e2e_t0287/backend_targeted_summary.json`、`.scratch/e2e_t0287/frontend_test.log`、`.scratch/e2e_t0287/frontend_lint.log`、`.scratch/e2e_t0287/frontend_build.log`、`.scratch/e2e_t0287/checks.log`、`.scratch/e2e_t0287/doc_sensitive.log`。
- 黑盒：真实 FastAPI、Worker、PostgreSQL、IMAP 与 Chromium 执行 `scripts/run_full_stack_e2e.py`，17 项通过；存储页覆盖首次进入与刷新响应无整盘字段、无进度条和磁盘提示、刷新失败隐藏旧值并可重试、重试恢复且全过程无业务写请求。证据见 `.scratch/e2e_t0287/full_stack.log`、`.scratch/e2e_t0287/api.log`、`.scratch/e2e_t0287/worker.log`、`.scratch/e2e_t0287/summary.md`。
- review：full 级独立代码与测试 review 共 1 轮；两份报告均 `verdict: PASS`，5 条 AC 均 `TICK-VALID/re_verified`，无 finding。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 存储页与存储统计接口只统计 kkmail 在用加密文件，去重用量优先并完整保留明细、账号占比与失败反馈；整盘容量读取、响应契约与界面全部移除，读写与配额边界验证通过，无遗留 follow-up。

### 长期文档闭环

- 已更新 [`docs/specs/mail_sync_and_storage.md`](../../../docs/specs/mail_sync_and_storage.md) 与 [`docs/blueprint/architecture.md`](../../../docs/blueprint/architecture.md)，并同步 OpenAPI 与前端生成类型；`spec` 已登记 active slug `mail_sync_and_storage`。
