# Task review t113（reviewer_focus: 代码）

- task：`t113_sync_scope_and_deferred_settlement`
- spec：`docs/tasks/t113_sync_scope_and_deferred_settlement/task.md`
- diff_anchor：`3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- target：`git diff 3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- round：3
- reviewed_at：2026-12-02T00:51:33+08:00

## Round 2 (2026-12-01T23:50:00+08:00)

reviewed_scope: a854ca914f1079b9

### 前轮 finding 复核

- f001：仍存在（critical）。`admit_sync_targets` 的 blocker/criterion 分支仍只写 `touched_plans` 而不调用 `refresh_plans`；已用隔离 PostgreSQL 复现：invalid credential 账号创建 account plan 并 initial admission 后，target=`failed(credential_invalid)`、`failed_count=1`，plan 仍为 `queued`，提交后仍为 `queued`。
- f002：已消除。`mark_target_satisfied` 统一触发 discovery 展开，`_maintenance_targets` 在无 inbox 时仍加入可同步兄弟文件夹。
- f003：已消除。`converge_stalled_targets` 不再按 30 分钟 age 误杀排队 target；context 测试通过。
- f004：已消除。settle/bind/fail/converge 均按 Target→Execution→Plan 取锁；准入路径不再持有 Target 行锁后入队。
- f005：已消除。`resolve_sync_context` 只信任 typed `execution_origin`，不再用 plan/message payload 覆盖前台/后台分类。
- f006：已消除。`is_delta_data_settled_result` 仅接受 `status="ok" && exhausted && !followup_scheduled`；skipped/sync_disabled 不再推进数据水位。
- f007：已消除。`_inbox_folders` 纳入全部 role=inbox 别名；scope matrix 通过。
- f008：修不彻底（minor）。`touched_plans`、`expand_plan_after_discovery`、`TERMINAL_EXECUTIONS`、`SYNC_INCOMPLETE_MESSAGE`、`sync_plans.TERMINAL_TARGET_STATES`、`converge_stalled_targets(stale_after=...)`、迁移 `_folded_plan_state(fallback=...)` 仍为死代码；前端 `newSyncClientRequestId` 在 MessageList/SettingsModal 重复。
- f009：修不彻底（minor）。downgrade→upgrade 已保留 maintenance plan kind，但 target 级 foreground/background 分类丢失；隔离 PostgreSQL 复现：迁移前 1 foreground + 2 background，downgrade 再 upgrade 后 3 个 target 全为 foreground。
- f010：部分消除（minor）。`list_sync_plans` 已批量取 targets，`_upsert_target` 已去查询；`resolve_intent_targets` 仍对每个文件夹逐个查 checkpoint，属可接受的残留 N+1，不再单列 finding。
- f011：已消除。`_terminal_failure_for_result` 已区分 derived_view / folder_not_selectable / folder_deleted 并给出对应安全文案。

## Findings

### t0113_code_f0001 - 准入阶段终止 target 后不刷新 plan，plan 可永久停在 queued

- 严重度：critical
- 锚点：AC-0005、AC-0007；行为缺陷：新建/维护同步遇到 credential invalid、folder deleted、account deleted 或 target criterion 已在准入时满足，用户点击「立即同步」后 plan 永远不终态，前端无 deadline 等待永不结束。
- 位置：`src/mail_core/sync/planner.py:326-338`、`src/mail_core/sync/planner.py:387-389`、`src/mail_core/mail/application/sync_plans.py:193-197`
- 问题：`admit_sync_targets` 在 `target_blocker` 命中时把 target 置 `failed`，在 `target_criterion_met` 命中时置 `satisfied`，两处仅执行 `touched_plans.add(...)`，函数结束只做 `session.flush()`，从不调用 `refresh_plans(touched_plans)`。`run_planner_pass` 只刷新 `evaluate_open_targets` 返回的 plan，而 `evaluate_open_targets` 只扫描 `queued`/`running` target，已 failed/satisfied 的 target 不会再被看到。隔离 PostgreSQL 复现：账号 `credential_state=invalid`，`create_sync_plan(scope={"kind":"account",...}, initial_admission_limit=8)` 后 `target.state=failed / error_code=credential_invalid`、`failed_count=1`，`plan.state=queued`；提交后仍为 `queued`。`MessageList` 的 `waitForSyncPlan`（`src/frontend/src/api/sync.ts:84-105`）无 deadline，同步按钮永久旋转。
- 建议：让 `admit_sync_targets` 返回 `touched_plans` 并统一调用 `refresh_plans`（包括 `admitted==0` 的分支），或在 `run_planner_pass`/`create_sync_plan` 的准入后刷新全部受影响 plan；补 invalid credential / folder deleted / criterion-met 三类准入终态的回归测试，断言 plan 在同一事务内到终态。

### t0113_code_f0012 - 迁移可产生无 folder 的 delta/metadata target，planner 无法执行，plan 永久挂起

