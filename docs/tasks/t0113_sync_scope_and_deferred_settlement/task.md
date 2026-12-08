# Task spec

## 背景

用户在 Gmail 网页发送邮件后，在 kkmail 点击「立即同步」，收件箱正常但「已发邮件」约 7.5 分钟后才出现。p116、p117 已确认两条直接缺陷：手动同步按钮没有把当前可见视图映射为同步作用域；同步任务延后到后继时，绑定在原始任务上的请求目标被提前结算 complete。但按开发铁律继续向上追溯，两者同源于同一个架构断层：**同步控制面没有一等公民的意图、计划与目标模型**。

当前实现把用户意图、调度拓扑、执行血缘和完成判定混在一起：

1. 前端 `ViewState`、列表查询 scope、同步按钮 scope 各自推导，没有单一真相；
2. A21 把「账号级刷新」在 `create_sync_request` 内部改写成「收件箱 + 子后台请求」，用户意图被调度方案替换；
3. t082 已为 delta 引入数据水位，但 discovery/metadata 仍由 `SyncRequestTargetJob` + `needs_successor` 的 job 链接决定完成，形成双结算权威；
4. `create_sync_request` 直接展开并 enqueue 全部 job，队列、账号租约与容量重试充当事实调度器，sync-all 产生账号×文件夹级 job 风暴；
5. 前端的 `background_request_id` / `pollBackgroundSync` / 120 秒上限把可观测性绑死在父子请求拓扑上。

本 task 不再做症状级修补，而是重建同步控制面：`SyncIntent → SyncPlan → SyncTarget → SyncExecution`。用户可见的同步单位是 plan；target 是计划中的数据目标；execution 是可重试、可延后、可被替代的执行尝试。target 完成只由数据目标是否满足决定，execution 结束不再直接结算 target。

产品总原则：**视图同步 = 同步当前视图正在显示的数据范围；账号级全量维护 = 只在设置页「立即同步」与新账号初始化时发生。** 视图同步不附带兄弟文件夹后台目标，避免用户只想刷新已发送却触发整个账号的全目录后台扫描。

## 契约区

### 范围

- 引入统一的同步意图模型（`SyncIntent` 或等价命名）：scope 至少覆盖 `account` / `group` / `folder` / `folder_role` / `all`，携带 mode、trigger、priority class 与 client request id。
- 前端所有「立即同步」入口从同一个视图作用域解析器生成 `SyncIntent`；列表查询与同步共用同一 scope 真相，不再有第二套推导。
- 视图同步遵循「同步当前视图显示的数据范围」：所有收件箱与所有未读（全局、分组或账号级）→ 对应作用域内各启用账号的收件箱；其余全局、分组或账号级分类 → 该作用域内该角色的全部文件夹；文件夹视图 → 该文件夹本身；账号视图（若存在或从持久化恢复）→ 该账号的收件箱。未读、已标记、搜索与排序只是列表过滤，不改变同步目标。视图同步的 target 全部为前台，不附带兄弟文件夹后台目标。
- 设置页单账号/全局「立即同步」与新账号初始化是账号级维护意图，使用 A21 拓扑：收件箱前台 + 其余可同步文件夹后台；它们与视图同步共用同一 plan/target 模型，但不再产生父子请求。
- 派生只读视图、不可选结构节点、已消失文件夹与同步停用账号解析为零目标并给出明确状态；同一账号同一角色的多个别名文件夹全部纳入 target。
- HTTP API 暴露统一同步意图入口；删除 account/all 两套隐式 scope 语义。OpenAPI 与前端 generated schema 同步重生成。
- 引入 `SyncPlan` / `SyncTarget` / `SyncExecution`（或等价命名）一等公民模型。background 是 target/execution 的调度属性，不再是独立子请求；不再有 `parent_request_id` / `background_request_id` / `background_state`。
- 引入 planner / admission control：按账号分 lane、按 foreground/background 分类、按波次展开 group/all 范围，并在全局连接预算内准入；账号内单飞由 plan/lane 保证，不再依赖 `exclude_busy_lease_accounts` 隐式串行。
- target 完成改为数据驱动：delta 由 checkpoint 水位覆盖目标、metadata 由 baseline + reconcile 完成、discovery 由 generation 完成；`SyncExecution` 显式记录 `satisfied` / `deferred` / `continued` / `superseded` / `failed`，只有 satisfied 才允许 target satisfied。
- 前端订阅 plan/target 级进度，删除父子后台请求轮询与 120 秒上限；后台 target 未完成不得显示 complete。
- 破坏性数据库迁移：旧 `sync_requests` / `sync_request_targets` / `sync_request_target_jobs` 数据迁移到新模型或给出明确终态；不保留双写、兼容读取或旧字段回退。
- 更新 spec、architecture、domain 文档与测试矩阵。

