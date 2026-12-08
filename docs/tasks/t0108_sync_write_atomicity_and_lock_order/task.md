# Task spec

## 背景

同步写路径存在三个同源的权威分裂：

1. 远程推送按 100 条分片执行，前序分片成功结果已写入 `results_map`，但任一分片抛异常后 `_resolve_settlement_outcome` 完全忽略 `results_map`，把全部操作按该异常结算。远端已 move/trash 成功的操作被标失败并重试，本地 `message_locations` 与服务器分叉；未执行分片也被直接置 FAILED。容量异常走整批 defer 捷径，也会把已经成功的分片重新排队。
2. 模块与测试声明事务锁序为 Targets 先于 Bindings，但 `complete_job` 在持有 job 行锁后先执行 `migrate_waiting_links` 的 link UPDATE，再在 `settle_job_links` 中锁 target；`fail_open_targets`/`converge_stalled_targets` 走 Target→Link，形成 40P01 死锁窗口。
3. `mode="full"`、`requested_generation`、`scan_generation` 的 HTTP/应用入口不存在，却保留整套代际状态机与数据库列；同时存在 `sync:` 与 `sync-folders:` 两套文件夹发现 dedupe key，`sync_account_folders` 的 `lease_busy` 不带 followup，会被当作真实失败。收尾写入块只在成功路径释放账户 lease，异常时租约保留到 TTL。

根因是“批量执行结果”“事务锁序”“扫描状态”都没有单一权威：批量异常覆盖逐项结果，锁序靠注释与分散实现，不存在的 full 请求仍保留状态机，失锁后仍假设可以 PENDING 重排。按开发铁律，建立逐项结算、明确“已执行/结果未知/未执行”三态，统一 Target→Link 锁原语，删除不可达的 HTTP full 入口但保留基线重建，统一 dedupe key 与 lease 释放。

## 契约区

### 范围