- 严重度：important
- 锚点：AC-0008（旧数据必须具备 satisfied / failed / 可继续执行三种明确结果）；同时破坏 AC-0005 的 planner 推进保证。
- 位置：`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:100-105`、`:252-262`、`src/mail_core/sync/planner.py:151-154`
- 问题：迁移把旧 target 的 kind 只由 link phase 推导，folder 为空且 target_key 含 `folder:all:role:all` 的 open target 会跳过 folder_deleted 归一化。若旧 link phase 为历史默认 `sync`（旧 `bind_target` 默认 phase）而非 `folder_discovery`，迁移生成 `kind="delta", folder_id=NULL` 的 queued target；planner 的 `next_execution_phase` 对非 discovery 且 `folder_id is None` 直接返回 `None`，criterion 又永远为 false，target 永远 queued。隔离 PostgreSQL 复现（0012 → head，target_key=`account:<aid>:folder:all:role:all`，phase=`sync`）：迁移后 `kind=delta, folder_id=NULL, state=queued`，`next_execution_phase=None`，`admit_sync_targets(limit=8)=0`，plan 最终 `queued`。同类边界：`target_criterion_met` 对 `account_id is None` 的 discovery target 直接返回 True（`src/mail_core/sync/planner.py:118-120`），已删除账号的 discovery target 可能被误判 satisfied 而非显式 failed。
- 建议：迁移时对 `folder_id IS NULL` 的 account-discovery key 强制 `kind='discovery'`（或明确置 failed），并对无 account 的 discovery target 置 failed；planner 的 `target_blocker` 应对「kind 需要 folder 但 folder_id 为空」直接给出显式失败，避免任何未来数据形状静默挂起。补 phase=`sync` folder-less target 与 account-less discovery target 的迁移回归测试。

### t0113_code_f0008 - 死代码与未使用参数残留

- 严重度：minor
- 锚点：代码质量（死代码/可维护性）
- 位置：`src/mail_core/sync/planner.py:317`、`:392-398`；`src/mail_core/sync/execution.py:44-50`、`:63`、`:398-399`；`src/mail_core/mail/application/sync_plans.py:35-39`；`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:108`；`src/frontend/src/components/MessageList.tsx:55-61`、`src/frontend/src/components/SettingsModal.tsx:19-25`；`src/frontend/src/hooks/useMailCoreRealtime.ts:96-101`
- 问题：`touched_plans` 只在 f001 的错误路径被填充、从未消费；`expand_plan_after_discovery`、`TERMINAL_EXECUTIONS`、`SYNC_INCOMPLETE_MESSAGE`、`sync_plans.TERMINAL_TARGET_STATES` 无引用；`converge_stalled_targets` 的 `stale_after` 参数未使用；迁移 `_folded_plan_state(fallback=...)` 未使用；`_account_ids_for_scope` 的 folder 分支在 `resolve_intent_targets` 提前返回后不可达；两个前端组件逐字重复 `newSyncClientRequestId`；realtime 对不存在的 `['sync-plan', id]` 查询做 invalidation。
- 建议：删除或接通上述残留；`touched_plans` 的接通属于 f001 的修复内容。重复的 client id 生成器抽到 `lib` 单一实现。

### t0113_code_f0009 - downgrade→upgrade 丢失 maintenance target 的 foreground/background 分类

- 严重度：minor
- 锚点：AC-0008（失败可回退且迁移可重复执行）；前轮 f009 修不彻底。
- 位置：`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:550-565`、`:238-248`
- 问题：`_downgrade_legacy` 把整个 maintenance plan 折叠成一个 `scope.background=true` 的旧 request，所有 target 都挂在该 request 下；重新 upgrade 时没有 child request，`request_id in child_parent` 恒为 false，所有 target 被写成 `foreground`。隔离 PostgreSQL 复现：`maintenance_account` plan 迁移前 target 分类为 1 foreground（inbox）+ 2 background（sent/discovery），downgrade 再 upgrade 后 3 个 target 全为 foreground，plan 仍为 maintenance。数据仍可同步，但调度优先级语义不可逆丢失。
- 建议：upgrade 对 `priority_class=maintenance` 的 plan 依据 intent 和文件夹角色重算 target 分类（收件箱 foreground、其余 background），或 downgrade 按原 target 分类拆出后台 child request；补 maintenance 计划 downgrade→upgrade 的 target 分类回归断言。

### t0113_code_f0013 - 文档与实现/被删测试不一致

- 严重度：minor
- 锚点：文档与规格一致性
- 位置：`docs/specs/mail_sync_and_storage.md:27`、`docs/blueprint/architecture.md:135`、`docs/blueprint/domain.md:28`、`docs/blueprint/testing.md:97`
- 问题：两处文档称 `resolve_sync_context` 结合 `SyncPlan.priority_class` fail-closed，但实现只读取 typed `WorkerJob.execution_origin`（`src/mail_core/sync/context.py:73-87`），并在 docstring 明确 plan class 不覆盖；domain.md 把 `zero_target_reason` 写成 `SyncTarget` 字段，实际在 `SyncPlan`；testing.md 的 t108 行仍引用本 diff 已删除的 `test_sync_lock_order_unified` 与 `test_sync_settlement_target_prelock`，门禁命令会指向不存在的测试。
- 建议：统一文档与实现口径；删除/替换已失效测试引用，避免后续 review 与门禁按过期路径执行。

## 结论

