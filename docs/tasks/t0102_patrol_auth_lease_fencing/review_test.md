# Task review t102（reviewer_focus: 测试）

- task：`t102_patrol_auth_lease_fencing`
- spec：`docs/tasks/t102_patrol_auth_lease_fencing/task.md`
- diff_anchor：`0c56f76ea4076f7ac2ebf7446bc33e6ade03e09d`
- target：`git diff 0c56f76ea4076f7ac2ebf7446bc33e6ade03e09d`
- round：1
- reviewed_at：2026-11-29T12:30:55+08:00

reviewed_scope: f95f984f7cdbd042

## Findings

无。

## 结论

- 改测方向复核：`tests/mail_core/test_t097_patrol_account_state.py:506` 和 `:595` 保留 TRANSPORT 交错，新增 AUTH 参数并断言目录失败计数、最新冷却状态、凭据和同步开关。两个线程各用独立真实 PG Session。事件屏障保证 B 已提交后 A 才报告迟到 AUTH。
- `tests/mail_core/test_t097_patrol_account_state.py:190` 和 `:310` 保留构建与实际探测的区别，并检查已接受的 AUTH 结算确实停用同步。探测覆盖未持有租约与有效半开租约两种路径。
- 危险模式扫描：供应商桩仅提供可控协议结果。生产巡检、结算、凭据写入和 PostgreSQL 事务均实际执行。旧断言、PG 门禁条件、超时和原有交错语义均保留。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：运行 `428c70c32f6e4b05bf4ffdf86761a629` 两个 AUTH 变体均因过期持有者把凭据从 valid 写为 invalid 失败。运行 `742b9ebade234c189c53bc6bd1ac08b3` 共 49 通过，包含上述两例及有效 AUTH 的正向覆盖。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对两个 AUTH 事件交错与对应红绿灯 JUnit，B 写入新冷却和 B 清除状态两条路径均验证 A 的目录失败计数以及凭据有效、同步开启和状态保持。
- AC-0002：TICK-VALID，re_verified。核对构建零目录写入、探测只记录一条目录且无租约与有效半开租约均完成失效和停用同步的生产调用断言，三条均见绿灯 JUnit。

coverage = 2 / 2

verdict: PASS

## Round 2 (2026-11-29T12:37:16+08:00)

reviewed_scope: 8a22fa22a2e5f5ca

### Findings

无。

### 结论

- 前轮 finding 复核：测试轴零 finding。代码轴 `t0102_code_f0001` 所述回归已由 `tests/mail_core/test_t097_patrol_account_state.py:676` 的三世代交错捕获。A 先探测成功，再等待 B 写入冷却和 C 完成全部探测并清除状态，随后才返回 AUTH。运行 `1a1be02dbb3a44adab6e78da4ea143eb` 在凭据有效断言处失败。本轮验证失败记账、凭据、同步开关和清除结果均满足预期。
- 改测方向复核：`tests/mail_core/test_t097_patrol_account_state.py:746` 保留同世代 TRANSPORT 冷却断言并增加 AUTH 正向路径。先成功后失败仍可结算该世代，凭据和同步开关按故障域分别断言。
- 危险模式扫描：新增用例以事件屏障控制供应商结果，真实巡检服务及 PG Session 执行。断言、PG 门禁条件和线程等待上限均保留。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：复核运行 `7ea512434ba8421da2d984e68678d4cb` 的 51 项全过，0 失败、0 错误、0 跳过。三世代新回归与既有交错、正向路径同轮通过。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立核对双世代与三世代事件顺序、真实数据库后置断言和 JUnit，晚到 AUTH 在新世代写入冷却或清除后仅记录目录失败。
- AC-0002：TICK-VALID，re_verified。核对构建零目录记录、实际探测单目录记录、无租约和当前半开租约的失效与停用断言，同世代先成功再 AUTH 失败仍结算并通过。

coverage = 2 / 2

verdict: PASS
