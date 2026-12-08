# Task review t108（reviewer_focus: 代码）

- task：`t108_sync_write_atomicity_and_lock_order`
- spec：`docs/tasks/t108_sync_write_atomicity_and_lock_order/task.md`
- diff_anchor：`a924104d231ff48cb818147d29afc14e7e71ea2a`
- target：`git diff a924104d231ff48cb818147d29afc14e7e71ea2a`
- round：1
- reviewed_at：2026-12-01T11:35:40+08:00

reviewed_scope: e5bd5c30c2a8089c

## Findings

### t0108_code_f0001 - AC-0001 的“未知项进入对账”没有消费方，move/trash 永久滞留 IN_PROGRESS

- 严重度：important
- 锚点：AC-0001（“未知项不盲目重放并进入对账”未实现）
- 位置：`src/mail_core/sync/remote_push.py:626-634`、`src/mail_core/mail/application/remote_ops.py:271-300`、`docs/pending/p119_remote_operation_outcome_reconciliation.md`
- 问题：`_settle_claimed_item` 对 `unknown_ids` 只调用 `mark_outcome_unknown` 把行保持在 `in_progress` 并写 `remote_outcome_unknown` 标记；`reclaim_stale_in_progress` 显式排除带标记行和全部 move/trash；全仓没有任何执行器读取该标记（grep 仅命中该回收过滤器与 t108 测试）。新登记的 p119 也自述“仓库尚无对账器消费这些行，它们会一直停留到人工处理”。可复现路径：200+ 条 move/trash 推送，第二分片 provider 在连接阶段抛非容量异常，当批 move 被标 unknown、后续分片 defer；后续 push 不再选中 unknown 行，回收器（15 分钟）也跳过 move/trash，远端可能已 move 而本地 `message_locations` 永久不再推进。fencing 丢失时连已完成分片的确定成功结果也因“不回写”被丢弃，同样只能等待不存在的对账器。现有测试只断言标记存在与“第二次不重放”，没有对账结算动作。
- 建议：实现最小对账消费者（扫描 `remote_outcome_unknown` 与无标记的 IN_PROGRESS move/trash，按远端可观测状态结算 DONE 或回 PENDING），或把未知行落为可执行的 `remote_operation_reconcile` 工作项并由 worker 处理，补对账测试后再打勾 AC-0001。

### t0108_code_f0002 - provider 构建的非容量异常使已 claim 的 move/trash 永久滞留

- 严重度：important
- 锚点：可观测行为缺陷（与 AC-0002“未执行项在安全条件下回到 PENDING”同源）
- 位置：`src/mail_core/sync/remote_push.py:795-799`、`src/mail_core/mail/application/remote_ops.py:290-300`
- 问题：`_claim_ops_in_progress` 先把全部 work 标为 `in_progress`（attempts +1）并提交；随后 `build_provider` 抛非 `CAPACITY_ERRORS` 异常（凭据缺失、配置错误等）时，代码只释放 lease 后原样抛出，没有把任何 item 结算为“明确未执行”。改动前的 `reclaim_stale_in_progress` 会在 15 分钟后回收全部 IN_PROGRESS，本次改为只回收幂等 flag，move/trash 永不回收。结果是一次 provider 构建失败（或进程在 claim 提交后、派发开始前崩溃）就让这些 move/trash 永久停留在 IN_PROGRESS，后续 push 的 PENDING 查询与回收器都不再选中它们。复现：存在 pending move op → `build_provider` raise ValueError → 该 op 为 `in_progress`；15 分钟后执行 `reclaim_stale_in_progress` 仍为 `in_progress`。
- 建议：在非容量 `build_provider` 失败分支用 `_settle_push_results` / `_defer_unexecuted` 把 `valid_items` 结算为未执行并回 PENDING（保留 retry_after）后再抛出或返回错误状态；若要覆盖 claim 后崩溃，需在派发前落“已派发/未派发”状态，让回收器能安全区分。

### t0108_code_f0003 - 删除 full-scan 逻辑后遗留未使用导入

