# Task review t101（reviewer_focus: 测试）

- task：`t101_migration_downgrade_pg_gate`
- spec：`docs/tasks/t101_migration_downgrade_pg_gate/task.md`
- diff_anchor：`2638ab942bc2c40604b0ec08fbae7b21f6a1717c`
- target：`git diff 2638ab942bc2c40604b0ec08fbae7b21f6a1717c`
- round：1
- reviewed_at：2026-11-29T11:50:35+08:00

reviewed_scope: a87369c0a220fc18

## Findings

无。

## 结论

- 改测方向复核：`tests/mail_core/test_migration_validation.py:507` 保留生产盖章函数和原有基线行断言，隔离主动清空版本与真实 `INSERT` 的事务，另加事务退出后共享 head 检查。`tests/mail_core/test_t095_combined_regression.py:213` 先观察已提交补偿任务再删除。监听线程先发布 `idling` 再调用 `_enqueue_catchup`，原测试可能删不到补偿任务，导致轮询因已有任务去重。轮询抑制、入队数与优先级、SSE 及 `/ready` 原断言全部保留。
- 危险模式扫描：无恒真或弱化断言、跳过、独占、替代真实交互、关键逻辑 mock 或放宽超时。新增等待沿用测试原有 5 秒期限，并检查真实 PostgreSQL 中任务对独立会话可见。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：针对相同故障链，核实红灯报告的两条降级、四条就绪失败，以及中间报告的轮询入队竞态。最终定向报告 59 通过，0 失败、0 错误、0 跳过。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对真实插入、事务后 head 校验、原生 Alembic 降级重升和两条 0030 转换断言，对照运行 `759862fb5aba41ae9570c5bdcb19e9fc` 中四条用例均通过。
- AC-0002：TICK-VALID，re_verified。检查同一运行的 JUnit 顺序及状态，迁移用例均先于 t095，四条原失败的用例保留 HTTP 就绪、故障原因或恢复断言并全部通过。

coverage = 2 / 2

verdict: PASS
