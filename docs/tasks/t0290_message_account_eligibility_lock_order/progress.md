---
tid: "t0290"
slug: "message_account_eligibility_lock_order"
title: "统一验证码资格触发器锁顺序并验证消息换绑并发路径"
kind: "bug"
created_at: "2027-01-02T08:35:05+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0290_message_account_eligibility_lock_order"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "cf278952f1f6ce460e2c7d5c763806f0dbb94cf9"
spec_source_sha: "cf278952f1f6ce460e2c7d5c763806f0dbb94cf9"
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

- 2027-01-02T13:36:55+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-02T16:26:34+08:00 | Round 2 修正：`refresh_message_scan_eligible` 不再预锁目录行，仅以消息行锁串行重算，消除持消息锁后补锁新目录与目录更新成环；新增持消息锁重算与目录更新并发回归；已知限制（多消息双向换绑叠加两账号启停的潜在环，无生产换绑路径）转入 t0297。
- 2027-01-02T16:01:22+08:00 | 新增迁移 `20270102_0010`：目录/账号触发器持有父行后按消息 id 排序锁定并单次重算，位置写入按目录→账号→消息加锁，重算按目录→消息读取消息最新账号，消息换绑在已锁消息行上锁定目标账号并重算；资格谓词收敛为单一 SQL 函数；补充消息重赋与目录/账号启停双顺序、既有消息位置增删改/重算与账号启停及目录变更双顺序、迁移往返与残留修复测试。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T16:08:27+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0290_code_f0001|critical|已修|统一为父级目录/账号先于消息的加锁顺序；位置写入按目录→账号→消息排序，重算按目录→消息且不再反向锁父行；补齐既有消息位置增删改与重算对账号启停及目录变更双顺序并发回归|src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:33,155；tests/mail_core/test_verification_scan_eligibility_concurrency.py:312|
|t0290_code_f0002|minor|已修|资格谓词收敛为 `verification_scan_eligible` 单一 SQL 函数；移除重复 BEFORE 扫描，父表触发器改为单次加锁后按 computed CTE 比较更新|src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:10,66,90|
|t0290_test_f0001|critical|已修|并发用例改为真实持有行锁并等待后端锁阻塞后再推进：辅助会话锁定另一消息使父表事务持父行等待消息，竞争者持父行锁或消息锁形成真实交错；重写换绑/目录/账号/重算双顺序用例并新增父表停滞交错辅助断言|tests/mail_core/verification_concurrency_support.py:194,233；tests/mail_core/test_verification_scan_eligibility_concurrency.py:247；tests/mail_core/test_verification_message_account_concurrency.py:31|
|t0290_test_f0002|important|已修|目录归属变更用例改为目标目录初始归属变更前账号、动作切换到另一账号，触发目录归属分支并断言终态|tests/mail_core/test_verification_message_account_concurrency.py:31|
|t0290_test_f0003|minor|已修|重算用例名称与实际先执行顺序对齐并移除无用变量；测试拆分到独立文件保持行数阈值内|tests/mail_core/test_verification_message_account_concurrency.py:225|

### Round 2 (2027-01-02T16:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0290_code_f0003|critical|已修|重算函数移除目录行预锁，仅锁消息行后读取最新目录状态，位置 AFTER 路径不再反向等待目录锁；新增持消息锁调用重算与目录更新并发的确定性回归|src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:33；tests/mail_core/test_verification_scan_eligibility_concurrency.py:466|
|t0290_code_f0004|minor|遗留|当前无生产消息账号重赋路径；多消息双向换绑叠加两账号启停的潜在多事务等待环记录为已知限制并建草稿跟踪|t0297|
|t0290_test_f0004|minor|已修|用例改名并修正 docstring，仅声明验证账号更新持锁时目录更新等待共享账号锁后串行收敛，不再声称验证消息升序死锁语义|tests/mail_core/test_verification_message_account_concurrency.py:263|

### Round 3 (2027-01-02T16:45:00+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run -k "verification" --no-cov` 45 passed；`scripts/run-mail-core-tests.sh run -k "migration_validation or schema_pg or baseline_unit" --no-cov` 23 passed；日志 `.scratch/t0290_verification.log`、`.scratch/t0290_schema.log`
- 黑盒：真实 PostgreSQL 测试数据库多会话并发回归（辅助行锁制造父行/消息行阻塞交错）与 Alembic 升级/降级往返；观测无死锁、事务在限定时间完成、最终 `scan_eligible` 与资格谓词一致且数据/索引保留；证据目录 `.scratch/e2e_t0290/`（真实 PostgreSQL 并发测试与迁移 schema 测试原始输出）
- review：code Round 3 PASS、test Round 3 PASS（零 finding，AC 全部 TICK-VALID，reviewed_scope=f718d9296c13bb63）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 验证码资格维护统一父级目录/账号先于消息的加锁顺序，重算按消息最新账号归属计算；消息重赋、位置写入/重算与账号/目录并发双向交错无死锁且最终一致，迁移往返保留数据与待办索引。
- 遗留：t0297 跟踪多消息双向换绑叠加两账号启停的潜在多事务等待环（当前无生产换绑路径）。

### 长期文档闭环

- `docs/specs/mail_sync_and_storage.md` 已补充资格维护在账号重赋与目录/账号并发变化下无死锁、按最新账号重算及迁移往返保留数据约定。