### 非范围

- 不改 IMAP/Graph 协议适配、连接预算算法、fencing、租约、限流退避与分页实现的内部逻辑；planner 只消费既有容量/租约原语。
- 不改全夹巡检周期、IDLE 会话生命周期、正文归档、远端写回与搜索。
- A21 只作为设置页/初始化的账号级维护拓扑保留；视图同步不再附带兄弟文件夹后台目标，这是相对现状的明确行为变更。
- 不新增发信、联系人、系统通知或浏览器扩展。
- 不保留任何旧 API、旧字段、旧表或旧前端轮询的兼容层；旧数据只做一次性迁移，不做双写。
- 不在本 task 内处理生产部署、push 或运行中容器；迁移验证使用隔离数据库。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：任一视图点击「立即同步」生成的同步意图与该视图列表 scope 完全一致：所有收件箱与所有未读（全局、分组或账号级）→ 对应作用域内各启用账号的收件箱；其余全局、分组或账号级分类 → 该作用域内该角色的全部文件夹；文件夹视图 → 该文件夹；账号视图（若存在或从持久化恢复）→ 该账号的收件箱。不存在第二套同步作用域推导，也不存在视图有 scope 而意图丢失 folder/role 的分支。
- [x] AC-0002：视图同步产生的 target 全部为 foreground，其调度优先于任何 maintenance background target；在某个账号的已发送文件夹点击同步，只前台同步该账号的已发送文件夹（多个同角色别名全部纳入），新邮件在 target satisfied 后可见，不依赖巡检、后台发现或账号级全量维护。
- [x] AC-0003：视图同步只产生视图显示范围内的 target，不附带兄弟文件夹后台目标；设置页单账号/全局「立即同步」与新账号初始化作为账号级维护意图，产生唯一的 plan（收件箱 foreground + 其余可同步文件夹 background）。任何场景都不存在 parent/child 同步请求、`background_request_id`、`background_state` 或第二个用户可见请求。
- [x] AC-0004：每个 target 的 satisfied 只由其 completion criterion 决定：delta 由 checkpoint 水位覆盖目标、metadata 由 baseline + reconcile 完成、discovery 由 generation 完成；任何 execution 结束（包括 deferred / continued / superseded）不得单独使 target satisfied。
- [x] AC-0005：execution 因容量、限流、租约冲突或分页未耗尽而 deferred/continued 时，target 保持 pending/running，planner 继续排下一次 execution；execution 终态 failed 时 target failed；不存在请求 complete 但目标数据未落库的状态。
- [x] AC-0006：planner 保证同账号 target 串行单飞、不同账号可并行；foreground target 先于 background target；全局、分组与全部维护范围展开为受全局连接预算约束的波次，不产生超过预算的并发连接或无界 job 风暴。
- [x] AC-0007：前端同步进度来自 plan/target 状态；后台 target 未 satisfied 前不得显示 complete；不存在 120 秒等待上限、`background_request_id` / `background_state` / `pollBackgroundSync` 或父子请求拼接的进度文案。
- [x] AC-0008：旧结构与旧语义被删除：父子同步请求、background scope 键、`needs_successor`、`migrate_waiting_links`、job-link completion authority、account/all 专用同步端点均不再存在；旧数据迁移到新模型后报告、列表与未终态请求行为一致，迁移可重复执行且失败可回退。
- [x] AC-0009：测试覆盖全视图 scope 映射、planner lane/wave/priority/admission、三类 target 的数据驱动完成、五类 execution outcome、前端 plan 进度与 sent 文件夹 E2E；`test_cmd` 与 `blackbox_verify` 全量通过，无弱化断言或临时补丁残留。
- [x] AC-0010：派生只读视图、不可选结构节点、已消失文件夹与同步停用账号解析为零目标并给出明确状态，不产生任务也不误报完成；同一账号同一角色的多个别名文件夹全部纳入 target；未读、已标记、搜索与排序只影响列表显示，不改变同步目标。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001/002/003/007/010 由前端组件测试、API 契约测试与 stubApi E2E 验证；AC-0004/005/006/008 由 PostgreSQL 集成测试驱动真实 plan/target/execution 与迁移验证；AC-0009 由门禁命令实际执行结果验证。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：p116、p117（2026-11-30 核实；生产证据：request `13a29749-8a52-4600-ad79-e0e83b1ef955`、后台 request `871aba51-6df8-40d2-9ad3-ae06d29dc4d3`、discovery `bb798744-8e42-41bd-8ee9-5343f5fc7dcd` 与后继 `e34e2727-8e9d-4c58-9f81-7a40665c622d`、sent delta `07ddd50b-a9d0-408f-9b28-7659643db14c`；12:57:02Z 发送 → 13:04:29Z 入库；`.scratch/repro_sent_manual_sync_scope.py` 稳定复现 scope 与提前结算两项机制）

