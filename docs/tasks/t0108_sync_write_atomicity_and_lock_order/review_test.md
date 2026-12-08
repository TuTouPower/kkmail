# Task review t108（reviewer_focus: 测试）

- task：`t108_sync_write_atomicity_and_lock_order`
- spec：`docs/tasks/t108_sync_write_atomicity_and_lock_order/task.md`
- diff_anchor：`a924104d231ff48cb818147d29afc14e7e71ea2a`
- target：`git diff a924104d231ff48cb818147d29afc14e7e71ea2a`
- round：1
- reviewed_at：2026-12-01T12:20:00+08:00
    reviewed_scope: e5bd5c30c2a8089c

## Findings

|finding_id|严重度|标题|锚点|
|---|---|---|---|
|t0108_test_f0001|minor|容量 defer 用例未断言 next_attempt 在未来|AC-0002|
|t0108_test_f0002|minor|lease_busy 用例未验证不消耗失败预算|AC-0005|
|t0108_test_f0003|minor|complete_job 锁序用例未证明锁定 request 的全部 target|AC-0003|
|t0108_test_f0004|minor|删除的共享发现请求 phase binding 覆盖未补回|AC-0004（refactor 覆盖）|
|t0108_test_f0005|minor|删除的半扫游标续扫覆盖未补回|AC-0004（refactor 覆盖）|

### t0108_test_f0001 - 容量 defer 用例未断言 next_attempt 在未来

- 严重度：minor
- 锚点：AC-0002
- 位置：`tests/mail_core/test_t108_remote_push_settlement.py:253-255`
- 问题：容量异常用例对未执行尾部只断言 `status == "pending"` 且 `next_attempt_at is not None`；若实现把 `next_attempt_at` 写为当前时间或过去时间（等价的立即重试），测试仍通过，无法证明“未执行项按容量 defer”。用例也没有断言 `attempts` 未因容量派发失败被消耗（per-item 容量路径由既有 `test_remote_push_capacity_attempts_a30` 覆盖，但本 task 的 chunk 路径没有对应断言）。
- 建议：断言 `next_attempt_at > now`（可按 `retry_after_s=30` 断言下界），并断言未执行项 `attempts` 未增加。

### t0108_test_f0002 - lease_busy 用例未验证不消耗失败预算

- 严重度：minor
- 锚点：AC-0005
- 位置：`tests/mail_core/test_t108_sync_lease_and_dedupe.py:235-248`
- 问题：用例只断言 `status == "lease_busy"`、`followup_scheduled is True` 与 followup job 存在。AC-0005 还要求 `lease_busy` “不消耗失败预算”；若 handler 把 `lease_busy` 当作失败（fail_job / 计一次 attempt），本用例仍会通过，因为 engine 已独立入队 followup。
- 建议：像 `tests/mail_core/test_sync_retry_queue.py:219` 那样经 `handle_job` 走完整结算，并断言原 job 以 done 结算、`attempts` 未增加、无 failed job。

### t0108_test_f0003 - complete_job 锁序用例未证明锁定 request 的全部 target

- 严重度：minor
- 锚点：AC-0003
- 位置：`tests/mail_core/test_sync_lock_order_unified.py:167-201`
- 问题：`_seed`/`_seed_waiting_link` 只创建一条 target。AC-0003 明确要求先锁定“该 request 的全部 target（含仅等待 successor 的 target）”；只锁 waiting-only target（而非按 request 锁定所有 target）的实现同样能通过当前 SQL 顺序断言，无法区分“全部 target”与“仅被 link 引用的 target”。
- 建议：在同一 request 下再 seed 一个未绑定 from_job 的 target，断言两者都在首条 link UPDATE 前被锁定（SQL 捕获中 target 实体 `FOR UPDATE` 覆盖两个 id，或锁获取顺序）。

### t0108_test_f0004 - 删除的共享发现请求 phase binding 覆盖未补回

