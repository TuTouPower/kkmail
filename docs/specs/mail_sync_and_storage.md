---
slug: mail_sync_and_storage
status: active
tasks: [t0001, t0026, t0035, t0036, t0037, t0041, t0042, t0043, t0051, t0052, t0056, t0074, t0075, t0077, t0082, t0086, t0087, t0088, t0089, t0090, t0091, t0092, t0094, t0095, t0096, t0097, t0098, t0099, t0100, t0102, t0107, t0108, t0109, t0113]
---
# 邮件增量同步、MIME解析与分块加密存储技术规范 (Mail Sync, Parsing & Storage Specification)

本文档定义 kkmail 多协议邮件同步引擎、Worker 任务调度、MIME 归档解析、安全删除阻断与分块内容寻址加密存储技术规范。

______________________________________________________________________

## 一、 协议同步引擎与状态流转

系统支持从标准 IMAP 服务与 Microsoft Graph API 持续增量同步邮件元数据：

### 1. IMAP 协议同步与异常容错

- **连接与安全性**：统一由 `src/mail_core/net/` 原语建连（覆盖短连接同步、`open_idle_session` 与 OAuth HTTP 客户端策略解析），强制开启 TLS 证书与主机名 SNI 校验，直连实施 Pin-IP SSRF 防护，支持 HTTP/HTTPS `CONNECT` 与 SOCKS5/SOCKS5h 代理隧道；连接预算分离为有界 `connect_timeout`（默认 10s，单 IP 尝试上限 5s）与建连/TLS 握手完成后的 `io_timeout`（默认 60s），双栈建连按 IPv4 优先尝试并保留 `TimeoutError` / 远端拒绝语义不被本地 IPv6 `ENETUNREACH` 掩盖；mailbox 文件夹包含空格或特殊字符时自动带双引号转义。
- **目录发现与 RFC 6154 属性映射**：
    - 标准角色映射：`\Sent` / 已发送 映射为 `sent`；`Deleted Messages` / `\Trash` 映射为 `trash`；`\Drafts` 映射为 `drafts`；`\All` 映射为 `all`；`\Flagged` / `\Starred` 映射为 `flagged`；`\Important` 映射为 `important`；
    - 正交状态与结构节点处理：`folders` 以 `kind`（`container` / `view`）、`selectable`（`bool`）与 `remote_state`（`active` / `missing`）正交建模；带有 `\NoSelect` 属性的目录以 `selectable=false` 结构节点保留并处于 `remote_state="active"`，仅用于树形层级展示而不排发邮件同步作业；远端不再返回的 `container` 与 `view` 统一收敛为 `remote_state="missing"` 并发射 `folder_deleted`；当同账号存在唯一缺失旧行与唯一新增远端同系统角色（`sent` / `drafts` / `trash` / `junk` / `archive` / `all` / `flagged` / `important`，优先匹配刚消失的 `active` 行）时执行 1-to-1 原位换绑，保留 `Folder.id`、位置关联与同步基线并同步重写物理容器的 `Message.remote_id` 内嵌目录路径与在途 `RemoteOperation`；
    - Gmail 虚拟标签与快照投影：Gmail 身份统一由 `mail_core/mail/domain/folder_views.py` 的 `is_gmail_account` 精确判定（域名 `gmail.com` / `googlemail.com` 或标准 Gmail IMAP 主机白名单）；已知角色匹配剥离 `[Gmail]/` 前缀，其 `\All` 与 `\Important` 虚拟汇总标签建模为 `kind="view"` 的只读派生视图，视图成员由常规 FETCH 携带的 `X-GM-LABELS` 三态快照投影至 `message_locations`（未提供/截断保留，明确空列表清除，完整列表替换；消息仅在至少存在一个物理容器位置时保留），不进入同步队列。
- **分批拉取与瞬态网络重试**：
    - 单次元数据同步任务最大拉取批次限制为 10 页（约 500 封），避免长时间占用连接与执行槽位；
    - 遇到 `TimeoutError`、`SSLEOFError` 等网络瞬态故障时由 Worker 框架按指数退避重排。
