# 单进程内存协调器与 17 表终态 Schema（t0243）

## 背景

t0242 已确立单机单进程容器为唯一运行形态，但后端仍背负面向多机分布式 Worker 集群的协调栈：`worker_jobs`、`account_sync_leases`、`sync_plans`、`sync_targets`、`sync_runs`、`message_archive_state`、`blob_quota_reservations`、`folder_patrol_status`、`outbox`、`outbox_publication_state` 等瞬态表与 DB 心跳、`LISTEN/NOTIFY`、定时清扫在单进程内"左手倒右手"；`threads`/`thread_messages` 只写不读；常规新信两阶段归档且预取路径因参数名错误静默失效造成双倍下载；`message_search.from_text` 双份等价 GIN 索引被漂移白名单掩盖。用户明确单用户、允许一次性破坏性迁移、零兼容层。

## 决策

1. **17 表终态 Schema（30→17）**：一次性删除 14 张表（threads、thread_messages、message_blob_links、message_remote_image_allows、message_archive_state、account_sync_leases、blob_quota_reservations、worker_jobs、sync_plans、sync_targets、sync_runs、folder_patrol_status、outbox、outbox_publication_state）；1:1 关系内联主表（messages.raw_blob_id/remote_images_allowed/archive_state/archive_error）；巡检快照内联 `folders.last_patrol_status`（选择 folders 而非 sync_checkpoints：巡检状态是文件夹维度，与 checkpoint 的同步游标解耦）；新增 `account_aliases(account_id, alias_email, source, first_seen_at, last_seen_at)` 承接 `accounts.recipient_addresses` 存量后删原列（别名提取规则归 t0244）；删重复索引 `ix_message_search_from_trgm`，全部有效索引声明进 ORM metadata 并清空漂移白名单；`message_bodies.is_hot_only` 删除。迁移 `20261212_0002` 提供升级（数据搬运后删表）与降级（重建表并回填内联列）。
2. **单进程单账号串行协调器**：每账号一个进程内线程串行执行任务（驻留连接复用、天然无同账号并发冲突），不同账号并行；固定优先级为按需正文 → remote_operations 批量写回 → 前台立即同步 → IDLE/增量/巡检。原 JobPayload/完成/失败/重排语义由内存任务承载，入队经 Session 暂存、事务提交后才进入协调器（回滚不执行）。
3. **SyncPlanTracker**：手动同步契约不变（POST /api/mail/sync/intents、GET /api/mail/sync/plans/{id}），计划/目标改由进程内跟踪器维护，完成判据仍是 checkpoint 数据水位；准入沿用 planner 波次语义（前台优先、每账号每波一个、limit），结算在事务提交后应用（回滚不污染内存计划）。
4. **进程内事件总线**：有序环形缓冲（默认 1000 条）直接驱动 `/api/events` SSE；事件在业务事务提交后才广播，回滚绝不广播；断线/落后窗口下发 `client.resync_hint`。删除 outbox 写放大、`LISTEN/NOTIFY` 与定时清扫；改密后 `session_epoch` 递增即切断本进程 SSE 流。磁盘配额改进程内原子计数（软/硬上限 + GC 双重核验不变）；`/ready` 检查 DB + schema 版本 + 协调器运行态，删除 worker heartbeat/healthcheck/liveness 与 `worker:heartbeat:*` 键写入。
5. **一步流式归档**：增量发现的常规新信（≤1MiB）在同一驻留连接上一次拉取完成加密归档、解析、附件与搜索入库，列表出现时正文立即可读；超大/受阻标记待补拉（archive_pending/archive_paused_quota），经 sync-body 或后台批次补齐；MIME 解析失败保留原文 Blob 并暴露 `parse_error`。
6. **清理**：删除 threading 模块、system_metrics、retention ANALYZE 钩子、6 个零调用端点；HTML 纯文本提取合并为 `mail/domain/html_text.py` 单一实现；生产代码标准多行格式化。

## 取舍

- 协调状态（任务队列、计划、租约 fencing、配额预留）仅存活于进程内：重启后由持久化 remote_operations + 到期增量轮询恢复，瞬态任务不跨重启保留（旧 DB 队列的"重启续跑"能力换为结构简单与零写放大；remote_operations 是唯一需要防丢的写回队列，其持久化语义不变）。
- 内存任务状态不参与事务回滚（例：complete_job 对任务对象的状态变更在 DB 回滚后不自动恢复）；同步安全由 checkpoint 水位与幂等 upsert 保证，回滚的计划结算经暂存机制不污染跟踪器。
- `folders.last_patrol_status` 以 JSONB 保存 `{status, last_probe_at, last_probe_failures}`，巡检维度与失败计数与原表等价。
- 全栈 E2E 的 AC-005（双页 SSE 收敛）在基线 c64ec425 同样失败（NumberFlow 徽章文本提取与后台页时序），非本次回归；本次为 RollingNumber 增加 aria-label 并让用例从 stats API/aria 读取计数。