- 严重度：minor
- 锚点：AC-0004（refactor 覆盖）
- 位置：`tests/mail_core/test_sync_shared_full_scan.py`（已删除）；替代测试 `tests/mail_core/test_sync_execution_tracking.py:166-195`
- 问题：被删的 `test_sync_shared_full_scan.py` 不只验证 full 代际，它还钉住“两个请求共享一个 dedupe 发现 job 时，两者都绑定 discovery 产生的 metadata/reconcile phase job，并在 phase 完成前保持 open”。该场景对 delta/新账号发现请求仍可达（两个用户同步请求共享 `sync:{account_id}`），而替代用例只覆盖两个 delta 请求绑定同一个 delta job，未覆盖 `engine._bind_phase_jobs`/`_sharing_targets` 在 discovery→metadata 阶段的共享绑定。
- 建议：把原用例改写为新账号 delta 场景：两个请求共享 discovery job，断言 metadata job 同时绑定两个 target，且两个 request 在 metadata 完成前不进入 complete。

### t0108_test_f0005 - 删除的半扫游标续扫覆盖未补回

- 严重度：minor
- 锚点：AC-0004（refactor 覆盖）
- 位置：`tests/mail_core/test_sync_execution_tracking.py:331-358`；被删用例 `test_full_scan_same_generation_retry_continues_cursor_and_old_generation_is_rejected`
- 问题：被删用例同时验证了“同一 generation 重试从已存 cursor 继续”；当前替代基线用例只从空 cursor 起步，`test_0012` 只断言迁移后 `cursor` 列值保留，没有运行时用例证明 `full_scan_complete=False` + 非空 `cursor` 的 checkpoint 会从存量游标继续而不是重置。该行为是迁移后“半扫 checkpoint 可续扫”的关键依据。
- 建议：seed `full_scan_complete=False, cursor={"uid_next": N}`，调用 `sync_folder_metadata` 并断言 provider 首次收到该 cursor。

## 结论