- 前轮 finding 复核：f001 仍存在（critical）；f002/f003/f004/f005/f006/f007/f011 已消除；f008/f009 修不彻底（见上）；f010 部分消除，仅剩 N+1 提示。
- 本轮新发现：2 条（f012 important、f013 minor）；另有前轮 f001 未解决、f008/f009 残留 minor 计入当前 finding 表。
- 未进表的提示：
    - 文件过大：`src/mail_core/worker/main.py` 1261 行（本 task 净 +20，超 800 实现阈值，属既有大文件）、`src/mail_core/sync/jobs.py` 858 行（净 -37）、`src/frontend/src/components/MessageList.tsx` 910 行（净 -30），按规则仅提示不单列 finding；`src/mail_core/sync/planner.py` 413 行新文件刚过 400 minor 阈值；`src/frontend/src/components/SettingsModal.test.tsx` 1372 行、`tests/mail_core/test_sync_background_lineage.py` 647 行属测试阈值，归 test 轴。
    - 复杂度：`resolve_intent_targets`（`src/mail_core/mail/application/sync_scope.py:273-341`）约 16 个分支、`admit_sync_targets`（`src/mail_core/sync/planner.py:272-389`）约 18 个分支，建议后续拆分准入/跳过/结算三段；本轮未发现由复杂度直接产生的新漏分支。
    - 并发/公平性观察：HTTP initial admission 与 worker planner 可并发为同一账号创建 pending job，最终靠租约 defer 收敛而不是准入互斥；`admit_sync_targets` 的行预取上限 `limit*8` 在大量同账号旧 queued target 占满窗口时可能延迟其他空闲账号的并行准入——当前只作为调度公平性观察，未证明导致数据错误。
    - 范围外观察：OAuth 重新授权仍走 `enqueue_account_sync`（`src/mail_core/api/oauth_routes.py:147-153`）产生无 plan 的 legacy discovery job；若产品将其视为账号级维护同步，后续应改用 maintenance intent。
    - 本轮实际验证：后端 `scripts/run-mail-core-tests.sh run -k "test_t113 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor"` 53 passed；前端 `npx vitest run` 669 passed；sent E2E 1 passed；`npm run openapi:check` 与 `npx tsc -b` 通过；隔离 PostgreSQL 手工探针复现了 f001、f012、f009。全量 backend suite 未在本轮窗口跑完，测试轴全量门禁由 test reviewer 独立判定。
