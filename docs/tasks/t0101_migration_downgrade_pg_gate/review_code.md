# Task review t101（reviewer_focus: 代码）

- task：`t101_migration_downgrade_pg_gate`
- spec：`docs/tasks/t101_migration_downgrade_pg_gate/task.md`
- diff_anchor：`2638ab942bc2c40604b0ec08fbae7b21f6a1717c`
- target：`git diff 2638ab942bc2c40604b0ec08fbae7b21f6a1717c`
- round：1
- reviewed_at：2026-11-29T11:50:19+08:00

reviewed_scope: a87369c0a220fc18

## Findings

无。

## 结论

- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：盖章测试把真实写入约束在同一个连接事务内，连接关闭后回滚版本变更。IDLE 组合用例用已提交的补偿任务作同步点，再沿原断言验证轮询接管与就绪恢复。已核对正确性、安全、公共契约、资源、可维护性、异常清理和文档一致性，改动限于测试隔离和相关说明。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立核对 `tests/mail_core/test_migration_validation.py:507` 与 `src/mail_core/db/baseline.py:777`，删除、生产 INSERT 和读取使用同一连接，关闭后从独立检出连接确认 head。正式 PG 运行 `759862fb5aba41ae9570c5bdcb19e9fc` 的 JUnit 中盖章、head/base/head、schema 比对和两条 0030 转换均 PASS，转换用例仍以原生迁移和真实事务执行，并由 `_pg_restore_head` 恢复 head。
- AC-0002：TICK-VALID，re_verified。独立检查同一正式 PG JUnit 按顺序记录迁移用例和原失败的四条 t095 用例，汇总 59 通过、0 失败、0 跳过。`tests/mail_core/test_t095_combined_regression.py:214` 等待独立事务提交的补偿任务，`/ready` 的故障原因、恢复 200 和运行时断言维持原语义。

coverage = 2 / 2

verdict: PASS