- **账号三维健康状态机与结构化故障分类**：
    - 账号健康由 `credential_state`（`valid` / `invalid`，`invalid` 时 `sync_enabled=false`）、`connectivity_state`（`connected` / `degraded` / `unreachable`）与 `sync_activity`（`idle` / `syncing`）三维独立表达，链路诊断写入脱敏 `last_connectivity_error`；
    - `connectivity_state` 仅在 5 分钟滑动窗口内累计 5 次传输失败且跨度达到 5 分钟时升级为 `unreachable`（单次抖动为 `degraded`，窗口外失败开启新计数，任一次链路成功立即复位 `connected`）；`unreachable` 账号（含暂停同步但凭据有效的账号）由 Worker 执行有界半开只读探测（`AUTH` 置凭据失效，`TRANSPORT` 维持 `unreachable` 并指数退避至上限 6 小时，`UNKNOWN` 仅留诊断，`CONTROL` 按 `retry_after` 重试，claim 以唯一 token fencing，恢复发现以 `background` 入队）；
    - OAuth token 端点永久拒绝码（如 `invalid_grant`）在 HTTP 400 与 200 错误体路径均由生产者定型为 `AUTH`，直接终止当前任务并停用同步直至凭据更新；
    - `StructuredFailure`（`domain`、`error_type`、`phase`、`http_status`、`errno`、`socks_reply`、`retry_after_s`、`symbolic_code`）是故障分类与诊断白名单投影的唯一事实来源，非网络 `OSError`（如 `ENOSPC`/`EMFILE`/`EACCES`）与自由文本错误不计入传输健康。
- **任务强类型执行血缘与后台健康隔离**：`worker_jobs.execution_origin`（`foreground` / `background`，非空持久化列）强制在 `enqueue_job` 显式声明，并在去重合并（前台优先且不篡改在途任务）、重试重排与后续派生链路自动继承；后台来源（周期轮询、全夹巡检、IDLE 补偿与唤醒、常规批归档、远程写回目录兜底、维护计划后台目标）的传输错误不污染账号 `connectivity_state`、不触发侧栏全局告警，有效认证拒绝（`AUTH`）仍按账号级结算。

### 2. Microsoft Graph 同步

- 通过 `/me/mailFolders/inbox` 权威端点解析真实收件箱 ID；
- Delta 增量拉取按 `RemoteMessageMeta.supplied_fields` 仅更新本次明确返回的字段；响应缺省 `isRead` 或 `flag` 时保留已有状态，显式返回的空主题、空摘要或空收件人数组按原值清空。

______________________________________________________________________

## 二、 任务调度、并发执行器与瞬态队列治理

1. **Worker 并发执行器与优先级梯度**：
    - Worker 执行位并发上限等于 `mail_core/runtime_budget.py` 派生的 `total_slots`（单机默认 8）；后台批量归档任务（无 `message_id` 的 `archive_mime_batch`）并发上限为 `total_slots - background_start_slot`（默认 6），至少保留 `background_start_slot`（默认 2）个执行位给前台即时任务；
    - 队列按优先级升序认领：**10** 按需即时正文归档（`archive_msg:{id}`）、**20** 前台计划发现/元数据/增量（前台对账 **25**）、**40** 远端状态写回与游标失效重建、**45** 新账号收件箱初始化 metadata（同账号其他目录 **50**）、**55** 发现派生的收件箱 delta（同账号其他目录 **60**，后台批量归档续批同为 **60**）、**75** 周期增量轮询与巡检触发 delta（`delta:{account_id}:{folder_id}`）、**80** 定期对账；
    - 因租约占用、限流、连接预算不足、瞬时错误或分页未耗尽重排时，后续任务保持原任务优先级（游标失效重建固定为 40）；
    - 同账号租约类任务（`sync_account_folders`、`sync_folder_metadata`、`sync_folder_delta`、`reconcile_folder`、`remote_operation_push`）在认领期互斥，执行层使用唯一 `execution_owner = "{worker_id}:{job_id}"` 持有租约与归档认领，全局 `UnifiedClaimHeartbeatLoop` 统一续期，停机在超时内等待在途任务优雅结算。
2. **连接池预算与端点熔断隔离**：
    - 全局与后台网络连接槽位通过会话级 PostgreSQL Advisory Lock 持有；容量不足时任务经 `reschedule_job` 延后且不消耗失败重试预算；
    - 不可达端点由进程级 `EndpointBulkhead` 按 `(proxy_safe_key, host, port)` 提供有界负缓存冷却与单探针半开恢复，冷却期内在申请连接槽位前快速失败。