- 总体判断：意图/计划/目标/执行模型、前端 scope 真相、数据驱动水位与旧结构删除整体成型，但准入终态不刷新 plan 会让用户同步永久悬挂（f001），迁移还会产生 planner 无法执行的 target（f012）；当前不可 PASS。
- 系统性 follow-up：无新增 task；f001/f012 应在当前 task 修复并重验，f008/f009/f013 随下一轮收尾处置。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.ts:35-75` 的 `resolveViewScope`/`syncScopeForView` 同时供列表与 `MessageList.tsx:553-557` 的 intent 使用，后端 `sync_scope.py:273-341` 按 all/group/account/folder 解析；scope matrix、前端 MessageList 与 viewScope 测试通过。
- AC-0002：TICK-VALID，re_verified。`_account_view_targets`（`sync_scope.py:171-196`）对角色视图返回全部 syncable 别名且 priority=foreground；planner 按 foreground 优先准入；sent E2E 断言 `{kind:"all",folder_role:"sent"}` 与列表刷新，1 passed。
- AC-0003：TICK-VALID，re_verified。`_maintenance_targets`（`sync_scope.py:199-242`）产生 inbox foreground + 其余 syncable 文件夹 background + discovery，view 分支不带兄弟 background；API 单 plan，无 parent/child 字段；maintenance 测试通过。
- AC-0004：TICK-VALID，re_verified。`is_delta_data_settled_result`（`checkpoints.py:104-117`）只允许真实 exhausted ok 推进 `last_delta_data_settled_at`，metadata 由 `last_reconciled_at`、discovery 由 SyncRun 完成；`settle_job_executions` 只在 criterion 满足时 satisfied。
- AC-0005：TICK-VOID，re_verified。f001 使 admission 阶段 failed/satisfied 的 target 不刷新 plan，plan 永久 queued；f012 使迁移出的 folder-less target 无法被 planner 排下一次 execution，均不满足“planner 继续排下一次 execution / 请求终态”语义。隔离 PG 复现 plan queued、admit=0。
- AC-0006：TICK-VALID，re_verified。`admit_sync_targets` 按 target priority 排序、`used_accounts` 单账号单飞、`limit` 波次准入，worker tick 以 free_slots 为预算；lane/wave/foreground priority 测试通过；并发准入公平性仅作提示。
- AC-0007：TICK-VOID，re_verified。前端 plan 轮询已删除 120 秒与 background_request_id/background_state，但 f001/f012 下 plan 永不终态，`waitForSyncPlan` 无 deadline 会让同步按钮永久等待，用户进度无法收敛。
- AC-0008：TICK-VOID，re_verified。旧表、旧端点、父子请求与 needs_successor 运行时路径已删除；但 f012 迁移可产生 planner 无法执行的 target，f009 显示 downgrade→upgrade 丢失 target 调度分类，不满足“未终态请求行为一致、迁移可重复执行且可回退”。
- AC-0009：TICK-VALID，re_verified。测试文件覆盖 scope matrix、planner lane/wave、三类 completion、五类 outcome、迁移与 sent E2E；本轮后端目标套件 53 passed、前端 669 passed、sent E2E 1 passed、OpenAPI/tsc 通过；测试断言强度由 test reviewer 独立判定。
- AC-0010：TICK-VALID，re_verified。`folder_sync_skip_reason` 对 derived_view/folder_deleted/folder_not_selectable 显式返回，account_sync_disabled/no_enabled_accounts 零目标有 reason；同角色多别名（inbox/sent）全部纳入，未读/已标记/搜索/排序不进入 intent。

coverage = 7 / 10

verdict: FAIL

## Round 3 (2026-12-02T00:51:33+08:00)

reviewed_scope: 686bb6112757fe46

### 前轮 finding 复核

- f001：已消除。`src/mail_core/sync/planner.py:397-402` 在准入结束统一 `refresh_plans(touched_plans)`；`tests/mail_core/test_sync_execution_tracking.py:528-570` 的 invalid credential / criterion-met 准入收敛用例在定向 PG 套件中通过。
- f012：已消除。`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:249-282` 对 folder-less account-discovery 键强制 discovery、对无账号 discovery 置 failed；`src/mail_core/sync/planner.py:105-107` 对需 folder 但缺失的非 discovery target 显式 failed。隔离 PostgreSQL 探针复验：`account:<aid>:folder:all:role:all` + phase=sync 迁移后 `kind=discovery, state=queued, next_phase=folder_discovery, blocker=None`，account_id NULL 的 discovery 迁移后 `failed/account_deleted`。
- f008：修不彻底（minor）。`expand_plan_after_discovery`、`TERMINAL_EXECUTIONS`、`SYNC_INCOMPLETE_MESSAGE`、未用参数与重复 client id 已清理，但 `src/mail_core/mail/application/sync_scope.py:245-262` 的 `_account_ids_for_scope` else 分支与 `_single_enabled_account` 仍不可达（`resolve_intent_targets` 对 account/maintenance_account/folder 已提前返回）。
- f009：已消除。`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:256-265` 在 re-upgrade 时按 maintenance plan 的文件夹角色重算 foreground/background；`tests/mail_core/test_t113_migration.py:278-306` 的 downgrade→upgrade 往返断言 child/deleted target 均保持 background，定向套件通过。
- f013：已消除。`docs/blueprint/architecture.md:135`、`docs/blueprint/domain.md:25-34`、`docs/blueprint/testing.md:96-97` 已改为 typed origin、SyncPlan.zero_target_reason 与现行测试路径。
- f010（前轮结论中的残留）：`src/mail_core/mail/application/sync_scope.py:128` 仍按文件夹逐个查 checkpoint，属已接受的一次性解析成本，继续仅作提示。
- f011：无回归；`_terminal_failure_for_result` 的 derived_view / folder_not_selectable / folder_deleted 文案仍在。

### Findings

#### t0113_code_f0014 - 无账号 discovery target 在 evaluate 路径被误判 satisfied

- 严重度：minor
- 锚点：AC-0005「不存在请求 complete 但目标数据未落库」；行为缺陷：账号删除与新建 plan 并发时，FK `ON DELETE SET NULL` 可留下 `account_id IS NULL` 的 open discovery target，被 `evaluate_open_targets` 直接判定 satisfied，plan 显示 complete 但没有任何数据同步。
- 位置：`src/mail_core/sync/planner.py:121-123`、`src/mail_core/sync/planner.py:230-235`
- 问题：`target_criterion_met` 对 `kind=discovery AND account_id IS NULL` 无条件返回 True；而 `evaluate_open_targets` 不先检查 `target_blocker`（同函数在 `admit_sync_targets` / `converge_stalled_targets` 中都是先 blocker 后 criterion）。正常删除路径与 0013 迁移已先把这类 target 置 failed，因此只在「`delete_account` 的 `fail_open_targets` 之后、DELETE 提交之前，另一事务为新 plan 插入 discovery target」的窗口出现；命中后该 plan 会误报完成。无回归测试覆盖该状态。
- 建议：`target_criterion_met` 对 account_id 缺失的 discovery 返回 False（交给 `target_blocker` 显式 failed），或让 `evaluate_open_targets` 与另两条路径一致先查 blocker；补 account-less discovery 的 evaluate 回归用例。

#### t0113_code_f0015 - 准入不锁 target 行，可把并发收敛后的终态 target 复活为 running

- 严重度：minor
- 锚点：AC-0005（failed target 只能由 planner 对 open target 重新排执行）；并发时序缺陷：`admit_sync_targets` 先无锁 `SELECT` queued target，随后 `enqueue_job` + 插入 execution，最后无条件 `target.state = RUNNING`；并发的 `converge_stalled_targets`（reclaim sweep，多 worker/HTTP 准入下可同时运行）或 `evaluate_open_targets` 已把该 target 置 failed/satisfied 并提交时，准入会把它覆盖回 RUNNING，plan 状态从 failed/complete 翻回 running，并留下一个针对终态 target 的 Job/Execution。
- 位置：`src/mail_core/sync/planner.py:299-314`、`src/mail_core/sync/planner.py:393-398`；对端 `src/mail_core/sync/execution.py:398-431`、`src/mail_core/sync/planner.py:213-238`
- 问题：`converge`/`evaluate` 用 `FOR UPDATE SKIP LOCKED` 锁 target，但准入选择完全无锁且无终态复核；命中后由后续 settle 再收敛，属自愈型状态抖动而非数据丢失，故不 blocking。单 worker 主循环内 reclaim/tick 串行，仅在多 worker 或 HTTP 准入与 worker sweep 并发时出现。
- 建议：准入用条件更新（`UPDATE sync_targets SET state='running' WHERE id=:id AND state='queued'`，rowcount=0 则跳过）或插入 execution 后重新读取 target 终态再决定是否入队；补准入与 converge/evaluate 并发用例。

#### t0113_code_f0016 - discovery 完成判据在 planner 热循环中对无索引 `sync_runs` 逐 target 查询

- 严重度：minor
- 锚点：性能（循环内查库 / 缺索引）
- 位置：`src/mail_core/sync/planner.py:124-133`；表定义 `src/mail_core/mail/storage/models.py:333-345`、基线 `src/mail_core/db/alembic/versions/20261107_0001_unified_baseline.py:279-292`
- 问题：`target_criterion_met` 对每个 discovery target 执行 `sync_runs(account_id, phase, status, finished_at)` 查询，`sync_runs` 仅有主键、无 account/phase/status/finished_at 索引，且无 retention；`evaluate_open_targets` 每 tick 最多扫描 500 个 open target，在维护计划一次展开数十账号 discovery 时会形成逐 target 的全表扫描。当前数据量下未测到可见延迟，故仅 minor。
- 建议：在 0013（或后续迁移）增加 `(account_id, phase, status, finished_at)` 组合/部分索引，或按 account 批量取最近一次完成 discovery 后内存判定；同时给 `sync_runs` 增加与 worker_jobs 一致的生命周期收敛。

### 结论

- 前轮 finding 复核：f001/f012/f009/f013 已消除；f008 仍有不可达 `_single_enabled_account` 残留（minor）；f010 的 checkpoint N+1 维持提示；f011 无回归。
- 本轮新发现：3 条，均为 minor（f014/f015/f016），无 critical/important。
- 未进表的提示：
    - 文件过大：实现侧 `src/mail_core/worker/main.py` 1261 行（净 +20）、`src/mail_core/sync/delta.py` 905 行（净 +4）、`src/frontend/src/components/MessageList.tsx` 904 行（净 +4）超 800 阈值；`src/mail_core/mail/storage/models.py` 727（净 +42）、`src/frontend/src/components/SettingsModal.tsx` 737（净 +8）、新文件 `src/mail_core/sync/planner.py` 418、迁移 `20261201_0013` 787 超 400 阈值，按规则仅提示。测试侧 `src/frontend/src/components/SettingsModal.test.tsx` 1372（净 +23）、`tests/mail_core/test_sync_background_lineage.py` 647（净 +93）超测试阈值，归 test 轴。
    - 复杂度：手算 `admit_sync_targets`（`src/mail_core/sync/planner.py:277-403`）约 18 分支、`resolve_intent_targets`（`src/mail_core/mail/application/sync_scope.py:265-333`）约 16 分支、`settle_job_executions`（`src/mail_core/sync/execution.py:161-275`）约 12 分支，建议后续按「准入/跳过/结算」拆小；本轮未发现由复杂度直接产生的新漏分支。
    - 并发/公平性观察：HTTP initial admission 与 worker planner 仍可并发为同账号创建 pending job（由租约 defer 收敛）；`admit_sync_targets` 的 `limit*8` 预取窗口在大量同账号 queued target 下可能推迟其他空闲账号准入，未证明导致数据错误。
    - 范围外观察：OAuth redirect-exchange 的既有账号重新授权仍走 `enqueue_account_sync`（`src/mail_core/api/oauth_routes.py:147-153`）产生无 plan 的 legacy discovery job；新账号初始化与 flow 更新已走维护 plan，此项与 round 2 一致，不在本 task 范围。
    - 本轮实际验证：后端定向 PG `scripts/run-mail-core-tests.sh run -k "test_t113 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor"` 53 passed，补跑迁移/模式/账户/水位/worker 相关 157 passed；前端 `npx vitest run` 668 passed（首轮全量曾出现 1 次 SettingsModal 1000ms waitFor 超时，单文件与重跑均通过，属测试时序抖动，归 test 轴）；`npm run openapi:check`、`npx tsc -b`、`npm run lint`、`npm run css:check` 通过；sent E2E 1 passed；隔离 PostgreSQL 探针复验 f012 迁移形状。完整后端 2592 用例与桌面/构建门禁由 test reviewer 轮次独立覆盖。
- 总体判断：round-2 的两个 blocker（f001/f012）已真实修复，意图/计划/目标/执行模型、视图 scope 单一真相、数据驱动完成、迁移与前端 plan 进度在完整交付内容上成立；本轮仅余 3 条 minor 与既有死代码残留，可 PASS。
- 系统性 follow-up：无新增 task；f014/f015/f016 建议在当前 task 收尾处置（f016 若单列迁移索引需评估 0013 变更成本），f008 残留与 f010 N+1 可并入后续清理。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.ts:35-75` 的 `resolveViewScope`/`syncScopeForView` 同时供列表查询与 `src/frontend/src/components/MessageList.tsx:111-117,147,550` 的 intent 使用；后端 `src/mail_core/mail/application/sync_scope.py:265-333` 是唯一 scope→target 解析；viewScope/MessageList 单测与 scope matrix 定向 PG 通过。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/sync_scope.py:171-196` 对角色视图返回全部 syncable 别名且 priority=foreground，`src/mail_core/sync/planner.py:293-298` foreground 优先；`tests/e2e/sent_sync_scope.spec.ts` 断言 sent scope 与列表刷新，1 passed。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/mail/application/sync_scope.py:199-242` 产生 inbox foreground + 其余 syncable background + discovery；`src/mail_core/mail/application/sync_plans.py:123-192` 一 intent 一 plan；`tests/mail_core/test_sync_backend_sync_requests.py:88-147` 与 `test_sync_mode_policy.py:73-116` 通过，旧 account/all 端点已 404/405。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/sync/planner.py:117-145` 的 delta/metadata/discovery 判据分别读 `last_delta_data_settled_at`、`full_scan_complete+last_reconciled_at`、完成 `SyncRun`；`src/mail_core/sync/checkpoints.py:106-117` 只允许真实 exhausted ok 推进数据水位；`settle_job_executions` 仅在判据满足时 satisfied，定向用例通过。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/sync/execution.py:260-269` deferred/continued/superseded 把 target 置回 queued 由 planner 重排，failed 置 target failed；`src/mail_core/sync/planner.py:397-402` 准入终态同事务刷新 plan；transient failure/终态失败/invalid credential 用例与定向 PG 通过（f014/f015 为窄并发残留，不改变主路径结论）。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/sync/planner.py:277-403` 按 target priority 排序、`used_accounts` 单账号单飞、`limit` 波次准入；`src/mail_core/worker/main.py:921-940` 以 free_slots 为预算且 foreground/background 分流；lane/wave/parallel/foreground-priority 用例通过。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/api/sync.ts:16-105` 轮询 plan、无 deadline，`src/frontend/src/components/MessageList.tsx:543-578` 进度只读 plan 计数；后台 target 未 satisfied 时 plan 不 complete，`background_request_id`/`background_state`/`pollBackgroundSync` 已无引用；前端 668 passed、sent E2E 通过。
- AC-0008：TICK-VALID，re_verified。`src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py` 折叠旧 request/target/link 并删除旧表，upgrade/downgrade 往返与失败回滚在 `tests/mail_core/test_t113_migration.py` 中通过；隔离 PG 探针确认 folder-less phase=sync 键迁移为 discovery、无账号 discovery 为 failed；runtime 已无 parent/child、needs_successor、job-link authority 与 account/all 端点。
- AC-0009：TICK-VALID，re_verified。`tests/mail_core/test_t113_sync_scope_matrix.py`、`test_t113_migration.py`、`test_sync_execution_tracking.py`、`test_sync_background_lineage.py`、`tests/e2e/sent_sync_scope.spec.ts` 覆盖 scope/lane/wave/priority/admission、三类 completion、五类 outcome、迁移与前端 plan 进度；本轮后端定向 210 passed、前端 668 passed、sent E2E 1 passed、openapi/tsc/lint/css 通过，test reviewer 另跑全量门禁通过，未发现 `.only`/`.skip`/注释断言残留。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/mail/domain/folder_views.py:108-116` 对 derived_view/folder_deleted/folder_not_selectable 显式返回，`src/mail_core/mail/application/sync_scope.py:283-320` 映射 folder_not_found/account_sync_disabled/no_matching_folders/no_enabled_accounts；`tests/mail_core/test_t113_sync_scope_matrix.py:163-216` 覆盖零目标、多别名与六分类；前端 MessageList 断言 flagged/search/sort 不改变 intent。

coverage = 10 / 10

verdict: PASS

## Round 4 (2026-12-02T01:52:33+08:00)

reviewed_scope: afd2b2c26907b84a

### 前轮 finding 复核

- f014：已消除。`target_criterion_met`（`src/mail_core/sync/planner.py:117-123`）对 `kind=discovery AND account_id IS NULL` 返回 False，交 `target_blocker`（同文件 :94-96）显式 failed；`evaluate_open_targets`（:232）在判据前先查 blocker，与 `admit_sync_targets`（:339）一致。无账号 discovery 不再被判 satisfied。
- f015：已消除。`admit_sync_targets`（`src/mail_core/sync/planner.py:363-372`）改用条件 UPDATE（`WHERE id=:id AND state='queued'`），rowcount=0 时跳过并发已终态 target；全仓仅 `bind_executions_for_job`（`src/mail_core/sync/execution.py:100-154`）另一处写 RUNNING，已用 `with_for_update` + `TERMINAL_TARGET_STATES` 守卫。准入不再复活并发收敛后的终态 target。
- f016：已消除。`sync_runs` 新增 `(account_id, phase, status, finished_at)` 索引，模型层 `src/mail_core/mail/storage/models.py:335-337` 与迁移 `src/mail_core/db/alembic/versions/20261201_0013_sync_plan_target_execution.py:516-521` 双向一致，downgrade 在 :792 同步 drop。discovery 判据按索引列查询，不再是逐 target 全表扫描。
- f008 残留（前轮提示）：本轮补修。`newSyncClientRequestId` 已抽到 `src/frontend/src/lib/syncClientId.ts` 单一实现，MessageList/SettingsModal 改为 import 调用，无逐字重复。

### Findings

本轮无新增 finding。前轮 f014/f015/f016 三条 minor 均经 diff 与代码复核真实修复，无回归。

## 结论

- 前轮 finding 复核：f014 已消除（discovery 无账号判据 False + evaluate 先查 blocker）；f015 已消除（条件 UPDATE + rowcount 守卫）；f016 已消除（sync_runs 组合索引，模型/迁移一致）；f008 前端重复 client id 残留已清理。
- 本轮新发现：0 条。
- 未进表的提示：
    - 规模：实现侧 `src/mail_core/worker/main.py` 1261 行、`src/mail_core/sync/delta.py` 905 行、`src/frontend/src/components/MessageList.tsx` 904 行、`src/mail_core/mail/storage/models.py` 727 行、`src/frontend/src/components/SettingsModal.tsx` 737 行、`src/mail_core/sync/planner.py` 436 行、迁移 `20261201_0013` 794 行，多数为净减或既有大文件，按规则仅提示。测试侧大文件归 test 轴。
    - 复杂度：`admit_sync_targets`（`src/mail_core/sync/planner.py:285-423`）、`resolve_intent_targets`（`src/mail_core/mail/application/sync_scope.py`）分支较多，本轮未发现由复杂度新产生的漏分支。
    - 前端测试抖动：本轮定向跑 `SettingsModal.test.tsx` 出现 1000ms `waitFor`（`src/frontend/src/test/render.tsx:37`）超时，两次失败落在不同用例（:831 与 :864），判定为测试时序抖动，非 `syncClientId` 重构回归（该函数体逐字等价迁移、仅 import + 调用替换）。归 test 轴，不进本 finding 表。
    - 范围外观察（与 round 2/3 一致）：OAuth redirect-exchange 既有账号重新授权仍走 `enqueue_account_sync` 产生无 plan 的 legacy discovery job，不在本 task 范围。
    - 本轮实际验证：后端定向 PG `scripts/run-mail-core-tests.sh run -k "test_t113 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor or test_t113_migration"` 53 passed；前端 `MessageList/viewScope/sync` 三个文件 106 passed，`SettingsModal` 35 passed + 1 次抖动失败（重跑落点不同）。reviewed_scope 指纹 `afd2b2c26907b84a` 与注入锚点一致，确认审查范围完整（含未跟踪交付文件 `src/frontend/src/lib/syncClientId.ts`）。
    - 交付门禁观察：`task.py review-status` 当前因 `progress.md` 处置表跨 Round 2/3 重复登记 `t0113_code_f0008`（:51 与 :62）报 `finding_id 重复`。属实施侧 process 文件问题（reviewer 不改 progress.md），需实施方合并为单条后门禁方可通过；不影响代码实现层 verdict。
- 总体判断：round-3 三条 minor（f014/f015/f016）与 f008 残留全部真实修复，意图/计划/目标/执行模型、视图 scope 单一真相、数据驱动结算与迁移在完整交付内容上成立，无未解决 critical/important，可 PASS。
- 系统性 follow-up：无新增 task；`progress.md` 重复 f008 行需实施方处置以满足机器门禁。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.ts` 的 `resolveViewScope`/`syncScopeForView` 同时供列表查询与 `src/frontend/src/components/MessageList.tsx` 的 intent 使用；后端 `src/mail_core/mail/application/sync_scope.py` 为唯一 scope→target 解析；scope matrix 与 viewScope 定向测试通过。
- AC-0002：TICK-VALID，re_verified。`sync_scope.py` 角色视图返回全部 syncable 别名且 priority=foreground，`src/mail_core/sync/planner.py:293-298` foreground 优先；`tests/e2e/sent_sync_scope.spec.ts` 断言 sent scope 与列表刷新。
- AC-0003：TICK-VALID，re_verified。`_maintenance_targets` 产生 inbox foreground + 其余 syncable background + discovery，`src/mail_core/mail/application/sync_plans.py` 一 intent 一 plan；旧 account/all 端点已移除，无 parent/child 字段。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/sync/planner.py:117-145` 的 delta/metadata/discovery 判据分别读 `last_delta_data_settled_at`、`full_scan_complete+last_reconciled_at`、完成 `SyncRun`；`src/mail_core/sync/checkpoints.py` 仅允许真实 exhausted ok 推进数据水位。
- AC-0005：TICK-VALID，re_verified。deferred/continued/superseded 回 queued 由 planner 重排、failed 置 failed；`src/mail_core/sync/planner.py:420` 准入终态同事务刷新 plan；f014（无账号 discovery）/f015（条件 UPDATE）修复后，终态不会被误判 satisfied 或被并发准入复活。invalid credential/终态失败用例定向通过。
- AC-0006：TICK-VALID，re_verified。`admit_sync_targets` 按 priority 排序、`used_accounts` 单账号单飞、`limit` 波次准入；worker tick 以 free_slots 为预算且 foreground/background 分流；lane/wave/parallel 用例通过。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/api/sync.ts` 轮询 plan、无 120s deadline，`background_request_id`/`background_state`/`pollBackgroundSync` 已无引用；进度只读 plan 计数，后台 target 未 satisfied 时 plan 不 complete。
- AC-0008：TICK-VALID，re_verified。`20261201_0013` 折叠旧 request/target/link 并删除旧表；f012 修复（folder-less phase=sync → discovery、无账号 discovery → failed）与 f009（maintenance 往返分类）在迁移测试中通过；新增 `ix_sync_runs_discovery_generation` 索引模型/迁移一致，downgrade 同步 drop。
- AC-0009：TICK-VALID，re_verified。`test_t113_sync_scope_matrix.py`、`test_t113_migration.py`、`test_sync_execution_tracking.py`、sent E2E 覆盖 scope/lane/wave/priority/admission、三类 completion、五类 outcome、迁移；本轮后端定向 53 passed、前端 106+35 passed，未发现 `.only`/`.skip`/注释断言残留；SettingsModal 1000ms waitFor 抖动归 test 轴。
- AC-0010：TICK-VALID，re_verified。`folder_sync_skip_reason` 对 derived_view/folder_deleted/folder_not_selectable 显式状态，account_sync_disabled/no_enabled_accounts 零目标有 reason；同角色多别名全纳入，未读/已标记/搜索/排序不进入 intent。