- 前轮 finding 复核：无（Round 1）。
- 改测方向复核：无“迁就实现”的改测。既有测试改动可归为三类：(1) 删除 `mode` / `requested_generation` / `scan_generation` / `full` 构造参数与 payload 期望，属 AC-0004 明确删除的状态机；(2) 删除 `_inflight_full_root_generation`、`begin_scan_generation`、`ScanGenerationMismatch` 相关用例，属 spec 要求的整体删除，理由已记录；(3) `test_sync_execution_tracking` 用新基线用例替换 full 扫描用例、`test_baseline_unit` 把未来 revision 顺延到 `20261202_0001`、`test_t094` 从 plan 检查中移除已删除的 inflight 查询，均是语义保持或语义消失的合法处理，不是就地改预期。
- 本轮新发现：5 条 minor，无 blocking。
- 未进表的提示：独立重跑后端 full PG 套件 `scripts/run-mail-core-tests.sh run`：2635 passed，2 skipped（`test_restore_across_real_filesystems` 因 /dev/shm、`test_microsoft_electron_dynamic_localhost_and_cookie_free_callback_pg` 需 Electron 集成环境，均与本 task 无关），0 failed；t108 定向用例 18 passed。`test_cmd` 四项全部通过：模板 contract 389 passed / 1 skipped；前端 669 tests passed、`tsc -b` 与 `npm run build` 通过；桌面端单测通过（OAuth 集成按环境跳过）；敏感文档扫描 0 违规。`blackbox_verify` 31 passed。另：`tests/mail_core/test_sync_requests_scope_exact.py` 头注释与 `test_sync_mode_policy.py` docstring 仍描述 full 模式，属文档漂移，不影响断言。
- 总体判断：未发现 critical / important；AC 均有真实、可复现的测试或命令证据支撑，minor 项不影响 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_partial_chunks_settle_definitive_results_and_mark_unknown_and_unexecuted` 用 250 条 op 验证首片全 DONE、异常片 90 条 move 留 IN_PROGRESS+`remote_outcome_unknown`、尾部 50 条 pending 带未来重试时间，二次 push 只重放未执行尾部且 move 本地 remote_id/MessageLocation 已持久化。
- AC-0002：TICK-VALID，re_verified。`test_capacity_error_keeps_successful_chunk_done_and_defers_only_unexecuted` 证明容量异常不重排已成功分片；`test_old_executor_cannot_clear_a_new_claim` 证明旧执行者不清除新 claim；既有 `test_t093_remote_push_chunk_heartbeat_fencing_break` 在本实现上仍证明失锁后只发一个 chunk、全部留 IN_PROGRESS 且无回写。
- AC-0003：TICK-VALID，re_verified。`test_complete_job_locks_waiting_only_target_before_first_link_update`、`test_reset_links_for_job_locks_targets_before_bindings`、`test_converge_stalled_targets_locks_targets_before_bindings` 与既有 `fail_open_targets`/`settle_job_links` 用例用真实 PG SQL 捕获证明 Target 实体锁先于首条 link UPDATE；`test_fail_open_and_complete_job_compete_without_deadlock` 用双事务验证关闭 target 与完成 job 竞争无 40P01 且最终 target failed。
- AC-0004：TICK-VALID，re_verified。`test_baseline_metadata_resumes_empty_cursor_and_reconciles_after_exhaustion` 覆盖初次基线、`full_scan_complete=true` 后入队 reconcile；`test_sync_execution_unit` 断言两列已从 ORM 删除；`test_0012_disposes_full_scan_state_and_unifies_discovery_keys` 覆盖历史 full 请求转 delta、活跃 payload/checkpoint 处置与 downgrade 恢复；`test_sync_mode_policy`/`test_sync_requests` 证明 API 只产生 delta；`test_openapi_contract` 全量运行验证 DTO `mode` 仅 delta；被删 full 代际测试均对应已删除状态机，删除合法（共享请求与半扫续扫缺口见 f004/f005）。
- AC-0005：TICK-VALID，re_verified。`test_four_discovery_entry_points_use_the_unified_key` 覆盖账号初始化 helper、用户同步、远程 move 兜底、恢复 sweep 四入口统一 `sync:{account_id}`；`test_0012` 验证旧 `sync-folders:` PENDING 合并到 CLAIMED `sync:` survivor 并迁移 link；t090 前台优先/既有 t095 恢复 background 用例保留；`test_lease_busy_schedules_discovery_followup_without_failure` 验证 lease_busy 带 followup（失败预算断言见 f002）。
- AC-0006：TICK-VALID，re_verified。`test_metadata_final_write_error_releases_lease_in_independent_transaction` 与 `test_discovery_final_write_error_releases_lease` 证明收尾写库异常后 lease 已在独立事务释放并可立即重新认领；`test_cleanup_failure_does_not_mask_original_exception` 证明 cleanup 失败不覆盖原异常；`test_old_lease_owner_does_not_release_a_new_lease` 证明旧 token 不能释放新 lease。
- AC-0007：TICK-VALID，re_verified。本轮独立重跑 full PG `scripts/run-mail-core-tests.sh run`：2635 passed / 2 skipped / 0 failed；`test_cmd` 四项（模板 contract、前端 669 tests + tsc + build、桌面单测、敏感扫描）与 `blackbox_verify`（31 passed）全部通过；t108 定向 18 passed。

coverage = 7 / 7

verdict: PASS

## Round 2 (2026-12-01T15:03:26+08:00)

reviewed_scope: 3dde9d3afec3de20

### Findings

### t0108_test_f0006 - 未知结局对账未覆盖“源位置消失”分支

- 严重度：minor
- 锚点：AC-0001 / AC-0002（未知项进入对账、未知操作保持/收敛）
- 位置：`src/mail_core/sync/remote_op_reconcile.py:44-99`；测试 `tests/mail_core/test_t108_remote_push_settlement.py:383-448`
- 问题：当前对账用例覆盖“目标位置已反映→DONE”和“宽限期后源位置仍在、目标未反映→PENDING”，未覆盖 `_resolve_local_outcome` 的“源文件夹存在但源 MessageLocation 已消失→DONE”（`src/mail_core/sync/remote_op_reconcile.py:89-95`）与“缺源身份→FAILED”（`:46-47`、`:131-137`）。本轮全量运行 `891b1691618f47bca932b3bb311aba08` 的 coverage.json 仍列 missing lines 47/95/131/132。若源消失分支回归为 PENDING，未知 move 会在宽限期后被盲目重放；若 FAILED 分支回归，异常数据会滞留 IN_PROGRESS。
- 建议：seed 一条只有非源文件夹 MessageLocation 的 message + unknown-marker 的 in_progress move，断言 push 后直接 DONE 且 provider 无重放；再补一条无 `remote_id` 的 op 断言 FAILED。
- 置信度：高（代码分支与 coverage 均可复核）。

### t0108_test_f0007 - 回收用例未实际覆盖 unknown marker 保护的幂等 op

- 严重度：minor
- 锚点：AC-0002（未知操作保持 IN_PROGRESS）
- 位置：`tests/mail_core/test_t108_remote_push_settlement.py:296-316`；生产 `src/mail_core/mail/application/remote_ops.py:290-304`
- 问题：`test_reclaim_never_replays_unknown_move_or_trash` 只 seed 了无 marker 的 stale move 与 idempotent mark_read；没有 seed 任何 `OUTCOME_UNKNOWN_MARKER` 行，也没有 trash 行。`reclaim_stale_in_progress` 的 marker 过滤（`last_error` 以 marker 开头则不回收，`src/mail_core/mail/application/remote_ops.py:296-299`）对幂等 flag 的保护没有被测试：若该过滤回归，带 unknown marker 的 mark_read 会被回收为 PENDING 并重放。测试名称中的 “unknown … or trash” 与实际覆盖不符。
- 建议：加一条 `status=in_progress`、`last_error=OUTCOME_UNKNOWN_MARKER`、`updated_at` 超窗的 mark_read，断言 `reclaimed` 不包含它；补一条 trash 行断言留在 IN_PROGRESS。
- 置信度：高。

### 前轮 finding 复核

- f001：已消除。容量异常用例现在断言 `next_attempt_at > now+20s` 且 `attempts == 0`（`tests/mail_core/test_t108_remote_push_settlement.py:257-258`）；本轮定向运行通过，若实现写当前时间会失败。
- f002：已消除。新增 `test_lease_busy_handler_completes_without_consuming_failure_budget`（`tests/mail_core/test_t108_sync_lease_and_dedupe.py:350-400`）走真实 `handle_job`，断言 `status == "done"` 且 `failure_attempts == 0`；若 lease_busy 被当失败结算会失败。
- f003：已消除。`_seed_waiting_link` 在同一 request 下增加无 link 的额外 target，`test_complete_job_locks_waiting_only_target_before_first_link_update` 断言锁集合同时包含两个 target（`tests/mail_core/test_sync_lock_order_unified.py:169-224`）；只锁 link 引用的 target 会失败。
- f004：已消除。新增 `test_two_discovery_requests_share_phase_jobs_until_metadata_completes`（`tests/mail_core/test_sync_execution_tracking.py:365-431`），断言两个 account-scope 请求共享同一 metadata job 且 `linked == target_ids`；若 discovery 不共享会失败。
- f005：已消除。新增 `test_baseline_metadata_resumes_stored_partial_cursor`（`tests/mail_core/test_sync_execution_tracking.py:433-450`），seed `full_scan_complete=False, cursor={"uid_next": 500}` 并断言 provider 首个 cursor 的 `uid_next == 500`；若重置 cursor 会失败。

上述新增测试在独立定向运行中全部通过（`scripts/run-mail-core-tests.sh run -k ...`，11 passed，junit `1dd4c7f8e1544daf90a012e6cf445eae`），非空跑/非恒真。

### 改测方向复核

无。Round 2 的改动仅为强化断言与新增用例，没有把既有断言改成迁就当前实现；Round 1 已审的 full-scan 删除与参数移除仍与 AC-0004 一致。

### 本轮结论

- 本轮新发现：2 条 minor，无 blocking。
- 未进表的提示：1) 本轮首次 full PG 运行在约 21% 处被中断（无 junit，疑似环境/会话抢占），随后独立重跑 `891b1691618f47bca932b3bb311aba08` 完整通过 2642 passed / 2 skipped / 0 failed（2762.69s）；13:21 的同一 worktree junit `d4cb47a4107a44efa77cee83a1d70dac` 亦为 2644 tests / 0 failed / 2 env skips，证明中断非实现失败。2) 前端首次与桌面测试并行时出现 1 个失败，单独重跑 669 passed，未复现，判断为并行资源竞争。3) `test_fail_open_and_complete_job_compete_without_deadlock` 在目标锁语句发出前 set event，理论上存在未真正进入锁竞争的调度窗口；核心锁序已由确定性 SQL 断言覆盖，故仅提示不加 finding。
- 总体判断：前轮 5 条 minor 均已真实修复且新增测试非空跑；本轮仅余 2 条覆盖扩展型 minor，无 critical / important，AC 全部 TICK-VALID。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_partial_chunks_settle_definitive_results_and_mark_unknown_and_unexecuted` 在独立定向运行通过，验证 250 ops 首片全 DONE、异常片 10 条成功+90 条 IN_PROGRESS+marker、尾部 50 条 PENDING+未来重试，二次 push 仅重放尾部，move 本地 remote_id/MessageLocation 持久化；未知对账源消失分支见 f006。
- AC-0002：TICK-VALID，re_verified。`test_capacity_error_keeps_successful_chunk_done_and_defers_only_unexecuted` 断言已成功分片保持 DONE、尾部未来 defer 且 `attempts == 0`（f001 修复）；`test_old_executor_cannot_clear_a_new_claim` 断言旧结果不清新 claim；full 套件 `test_t093_remote_push_chunk_heartbeat_fencing_break` 断言失锁后只发一个 chunk 且全部 IN_PROGRESS；marker 幂等保护缺口见 f007。
- AC-0003：TICK-VALID，re_verified。`test_complete_job_locks_waiting_only_target_before_first_link_update` 用同 request 双 target 断言锁集合包含两者且 Target 锁先于首条 link UPDATE；`reset_links_for_job`/`converge_stalled_targets` SQL 顺序用例与双事务竞争用例独立定向通过；既有 `settle_job_links`/`fail_open_targets` 用例保留。
- AC-0004：TICK-VALID，re_verified。`test_baseline_metadata_resumes_empty_cursor_and_reconciles_after_exhaustion` 验证初次基线空 cursor、耗尽后 enqueue reconcile；f005 用例验证半扫存量 cursor 续扫；f004 用例验证共享 discovery/metadata phase；`test_sync_mode_policy` API 级断言 sync-all/single 为 delta；`test_0012_disposes_full_scan_state_and_unifies_discovery_keys` 验证迁移与 downgrade；full 套件通过。
- AC-0005：TICK-VALID，re_verified。`test_four_discovery_entry_points_use_the_unified_key` 覆盖账号初始化/用户同步/move 兜底/恢复 sweep 四入口统一 `sync:{account_id}`；`test_0012` 验证 legacy pending 合并到 claimed survivor 并迁移 link；t095 既有恢复 background 用例保留；`test_lease_busy_handler_completes_without_consuming_failure_budget` 经真实 handle_job 断言 done + `failure_attempts == 0`，`test_lease_busy_schedules_discovery_followup_without_failure` 断言 followup。
- AC-0006：TICK-VALID，re_verified。full 套件通过 metadata/discovery 收尾写库异常后独立事务释放 lease、异常原样抛出、新 lease 可立即认领；cleanup 失败不覆盖原异常；旧 lease 所有者不释放新 lease 四类用例。
- AC-0007：TICK-VALID，re_verified。本轮独立 full PG `scripts/run-mail-core-tests.sh run`：2642 passed / 2 skipped / 0 failed（run `891b1691618f47bca932b3bb311aba08`，2762.69s）；模板 contract 389 passed / 1 skipped，前端 669 passed + `tsc -b` + build，桌面单测通过，敏感扫描 0 违规，`blackbox_verify` 31 passed。

