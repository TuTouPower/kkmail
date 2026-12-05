# 领域模型 (Domain Model)

kkmail 的核心领域概念与数据库表（共 30 张 ORM 实体表，代码定义位于 `src/mail_core/mail/storage/models.py`）唯一术语表。各层代码、迁移与文档命名统一以此为准。

## 实体与概念术语表

|概念 (English)|对应数据库表|业务定义与生命周期说明|
|:---|:---|:---|
|**Account**|`accounts`|邮件账户实体。包含邮箱、提供商 (`imap`/`graph`/`memory`/`stub`)、关联凭据引用 (`credential_ref`)、分组与排序位置、配置项、三维健康状态（`credential_state` / `connectivity_state` / `sync_activity`）及版本化 Gmail 标签回填标记（`label_backfill_completed_at`、`label_backfill_version`）。|
|**AccountGroup**|`account_groups`|账户分组。支持单层分组、颜色标记与组排序，删除分组时成员账户自动解除关联保留。|
|**AccountSyncLease**|`account_sync_leases`|账户级排他同步租约。维护持有者、到期/心跳时间与单调递增 `fencing_token`，防止并发 Worker 踩踏同一账户。|
|**AppSetting**|`app_settings`|非敏感实例设置键值表。严禁存放口令、API 密钥或 OAuth 令牌。|
|**Attachment**|`attachments`|邮件附件元数据。提取自 MIME multipart，关联 `blob_id`，记录文件名、MIME 类型、字节大小与内联 `Content-ID`。|
|**AuthCredential**|`auth_credentials`|单用户登录鉴权单例表。持久化登录密码 `bcrypt` 哈希与全局会话吊销代次 `session_epoch`。|
|**BlobQuotaReservation**|`blob_quota_reservations`|归档写入配额预留表。记录在途 Worker 预占字节数与过期时间，支撑软/硬磁盘配额门禁。|
|**CredentialSecret**|`credential_secrets`|加密凭据存储表。以 `ref` 为主键，使用由 Blob 主密钥派生的 AES-256-GCM 密文存储账户口令、OAuth 令牌与翻译服务 API 密钥（`setting:translation_api_key`）。|
|**Folder**|`folders`|邮件文件夹或标签。以正交三轴建模：`kind`（`container` 物理同步目录 / `view` 派生只读投影）、`selectable`（布尔，IMAP `\Noselect` 为 `false`）与 `remote_state`（`active` / `missing`），维护标准 `role`（`inbox`, `sent`, `drafts`, `trash`, `junk`, `archive`, `all`, `flagged`, `important`, `other`）。|
|**FolderPatrolStatus**|`folder_patrol_status`|非收件箱目录 STATUS 巡检状态表。按 `folder_id` 存储最近一次探测快照 (`last_status`)、探测时间与连续失败计数，与同步协议游标解耦，随文件夹级联删除。|
|**FolderStats**|`folder_stats`|文件夹统计缓存表。维护总邮件数 (`total_count`) 与可空未读数 (`unread_count`，含未知读状态邮件时为 `null`)。|
|**Message**|`messages`|逻辑邮件主体元数据。包含所属账户、远端标识、线程关联、主题、发件人、结构化收件/抄送列表、可空布尔状态 (`is_read`/`is_flagged`/`has_attachments`) 与本地写回意图修订号。|
|**MessageArchiveState**|`message_archive_state`|逐封邮件 MIME 归档状态机。记录归档阶段 (`state`)、调度优先级、认领归属、暂停原因与拉取错误 (`last_error`)。|
|**MessageBlob**|`message_blobs`|内容寻址加密二进制块表。按 `(content_sha256, key_version)` 去重存储原始 MIME 与附件数据，维护引用计数与 GC 候选时间。|
|**MessageBlobLink**|`message_blob_links`|邮件与原始 MIME Blob 的强引用关联表，与 `attachments.blob_id` 共同构成 GC 双重引用依据。|
|**MessageBody**|`message_bodies`|邮件正文解析产物表。独立存储提取出的 `text_plain`、`text_html`、配色提示与脱敏解析错误 (`parse_error`)。|
|**MessageLocation**|`message_locations`|邮件与文件夹的多对多位置关联表。记录邮件在物理容器下的 UID，以及由 Gmail `X-GM-LABELS` 完整快照投影生成的 `kind="view"` 视图成员关系；消息仅在至少存在一个物理容器位置时保留。|
|**MessageRemoteImageAllow**|`message_remote_image_allows`|单封邮件远程图片放行授权表。以 `message_id` 为主键，随邮件删除级联清理。|
|**MessageSearch**|`message_search`|邮件全文检索投影表。维护主题、发件人、收件人与正文检索文本及 PostgreSQL Trigram GIN 索引。|
|**OutboxEvent**|`outbox`|事务性事件出箱表。由业务写事务原子写入并触发 `LISTEN/NOTIFY`，按单调 `publication_seq` 驱动 SSE 推送，已发布超窗事件定期修剪。|
|**OutboxPublicationState**|`outbox_publication_state`|Outbox 发布状态单例表。维护当前事件流 `epoch`、下一序号 `next_seq` 与已修剪上界 `pruned_through_seq`。|
|**RemoteOperation**|`remote_operations`|异步远端写回队列表。记录读状态、星标与移入废纸篓等本地期望，支持幂等合并、CAS 结算与指数退避重试。|
|**SenderRemoteImageAllow**|`sender_remote_image_allows`|跨账号全局发件人远程图片白名单表，按规范化小写 `from_address` 唯一索引。|
|**SyncCheckpoint**|`sync_checkpoints`|文件夹增量同步检查点表。保存协议游标 (`cursor`/`uidvalidity`/`modseq`/`history_id`/`delta_link`)、基线完成标记 (`full_scan_complete`)、周期轮询调度水位 (`last_delta_settled_at`)、计划目标数据完成水位 (`last_delta_data_settled_at`) 与最近对账时间 (`last_reconciled_at`)。|
|**SyncPlan**|`sync_plans`|用户可见同步计划表。记录客户端幂等请求 ID、触发来源、优先级类 (`foreground`/`maintenance`)、规范化同步意图、计划状态 (`queued`/`running`/`complete`/`failed`/`cancelled`) 与零目标原因。|
|**SyncRun**|`sync_runs`|单次同步执行记录表。记录账号或文件夹在发现、元数据、增量或对账阶段的起止时间、统计与脱敏错误。|
|**SyncTarget**|`sync_targets`|同步计划内的数据目标表。记录目标类型 (`discovery`/`metadata`/`delta`)、当前执行阶段、关联 `WorkerJob`、优先级类、请求时刻边界与目标状态 (`queued`/`running`/`satisfied`/`failed`/`cancelled`)，仅在底层数据水位满足判据时收敛为 `satisfied`。|
|**Thread**|`threads`|邮件会话线程表。按账户与服务商线程键 (`provider_thread_key`) 聚合往来邮件。|
|**ThreadMessage**|`thread_messages`|线程内邮件成员与排序位置关联表。|
|**WorkerJob**|`worker_jobs`|持久化后台任务队列表。强制声明类型化执行来源 `execution_origin`（`foreground` / `background`），基于 `FOR UPDATE SKIP LOCKED` 并发认领，支持活跃去重、优先级调度与 24 小时终态保留回收。|