coverage = 10 / 10

verdict: PASS

## Round 5 (2026-12-02T02:04:15+08:00)

reviewed_scope: f24bec57b429029f

### 前轮 finding 复核

- Round 4 代码轴无未解决 finding（f014/f015/f016 已消除，f008 前端重复 client id 已清理）。本轮重算指纹 `f24bec57b429029f` 与注入锚点一致，确认审查范围覆盖全部交付文件（含未跟踪 `src/frontend/src/lib/syncClientId.ts`）。
- 前轮之后唯一改动：`src/frontend/src/api/sync.ts:18` 的 `SYNC_POLL_INTERVAL_MS` 由 `1_000` 降为 `200`（注释同步修改）。该改动只触及 `waitForSyncPlan` 默认轮询间隔，不触及 f014/f015/f016/f008 对应路径；逐一复核无回归。
- Round 4 结论中提示的 `progress.md` 重复登记 `t0113_code_f0008` 流程问题：本轮确认处置表已合并为单行（`progress.md:58`），门禁层面的 `finding_id 重复` 已消解。

### Findings

#### t0113_code_f0017 - 生产轮询默认值被改为迁就组件测试 waitFor 超时

- 严重度：minor
- 锚点：代码质量（可维护性 / 性能），不违反任何 AC；无正确性缺陷，故不阻断。
- 位置：`src/frontend/src/api/sync.ts:13-18`
- 问题：`SYNC_POLL_INTERVAL_MS` 生产默认从 1000ms 改为 200ms，注释明确写其目的是“far below component-test waitFor timeouts (1s) so a plan can settle well within a test expectation window”。这把测试时序诉求固化进生产常量：`waitForSyncPlan`（同文件 `:89-109`）无 deadline，长同步期间每次活跃 plan 轮询频率提升 5 倍；`src/frontend/src/components/SettingsModal.tsx:390` 的批量同步按账号并发 `waitForSyncPlan`，N 个账号即约 5N req/s 打向 `api.getSyncPlan`。根因属于组件测试 `waitFor` 1000ms 与轮询 1000ms 同额（test reviewer `t0113_test_f0013`），其正确修复在测试侧（注入 `pollIntervalMs` 或提升 `waitFor` 超时），而非改生产默认值。生产常量注释以测试超时为设计依据，构成泄漏的抽象。
- 建议：恢复 `SYNC_POLL_INTERVAL_MS = 1_000` 并在组件测试注入 `pollIntervalMs: 50`（或把等待 plan 的 `waitFor` 超时提到 3000ms）消除竞态；若产品确需 200ms 刷新，作为独立 UX 决策落地并移除注释中的测试理由。属 minor，可由实施方在处置表记录后维持现状。

