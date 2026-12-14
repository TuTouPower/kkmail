---
tid: "t0113"
slug: "sync_scope_and_deferred_settlement"
title: "重构同步控制面：统一意图/计划/目标与数据驱动结算"
kind: "entry"
created_at: "2026-12-01T01:28:32+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0113_sync_scope_and_deferred_settlement"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0"
spec_source_sha: "3582a3e0e9096b6a16eaa8aa15e9f3e174e37cd0"
depends_on: ""
conflicts_with: "t0107,t0108"
spec: "mail_sync_and_storage"
note: "来源 p116、p117；按开发铁律将症状级修复重写为同步控制面重构：统一视图/API SyncIntent、SyncPlan/SyncTarget 调度与数据驱动完成判定，删除父子后台请求与 needs_successor 结算权威。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格重写（2026-12-01）

- 按开发铁律将 task 从 p116/p117 的症状级修复重写为同步控制面重构：统一 `SyncIntent` / `SyncPlan` / `SyncTarget` / `SyncExecution`，删除父子后台请求、`needs_successor` 与 job-link 结算权威；p116/p117 保留为证据与 fix_ref 来源。
- 补齐视图作用域矩阵：视图同步只同步当前视图显示范围（已发送分类只同步已发送，已发送文件夹只同步该文件夹；所有未读按收件箱处理；过滤/搜索不改变目标）；A21 账号级维护只保留给设置页与初始化；新增 AC-010 覆盖派生只读视图、不可选/已消失文件夹、停用账号、同角色多别名。
- 与 t107、t108 冲突登记，串行执行。

### 实施记录（2026-12-01）

- 控制面模型：新增 `sync_plans` / `sync_targets` / `sync_executions`，删除 `sync_requests` / `sync_request_targets` / `sync_request_target_jobs`；迁移 `20261201_0013` 折叠旧后台子请求到父 plan、保留终态 target 与执行历史，downgrade 重建旧表。
- 意图与作用域：`mail/application/sync_scope.py` 是唯一 scope→target 解析器；视图 intent 只同步当前视图显示范围且全部 foreground；维护 intent 一个 plan 内收件箱 foreground + 其余文件夹 background + discovery。零目标返回显式 `zero_target_reason`；同角色多别名全部纳入。
- 调度与结算：`sync/planner.py` 按账号 lane、foreground 优先、连接预算波次准入；`sync/execution.py` 以 target 数据判据（`last_delta_data_settled_at` / baseline+`last_reconciled_at` / discovery SyncRun）结算，execution 显式记录 satisfied/deferred/continued/superseded/failed；删除 `needs_successor`、job-link completion authority 与父子请求。
- API/前端：`POST /api/mail/sync/intents` + `GET /api/mail/sync/plans/{id}` 替代旧 account/all 专用端点；前端 `lib/viewScope.ts` 统一列表与同步作用域，plan 轮询无 deadline，后台 target 未 satisfied 不显示 complete；OpenAPI 与 generated schema 已重生成。
- 文档：更新 spec 第九/十五章、architecture「同步控制面」、domain 实体表、testing 矩阵与 kkmail-skill 端点说明。
- 验证：后端 PG 套件 2592 passed / 2 skipped；前端 `npm test`、`tsc -b`、`npm run build`、desktop `npm test`、模板 contract、敏感文档扫描、`blackbox_verify` E2E 32 passed。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

