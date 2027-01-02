---
tid: "t0288"
slug: "code_index_ineligible_backlog"
title: "避免不合格待检查邮件滞留验证码部分索引"
kind: "bug"
created_at: "2027-01-01T19:54:57+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0288_code_index_ineligible_backlog"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f"
spec_source_sha: "5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f"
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

- 2027-01-02T07:36:08+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-02T08:13:45+08:00 | 实施完成：新增 `messages.scan_eligible` 与数据库触发器维护账号启停、目录角色/远程状态、位置增删及消息账号变更下的合格资格；待办查询与 `ix_messages_codes_pending` 部分索引改用资格谓词，停用账号、仅废纸篓、缺失目录和无位置历史不再进入索引或扫描成本；新增迁移 `20270102_0009` 回填既有资格并支持降级恢复旧索引且保留数据。隔离 PG 覆盖 300 条不合格积压与索引扫描、资格恢复后识别、内容失效重检和迁移往返；证据 `.scratch/e2e_t0288/`。
- 2027-01-02T08:32:48+08:00 | 按 Round 1 代码审阅 `t0288_code_f0001` 修复并发一致性：资格重算先按目录、账号、消息行顺序加共享/行锁并重新计算，目录与消息换绑触发器同步锁定账号与目录，避免并发账号/目录状态变化与位置写入留下过期资格。补充两个数据库会话交错的账号/目录双向并发回归测试，并补测无位置、缺失目录、非有效角色、archive/junk 恢复、账号删除级联、维护副作用与目录结果断言；靶向 PG 77 项、`full_gate_cmd` 与全栈 E2E 17 项复验通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T08:17:32+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0288_code_f0001|important|已修|资格触发器跨表重算前锁定目录、账号与消息行并在锁后重算，账号/目录批量触发器锁定父账号，新增并发交替回归测试验证不再留下过期资格|src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py:27-52、tests/mail_core/test_verification_scan_eligibility_concurrency.py:91|
|t0288_test_f0001|minor|已修|积压样本补充无位置、缺失目录与非有效角色邮件，并断言仍不进入待办与索引扫描|tests/mail_core/test_verification_pending_eligibility.py:124|
|t0288_test_f0002|minor|已修|补充删除带邮件与位置的账号级联路径及已读/星标/远端操作不变断言|tests/mail_core/test_verification_pending_eligibility.py:344|
|t0288_test_f0003|minor|已修|位置恢复用例改为含验证码邮件，补充 archive/junk 恢复并断言处理后进入验证码目录|tests/mail_core/test_verification_pending_eligibility.py:228|

### Round 2 (2027-01-02T08:34:22+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0288_code_f0002|minor|遗留|无生产路径重赋消息账号时触发器锁顺序反转存在并发死锁窄窗口，转旁支草稿统一锁顺序并补并发回归|t0290|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端靶向 PG 套件 `scripts/run-mail-core-tests.sh run -k "test_verification_pending_eligibility or test_scan_eligibility_serializes_concurrent_account_and_folder_changes or test_verification_codes or test_migration_validation or test_clean_slate_invariants or test_baseline_unit or test_t099_migration_executor or test_schema_pg or test_t092_orthogonal_folder_lifecycle or test_sidebar_group_scope"` 77 项通过（含账号/目录双向并发锁等待回归）；`full_gate_cmd` 通过（模板 contract、前端 `npm test`/`tsc -b`/`npm run build`、敏感文档扫描），`md_format.py --changed --check`、`git diff --check` 通过。证据见 `.scratch/e2e_t0288/red.log`、`.scratch/e2e_t0288/t0288_tests_after_fix.log`、`.scratch/e2e_t0288/backend_targeted_final.log`、`.scratch/e2e_t0288/backend_targeted_final_summary.json`、`.scratch/e2e_t0288/full_gate.log`。
- 黑盒：真实 FastAPI、Worker、PostgreSQL、IMAP 与 Chromium 执行 `scripts/run_full_stack_e2e.py`，17 项通过；覆盖账号同步、验证码目录桌面与手机打开、刷新恢复遮码及全栈读写链路。复现与验证证据见 `.scratch/e2e_t0288/repro.log`、`.scratch/e2e_t0288/full_stack_round2.log`、`.scratch/e2e_t0288/api.log`、`.scratch/e2e_t0288/worker.log`。
- review：full 级独立代码与测试 review Round 2 两份报告均 `verdict: PASS`，5 条 AC 均 `TICK-VALID/re_verified`；唯一 minor 并发死锁窗口已转旁支草稿 `t0290`，无未解决 critical/important。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待检查待办资格由数据库触发器在并发账号/目录/位置写入下保持一致，验证码待办索引仅包含启用账号有效位置中的未检查邮件；迁移回填既有资格且降级保留数据。唯一非阻断并发死锁窄窗口遗留旁支草稿 `t0290`。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
