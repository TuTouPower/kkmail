---
tid: "t0108"
slug: "sync_write_atomicity_and_lock_order"
title: "同步写路径原子性、锁序与 full-scan 状态机收口"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0108_sync_write_atomicity_and_lock_order"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a924104d231ff48cb818147d29afc14e7e71ea2a"
spec_source_sha: "a924104d231ff48cb818147d29afc14e7e71ea2a"
depends_on: "t0110"
conflicts_with: "t0107,t0109"
spec: "mail_sync_and_storage"
note: "来源：2026-11-30 十天累计改动审阅；分片异常覆盖前序成功、complete_job 锁序、无入口 full-scan 状态机与收尾租约泄漏"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t108 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t108 与 t109、t107 登记冲突；与 t107 的 front/background 合并语义按 t090 前台优先在 AC-005 验收。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径；旧测试处理遵循 AGENTS.md。
- 108-01：采纳。区分“有逐项结果/已发出但结果未知/明确未执行”，容量异常不得重排已完成分片，未知 move/trash 不盲目重放。
- 108-02：采纳。失锁后停止发送，未知操作保持 IN_PROGRESS 对账，未执行项安全转 PENDING，旧执行者不得回写或清除新 claim。
- 108-03：采纳。waiting-only target 也必须在首条 link UPDATE 前锁定，并补关闭 target 与完成 job 的双事务竞争。
- 108-04：采纳。只删除无 HTTP/应用入口的 full 请求与代际状态机；保留初次基线、游标失效重建、full_scan_complete 与 reconcile 门禁；迁移与 downgrade 提供历史数据处置。
- 108-05：采纳。覆盖四类入口、旧键在途 job、t090 前台优先；lease 在独立事务释放，cleanup 不覆盖原异常。
- 未采纳项：无。

### 实施笔记（2026-12-01）