3. **检查点单一水位与瞬态队列保留回收**：
    - `sync_checkpoints.last_delta_settled_at` 是周期收件箱轮询的唯一调度水位（无完整基线不排 delta；基线就绪且水位为空立即到期并错峰打散；水位已置按轮询间隔判定），仅在真实结算态同事务单调（`GREATEST`）推进并受 `fencing_token` 保护；
    - 终态 `worker_jobs`（`done`/`failed`）与已发布 `outbox` 行固定保留 24 小时（单批清理上限 5,000 行，每 60 秒执行）：`worker_jobs` 排除仍关联活跃 `SyncTarget` 的行；`outbox` 仅删除已发布连续前缀并同事务推进 `OutboxPublicationState.pruned_through_seq`，落后游标经 `client.resync_hint` 触发全量重同步；大批量清理或写入（`>= 1,000` 行）按需限频执行 `ANALYZE`。

______________________________________________________________________

## 三、 出站状态写回与安全删除阻断

1. **按文件夹批量合并写回与 CAS 结算**：
    - 单次远程写回取出目标账号至多 500 条待处理操作，在单条连接与单个连接槽内按（源文件夹，操作类型，目标值）分组合并（IMAP 使用连续区间压缩 UID STORE/MOVE 并在 1000 字符处分块；Graph 使用单批上限 20 的 JSON batching），不设人为等待窗口；
    - 网络执行前短事务校验 fencing 并将批次置为 `IN_PROGRESS`，返回后逐项按 `revision` CAS 结算；批量异常区分「有逐项结果」「已发出但结果未知」（move/trash 保持 `IN_PROGRESS` 并带 `remote_outcome_unknown` 标记，宽限期后由租约内本地状态对账器收敛，禁止盲目重放）与「明确未执行」（退回 `PENDING` 退避重试）；
    - 入站同步更新远端元数据前检查待推送队列与 60 秒写回保护窗口，仅保护受本地未收敛意图影响的读/旗标字段。
2. **IMAP 删除安全阻断契约**：
    - IMAP 邮件删除优先调用 `UID MOVE` 移入废纸篓目录；
    - 若服务器不支持 `MOVE` 或移动失败，**严禁调用全目录 `EXPUNGE`，严禁回退标记 `\Deleted`**，必须 Fail-Closed 报错阻断，防止清空整个远端文件夹。

______________________________________________________________________

## 四、 MIME 归档解析与分块加密存储

1. **原文持久化、错误可见性与按需归档**：
    - 增量同步入库新邮件后同事务入队 `ARCHIVE_MIME_BATCH`；客户端阅读未归档邮件时通过 `POST /api/mail/messages/{id}/sync-body`（HTTP 202）入队最高优先级单封归档任务（`GET` 详情保持只读）；
    - 原始 MIME 先写入加密 Blob 存储，再提取 `text_plain`、`text_html` 与附件元数据；远端拉取失败仅记入 `MessageArchiveState.last_error`，MIME 解析或严格字符集解码失败持久记录脱敏 `MessageBody.parse_error` 并尽力保留可提取正文，前端阅读器将解析告警横幅与可读正文并存展示。
2. **分块 AES-256-GCM 存储 (`KKMS`)、GC 与私有权限边界**：
    - 原始 MIME 与独立附件按流式分块 AES-256-GCM 加密，以 `(content_sha256, key_version)` 内容寻址去重，支持多版本密钥轮换；
    - GC 同时校验 `MessageBlobLink` 与 `Attachment.blob_id` 双重引用计数，物理删除前二次核验，异常立即跳过；
    - API、Worker、备份与恢复进程统一使用应用 UID，Blob 文件固定 `0600`、私有目录固定 `0700`，备份容器只读挂载 Blob 卷并经宿主 `0700` staging 校验导出，恢复显式重建目标权限，启动路径不做递归 `chmod`/`chown`。
3. **遗留数据导入与未知状态可空语义**：
    - 历史邮件空白主题/发件人、缺失时区时间与缺失远端寻址均以真实空值或 `null` 保真导入，不伪造默认值；
    - `Message.is_read`、`is_flagged`、`has_attachments` 全链路采用可空布尔类型，服务商缺失标志时存 `null`，统计与界面严格传播并呈现未知状态（`-`）。

______________________________________________________________________

## 五、 实时唤醒、IDLE 监听与全文件夹 STATUS 巡检

1. **事务性 Outbox 与任务入队即时唤醒**：
    - 任何写入 `OutboxEvent` 的事务在 `before_commit` 向 `mail_core_outbox` 发送单次 `NOTIFY`；任何新增立即可执行 `WorkerJob`（或将待执行任务 `run_after` 提前至当前）的事务在 `before_commit` 向 `mail_core_jobs` 发送单次 `NOTIFY`；
    - `JobWakeListener` 收到通知后 1 秒内唤醒空闲等待认领任务，监听断连期间自动退避重连并平滑退化为定时轮询。