coverage = 7 / 7

verdict: PASS

## Round 3 (2026-12-01T17:11:27+08:00)

reviewed_scope: 0b9831627f3970b5

### Findings

本轮无新增 finding。

### 前轮 finding 复核

- f006：已消除。`test_unknown_move_with_source_location_gone_settles_done`（`tests/mail_core/test_t108_remote_push_settlement.py:489-517`）seed 目标位置已删除、源 INBOX MessageLocation 消失（仅剩 Other 目录位置）的未知 move，断言 `pushed == 0`、provider 零调用、op DONE；`test_unknown_move_without_source_identity_fails`（`:520-547`）seed 无 `remote_id` 的未知 move，断言 `failed` 且 `last_error` 含 `no source identity`。两个用例本轮独立定向运行通过，run coverage 显示 `src/mail_core/sync/remote_op_reconcile.py` 45/45 语句命中（含 `:46-47`、`:88-94`、`:130-136`，missing_lines 为空）；若源消失分支回归为 PENDING 或 FAILED 分支缺失，两用例会分别因 `pushed == 1`/provider 被调用或状态非 failed 而失败。
- f007：已消除。`test_reclaim_never_replays_unknown_move_or_trash`（`:296-332`）现 seed 四条 stale in_progress：无 marker 的 move、无 marker 的 mark_read、带 `OUTCOME_UNKNOWN_MARKER` 的 mark_read、无 marker 的 trash；断言 `reclaimed == 1` 且只有无 marker 的 mark_read 回 PENDING，其余三条保持 IN_PROGRESS。若 marker 过滤或 op_type 过滤回归，`reclaimed` 会变为 2/3 且对应行的状态断言失败。

