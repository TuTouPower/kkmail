# Task spec

## 背景

- 现象：消息账号重赋触发器先持有消息行锁再请求目录与新旧账号共享锁，而目录触发器与账号停用触发器先持有父行锁再更新消息行，并发交错时 PostgreSQL 死锁检测会中止其中一个事务。当前仓库没有生产代码路径重赋 `messages.account_id`（仅测试覆盖），因此记为非阻断并发风险。
- 影响：仅影响消息换绑与目录角色/状态或账号启停并发执行的潜在死锁窗口，不影响现有生产路径的顺序行为与资格一致性。
- 根因：`src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py` 中 `message_account_scan_eligible_trigger` 与 `folder_scan_eligible_trigger`、`account_scan_eligible_trigger` 的加锁顺序相反；`refresh_message_scan_eligible` 在消息账号于步骤间被重赋时仍按旧 `target_account` 锁定账号，属同一换绑路径的窄窗口。
- 测试缺口：`tests/mail_core/test_verification_scan_eligibility_concurrency.py` 已覆盖账号/目录状态变化与位置写入双向交错，尚未覆盖消息账号重赋同目录角色变化或账号停并发的双会话路径；需验证无死锁且最终 `scan_eligible` 与可识别范围一致。
- 线索：`docs/tasks/t0288_code_index_ineligible_backlog/review_code.md` Round 2 `t0288_code_f0002`（t0288 已完成并转入本草稿）。