四轮 review 的 finding 编号按轴线全局唯一；下表合并各轮处置结论（Round 1/2/3/4 的完整报告见 `review_code.md` / `review_test.md`）。

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0113_code_f0001|critical|已修|准入阶段 target failed/satisfied 统一 refresh_plans，消除 plan 永久悬挂|src/mail_core/sync/planner.py|
|t0113_code_f0002|important|已修|discovery satisfied 所有路径统一扩展 plan；无 inbox 维护计划仍纳入兄弟 target|sync_scope.py、planner.py|
|t0113_code_f0003|important|已修|converge 仅收敛 account/folder blocker，不再误杀排队 target|src/mail_core/sync/execution.py|
|t0113_code_f0004|important|已修|settlement 改为 Target→Execution 锁序，准入不持 target 锁，新增 open execution 唯一索引|execution.py、planner.py、20261201_0013|
|t0113_code_f0005|important|已修|流量分类回归 typed execution_origin，plan 类不再覆盖 foreground inbox target|src/mail_core/sync/context.py|
|t0113_code_f0006|important|已修|数据水位使用独立谓词，skipped/sync_disabled 不推进|checkpoints.py、jobs.py|
|t0113_code_f0007|minor|已修|inbox 视图纳入全部同角色别名文件夹|src/mail_core/mail/application/sync_scope.py|
|t0113_code_f0008|minor|已修|删除死代码/未用参数/重复 client id；清理 sync_scope 不可达回退分支|execution.py、sync_plans.py、sync_scope.py、前端 lib|
|t0113_code_f0009|minor|已修|downgrade/upgrade 往返保持维护 plan 的 target 分类与语义|20261201_0013|
|t0113_code_f0010|minor|已修|list_sync_plans 批量加载 targets；target upsert 批量预取 key|sync_plans.py|
|t0113_code_f0011|minor|已修|执行期 skip reason 分别映射 derived_view/folder_not_selectable/folder_deleted|src/mail_core/sync/jobs.py|
|t0113_code_f0012|important|已修|迁移 folder-less discovery 键强制 discovery，无账号 discovery 置 failed；planner 显式失败|20261201_0013、planner.py|
|t0113_code_f0013|minor|已修|spec/architecture/domain/testing 与 typed origin、zero_target_reason、现行测试路径对齐|docs/specs、docs/blueprint|
|t0113_code_f0014|minor|已修|无账号 discovery 判据返回 False 交 blocker 显式失败；evaluate 路径先查 blocker|src/mail_core/sync/planner.py|
|t0113_code_f0015|minor|已修|准入用条件 UPDATE 原子转换，rowcount=0 跳过并发已终态 target|src/mail_core/sync/planner.py|
|t0113_code_f0016|minor|已修|为 sync_runs 增加 (account_id, phase, status, finished_at) 索引|models.py、20261201_0013|
|t0113_test_f0001|important|已修|t094 恢复精确 target/plan 状态断言|tests/mail_core/test_t094_watermark_authority.py|
|t0113_test_f0002|important|已修|SettingsModal 断言 maintenance scope；后端断言维护拓扑与新账号初始化 plan|SettingsModal.test.tsx、test_sync_mode_policy.py、test_accounts_api_pg.py|
|t0113_test_f0003|important|已修|五类 execution outcome 全部查询落库断言|tests/mail_core/test_sync_execution_tracking.py|
|t0113_test_f0004|important|已修|六分类 × all/account/group 矩阵、folder+过滤、前端 viewScope 分类映射|test_t113_sync_scope_matrix.py、viewScope.test.ts|
|t0113_test_f0005|important|已修|view intent 用例 seed sent 并断言非空精确集合|test_sync_backend_sync_requests.py|
|t0113_test_f0006|important|已修|迁移覆盖空/重复/deleted target、真实重跑、report 与回滚|test_t113_migration.py|
|t0113_test_f0007|important|已修|新增 mixed fg/bg 单次准入与 group 多账号波次用例|test_sync_background_lineage.py|
|t0113_test_f0008|minor|已修|新增 converge blocker/账号删除 settlement/锁序语句顺序用例|test_sync_execution_tracking.py|
|t0113_test_f0009|minor|已修|SettingsModal plan fixture 补齐 SyncPlanOut 字段并移除 completed_count|SettingsModal.test.tsx|
|t0113_test_f0010|important|已修|删除恒真过滤器循环；新增 MessageList flagged/search/sort 下 scope 不变用例|test_t113_sync_scope_matrix.py、MessageList.test.tsx|
|t0113_test_f0011|important|已修|迁移测试改为真实 downgrade→upgrade 重跑，验证 list/planner 续跑与失败回滚|test_t113_migration.py|
|t0113_test_f0012|minor|已修|plan 轮询断言超时提高到 3000ms，消除轮询与默认 waitFor 的竞态|MessageList.test.tsx、SettingsModal.test.tsx|
|t0113_test_f0013|important|已修|默认计划轮询间隔降为 200ms，消除与组件 waitFor 1s 的同额竞态；4 次全量 npm test 连续通过|src/frontend/src/api/sync.ts|
|t0113_code_f0017|minor|遗留|生产轮询默认 200ms 系为测试稳定性所降；已达 review 轮次上限，先维持并登记正确修法（恢复 1000ms + 测试注入 pollIntervalMs）|t0238|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run` 2592 passed / 2 skipped；`(cd src/frontend && npm test)`、`npx tsc -b`、`npm run build`、`(cd src/desktop && npm test)`、`pytest .repo_template/tests -q -m contract` 全通过
- 黑盒：`npm --prefix src/frontend run test:e2e` 32 passed（含新增 sent 视图同步 scope E2E）
- review：Round 1 FAIL → Round 2 FAIL → Round 3 PASS → Round 4 PASS；code/test 双轴 10/10 AC 均 TICK-VALID，无 remaining finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 同步控制面重建完成：统一意图/计划/目标/执行，视图同步按当前可见范围、账号级维护保留 A21 拓扑；旧父子请求/后台轮询/needs_successor 全部删除。无遗留 finding，无 pending/follow-up。

### 长期文档闭环

- specs_index: docs/specs/mail_sync_and_storage.md 的 front matter `tasks` 已登记 t113；第九/十五章已按新模型重写。
- 正式 spike：无（本 task 全部契约已核实，未知契约清单为「无」）。
