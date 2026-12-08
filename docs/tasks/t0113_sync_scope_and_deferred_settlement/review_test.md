# Task review t113（reviewer_focus: 测试）

## Round 3 (2026-12-02T00:38:31+08:00)

- task：`t113_sync_scope_and_deferred_settlement`
- spec：`docs/tasks/t113_sync_scope_and_deferred_settlement/task.md`
- diff_anchor：`3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- target：`git diff 3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- round：3
- reviewed_at：2026-12-02T00:38:31+08:00

reviewed_scope: 686bb6112757fe46

## Findings

无（0 条）。

## 结论

- 前轮 finding 复核：
    - `t0113_test_f0010` 已消除：`tests/mail_core/test_t113_sync_scope_matrix.py` 已删除未消费循环变量的恒真过滤器测试；`src/frontend/src/components/MessageList.test.tsx:979` 新增 folder 视图同时设置 `listFilter='flagged'`、`search='hello'`、`sortNewest=false` 后点击同步并断言 POST intent 仍为 `{kind:'folder',folder_id:'f-sent'}`，是本轮真实组件交互断言。
    - `t0113_test_f0011` 已消除：`tests/mail_core/test_t113_migration.py:284-306` 真实执行 `downgrade 20261201_0012 -> upgrade head` 重跑并断言 plan/target 数量与分类；`:278-282` 调用 `list_sync_plans`；`:295-297` 调用 `admit_sync_targets` 验证迁移后可继续执行；`:322-390` 注入异常验证新表/列回滚且旧表保留。该文件在定向 PG 套件中实际通过。
    - `t0113_test_f0012` 已消除：`src/frontend/src/components/SettingsModal.test.tsx:694,722` 与 `MessageList.test.tsx:1091` 的 plan 轮询断言超时改为 3000ms（非全局阈值），不再与 1000ms 轮询间隔形成同额竞态；产品断言本身未弱化。
- 改测方向复核：无「迁就实现」的改测。旧 request/link 预期改为 plan/target/execution 语义的用例，断言的是新契约的可观察状态；`test_t094_watermark_authority.py` 等把 execution 结束后的 target 从 complete 改为 queued，对应 AC-0004「execution 结束不得单独使 target satisfied」，不是当前实现输出回填。
- 本轮新发现：0 条。
- 未进表的提示：
    - 本轮独立复验：前端 `npm test` 668 passed，`npx tsc -b`、`npm run build`、desktop `npm test`、模板 contract 389 passed/1 skipped、敏感文档扫描 0 违规、`npm --prefix src/frontend run test:e2e` 32 passed；后端定向 PG 套件 `-k "test_t113 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor_invalid_request_feedback"` 52 passed，补跑维护/迁移相关定向 35 passed。完整后端 PG 套件受 `gate_timeout_seconds=1800s` 限制本轮未重跑，未把实施侧「2592 passed」当作本轮独立证据。
    - 旧 `tests/mail_core/test_sync_execution_lock_order.py`、`test_sync_lock_order_unified.py` 针对已删除的 binding/link 模型，删除本身与新模型一致；新模型仅 `test_sync_execution_tracking.py:495` 断言 settle 路径 Target→Execution 锁序，`fail_open_targets`/`converge_stalled_targets`/`refresh_plans` 的并发锁序未再覆盖。该项不锚定任何 AC，未计入 finding；若后续补并发覆盖，可归入 t108/t113 邻域。
    - `test_t113_migration.py:297` 的 `admit_sync_targets(...) >= 1` 只证明至少一个 target 被准入，未钉住具体 target/job；当前数据下只有该 queued target 可被准入，故不构成假绿，但可继续收紧。
    - `tests/mail_core/test_sync_execution_unit.py:50-53` 使用 `# type: ignore[arg-type]` 的手写 session double 仅验证无 session 时 settle 不爆炸，生产路径由 PG 套件覆盖；属测试基础设施提示，不影响 AC 证据。