## 结论

- 前轮 finding 复核：Round 4 代码轴无遗留 blocker；f014/f015/f016/f008 保持已消除，post-round-4 的轮询间隔改动未回归上述路径；`progress.md` 重复 f008 流程问题已消解。
- 本轮新发现：1 条 minor（f017），无 critical / important。
- 未进表的提示：
    - 文件过大：实现侧 `src/mail_core/worker/main.py` 1261 行、`src/mail_core/sync/delta.py` 905 行、`src/frontend/src/components/MessageList.tsx` 904 行、`src/mail_core/mail/storage/models.py` 727 行、`src/frontend/src/components/SettingsModal.tsx` 737 行、`src/mail_core/sync/planner.py` 436 行、迁移 `20261201_0013` 794 行，多数为净减或既有大文件；测试侧归 test 轴。均按规则仅提示。
    - 复杂度：`admit_sync_targets`（`src/mail_core/sync/planner.py:285-423`）、`resolve_intent_targets`（`src/mail_core/mail/application/sync_scope.py`）分支较多，本轮未发现由复杂度新产生的漏分支。
    - 测试轴：`t0113_test_f0013`（1000ms waitFor 同额竞态）属 test reviewer 职责；本轮生产轮询降到 200ms 意在缓解该竞态，但 gate 稳定性由测试轴独立判定，不在本 finding 表重复。
    - 范围外观察（与 round 2/3/4 一致）：OAuth redirect-exchange 既有账号重新授权仍走 `enqueue_account_sync` 产生无 plan 的 legacy discovery job，不在本 task 范围。
    - 本轮实际验证：指纹 `f24bec57b429029f` 与注入锚点一致；针对改动复核了 `src/frontend/src/api/sync.ts:89-109` 的轮询/取消/失败预算控制流完整，前端生产代码已确认无 `background_request_id`/`background_state`/`pollBackgroundSync`/120s 残留，运行时 `src/mail_core` 已无 `parent_request_id`/`needs_successor` 引用（仅 alembic 历史迁移文件保留），`refresh_plans` 在准入/结算/收敛三条路径均被调用。未重跑全量门禁（test 轴职责）。