- 远程推送：逐项结果优先结算；区分“有逐项结果”“已发出但结果未知”“明确未执行”三态；已成功项持久化，未知项不得盲目重放 move/trash，未执行项按 defer/retry；容量异常不得把已完成分片重新排队。
- 失锁：fencing 丢失后立即停止继续发送；已发出但未知的操作保持 IN_PROGRESS 供对账，不由过期执行者回写；未执行项在安全条件下回到 PENDING；两个 Worker 竞争时只有当前 lease 持有者能结算。
- 锁序：抽取唯一的 request targets 锁定原语；`complete_job`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job` 等所有入口统一 Target→Link；等待 successor 的 waiting-only target 也必须在首条 link UPDATE 前锁定。
- full-scan：删除无 HTTP/应用入口的 `mode="full"` 请求与代际状态机（`requested_generation`/`scan_generation` 运行路径与列）；保留初次历史基线、游标失效重建、`full_scan_complete` 与“完整扫描后才允许 reconcile”的现行生产路径；迁移明确历史 full 请求、活跃 job/payload、存量 checkpoint 的处置，并提供可验证的 downgrade 数据恢复路径。
- 文件夹发现 dedupe：统一为 `sync:{account_id}` 一个 key；覆盖用户同步、账号初始化、恢复 sweep、远程 move 兜底四类入口；旧键在途 PENDING/CLAIMED job 有明确合并/收敛策略；`lease_busy` 带 followup、不消耗失败预算，并沿用 t090 前台优先/后继规则。
- 账户 lease：`sync_account_folders` 与 `sync_folder_metadata` 的收尾写库块使用独立事务的 try/finally 或上下文管理器；异常释放 lease 后原样抛出；释放失败不得掩盖原异常；旧 lease 所有者不得释放新 lease。

### 非范围

- Gmail 标签派生视图成员生命周期（t109）。
- 远程推送的 provider 协议实现与批量命令格式。
- Worker 调度算法与连接预算参数。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：200+ 条远程操作按分片执行时，第一分片成功、第二分片抛非瞬时异常后，第一分片的操作保持 DONE 且本地 move/trash 状态持久化；第二分片区分“已发出但结果未知”和“明确未执行”，未知项不盲目重放并进入对账，未执行项按 retry_after 延迟重试。
- [x] AC-0002：分片过程中出现容量异常时，已成功的逐项结果不重新排队；未执行项按容量 defer；fencing 丢失后停止继续发送，过期执行者不得回写；未知操作保持 IN_PROGRESS，未执行项在安全条件下回到 PENDING，两个 Worker 场景验证新 claim 不被旧结果清除。
- [x] AC-0003：`complete_job` 在存在 successor 与 waiting-only target 时，先锁定该 request 的全部 target（含仅等待 successor 的 target）再执行首条 link UPDATE；`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job` 走同一 `Target→Link` 顺序；双事务覆盖“关闭 target”与“完成 job”竞争。
- [x] AC-0004：生产 HTTP/应用层只产生 delta 与文件夹发现请求；初次历史基线、游标失效重建、`full_scan_complete` 与完整扫描后 reconcile 仍可用；无 HTTP full 入口、代际运行路径与列；迁移覆盖历史 full 请求、活跃 job/payload、存量 checkpoint 的处置，downgrade 有可验证数据恢复路径；active spec 同步修订基线/重建语义。
- [x] AC-0005：用户同步、账号初始化、恢复 sweep、远程 move 兜底四类入口统一使用 `sync:{account_id}`；旧键在途 job 有明确合并/收敛结果；并发前台请求按 t090 前台优先合并，恢复方单独发起时保持 background；`lease_busy` 带 followup 且不消耗失败预算。
- [x] AC-0006：`sync_account_folders` / `sync_folder_metadata` 收尾写库块抛异常时，在独立事务中释放当前 lease 后原样抛出；后续任务无需等待 TTL 即可重新认领；cleanup 失败不覆盖原异常；旧 lease 所有者不释放新 lease。
- [x] AC-0007：后端完整 PG 套件与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。分片、未知态与失锁用 PG 事务与 stub provider；锁序用 SQL 顺序与双事务；full-scan 删除用迁移与符号/列扫描；基线保留用真实 PG 重启用例。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `remote_push.py` 分片结算、`jobs.py:587-595` 锁序、`api/accounts.py` 仅产生 delta 请求、`engine.py` 收尾释放路径。Codex 审阅 108-01..108-05 已纳入本规格（见 progress.md）。

### 有意不测

- 真实 IMAP 服务器上的 200+ 条移动：用 provider stub 覆盖分片、未知态与结果映射；真实协议行为不在本 task 重复测试。
- 极端 40P01 死锁的线上复现：用 SQL 顺序与并发事务测试证明锁序，不构造真实死锁。
- 真实历史 full 请求的线上回放：用迁移夹具覆盖历史行与 payload 处置。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 扩展 `test_t093_writeback_idle_and_push_invariants.py`、`test_t094_watermark_authority.py`、`test_sync_lock_order_unified.py`：部分分片成功、未知态对账、容量部分成功、失锁双 Worker、complete_job waiting-only target 锁序、lease 异常释放。
- 新增基线/重建回归：初次同步、游标失效重建、半扫失败不 reconcile、重建期间不排 delta。
- 新增迁移测试：历史 full 请求、活跃 job/payload、checkpoint 列处置与 downgrade 数据恢复。
- 旧测试处理遵循 AGENTS.md：保留原语义或整体删除并写明理由，新增覆盖新语义的测试，禁止就地改预期。
- 全量 PG 门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。相关状态机、基线路径与调用面已在仓库内核实。

### 风险与回退

- 风险：未知态对账增加复杂度；删除 full 代际列需迁移且触及历史请求/checkpoint；dedupe key 统一会影响在途旧 job；锁序调整可能影响 successor 迁移。
- 回退：撤回实现 commit；迁移提供 downgrade 与历史数据恢复路径；远程推送恢复 batch 结算语义；保留旧键兼容收敛任务。

### 依赖与约束

- 依赖 t093/t094/t095 的现有分片、锁序与租约实现；与 t109 冲突（迁移头与同步写路径），与 t107 冲突（worker/main 恢复入队点）。
- 依赖 t110 作为共享 full PG 基线（翻译 API 测试签名修复）。
- 约束：零兼容负担，不保留 `mode="full"` 的隐藏 HTTP 入口；锁序原语必须被所有入口复用；未知副作用不得盲目重放。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_sync_settlement_and_lock_authority.md`：逐项结算、三态对账与 Target→Link 锁序。
- `docs/blueprint/architecture.md`：删除 HTTP full 入口后的同步请求模型与保留的基线/重建路径。
- `docs/specs/mail_sync_and_storage.md`：移除 `scan_generation` 防误删表述，保留 `full_scan_complete`/基线/重建/reconcile 契约。
- `docs/blueprint/testing.md`：分片结算、失锁、锁序与基线重建门禁用例。