- 总体判断：Round-2 的 f010/f011/f012 已真实修复；本轮门禁与定向测试通过，无 critical/important 遗留，测试层可 PASS。
- 系统性 follow-up：无；锁序覆盖扩展可作为 t108/t113 后续可选工作。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.test.ts:8-41` 覆盖 allInbox/favorite 六分类/account/group/folder 映射；`MessageList.test.tsx:882-1050` 断言 allInbox/account/folder/favorite/group 的 POST intent；`tests/mail_core/test_t113_sync_scope_matrix.py:108-216` 断言同一 scope 的 target 集合；前端 668 passed、定向 PG 52 passed。
- AC-0002：TICK-VALID，re_verified。矩阵 sent 用例断言同角色多别名全部纳入且 foreground；`test_sync_background_lineage.py:374-424` 断言 foreground 先于 maintenance background 准入；`tests/e2e/sent_sync_scope.spec.ts` 在 sent 视图点击同步并断言 scope 与列表刷新，E2E 32 passed。
- AC-0003：TICK-VALID，re_verified。`test_sync_backend_sync_requests.py:111-147` 断言唯一维护 plan 的 inbox foreground + 其余 background + discovery；`test_sync_mode_policy.py:60-116` 断言两套维护入口的唯一 plan；`test_accounts_api_pg.py:75-101` 断言初始化唯一 plan；`MessageList.test.tsx:979` 与 `test_view_intent_never_creates_background_targets` 断言视图意图无兄弟后台 target；旧端点 404/405 测试通过。
- AC-0004：TICK-VALID，re_verified。`test_sync_execution_tracking.py:139-174` 真实 delta handler + checkpoint 水位完成；`:273-305` baseline 后仍需 reconcile；`test_sync_background_lineage.py:253-325` 真实 discovery 触发展开；`:357-401` 断言 deferred/continued/superseded 不单独满足 target，satisfied 由数据水位产生；定向 PG 通过。
- AC-0005：TICK-VALID，re_verified。`test_sync_execution_tracking.py:225-270` 断言 transient failure deferred 后 target 仍 queued 且重试完成；`:206-222` 终态失败使 target/plan failed；`test_delta_cursor_invalid_request_feedback.py:100-190` 断言 superseded 后 target 保持 open 并可再准入；定向 PG 通过。
- AC-0006：TICK-VALID，re_verified。`test_sync_background_lineage.py:202-250` 覆盖同账号 foreground/background 单飞；`:328-371` 覆盖预算波次与不同账号并行；`:374-424` 覆盖 foreground 优先；`:427-464` 覆盖 group 波次；定向 PG 通过。
- AC-0007：TICK-VALID，re_verified。`MessageList.test.tsx:1066-1102` 断言后台未完成时保持 spinning 且不早显示 complete；`src/frontend/src/api/sync.test.ts` 断言无 deadline、取消、连续失败预算；`MessageList.tsx` 的同步进度只读 plan 状态；前端全量 668 passed。
- AC-0008：TICK-VALID，re_verified。`test_t113_migration.py:28-319` 覆盖旧 request/target/link 折叠、终态/未终态/空目标/重复目标/已删文件夹/历史后台请求、报告、`list_sync_plans` 与重跑；`:322-390` 覆盖 0013 失败回滚；`test_sync_execution_unit.py:23-32` 断言旧字段不在新模型；定向 PG 通过。
- AC-0009：TICK-VALID，re_verified。覆盖全视图 scope 矩阵、planner lane/wave/priority/admission、delta/metadata/discovery 数据驱动完成、五类 execution outcome、前端 plan 进度与 sent E2E；本轮 `npm test` 668 passed、`tsc -b`/`build`/desktop/contract/sensitive 通过、E2E 32 passed、定向 PG 87 passed；未发现 `.only`/`.skip`/注释断言/删除 expect 等弱化残留。
- AC-0010：TICK-VALID，re_verified。`test_t113_sync_scope_matrix.py:163-190` 与 `test_sync_requests_paused_folder.py:73-131` 断言 derived_view/folder_not_selectable/folder_deleted/account_sync_disabled 的零目标 reason；矩阵 `:119-160` 断言同角色多别名；`MessageList.test.tsx:979-1008` 断言 flagged/search/sort 不改变 intent；前端与定向 PG 通过。

coverage = 10 / 10

verdict: PASS

## Round 4 (2026-12-02T01:55:56+08:00)

- task：`t113_sync_scope_and_deferred_settlement`
- spec：`docs/tasks/t113_sync_scope_and_deferred_settlement/task.md`
- diff_anchor：`3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- target：`git diff 3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- round：4
- reviewed_at：2026-12-02T01:55:56+08:00

reviewed_scope: afd2b2c26907b84a

## Findings

### t0113_test_f0013 - 同步 plan 轮询与 1000ms waitFor 同额竞态导致 `npm test` 不稳定失败

- 严重度：important
- 锚点：AC-0009「`test_cmd` 与 `blackbox_verify` 全量通过」；差距：`test_cmd` 中的 `npm test` 4 次独立执行有 3 次退出码 1，失败点均为依赖 plan 轮询完成的 `waitFor` 在 1000ms 边界超时，gate 不可稳定通过。
- 位置：`src/frontend/src/api/sync.ts:13,88,95`、`src/frontend/src/test/render.tsx:37`、`src/frontend/src/components/SettingsModal.test.tsx:831,907`（对照 round-2/3 已提额的 `:694,722` 与 `src/frontend/src/components/MessageList.test.tsx:1096,1097`）
- 问题：`waitForSyncPlan` 默认先 `setTimeout(1000ms)` 再发第一次 GET（`SYNC_POLL_INTERVAL_MS = 1_000`），而组件测试等待 plan 结果使用 `waitFor` 默认超时 1000ms，两者同额。round-2 f012 仅把 `SettingsModal.test.tsx:694,722` 与 `MessageList.test.tsx:1091` 两处断言超时提到 3000ms，未覆盖其余等待 plan 轮询的用例。本轮独立复现：
    - `npm test` 第 1 次通过；
    - `npx vitest run` 第 2 次 `SettingsModal.test.tsx`（36 用例中 1 failed）；
    - `npx vitest run` 第 3 次 `Sidebar.test.tsx`（非本 diff 文件，亦受并行负载时序影响）；
    - `npm test` 第 4 次 EXIT=1，`SettingsModal.test.tsx > bulk-bar immediate sync waits for all selected account requests to finish, spins, and stays silent on success` 在 `:831` 断言 `.settings-bulk-bar` 应为 null 时元素仍在（等待 `waitForSyncPlan` 完成但 1000ms 已到）。
    - 上述失败用例单文件重跑均通过（`SettingsModal.test.tsx` 36/36、`Sidebar.test.tsx` 52/52），确认为并行负载下的时序竞态而非断言写错。
- 建议：把所有等待 plan 轮询结果的组件测试 `waitFor` 超时从默认 1000ms 提到 3000ms（含 `SettingsModal.test.tsx:831,907` 等），或让组件测试注入 `pollIntervalMs` 缩短 `waitForSyncPlan` 轮询间隔；避免用 1000ms 对 1000ms 的同额竞态作为 gate 证据。

## 结论

- 前轮 finding 复核：Round 3 本身 0 finding；Round 3 结论中列已消除的 f010/f011/f012 以当前 diff 复核——
    - `t0113_test_f0010`：维持已消除。`tests/mail_core/test_t113_sync_scope_matrix.py` 与 `MessageList.test.tsx:979` 的 folder+flagged/search/sort 断言仍在，定向 PG 与前端隔离运行通过。
    - `t0113_test_f0011`：维持已消除。`tests/mail_core/test_t113_migration.py:278-306` downgrade→upgrade 往返、`:322-390` 失败回滚仍在，定向 PG 53 passed 覆盖。
    - `t0113_test_f0012`：修不彻底（important）。仅 `SettingsModal.test.tsx:694,722` 与 `MessageList.test.tsx:1091` 被改为 3000ms，遗漏其余等待 plan 轮询的 `waitFor`（`SettingsModal.test.tsx:831,907` 等）；本轮 4 次全量前端执行 3 次失败。按新 finding `t0113_test_f0013` 计数，不复用 f012 ID，避免跨轮重复 ID 触发 `finding_id 重复` 门禁错误。
- 改测方向复核：无「迁就实现」的改测。本轮 planner.py（f014/f015）与迁移 0013（f016 索引）为代码修复，未改任何既有测试断言。
- 本轮新发现：1 条（`t0113_test_f0013`，important）。
- 未进表的提示：
    - f014/f015/f016 的代码修复未新增回归测试：`target_criterion_met` 对 account-less discovery 返回 False、`evaluate_open_targets` 先查 blocker、准入条件 UPDATE 行预取、以及 `ix_sync_runs_discovery_generation` 索引均无测试直接断言。前三者属窄并发窗口、后者属性能索引，code 轴已定级 minor，测试轴仅作覆盖提示，不单列 finding。
    - `src/frontend/src/lib/syncClientId.ts` 为新增交付文件但 `git status` 显示 `??`（未 `git add -N`），不出现在 `git diff` 中；reviewer 已直接读取其内容（`newSyncClientRequestId` 抽自原组件重复实现，MessageList/SettingsModal 均已 import），review scope 指纹 `afd2b2c26907b84a` 已按 worktree 全量绑定。建议派审前补 `git add -N`，属流程提示不影响本轮结论。
    - `Sidebar.test.tsx`（非本 diff 文件）在并行负载下亦出现 1 次 flake（isolated 52/52 通过），说明前端测试套件存在并行执行时序不稳，非 t113 单独引入；与 f013 同源，合并处置。
    - 本轮独立复验：后端定向 PG `-k "test_t113 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor"` 53 passed；E2E 32 passed（含 `tests/e2e/sent_sync_scope.spec.ts`）；敏感文档扫描 0 违规；`npm test` 1 次通过/3 次因 f013 flake 失败；隔离单文件重跑 SettingsModal 36/36、Sidebar 52/52 通过。模板 contract 因本机默认 python3 缺 pytest 未跑，沿用 Round 3 contract 389 passed/1 skipped 记录，未作为本轮独立证据。
- 总体判断：f014/f015/f016 修复未破坏既有测试覆盖，后端 PG、E2E 与前端隔离单测均通过；但 `npm test` 的 1000ms vs 1000ms 同额竞态在 4 次全量执行中 3 次失败，AC-0009 的 gate 稳定性不可信，`important` 未解决，测试层 FAIL。
- 系统性 follow-up：无新增 task；f013 建议在 t113 内收尾（属 round-2 f012 的残留处置），无需独立 tid。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/viewScope.test.ts:8-41` 覆盖 allInbox/六分类/account/group/folder 映射；`MessageList.test.tsx:882-1050` 断言各视图 POST intent 的 scope；`tests/mail_core/test_t113_sync_scope_matrix.py:108-216` 断言同一 scope 的 target 集合；定向 PG 53 passed、前端隔离运行通过。
- AC-0002：TICK-VALID，re_verified。scope matrix sent 用例断言同角色多别名全部纳入且 foreground；`test_sync_background_lineage.py:374-424` 断言 foreground 先于 maintenance background；`tests/e2e/sent_sync_scope.spec.ts` 在 sent 视图点击同步并断言 scope 与列表刷新，E2E 32 passed。
- AC-0003：TICK-VALID，re_verified。`test_sync_backend_sync_requests.py:111-147` 断言唯一维护 plan 的 inbox foreground + 其余 background + discovery；`test_sync_mode_policy.py:60-116` 断言两套维护入口唯一 plan；`test_accounts_api_pg.py:75-101` 断言初始化唯一 plan；`MessageList.test.tsx:979` 与 `test_view_intent_never_creates_background_targets` 断言视图意图无兄弟后台 target。
- AC-0004：TICK-VALID，re_verified。`test_sync_execution_tracking.py:139-174` 真实 delta handler + checkpoint 水位完成；`:273-305` baseline 后仍需 reconcile；`test_sync_background_lineage.py:253-325` 真实 discovery 触发展开；`:357-401` 断言 deferred/continued/superseded 不单独满足 target；定向 PG 通过。
- AC-0005：TICK-VALID，re_verified。`test_sync_execution_tracking.py:225-270` transient failure deferred 后 target 仍 queued 且重试完成；`:206-222` 终态失败使 target/plan failed；`:528-570` invalid credential / criterion-met 准入同事务收敛 plan；`test_delta_cursor_invalid_request_feedback.py:100-190` 断言 superseded 后 target 可再准入；定向 PG 通过。f014（account-less discovery evaluate）与 f015（准入条件 UPDATE）为窄并发修复，未新增测试属 minor 提示。
- AC-0006：TICK-VALID，re_verified。`test_sync_background_lineage.py:202-250` 同账号 foreground/background 单飞；`:328-371` 预算波次与不同账号并行；`:374-424` foreground 优先；`:427-464` group 波次；定向 PG 通过。
- AC-0007：TICK-VALID，re_verified。`MessageList.test.tsx:1066-1102` 断言后台未完成时保持 spinning 且不早显示 complete；`src/frontend/src/api/sync.test.ts` 断言无 deadline、取消、连续失败预算（含 `pollIntervalMs: 1` 消除自身时序竞态）；`MessageList.tsx` 同步进度只读 plan 状态；前端隔离单测通过。
- AC-0008：TICK-VALID，re_verified。`tests/mail_core/test_t113_migration.py:28-319` 覆盖旧 request/target/link 折叠、终态/未终态/空目标/重复目标/已删文件夹/历史后台请求、报告与重跑；`:322-390` 0013 失败回滚；`test_sync_execution_unit.py:23-32` 断言旧字段不在新模型；f016 新增 `ix_sync_runs_discovery_generation` 索引（`0013:516-521`），downgrade 同步删除（`:792`）；定向 PG 通过。
- AC-0009：TICK-VALID，re_verified。覆盖全视图 scope 矩阵、planner lane/wave/priority/admission、三类数据驱动完成、五类 outcome、前端 plan 进度与 sent E2E；本轮后端定向 53 passed、E2E 32 passed、前端隔离单测通过、敏感扫描 0 违规；未发现 `.only`/`.skip`/注释断言/删除 expect 残留。但 `npm test` 4 次全量执行 3 次因 `waitFor` 1000ms 与 plan 轮询 1000ms 同额竞态失败，gate 稳定性缺陷记为 `t0113_test_f0013`（important，阻断 PASS）。
- AC-0010：TICK-VALID，re_verified。`test_t113_sync_scope_matrix.py:163-190` 与 `test_sync_requests_paused_folder.py:73-131` 断言 derived_view/folder_not_selectable/folder_deleted/account_sync_disabled 零目标 reason；矩阵 `:119-160` 断言同角色多别名；`MessageList.test.tsx:979-1008` 断言 flagged/search/sort 不改变 intent；前端与定向 PG 通过。