- 总体判断：意图/计划/目标/执行模型、视图 scope 单一真相、数据驱动结算与迁移在完整交付内容上成立；post-round-4 的轮询间隔改动不改变任何 AC 语义、无正确性缺陷，仅留一条 minor。代码轴可 PASS。
- 系统性 follow-up：无新增 task；f017 由实施方在处置表记录即可（不阻断）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.ts` 的 `resolveViewScope`/`syncScopeForView` 同时供列表与 `src/frontend/src/components/MessageList.tsx` 的 intent 使用；`src/mail_core/mail/application/sync_scope.py` 为唯一 scope→target 解析；本轮无改动。
- AC-0002：TICK-VALID，re_verified。`sync_scope.py` 角色视图返回全部 syncable 别名且 foreground，`src/mail_core/sync/planner.py:293-298` foreground 优先；`tests/e2e/sent_sync_scope.spec.ts` 断言 sent scope 与列表刷新。
- AC-0003：TICK-VALID，re_verified。`_maintenance_targets` 产生 inbox foreground + 其余 background + discovery，`src/mail_core/mail/application/sync_plans.py` 一 intent 一 plan；旧 account/all 端点已移除，无 parent/child 字段。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/sync/planner.py:117-145` 的 delta/metadata/discovery 判据分别读数据水位/reconcile/完成 `SyncRun`；`src/mail_core/sync/checkpoints.py` 仅允许真实 exhausted ok 推进数据水位。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/sync/execution.py:260-274` deferred/continued/superseded 回 queued、failed 置 failed；`src/mail_core/sync/planner.py:418-420` 准入终态同事务 `refresh_plans`；f014/f015 修复保持。
- AC-0006：TICK-VALID，re_verified。`admit_sync_targets` 按 priority 排序、`used_accounts` 单账号单飞、`limit` 波次准入；worker tick 以 free_slots 为预算且 foreground/background 分流。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/api/sync.ts:89-109` `waitForSyncPlan` 轮询 plan、无 deadline、进度只读 plan 计数；前端生产代码无 `background_request_id`/`background_state`/`pollBackgroundSync`/120s 残留；本轮仅默认间隔 1000→200ms，不改变语义。
- AC-0008：TICK-VALID，re_verified。`20261201_0013` 折叠旧 request/target/link 并删除旧表；f012（folder-less phase=sync → discovery、无账号 discovery → failed）与 f009（maintenance 往返分类）修复保持；`parent_request_id`/`needs_successor` 仅存在于 alembic 历史迁移文件，运行时无引用。
- AC-0009：TICK-VALID，re_verified。测试文件覆盖 scope/lane/wave/priority/admission、三类 completion、五类 outcome、前端 plan 进度与 sent E2E；代码轴未发现临时补丁残留；前端 gate 稳定性由 test reviewer `t0113_test_f0013` 独立判定。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/mail/domain/folder_views.py` 的 `folder_sync_skip_reason` 对 derived_view/folder_deleted/folder_not_selectable 显式状态，`sync_scope.py` 零目标 reason 齐全；同角色多别名全纳入，未读/已标记/搜索/排序不进入 intent。

coverage = 10 / 10

verdict: PASS