2. **收件箱周期错峰轮询与 IMAP IDLE 监听**：
    - Worker 每 60 秒巡检启用账号的有效收件箱，对超期（默认 1200 秒，`MAIL_CORE_INBOX_POLL_INTERVAL_S`）且未持有有效 IDLE 订阅的收件箱按窗口错峰入队 `SYNC_FOLDER_DELTA`；
    - `IdleWatcherManager` 在独立配额（单机默认 8，不占任务连接槽）内为已完成基线的 IMAP 收件箱维持 IDLE 长连接，仅将变化信号与建连补偿转化为同去重键 `SYNC_FOLDER_DELTA`；配额席位按收件箱现存邮件最大服务器到达时间（`Message.sort_time`）倒序分配（空收件箱居后，同组内启用默认 300 秒滞回防抖）；`idle_policy.py` 纯策略、`IdleWatchSession` 单会话生命周期与 `IdleWatcherManager` 实例归属登记严格分离，仅 `idling`/`changed` 有效订阅跳过周期轮询。
3. **非收件箱目录 STATUS 周期巡检**：
    - 对启用账号下非收件箱的可同步物理目录（`kind="container"`、`selectable=True`、`remote_state="active"`）执行短连接 IMAP `STATUS` 或 Graph 文件夹计数探测（同轮同账号复用单次会话，短事务在网络探测前释放）；
    - 目录探测基线与失败计数独立存于 `FolderPatrolStatus`（`folder_patrol_status` 表），账号级 300 秒故障冷却维护于进程内存并在本轮短路同账号剩余目录；仅双方均有值的维度发生变化且目录已完成基线（`full_scan_complete=True`）时入队后台 `SYNC_FOLDER_DELTA`（`priority = 75`），有效 `AUTH` 失败在锁保护下置凭据失效并停用同步。

______________________________________________________________________

## 六、 同步意图、计划与目标结算契约 (`SyncIntent → SyncPlan → SyncTarget`)

1. **单一同步入口与视图作用域对齐**：
    - 生产环境全部同步请求均为增量模式（`mode="delta"`），唯一 HTTP 入口为 `POST /api/mail/sync/intents`，返回 `SyncPlan` 并由前端轮询 `GET /api/mail/sync/plans/{id}`；
    - 列表页「立即同步」按当前视图生成全 `foreground` 目标：全局/分组/账号收件箱与未读视图解析为范围内启用账号的收件箱，其他角色视图解析为对应角色文件夹，单文件夹视图仅解析为该文件夹，单账号视图解析为该账号收件箱（不附带兄弟文件夹后台目标）；派生视图、不可选节点、缺失文件夹或停用账号返回零目标计划并标注 `zero_target_reason`；
    - 设置页单账号/全局「立即同步」与新账号首次接入生成维护计划：收件箱为 `foreground` 目标，其余可同步目录为 `background` 目标（目录未知时先生成 `foreground` 发现目标，完成后动态扩展同一 `SyncPlan`）；四个文件夹发现入口统一使用 `sync:{account_id}` 去重键。
2. **Planner 波次准入与数据水位结算**：
    - `sync/planner.py` 是将 `queued` 态 `SyncTarget` 转化为 `WorkerJob` 的唯一准入点，按账号单飞、跨账号并行、`foreground` 优先，并按空闲连接槽分波次准入；
    - `SyncTarget` 的完成仅由底层数据判据决定：`delta` 目标要求 `sync_checkpoints.last_delta_data_settled_at >= requested_at`，`metadata` 目标要求 `full_scan_complete` 且 `last_reconciled_at >= requested_at`，`discovery` 目标要求对应账号存在 `finished_at >= requested_at` 的完成态目录发现 `SyncRun`；
    - 任务执行结算（`SyncExecutionOutcome`：`satisfied` / `deferred` / `continued` / `superseded` / `failed`）统一遵守 `WorkerJob → SyncTarget（UUID 升序）→ SyncPlan（UUID 升序）` 锁序；容量、限流、租约冲突或分页续跑仅将未满足目标置回 `queued` 等待下一波次，仅凭据失效、账号/文件夹删除或停用同步等明确阻断才将目标与计划结算为 `failed`（后台目标未完成前计划保持运行态）；全量历史重扫仅在远端游标失效（`CursorInvalidError`）清空检查点自愈或新目录无基线初始化时触发，且仅在 `full_scan_complete=True` 后才允许对账删除收敛。