- 严重度：minor
- 锚点：死代码
- 位置：`src/mail_core/mail/application/sync_requests.py:26`、`:32`、`:33`
- 问题：删除 `_payload_root_generation` / `_inflight_full_root_generation` 后，`WorkerJob`、`active_dedupe_job_predicates`、`active_job_status_predicate` 在文件中已无任何引用（仅剩导入行）。`func` 是改动前就存在的未用导入，不归入本 task。
- 建议：移除这三个导入；可顺带清理 `func`。

### t0108_code_f0004 - sync_folder_metadata 的异常 defer 写块缺少 lease 异常保护

- 严重度：minor
- 锚点：行为缺陷（AC-0006 主收尾块已覆盖，同类残留分支）
- 位置：`src/mail_core/sync/engine.py:646-720`（cursor_invalid / capacity / rate_limited 的 enqueue+release 写块），对比 `src/mail_core/sync/engine.py:727-729`
- 问题：`_lease_release_on_error` 只包裹成功/耗尽路径的收尾块；上述三个 `except` 分支在各自 `with Session()` 内先 `enqueue_job` 再释放 lease。若 `enqueue_job` 因 DB 瞬态错误抛出，lease 不会被释放（cursor_invalid 分支仅捕获 `FencingMismatch`），只能等 TTL 到期，违反 AC-0006 的“异常释放 lease 后原样抛出”语义。触发需要错误处理期间再次发生 DB 故障，风险低于主收尾块，故记 minor，但当前无测试覆盖。
- 建议：用 `_lease_release_on_error` 包裹这三个写块，或在其中用 try/finally 调 `_release_lease_after_failed_write`。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 本轮新发现：4 条（critical 0 / important 2 / minor 2）。
- 未进表的提示：
    - 文件过大：`src/mail_core/sync/remote_push.py` 859 行（基线 657，本 task 净 +202，达到实现源码 ≥800 的重要阈值）；`src/mail_core/sync/engine.py` 820 行（净 +4）处于阈值边缘。按降级规则不入 finding，建议后续把 `_ChunkOutcome` 分类/结算拆分。
    - 复杂度：手算 `_settle_claimed_item` 约 9，其余新增函数 \<10，无 ≥10 提示。
    - 范围外观察：幂等 op 类型策略在 `src/mail_core/mail/application/remote_ops.py:24` 与 `src/mail_core/sync/remote_push.py:282-284` 双处定义，当前可达 op_type 一致，但新增别名时存在分叉风险；`tests/mail_core/test_a85_apply_lease_release.py:4` 的 docstring 仍提已删除的 `ScanGenerationMismatch`（测试轴可清理）。