### 有意不测

- 真实 Gmail/Graph 服务商差异：协议适配不在本 task 范围；以内存 provider + 真实 PostgreSQL 驱动 plan/target/execution 与迁移。
- 40 账号生产容量风暴的端到端时延：外部负载相关；本 task 只断言 planner 的账号 lane、优先级与预算准入，不承诺特定时延。
- 现有生产实例在线升级：迁移使用隔离数据库和备份恢复演练；生产部署另行操作。

### 测试策略

- 视图作用域矩阵：覆盖所有收件箱/所有未读、全局六分类、账号级六分类、分组六分类、任意文件夹、文件夹 + 未读/已标记/搜索、账号视图、派生只读视图、不可选结构节点、已消失文件夹、同步停用账号与同角色多别名；逐项断言 target 集合、前/后台分类与零目标状态。
- 维护意图：设置页单账号/全局「立即同步」与新账号初始化分别断言唯一 plan、收件箱 foreground + 其余可同步文件夹 background；视图意图不得产生兄弟文件夹后台 target。
- 后端 PostgreSQL：种多账号、多文件夹（inbox/sent/drafts/trash/junk/自定义）与不同 baseline 状态，驱动真实 `SyncIntent` 创建、planner 展开、execution 认领/延后/续跑/替代/失败，断言 plan/target 状态与数据水位一致；覆盖 discovery、metadata、delta 三类 completion criterion。
- 迁移：从旧 `sync_requests` / targets / links 的真实形状升级到新模型，覆盖终态、未终态、空目标、重复目标、已删除文件夹与历史后台请求；断言迁移后 plan/target 可继续执行或明确失败，且降级可回退。
- 前端：`MessageList.test.tsx` 覆盖 folder/favorite/group/account/allInbox 的同步意图 scope；plan 进度组件测试覆盖 foreground/background target 并存、后台未完成不显示 complete；stubApi E2E 在 sent 视图点同步并断言请求 scope 与列表刷新。
- 回归：`test_sync_inbox_first.py`、`test_sync_background_lineage.py`、`test_sync_execution_tracking.py`、`test_sync_successor_binding_backfill.py`、`test_accounts_api_pg.py` 按新模型重写或删除旧语义测试，不允许把旧预期就地改成当前输出。
- 门禁：`test_cmd`、`blackbox_verify` 与后端 PG 套件全量通过。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。现有 `resolve_sync_targets`、`SyncCheckpoint` 水位、`SyncRun` generation、`connection_slots` 容量原语与 A21 语义均已核实；本 task 是内部模型重构，不依赖未核实外部契约。

### 风险与回退

- 风险：控制面重构同时改动请求模型、调度、结算、API、前端与迁移，单次变更面大；以数据驱动结算和 planner 单测/集成测试分层收敛，实施中按 AC 分批验证但只交付一个实现 commit。
- 风险：旧未终态请求迁移后可能因目标不可重建而悬挂；迁移必须为每个旧 target 给出 satisfied / failed / 可继续执行三种明确结果，并保留诊断。
- 风险：破坏性迁移影响生产数据；迁移前验证备份可恢复，迁移脚本可重复执行且提供降级路径，生产数据未经批准不直接删除。
- 回退：回退实现 commit 与迁移降级；不保留旧字段双写，回退以数据库备份/降级为唯一路径。

### 依赖与约束

- 依赖：t082 的 delta 数据水位、t090 的 execution_origin 血缘、t094 的 watermark/索引契约与 A21 账号级维护原则；不新增 task 依赖。
- 冲突：t107（失败域与后台恢复生命周期）与 t108（同步写路径原子性、锁序与 full-scan 状态机）修改同一同步写入/失败域；本 task 与二者串行，避免同一批文件并发修改。
- 约束：full review；破坏性 API/DB 变更；迁移、备份与降级按项目数据安全约定执行；不引入兼容层。

### Finalization 时更新的 blueprint

- `docs/specs/mail_sync_and_storage.md`：以 SyncIntent/Plan/Target/Execution 重写 A21 与同步请求完成判定章节；明确「视图同步 = 视图显示范围，设置页/初始化 = 账号级维护」，删除父子后台请求与 `needs_successor` 语义。
- `docs/blueprint/architecture.md`：更新 t082「同步请求完成判定」为数据驱动的 plan/target 结算；补充 planner/admission 与账号 lane。
- `docs/blueprint/domain.md`：以新 plan/target/execution 实体替换 `sync_requests` / `sync_request_targets` / `sync_request_target_jobs` 说明。
- `docs/blueprint/testing.md`：更新同步控制面测试矩阵与迁移/降级验证命令。
