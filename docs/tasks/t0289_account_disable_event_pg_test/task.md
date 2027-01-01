# Task spec

## 背景

- 现象：t0282 Round 3 测试审阅 minor `t0282_test_f0009`。`mark_credential_invalid` 自动停用账号与 `reset_credential` 重新启用路径新增了 `account.updated` 事件，但既有测试只覆盖非 PostgreSQL 假会话回退分支，没有断言生产 PostgreSQL 的 `UPDATE ... RETURNING` 分支。
- 影响：若生产分支漏发事件，前端打开的验证码目录不会在凭据失效自动停用账号后刷新并剔除该账号记录；当前实现静态复核正确，属测试覆盖缺口。
- 根因：`tests/mail_core/test_account_health_state_machine.py` 的 `_FakeSession` 未实现 `execute`/`get_bind`，`mark_credential_invalid` 因此始终走回退分支；`reset_credential` 的停用态事件分支也无直接断言。
- 测试缺口：需要真实 PostgreSQL 会话用例调用 `mark_credential_invalid` 与 `reset_credential`，通过实时事件分发器断言 `account.updated` 载荷包含 `account_id` 与 `sync_enabled`，同时覆盖自动停用和重新启用两条路径。
- 线索：`src/mail_core/accounts/health.py` 的 `mark_credential_invalid`、`reset_credential` 与 `_publish_sync_enabled_change`；来源审阅 `docs/tasks/t0282_verification_background_index/review_test.md` 的 Round 3。