- 总体判断：AC-0001 的“未知项进入对账”只有滞留状态、没有对账消费方，且 provider 构建的非容量异常会把已 claim 的 move/trash 永久留在 IN_PROGRESS；两项 important 未解决，判 FAIL。
- 系统性 follow-up：对账器缺口已由 `p119_remote_operation_outcome_reconciliation` 登记；本 task 的 AC-0001 仍要求对账行为，p119 不能替代打勾依据。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`remote_push.py:626-634` 只写 `remote_outcome_unknown` 并停留 IN_PROGRESS，`remote_ops.py:271-300` 的回收器排除这些行，全仓无对账消费方（grep 仅命中过滤器与 t108 测试），p119 明示“会一直停留到人工处理”；AC 的“进入对账”未实现。
- AC-0002：TICK-VALID，re_verified。`_chunk_failure_outcome` 容量分支只 defer 未执行项并保留 `results_map` 已完成项；fencing 丢失 `_settle_push_results` 直接返回不写回；`_claim_still_current` 用 claimed attempts 拒绝旧执行者；`test_capacity_error_keeps_successful_chunk_done_and_defers_only_unexecuted`、`test_old_executor_cannot_clear_a_new_claim` 与既有 t093 fencing 用例通过。
- AC-0003：TICK-VALID，re_verified。`lock_request_target_sets` 为唯一 target 锁原语；`migrate_waiting_links` 在首条 link UPDATE 前调用 `lock_job_targets`，`settle_job_links`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job`、`mark_links_running` 均先锁 target 再锁 link；`test_complete_job_locks_waiting_only_target_before_first_link_update` 与 `test_fail_open_and_complete_job_compete_without_deadlock` 在门禁运行中通过。
- AC-0004：TICK-VALID，re_verified。`api/accounts.py:335,362` 不再传 mode，`sync_requests.py:322` 固定 `mode="delta"`；运行时无 `full` / `scan_generation` / `requested_generation` 引用，模型列已删；迁移 `20261201_0012` 转换历史 full 请求、剥离活跃/后继 payload、保留 checkpoint 并恢复 downgrade 两列，`test_0012_disposes_full_scan_state_and_unifies_discovery_keys` 通过；active spec 与 blueprint 已同步修订。
- AC-0005：TICK-VALID，re_verified。`enqueue_account_sync`、`create_sync_request` 发现目标、`remote_push_move` 兜底、`worker/main.py` 恢复 sweep 均使用 `sync:{account_id}`；迁移合并旧键在途 job；`sync_account_folders` 的 lease_busy 入队 followup，handler 以 `followup_scheduled` 完成而非计失败；四个入口测试通过。
- AC-0006：TICK-VALID，re_verified。两个函数的成功/耗尽收尾写块由 `_lease_release_on_error` 包裹，异常在独立 Session 释放当前 lease 后原样抛出；`test_metadata_final_write_error_releases_lease_in_independent_transaction`、`test_discovery_final_write_error_releases_lease`、`test_cleanup_failure_does_not_mask_original_exception`、`test_old_lease_owner_does_not_release_a_new_lease` 通过；异常 defer 分支的残留风险见 f004。
- AC-0007：TICK-VALID，trust_prior。依赖 `.scratch/test_runs/1611db4c1fec421fa7ed3c0e9f1e5604/test_summary.json` 的全量记录（2637 collected / 2635 passed / 2 skipped / exit 0，含 4 个 remote push 与 6 个 lease/dedupe t108 用例）；该 run 后源文件未再修改，本轮未重跑（同测试会话有全量运行占用），非后端门禁仍应由测试轴复核。

coverage = 6 / 7

verdict: FAIL

## Round 2 (2026-12-01T13:48:04+08:00)

reviewed_scope: 3dde9d3afec3de20

### Findings

#### t0108_code_f0005 - 对账器中的消息身份比较分支不可达

- 严重度：minor
- 锚点：死代码
- 位置：`src/mail_core/sync/remote_op_reconcile.py:60-61`
- 问题：`message` 来自 `Message.remote_id == source_remote_id` 的查询，紧随其后的 `if message.remote_id != source_remote_id: return DONE` 恒为假、不可达。注释意在识别“远端身份已变化”，但该语义实际由前一条 `message is None` 分支承担；此死分支让读者误以为还有第二种身份判断路径，后续改动容易在此处补错逻辑。
- 建议：删除该分支，或将其改为真正需要的身份比较（如按 entity/message id 查询后比较旧 remote_id）。

### 结论

- 前轮 finding 复核：
    - f001：已消除。新增 `src/mail_core/sync/remote_op_reconcile.py:102-139` 对账消费者，扫描 IN_PROGRESS move/trash，在宽限期后按本地权威状态结算为 DONE/PENDING；`src/mail_core/sync/remote_push.py:137` 在推送租约内调用，`:598-608` 把未知行的 `updated_at + 15min` 纳入 followup 调度；`test_unknown_move_already_reflected_is_settled_without_replay`、`test_unknown_move_unchanged_after_grace_is_retried_once`、`test_fresh_unknown_move_waits_for_grace_and_schedules_reconcile` 均已通过（junit 8/8）。p119 已闭合（fix_ref t108）。
    - f002：已消除。`src/mail_core/sync/remote_push.py:804-822` 在非容量 `build_provider` 失败时先以 `unexecuted_ids={valid_items}` 走 `_settle_push_results`，把已 claim 项 defer 回 PENDING 再原样抛出；`test_provider_build_failure_returns_claimed_ops_to_pending` 断言 pending、attempts 归零、`next_attempt_at` 非空。claim 后进程崩溃的残留由同一对账器覆盖。
    - f003：已消除。`src/mail_core/mail/application/sync_requests.py:12` 现仅导入 `or_, select`，`WorkerJob` / `active_dedupe_job_predicates` / `active_job_status_predicate` 已无导入与引用。
    - f004：已消除。`src/mail_core/sync/engine.py:646-737` 的 cursor_invalid、capacity、rate-limited 三个 defer 写块均由 `_lease_release_on_error` 包裹；独立事务释放逻辑见 `:476-520`，cleanup 失败仅告警且不掩盖原异常。
- 本轮新发现：1 条（critical 0 / important 0 / minor 1）。
- 未进表的提示：
    - 文件过大：`src/mail_core/sync/remote_push.py` 882 行（基线 657，本 task 净 +225，超过实现源码 ≥800 阈值）；`src/mail_core/sync/engine.py` 832 行（净 +12）。按降级规则不入 finding，建议后续把分片结算分类与 `_enqueue_push_followup` 拆出。
    - 复杂度：`_settle_claimed_item` 约 9，其余新增函数 \<10，无 ≥10 提示。
    - 观察：本地优先的 trash/move 在未知态对账时通常经 `Message is None`/源位置缺失直接判 DONE，不验证远端实际结果；实现与“未知项不得盲目重放”一致且已写入决策文档，但远端操作未落地时消息可能在后续 inbound 同步中重新出现，属该策略的已知代价。`IDEMPOTENT_REPLAY_OP_TYPES`（`remote_ops.py:24`）与 `_is_idempotent_retry`（`remote_push.py:282-284`）仍是双份策略，当前取值一致；`_RECONCILE_OP_TYPES` 使用原始 `op_type` 名，生产写入均为规范名，暂无别名行滞留。
- 总体判断：Round 1 两个 important 均由可运行的实现与测试消除，AC-0001 的对账消费方已补齐；仅余 1 条 minor 死代码，判 PASS。
- 系统性 follow-up：p119 已闭合；无新增。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`remote_push.py:317-381` 保留逐项结果并分类三态，`:635-660` 对 unknown 写标记、retry 重试、unexecuted defer；`remote_op_reconcile.py:102-139` 为真实消费方并被 `remote_push.py:137` 调用；`test_partial_chunks_...` 与 3 个对账用例在修后全量 run 的 junit 中通过。
- AC-0002：TICK-VALID，re_verified。容量分支只 defer 未执行项（`remote_push.py:326-338`），fencing 丢失 `_settle_push_results` 早退不写回（`:681-685`），`_claim_still_current` 以 attempts/updated_at/desired 阻止旧执行者覆盖新 claim；`test_capacity_error_...`、`test_old_executor_cannot_clear_a_new_claim`、`test_reclaim_never_replays_unknown_move_or_trash` 通过。
- AC-0003：TICK-VALID，re_verified。`lock_request_target_sets` 是唯一 target 锁原语（`execution.py:159-180`），`migrate_waiting_links` 在首条 link UPDATE 前调用 `lock_job_targets`（`:110-129`），`settle_job_links`/`fail_open_targets`/`converge_stalled_targets`/`reset_links_for_job`/`mark_links_running` 均复用该原语；`test_complete_job_locks_waiting_only_target_before_first_link_update`、`test_fail_open_and_complete_job_compete_without_deadlock` 通过。
- AC-0004：TICK-VALID，re_verified。`api/accounts.py` 不再传 mode，`sync_requests.py` 仅创建/返回 delta，运行时无 `full`/`scan_generation`/`requested_generation` 引用，模型列已删；迁移 `20261201_0012` 转换历史 full 请求、剥离活跃/后继 payload、保留 checkpoint 并恢复 downgrade 两列；`test_0012_disposes_full_scan_state_and_unifies_discovery_keys` 等 14 个迁移用例通过；active spec 与 blueprint 已同步。
- AC-0005：TICK-VALID，re_verified。四个入口均使用 `sync:{account_id}`（`accounts/service.py:262`、`sync_requests.py:247/406`、`engine.py:230`、`remote_push_move.py:158`、`worker/main.py:569`）；迁移合并旧键在途 job；`sync_account_folders` lease_busy 入队 followup，handler 按 `followup_scheduled` 完成；7 个 lease/dedupe 用例通过。
- AC-0006：TICK-VALID，re_verified。`sync_account_folders` 收尾写块（`engine.py:307-460`）与 `sync_folder_metadata` 成功/耗尽及三个异常 defer 写块（`:646-799`）均由 `_lease_release_on_error` 包裹，异常在独立 Session 释放当前 lease 后原样抛出；`test_metadata_final_write_error_releases_lease_in_independent_transaction`、`test_discovery_final_write_error_releases_lease`、`test_cleanup_failure_does_not_mask_original_exception`、`test_old_lease_owner_does_not_release_a_new_lease` 通过。
- AC-0007：TICK-VALID，trust_prior。依赖 `.scratch/test_runs/d4cb47a4107a44efa77cee83a1d70dac/test_summary.json` 与 junit.xml 的全量记录（2644 collected / 2642 passed / 2 环境 skipped / exit 0，t108 两个新测试文件 8+7 用例与迁移、锁序用例均在列）；源/测试文件 mtime 均早于该 run，本轮未重跑（并发测试会话占用），非后端门禁由测试轴复核。

coverage = 6 / 7

verdict: PASS

## Round 3 (2026-12-01T16:08:04+08:00)

reviewed_scope: 0b9831627f3970b5

### Findings

本轮零 finding。前轮 finding 已按当前 diff 逐条复核消除，f005 修复未引入新问题。

### 结论

- 前轮 finding 复核：
    - f001：已消除。`src/mail_core/sync/remote_op_reconcile.py:101-138` 为真实对账消费方，`src/mail_core/sync/remote_push.py:137` 在推送租约内调用，`:598-608` 把滞留 IN_PROGRESS move/trash 的 `updated_at + 15min` 纳入 followup；本轮独立重跑 `test_t108_remote_push_settlement.py` 10 用例（含 3 个对账用例）全部通过。
    - f002：已消除。`src/mail_core/sync/remote_push.py:804-822` 在非容量 `build_provider` 失败时先以 `unexecuted_ids={valid_items}` 走 `_settle_push_results` 回 PENDING 再原样抛出；`test_provider_build_failure_returns_claimed_ops_to_pending` 在本轮 25/25 中通过。
    - f003：已消除。`src/mail_core/mail/application/sync_requests.py:12` 仅导入 `or_, select`，`WorkerJob` / `active_dedupe_job_predicates` / `active_job_status_predicate` 已无导入与引用。
    - f004：已消除。`src/mail_core/sync/engine.py:646-737` 的 cursor_invalid、capacity、rate-limited 三个 defer 写块均由 `_lease_release_on_error` 包裹；独立事务释放实现在 `:476-520`，cleanup 仅告警。
    - f005：已消除。`src/mail_core/sync/remote_op_reconcile.py:49-60` 现按 `Message.remote_id == source_remote_id` 查询后 `message is None` 直接 DONE，`message.remote_id != source_remote_id` 不可达分支已删除（diff 确认该行消失）；`test_unknown_move_with_source_location_gone_settles_done`、`test_unknown_move_without_source_identity_fails` 在本轮独立重跑中通过。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/mail_core/sync/remote_push.py` 882 行（基线 657，本 task 净 +225，超过实现源码 ≥800 阈值）；`src/mail_core/sync/engine.py` 832 行（净 +12）。按降级规则不入 finding，建议后续把 `_ChunkOutcome` 分类/结算与 service 收尾块拆分。
    - 复杂度：手算 `_settle_claimed_item` 约 9、`_chunk_failure_outcome` 约 5，其余新增函数 \<10，无 ≥10 提示。
    - 既有观察（非本 task 引入）：`src/mail_core/sync/engine.py:730-737` 通用 `except Exception` 分支内主释放若抛非 `FencingMismatch` 异常，末尾 `raise` 不可达，原异常会被释放异常替换（Python 隐式 `__context__` 仍保留）；该行为在 diff 基线已存在，本轮未因 t108 改动回归，仅作健壮性提示。
    - 既有观察：`IDEMPOTENT_REPLAY_OP_TYPES`（`src/mail_core/mail/application/remote_ops.py:24`）与 `_is_idempotent_retry`（`src/mail_core/sync/remote_push.py:282-284`）双处定义幂等重放策略，当前取值一致，无行为分叉。
