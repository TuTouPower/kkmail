# Task spec

## 背景

- 现象：t0282 首轮代码审阅 minor `t0282_code_f0004`。停用账号、仅废纸篓或已失效目录中的待检查邮件 `has_code` 永远为 NULL，会永久留在部分索引 `ix_messages_codes_pending` 中。
- 影响：不合格待检查行持续积压后，每次验证码目录查询的 `has_pending` 与 Worker 空闲轮询的 `index_pending` 都要扫描并过滤这些行，数据库负载随历史积压线性增长；功能结果不受影响。
- 根因：部分索引谓词只有 `has_code IS NULL`，不含账号启用状态与位置有效性，资格过滤在查询侧关联 `accounts`、`folders`、`message_locations` 完成；索引列也不含 `account_id`。
- 测试缺口：现有 PG 测试只断言不合格行不消耗批次、不返回结果，未断言这些行不进入待检查索引或待办探测成本不随历史积压增长；应补待办扫描计划或索引规模断言。
- 线索：`src/mail_core/mail/application/verification_codes.py` 的 `_pending_where`、`has_pending`，`src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py` 的 `ix_messages_codes_pending`；无独立复现脚本。
