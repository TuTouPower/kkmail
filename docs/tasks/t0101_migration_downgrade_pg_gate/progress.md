---
tid: "t0101"
slug: "migration_downgrade_pg_gate"
title: "隔离迁移回归测试并恢复 PG 门禁"
kind: "entry"
created_at: "2026-11-29T11:41:03+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0101_migration_downgrade_pg_gate"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2638ab942bc2c40604b0ec08fbae7b21f6a1717c"
spec_source_sha: "2638ab942bc2c40604b0ec08fbae7b21f6a1717c"
depends_on: ""
conflicts_with: ""
spec: ""
note: "来源 p106-p109；先验证降级与 t095 /ready 的同轮回归"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 正式 PG 同轮红灯（运行 `9f0ae203085e4a8ca18905be33f6be12`）：11 通过、6 失败，完整复现 p109。盖章用例提交了 0001 版本而保留 head 表结构，后续降级跳过 0009，`/ready` 也读到错误版本。
- 盖章真实插入改为在一个最终回滚的事务内验证，再从新连接确认共享 revision 仍在 head。原降级、迁移回滚、序列化和就绪断言维持原语义。
- 首次组合回归（运行 `d3d69e5d86964ea09cbe73ade62ed2e8`）：58 通过，t095 组合独失败于轮询入队数。IDLE 状态先于异步补偿提交可见，旧测试可能在提交前删除空集。现在先等补偿任务真实提交，仍严格断言禁轮询、回退入队和就绪恢复。
- `scripts/run-mail-core-tests.sh run -k "test_migration_validation or test_t095"` 59 通过（运行 `759862fb5aba41ae9570c5bdcb19e9fc`）。UI 黑盒 26 通过，敏感文档扫描 0 违规。
- specs_index: not_applicable: 迁移盖章和 IDLE 回归夹具隔离修复，产品行为与长期需求契约无变更。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-29T11:50:57+08:00)

Round 1 零 finding。代码、测试复审均 PASS，各自独立验证 2/2 AC。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：正式 PG 全量 2453 通过、0 失败、2 环境条件跳过（运行 `df96a34f01db47e2b0916c755f55d261`，退出码 0）；迁移与 t095 定向 59 通过、原六条失败均通过。
- 黑盒：`npm --prefix src/frontend run test:e2e` 26 通过；正式 PG 组合用例真实请求 `/ready`，覆盖故障原因和恢复。
- review：第 1 轮代码、测试复审均 PASS、零 finding，范围指纹 `a87369c0a220fc18`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 盖章验证事务回滚保留共享 head，恢复原生降级与 t095 就绪验证。IDLE 组合用例使用数据库中已提交的补偿任务作为同步点。p106-p109 由 t102 链尾以最终门禁证据闭环。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