- 总体判断：Round 2 唯一 minor 已消除；本轮独立重跑 t108 聚焦门禁 25/25 通过（含迁移 0012、锁序、分片结算、失锁、lease/dedupe），未发现新的 critical / important，判 PASS。
- 系统性 follow-up：无新增（p119 已按 t108 闭环）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`remote_push.py:306-314` 增量消费逐项结果、`:317-348` 三态分类、`:635-660` 对 unknown 写标记并对未执行项 defer；`remote_op_reconcile.py:101-138` 为真实对账消费方并在 `remote_push.py:137` 调用；本轮独立重跑 `test_partial_chunks_settle_definitive_results_and_mark_unknown_and_unexecuted` 与 5 个对账用例通过。
- AC-0002：TICK-VALID，re_verified。容量分支 `remote_push.py:326-338` 只 defer 未执行项、保留 `results_map` 已完成项；fencing 丢失 `:681-685` 早退不写回；`_claim_still_current`（`:454-467`）以 attempts/updated_at/desired 阻止旧执行者覆盖新 claim，`_release_stale_claim`（`:470-484`）不触碰新 claim；`test_capacity_error_...`、`test_old_executor_cannot_clear_a_new_claim`、`test_reclaim_never_replays_unknown_move_or_trash` 本轮通过。
- AC-0003：TICK-VALID，re_verified。`lock_request_target_sets`（`execution.py:159-180`）是唯一 target 锁原语，`lock_job_targets`（`:194-199`）覆盖 job 的完整请求 target 集，`migrate_waiting_links` 在首条 link UPDATE（`:118-129`）前调用它；`settle_job_links`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job`、`mark_links_running` 均先 target 后 link；`test_complete_job_locks_waiting_only_target_before_first_link_update`、`test_fail_open_and_complete_job_compete_without_deadlock` 及 settle/prelock 用例本轮通过。
- AC-0004：TICK-VALID，re_verified。运行时无 `full` / `scan_generation` / `requested_generation` / `ScanGenerationMismatch` 引用（grep 仅命中迁移）；`api/accounts.py` 不再传 mode，`sync_requests.py` 固定 `mode="delta"`，模型列已删；迁移 `20261201_0012` 转换历史 full 请求、剥离活跃/后继 payload、保留 checkpoint 并恢复 downgrade 两列，`CURRENT_HEAD_REVISION` 已同步；`test_0012_disposes_full_scan_state_and_unifies_discovery_keys` 本轮通过；active spec 与 blueprint 已修订。
- AC-0005：TICK-VALID，re_verified。四类入口统一 `sync:{account_id}`（`accounts/service.py:262`、`sync_requests.py:247/406`、`engine.py:230`、`remote_push_move.py:158`、`worker/main.py:569`）；迁移合并旧键在途 job；`sync_account_folders` 的 lease_busy 入队 followup，handler 以 `followup_scheduled` 完成而非计失败；`test_four_discovery_entry_points_use_the_unified_key`、`test_lease_busy_handler_completes_without_consuming_failure_budget` 本轮通过。
- AC-0006：TICK-VALID，re_verified。`sync_account_folders` 收尾写块与 `sync_folder_metadata` 成功/耗尽及三个异常 defer 写块均由 `_lease_release_on_error` 包裹（`engine.py:307-460`、`:646-799`），异常在独立 Session 释放当前 lease 后原样抛出，cleanup 失败仅告警，旧 token 无法释放新 lease；4 个 lease 用例（含 `test_cleanup_failure_does_not_mask_original_exception`、`test_old_lease_owner_does_not_release_a_new_lease`）本轮通过。
- AC-0007：TICK-VALID，trust_prior。依赖 `.scratch/test_runs/2bfdd6a1d53f4adc86ad32d2d0b7f8b8/test_summary.json` 与 junit.xml 的全量记录（2646 collected / 2644 passed / 2 环境 skipped / exit 0，时间 15:53 晚于最新源与测试 mtime 15:07，junit 含 t108 两测试文件 17 用例与 `test_0012`）；本轮未重跑全量（并发测试会话，仅独立重跑 t108 聚焦 25 用例），非后端门禁由测试轴复核。

coverage = 6 / 7

verdict: PASS