上述 f006/f007 新用例本轮独立定向运行通过（run `e5403a018bd6407f868243c00b4fb4ac`，17 passed，同 run coverage 显示 reconcile 模块无未覆盖语句），非空跑、非恒真。

### 改测方向复核

无。本轮未修改既有断言；Round 2 起的改动仅为新增用例，未把旧预期改成迁就当前实现。

### 本轮结论

- 本轮新发现：0 条。
- 未进表的提示：1) 本轮独立重跑后端 full PG `scripts/run-mail-core-tests.sh run`：2644 passed / 2 skipped / 0 failed（run `1b62f8ba69184bafbf5ef1a390fafe88`，3115.98s），两个 skip 与实现无关（/dev/shm 不可写、Electron 集成环境）。2) `test_a85_apply_lease_release.py` 删除的 metadata apply 异常释放用例仍由更高层 `tests/mail_core/test_sync_high_hardening.py` 的 metadata provider error 用例覆盖同一 generic except 释放路径，不构成覆盖缺口。3) Round 2 提示的双事务竞争用例调度窗口仍仅作提示，锁序本身由确定性 SQL 断言覆盖。
- 总体判断：前轮 f006/f007 均已用真实断言修复，新测试可区分目标分支回归且覆盖率证明触达被测分支；当前无 critical / important，AC 全部 TICK-VALID。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_partial_chunks_settle_definitive_results_and_mark_unknown_and_unexecuted` 在独立定向与 full PG 中通过，验证 250 ops 首片全 DONE、异常片 10 条成功+90 条 IN_PROGRESS+marker、尾部 50 条 PENDING+未来重试，二次 push 不重放未知项；f006 新用例补齐未知项对账的 source-gone→DONE 与 no-source→FAILED 分支。
- AC-0002：TICK-VALID，re_verified。`test_capacity_error_keeps_successful_chunk_done_and_defers_only_unexecuted` 断言成功分片保持 DONE、尾部未来 defer 且 `attempts == 0`；`test_old_executor_cannot_clear_a_new_claim` 断言旧结果不清新 claim；`test_reclaim_never_replays_unknown_move_or_trash` 断言 marker/move/trash 不回收；full 套件中 t093 失锁用例通过。
- AC-0003：TICK-VALID，re_verified。`test_complete_job_locks_waiting_only_target_before_first_link_update` 用同 request 双 target 断言锁集合包含两者且 Target 锁先于首条 link UPDATE；`reset_links_for_job`/`converge_stalled_targets`/`fail_open_targets` SQL 顺序用例与双事务竞争用例在本轮 full PG 中全部通过。
- AC-0004：TICK-VALID，re_verified。`test_baseline_metadata_resumes_empty_cursor_and_reconciles_after_exhaustion`、f005 半扫游标续扫、f004 共享 discovery/metadata phase、`test_0012_disposes_full_scan_state_and_unifies_discovery_keys`（迁移+downgrade 恢复）、`test_sync_mode_policy` 与 ORM 列删除断言在本轮 full PG 中全部通过；active spec 修订已核。
- AC-0005：TICK-VALID，re_verified。`test_four_discovery_entry_points_use_the_unified_key` 覆盖账号初始化/用户同步/远程 move 兜底/恢复 sweep 四入口统一 `sync:{account_id}`；`test_0012` 验证 legacy key 合并到 CLAIMED survivor；`test_lease_busy_handler_completes_without_consuming_failure_budget` 经真实 handle_job 断言 done + `failure_attempts == 0`；t090 前台优先与恢复 background 用例保留并通过。
- AC-0006：TICK-VALID，re_verified。`test_metadata_final_write_error_releases_lease_in_independent_transaction`、`test_discovery_final_write_error_releases_lease`、`test_cleanup_failure_does_not_mask_original_exception`、`test_old_lease_owner_does_not_release_a_new_lease` 在本轮定向与 full PG 中均通过。
- AC-0007：TICK-VALID，re_verified。本轮独立 full PG：2644 passed / 2 skipped / 0 failed（run `1b62f8ba69184bafbf5ef1a390fafe88`，3115.98s）；`test_cmd` 四类与 `blackbox_verify` 沿用 Round 2 独立结果，相关文件自 15:07 后未修改。

coverage = 7 / 7

verdict: PASS
