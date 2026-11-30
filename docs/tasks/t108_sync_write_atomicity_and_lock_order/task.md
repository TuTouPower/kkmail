# Task spec

## 背景

同步写路径存在三个同源的权威分裂：

1. 远程推送按 100 条分片执行，前序分片成功结果已写入 `results_map`，但任一分片抛异常后 `_resolve_settlement_outcome` 完全忽略 `results_map`，把全部操作按该异常结算。远端已 move/trash 成功的操作被标失败并重试，本地 `message_locations` 与服务器分叉；未执行分片也被直接置 FAILED。
2. 模块与测试声明事务锁序为 Targets 先于 Bindings，但 `complete_job` 在持有 job 行锁后先执行 `migrate_waiting_links` 的 link UPDATE，再在 `settle_job_links` 中锁 target；`fail_open_targets`/`converge_stalled_targets` 走 Target→Link，形成 40P01 死锁窗口。
3. `mode="full"`、`requested_generation`、`scan_generation` 在 HTTP/应用层没有任何生产入口，却保留整套状态机、分支与数据库列；同时文件夹发现存在 `sync:` 与 `sync-folders:` 两套 dedupe key，`sync_account_folders` 的 `lease_busy` 不带 followup，会被当作真实失败。收尾写入块只在成功路径释放账户 lease，异常时租约保留到 TTL。

根因是“批量执行结果”“事务锁序”“扫描状态”都没有单一权威：批量异常覆盖逐项结果，锁序靠注释与分散实现，不存在的 full-scan 仍保留完整状态机。按开发铁律，删除不可达状态机与重复 key，建立逐项结算与统一锁序原语。

## 契约区

### 范围

- 远程推送：逐项结果优先结算；仅缺失结果的 item 回退到批量异常；未执行分片按 defer/retry 处理；心跳/fencing 丢失同样 defer，不把未执行操作置 FAILED。
- 锁序：抽取唯一的 request targets 锁定原语；`complete_job`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job` 等所有入口统一 Target→Link；新增 complete_job 带 successor/waiting link 的锁序断言。
- full-scan：删除 `mode="full"`、`requested_generation`、`scan_generation` 及对应 API/DTO/数据库列/状态机分支与测试；同步请求只保留生产可达的 delta 路径。
- 文件夹发现 dedupe：统一为 `sync:{account_id}` 一个 key；`sync_account_folders` 的 `lease_busy` 与其他 engine 一样带 followup 且不计失败。
- 账户 lease：`sync_account_folders` 与 `sync_folder_metadata` 的收尾写库块使用 try/finally 或上下文管理器，任何异常释放 lease 后原样抛出。

### 非范围

- Gmail 标签派生视图成员生命周期（t109）。
- 远程推送的 provider 协议实现与批量命令格式。
- Worker 调度算法与连接预算参数。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：200+ 条远程操作按分片执行时，第一分片成功、第二分片抛非瞬时异常后，第一分片的操作保持 DONE 且本地 move/trash 状态持久化；只有失败分片与未执行分片进入重试，不重复移动已成功操作。
- [ ] AC-002：未执行分片的操作保持 PENDING 并按 retry_after 延迟重试，不被置为 FAILED；心跳/fencing 丢失同样只 defer。
- [ ] AC-003：`complete_job` 在存在 successor 与 waiting link 时先锁 target 再迁移/结算 link；`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job` 走同一 `Target→Link` 顺序，锁序测试覆盖 complete_job。
- [ ] AC-004：生产代码、API schema 与数据库不再存在 `mode="full"`、`requested_generation`、`scan_generation` 的可用路径与列；同步请求只产生 delta/文件夹发现路径，相关旧测试被删除或改写为新语义。
- [ ] AC-005：同一账号的文件夹发现只使用 `sync:{account_id}` 一个 dedupe key；并发用户同步与账号初始化不再产生两把 key 的重复发现；`lease_busy` 带 followup 且不消耗失败预算。
- [ ] AC-006：`sync_account_folders` / `sync_folder_metadata` 收尾写库块抛异常时账户 lease 在异常返回前释放，后续任务无需等待 TTL；异常仍向上抛出。
- [ ] AC-007：后端完整 PG 套件与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。分片与锁序用 PG 事务与 stub provider；full-scan 删除用迁移与符号扫描断言。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `remote_push.py` 分片结算、`jobs.py:587-595` 锁序、`api/accounts.py` 仅产生 delta 请求、`engine.py` 收尾释放路径。

### 有意不测

- 真实 IMAP 服务器上的 200+ 条移动：用 provider stub 覆盖分片与结果映射；真实协议行为不在本 task 重复测试。
- 极端 40P01 死锁的线上复现：用 SQL 顺序与并发事务测试证明锁序，不构造真实死锁。

### 测试策略

- 扩展 `test_t093_writeback_idle_and_push_invariants.py`、`test_t094_watermark_authority.py`、`test_sync_lock_order_unified.py`：部分分片成功、未执行 defer、complete_job 锁序、lease 异常释放。
- 新增 full-scan 符号/列删除迁移测试；dedupe key 一致性测试。
- 全量 PG 门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。相关状态机与调用面已在仓库内核实。

### 风险与回退

- 风险：删除 full-scan 列/状态机需迁移且会触及历史请求数据；逐项结算改变失败重试语义；锁序调整可能影响 successor 迁移。
- 回退：撤回实现 commit；迁移提供 downgrade 恢复列与索引；远程推送恢复 batch 结算语义。

### 依赖与约束

- 依赖 t093/t094/t095 的现有分片、锁序与租约实现。
- 约束：零兼容负担，不保留 `mode="full"` 的隐藏入口；锁序原语必须被所有入口复用，不允许注释约定。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_sync_settlement_and_lock_authority.md`：逐项结算与 Target→Link 锁序。
- `docs/blueprint/architecture.md`：删除 full-scan 状态机后的同步请求模型。
- `docs/blueprint/testing.md`：同步锁序与分片结算门禁用例。
