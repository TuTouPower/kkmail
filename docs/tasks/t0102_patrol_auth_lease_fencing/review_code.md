# Task review t102（reviewer_focus: 代码）

- task：`t102_patrol_auth_lease_fencing`
- spec：`docs/tasks/t102_patrol_auth_lease_fencing/task.md`
- diff_anchor：`0c56f76ea4076f7ac2ebf7446bc33e6ade03e09d`
- target：`git diff 0c56f76ea4076f7ac2ebf7446bc33e6ade03e09d`
- round：1
- reviewed_at：2026-11-29T12:31:37+08:00

reviewed_scope: f95f984f7cdbd042

## Findings

### t0102_code_f0001 - 更晚租约已清除状态后，旧 sweep 的 AUTH 仍可停用账号

- 严重度：important
- 锚点：AC-0001
- 位置：`src/mail_core/sync/patrol.py:175`、`src/mail_core/sync/patrol.py:273`、`src/mail_core/sync/patrol.py:668`
- 问题：A 持旧半开租约，成功探测首目录并删除账号的巡检状态行，本地 `self_cleared` 保留该账号。A 的下一个 STATUS 在途时，B 可从空状态开始普通巡检并在传输失败后写入新冷却。冷却到期后，C 取得新租约并成功清除状态。A 随后收到晚到 AUTH，按旧 token 的更新为空，但 `self_cleared` 分支的 `INSERT ... ON CONFLICT DO NOTHING RETURNING` 在空行上成功。A 因而重建冷却，`mark_credential_invalid` 又将有效凭据改为 `invalid` 并关闭同步。现有两条 AUTH 交错的 A 在首目录失败，未经过该分支。
- 建议：让旧 token 仍参与同轮后续账号结算。例如成功后记录待清除状态，待该账号本轮所有需探测目录处理结束再按 token 清除，可以去掉以空行作为旧 token 结算凭据的分支。补事件屏障交错，在确认 C 已成功清除后放行 A 的 AUTH，断言账号状态维持、仅目录记失败。

## 结论

- 本轮新发现：1 条。
- 未进表的提示：`src/mail_core/sync/patrol.py` 702 行，`tests/mail_core/test_t097_patrol_account_state.py` 950 行。
- 总体判断：代码已把 AUTH 副作用纳入冷却短事务，新增账号锁用 PostgreSQL 方言编译为 `FOR NO KEY UPDATE`。核对了正确性、安全、公共契约、资源、可维护性、异常清理和文档一致性。旧 sweep 可经 `self_cleared` 在新世代清除后再次获得账号副作用权限，阻断 AC-0001。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。直接核对 `src/mail_core/sync/patrol.py:175` 的旧 token 更新失败分支仍能在新世代成功删除状态后获得 `RETURNING`。两条正式 PG 红灯与 49 项绿灯确证 A 首探测晚到的结果，未覆盖先清除同轮状态的旧持有者。
- AC-0002：TICK-VALID，re_verified。核对 `src/mail_core/sync/patrol.py:266` 用冷却写入结果准入凭据更新，并保留 Provider 构建与实际探测的两条记账路径。正式 PG 运行 `742b9ebade234c189c53bc6bd1ac08b3` 中构建 AUTH、无租约 AUTH、半开 AUTH 都通过，并核查相应用例的同步开关、冷却和目录断言。

coverage = 2 / 2

verdict: FAIL

## Round 2 (2026-11-29T12:37:31+08:00)

reviewed_scope: 8a22fa22a2e5f5ca

### 结论

- 前轮 finding `t0102_code_f0001`：已消除。`src/mail_core/sync/patrol.py:543` 将清除推迟到该账号的最终选中目录，仍按 token 删除。`src/mail_core/sync/patrol.py:152` 的持租失败路径只允许按 token 更新，早先探测成功产生的本地状态无法恢复旧 token 的写入资格。新世代已清除状态后，晚到 AUTH 的旧 token 更新为空，凭据更新不会执行。
- 本轮新发现：0 条。
- 未进表的提示：`tests/mail_core/test_t097_patrol_account_state.py` 1019 行。本轮新增真实 PG 的世代交错用例。
- 总体判断：逐条核对了正确性、安全、公共契约、资源、可维护性、异常清理和文档一致性。账号级失败结算与清除仍分别位于短事务，提前成功和后续目录级失败的组合保留成功清除行为，账号级短路会跳过清除。账号锁与凭据更新仍在同一事务。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。逐条核对 `src/mail_core/sync/patrol.py:152`、`:238` 和 `:543`，旧 token 在行不存在、当前 token 不同、后继已写入无 token 冷却时均无法获准，目录失败由 `:576` 独立记录。事件屏障新用例在正式 PG 运行 `1a1be02dbb3a44adab6e78da4ea143eb` 真实复现失效，在 `7ea512434ba8421da2d984e68678d4cb` 连同两条原 AUTH 交错均通过。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/sync/patrol.py:244` 只在冷却写入成功后使凭据失效，`src/mail_core/sync/patrol.py:617` 和 `:576` 分隔构建与目录探测记账。独立核对正式 PG 运行 `7ea512434ba8421da2d984e68678d4cb` 的 JUnit 及断言，构建 AUTH、无租 AUTH、当前半开 AUTH 和当前租约首探测成功后 AUTH 都通过，51 项无失败或跳过。

coverage = 2 / 2

verdict: PASS
