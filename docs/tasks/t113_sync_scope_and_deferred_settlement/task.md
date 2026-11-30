# Task spec

## 背景

用户在 Gmail 网页发送邮件后，在 kkmail 点击「立即同步」，收件箱正常但「已发邮件」约 7.5 分钟后才出现。排查确认两条独立缺陷：手动同步按钮没有把当前可见文件夹/分类映射为同步作用域，非收件箱文件夹只能依赖 A21 后台目录发现或 20 分钟巡检；同时，同步任务因容量、限流、租约冲突或分页未耗尽而派发后继时，绑定在原始任务上的同步请求目标被提前结算 complete，后台请求在前台显示已完成但实际数据仍未落库。两项共同导致「同步完成但目标文件夹仍空」的用户可见症状。来源 p116、p117。

## 契约区

### 范围

- 前端「立即同步」按当前视图映射同步作用域：文件夹视图同步该 `folder_id`；已发送/草稿/废纸篓/垃圾邮件等角色分类视图同步对应 `folder_role`；分组分类视图同步该分组内账号的对应角色；账号视图、所有收件箱视图保持现有 A21 语义。
- HTTP 手动同步 API 暴露 `folder_id` / `folder_role` 作用域；folder-scoped delta 使用前台优先级，不再落入后台目录发现链。
- 同步请求结算语义：任务因容量、限流、租约冲突、分页未耗尽等原因派发后继时，绑定该任务的 open 同步目标迁移到后继并随后继终态结算；仅为 CLAIMED 期间新到 target 创建的 `needs_successor` 后继保持现有语义。
- 补齐前端、API 契约、后端 PG 集成与必要的黑盒测试，覆盖 p116、p117 列出的全部已确认位点。

### 非范围

- 不调整 A21 账号级「收件箱前台 + 其余文件夹后台」的基本拓扑；账号视图与所有收件箱视图仍按该契约工作。
- 不调整全夹巡检周期、IDLE 机制、provider 连接预算/熔断策略或 sync-all 的账号级限流；本次实例的 1254 次 `ProviderCapacityUnavailable` 属负载放大因素，另案处理。
- 不新增发信、联系人、系统通知或浏览器扩展能力。
- 不改设置页同步按钮的账号级语义（保持在 A21 账号级作用域内），除非实现中发现与 AC-003 冲突。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：在任一可同步文件夹视图（含自定义文件夹与系统文件夹）点击「立即同步」，前台同步请求的目标包含当前文件夹；该文件夹的 delta 任务优先级严格高于后台目录发现，发送后的新邮件不依赖 20 分钟巡检即可进入该文件夹列表。
- [ ] AC-002：在「已发送」「草稿」「废纸篓」「垃圾邮件」等角色聚合视图（全局收藏分类或分组分类）点击「立即同步」，请求目标为该作用域内所有启用账号的对应角色文件夹，而不是各账号收件箱。
- [ ] AC-003：账号视图、所有收件箱视图与设置页单账号/全局同步保持现有 A21 落地：收件箱前台优先结算，其余文件夹进入后台请求；不产生重复目标，也不遗漏账号作用域内的既有目标。
- [ ] AC-004：当 discovery、metadata 或 delta 任务因容量、限流、租约冲突或分页未耗尽而创建后继时，绑定该任务的同步请求目标不得在原始任务完成时结算；请求保持 queued/running，链接迁移到后继，并随后继完成或终态失败结算。
- [ ] AC-005：当后继仅因 CLAIMED 任务执行期间到达的新 target 而创建时，原本已满足的 target 仍在原任务完成时结算，只有新 target 等待后继（保留现有 `needs_successor` 语义）。
- [ ] AC-006：后台同步请求在延后后继未完成前，`background_state` 不得为 complete；前端在收件箱主请求完成后继续显示后台同步进度，直到后继完成或终态失败。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：p116、p117（2026-11-30 核实；生产证据：request `13a29749-8a52-4600-ad79-e0e83b1ef955`、后台 request `871aba51-6df8-40d2-9ad3-ae06d29dc4d3`、discovery `bb798744-8e42-41bd-8ee9-5343f5fc7dcd` 与后继 `e34e2727-8e9d-4c58-9f81-7a40665c622d`、sent delta `07ddd50b-a9d0-408f-9b28-7659643db14c`；延迟 12:57:02Z 发送 → 13:04:29Z 入库；`.scratch/repro_sent_manual_sync_scope.py` 稳定复现两项机制）

### 有意不测

- 真实 Gmail 服务端发送后同步：外部服务依赖，AC-001 用 stub provider + PG 集成测试验证 folder-scoped 目标与优先级；真实环境行为由既有手工/部署验证覆盖。
- 40 账号容量风暴下的端到端时延：负载与环境相关，不在本 task 的确定性验收范围；只断言可见文件夹请求优先级高于后台发现。

### 测试策略

- 后端 PG 集成：种 inbox + sent + 自定义文件夹，分别发起账号级、folder_id、folder_role 请求，断言 request targets、job priority 与不产生额外后台请求；覆盖全局收藏与分组作用域。
- 结算：对 discovery capacity/rate-limited、metadata lease-busy/capacity/rate-limited/unexhausted、delta lease-busy/capacity/rate-limited/fencing/unexhausted 每条延后路径，创建请求后 claim job、触发延后，断言 request 不终态、link 迁移到后继；再运行后继断言 complete；保留 `test_claimed_job_request_completes_after_successor_pass` 语义。
- 前端：`MessageList.test.tsx` 按 folder/favorite/group/account/allInbox 断言同步请求作用域参数；`sync.test.ts`/API client 断言新参数序列化；stubApi E2E 在 sent 视图点同步并断言请求目标与列表刷新。
- 回归：`test_sync_inbox_first.py`、`test_sync_background_lineage.py`、`test_sync_execution_tracking.py`、`test_accounts_api_pg.py` 保持通过或按新语义补测。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。application 层 `resolve_sync_targets` 已支持 `folder_id`/`folder_role`，本 task 仅补齐 HTTP 与前端映射；A21 账号级语义已在 `docs/specs/mail_sync_and_storage.md` 第十五节定义。

### 风险与回退

- 风险：请求结算语义改动可能让请求在后继终态失败时悬挂；实现须把后继终态失败映射为该请求 failed，并补测试。
- 风险：前端作用域映射可能回归账号/所有收件箱行为；用 AC-003 与现有测试保护。
- 回退：回退本 task 单个实现 commit 即可；无数据库迁移，无数据格式变更。

### 依赖与约束

- 依赖 p116、p117 的已确认根因与复现；不依赖其他 task。
- 前端与后端契约同步修改，需同步 OpenAPI 生成物（`schemas/openapi.json`、`src/frontend/src/api/generated/schema.ts`）。
- 不破坏既有 `needs_successor` 语义与 t082 的“目标只关联真实存在的 WorkerJob”契约。

### Finalization 时更新的 blueprint

- `docs/specs/mail_sync_and_storage.md`：A21 第十五节补充可见文件夹/角色作用域手动同步；同步请求完成判定补充延后后继迁移。
- `docs/blueprint/architecture.md`：t082「同步请求完成判定」补充延后/续跑后继的链接迁移语义。