- 锁序：抽取 `sync.execution.lock_request_target_sets` 作为唯一 request target 锁定原语；`settle_job_links`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job`、`mark_links_running` 全部复用它。`migrate_waiting_links` 在首条 link UPDATE 前调用 `lock_job_targets`，`complete_job` 的 waiting-only successor 因此不再先写 link。新增双事务“关闭 target vs 完成 job”竞争用例。
- 远程推送：按 provider 逐项结果结算；容量异常视为派发前控制失败，整批未执行项 defer；非容量批量异常把 move/trash 留在 IN_PROGRESS 并写 `remote_outcome_unknown` 标记，幂等 flag 写按原 retry/backoff 结算，后续未执行分片回 PENDING。`reclaim_stale_in_progress` 不再重放带未知标记的行或 move/trash；失锁立即停止发送且不写回；CAS 以 claimed attempts 区分“新 claim”与本执行自身的 desired 变更，旧执行者不清理新 claim。
- 新增 `sync.remote_op_reconcile.reconcile_unknown_remote_operations`：在推送租约内、宽限期后按本地权威同步状态消费 `remote_outcome_unknown` 与滞留 move/trash（已反映→DONE，未变化→PENDING 重试），并由 push followup 调度对账；p119 闭环为 resolved（fix_ref t108）。
- 租约：`sync_account_folders` / `sync_folder_metadata` 收尾写库块由 `_lease_release_on_error` 包裹，异常先回滚本事务，再在独立 Session 释放当前 lease；cleanup 仅告警不覆盖原异常，旧 token 无法释放新 lease。`sync_account_folders` 的 `lease_busy` 入队 followup。
- 发现键：用户同步、账号初始化、恢复 sweep、远程 move 兜底统一 `sync:{account_id}`；迁移 `20261201_0012` 合并存量 `sync-folders:` 活跃 job。
- full-scan：删除 `mode="full"` 创建路径、`requested_generation`、`scan_generation` 与全部代际校验；保留初次基线、游标失效重建、`full_scan_complete` 与耗尽后 reconcile。迁移将历史 full 请求改为 delta、剥离活跃/后继 payload 的 `full`/`scan_generation`、保留 checkpoint 游标与基线状态；downgrade 恢复两列（target 代际重新生成，checkpoint 代际为 NULL）。
- 旧测试处置（语义已失效，整体删除并注明理由）：`test_sync_full_scan_metadata_reuse.py`、`test_sync_shared_full_scan.py`、`test_sync_checkpoint_generation_order.py`、`test_checkpoint_generation_query_r4adopt_p29.py`、`test_r4adopt_p28_a84.py` 验证的都是已删除的 full 代际复用/排序/查询；`test_a85_apply_lease_release.py` 的 ScanGenerationMismatch 用例随异常删除。其余旧测试仅移除已删除列/参数，或在 `test_sync_execution_tracking.py` 用“初次基线从空游标开始且耗尽后才 reconcile”重写 full 基线场景。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T12:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0108_code_f0001|important|已修|新增推送租约内、宽限期后的本地状态对账消费者|src/mail_core/sync/remote_op_reconcile.py|
|t0108_code_f0002|important|已修|provider 构建非容量失败先结算全部 claim 为未执行再抛出|src/mail_core/sync/remote_push.py|
|t0108_code_f0003|minor|已修|删除未使用导入|src/mail_core/mail/application/sync_requests.py|
|t0108_code_f0004|minor|已修|metadata 异常 defer 写块同样包裹 lease 释放保护|src/mail_core/sync/engine.py|
|t0108_test_f0001|minor|已修|容量 defer 用例断言未来重试与 attempts 未增长|tests/mail_core/test_t108_remote_push_settlement.py|
|t0108_test_f0002|minor|已修|lease_busy 经 handler 结算并断言 done/零失败预算|tests/mail_core/test_t108_sync_lease_and_dedupe.py|
|t0108_test_f0003|minor|已修|complete_job 用例同 request 双 target 并断言全部锁定|tests/mail_core/test_sync_lock_order_unified.py|
|t0108_test_f0004|minor|已修|补两个发现请求共享 metadata phase binding 用例|tests/mail_core/test_sync_execution_tracking.py|
|t0108_test_f0005|minor|已修|补半扫 checkpoint 从存量游标续扫用例|tests/mail_core/test_sync_execution_tracking.py|

### Round 2 (2026-12-01T15:03:26+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0108_code_f0005|minor|已修|删除不可达的消息身份复查分支|src/mail_core/sync/remote_op_reconcile.py|
|t0108_test_f0006|minor|已修|补源位置消失→DONE 与缺源身份→FAILED 对账用例|tests/mail_core/test_t108_remote_push_settlement.py|
|t0108_test_f0007|minor|已修|补带 marker 的幂等 flag 与 trash 不回收断言|tests/mail_core/test_t108_remote_push_settlement.py|

### Round 3 (2026-12-01T16:10:00+08:00)

Round 3 零 finding。code/test 双轴 PASS，`task.py review-status` overall=PASS、review_scope=ok、ac_review=ok。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run` 全量 PG 2644 passed / 2 skipped（环境跳过）/ 0 failed（run `2bfdd6a1d53f4adc86ad32d2d0b7f8b8`）；`test_cmd` 模板 389 passed/1 skipped、前端 669 passed + `tsc -b` + build、桌面单测通过、敏感扫描 0 违规
- 黑盒：`npm --prefix src/frontend run test:e2e` 31 passed
- review：Round 1 code FAIL（2 important）与 Round 2 的 3 minor 均已修复；Round 3 双轴 PASS（code/test，零 finding，reviewed_scope 0b9831627f3970b5）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 远程推送按逐项结果结算，未知 move/trash 经本地状态宽限对账消费，容量/失锁/新 claim 语义符合 AC-001/002。
- Target→Link 单一锁原语覆盖全部结算/回收入口，双事务竞争无死锁（AC-003）。
- 删除不可达 full-scan 代际状态机与列，迁移处置历史 full 请求/活跃 payload/checkpoint 并验证 downgrade（AC-004）。
- 四类发现入口统一 `sync:{account_id}`，迁移合并旧键；lease_busy followup 不消耗失败预算（AC-005）。
- 收尾写库异常在独立事务释放 lease，cleanup 失败不掩盖原异常（AC-006）。
- 全量 PG：2644 passed / 2 skipped / 0 failed（run `2bfdd6a1d53f4adc86ad32d2d0b7f8b8`）；test_cmd 与 blackbox 全过（AC-007）。遗留只列引用：无。

### 长期文档闭环

- specs_index: `docs/specs/mail_sync_and_storage.md` front matter `tasks` 已登记 t108，基线/重建语义已同步修订。
- blueprint：`architecture.md` 更新同步请求模型与 t108 权威；`testing.md` 增加 t108 门禁行并更新 0012 迁移链；新增 `decisions/20261201_sync_settlement_and_lock_authority.md`。
- spike：无（未知契约清单为“无”，无正式 spike）。