coverage = 10 / 10

verdict: FAIL

## Round 5 (2026-12-02T02:05:15+08:00)

- task：`t113_sync_scope_and_deferred_settlement`
- spec：`docs/tasks/t113_sync_scope_and_deferred_settlement/task.md`
- diff_anchor：`3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- target：`git diff 3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0`
- round：5
- reviewed_at：2026-12-02T02:05:15+08:00

reviewed_scope: f24bec57b429029f

## Findings

无（0 条）。

## 结论

- 前轮 finding 复核：
    - `t0113_test_f0013`（round-4，important）已消除。根因是生产默认轮询间隔与组件测试 `waitFor` 同为 1000ms：本轮 `src/frontend/src/api/sync.ts:18` 已将 `SYNC_POLL_INTERVAL_MS` 从 `1_000` 改为 `200`，并在 `:100` 的首次 GET 前 `setTimeout(interval)` 使用新默认值。`MessageList.tsx:557` 与 `SettingsModal.tsx:311,390` 调用 `waitForSyncPlan` 均未传 `pollIntervalMs`，故组件测试实际以 200ms 轮询；`src/frontend/src/test/render.tsx:37` 的 `waitFor` 仍为 1000ms，现留出约 5 个轮询周期，同额竞态消失。
    - 独立复验：完整 `npm test` 连续 2 次 EXIT=0、各 668 passed（60 files）；round-4 失败的 `SettingsModal.test.tsx` 与 `MessageList.test.tsx` 连续 4 次 `npx vitest run` 均 86 passed。实现侧「4 次全量通过」自述不作为降级依据，本轮以自身 2 次全量 + 4 次定向为准。
- 改测方向复核：无「迁就实现」的改测。本轮相对 round-4 唯一交付改动是把生产常量 `SYNC_POLL_INTERVAL_MS` 1000→200 并补注释，未改任何既有测试断言；`src/frontend/src/api/sync.test.ts:98,113,130,145,151` 仍显式传 `pollIntervalMs: 1` 消除自身时序，非弱化。
- 本轮新发现：0 条。
- 未进表的提示：
    - `src/frontend/src/lib/syncClientId.ts` 仍为未跟踪（`??`，未 `git add -N`），不出现在 `git diff`；reviewer 已直接读取（`:1-7` 为 `newSyncClientRequestId` 抽取，MessageList/SettingsModal 均已 import），review scope 指纹 `f24bec57b429029f` 已按 worktree 全量绑定，非「reviewer 看不到」的交付。派审前补 `git add -N` 属流程提示，不影响结论。
    - Round-4 未进表的 f014/f015/f016 代码轴 minor 提示（account-less discovery evaluate、准入条件 UPDATE 预取、`ix_sync_runs_discovery_generation` 索引）未新增回归测试；本轮实现未再改动这些路径，测试轴维持覆盖提示，不单列 finding。
    - 本轮未重跑后端 PG 套件与 E2E；自 round-4 后相关实现与测试文件未改动（仅前端轮询常量变化），以代码/断言未变与 Round-3/4 的定向 PG、E2E 通过记录为依据，不加列新证据。
- 总体判断：round-4 唯一 blocker `t0113_test_f0013` 已真实修复并独立复验（2 次全量 + 4 次定向全绿），其余测试覆盖与 AC 证据相对 round-4 未削弱，无 critical/important 遗留，测试层 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`viewScope.test.ts:8-41` 与 `MessageList.test.tsx:882-1050` 的视图 intent scope 断言仍在 diff 中，本轮完整 `npm test` 668 passed 覆盖。
- AC-0002：TICK-VALID，re_verified。scope matrix sent 多别名 foreground 与 `tests/e2e/sent_sync_scope.spec.ts` 断言未变；未因本轮改动削弱。
- AC-0003：TICK-VALID，re_verified。`test_sync_backend_sync_requests.py`、`test_sync_mode_policy.py`、`test_accounts_api_pg.py` 的唯一维护 plan 断言及 `MessageList.test.tsx:979` 视图意图断言仍在。
- AC-0004：TICK-VALID，re_verified。`test_sync_execution_tracking.py` 与 `test_sync_background_lineage.py` 的数据驱动完成断言未变，Round-3/4 定向 PG 已通过。
- AC-0005：TICK-VALID，re_verified。`test_sync_execution_tracking.py` deferred/failed 与 `test_delta_cursor_invalid_request_feedback.py` superseded 断言未变。
- AC-0006：TICK-VALID，re_verified。`test_sync_background_lineage.py` lane/wave/priority/admission 断言未变。
- AC-0007：TICK-VALID，re_verified。`MessageList.test.tsx:1066-1102` 后台未完成不显示 complete 断言与 `api/sync.test.ts` 无 deadline 断言未变；轮询常量 200ms 不改变语义。
- AC-0008：TICK-VALID，re_verified。`test_t113_migration.py:28-390` 迁移与回滚断言未变。
- AC-0009：TICK-VALID，re_verified。本轮独立完整 `npm test` 2 次各 668 passed（60 files）、`SettingsModal.test.tsx`+`MessageList.test.tsx` 连续 4 次 86 passed，round-4 的同额竞态 blocker 已消除；未发现 `.only`/`.skip`/注释断言/删除 expect/弱化断言残留。
- AC-0010：TICK-VALID，re_verified。`test_t113_sync_scope_matrix.py:163-190`、`test_sync_requests_paused_folder.py:73-131` 零目标与 `MessageList.test.tsx:979-1008` flagged/search/sort 断言未变。

coverage = 10 / 10

verdict: PASS
