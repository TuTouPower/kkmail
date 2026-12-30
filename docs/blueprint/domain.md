# 领域模型 (Domain Model)

kkmail 的核心领域概念与数据库表（共 19 张 ORM 实体表，代码定义位于 `src/mail_core/mail/storage/models.py`）唯一术语表。各层代码、迁移与文档命名统一以此为准。瞬态协调状态（同步任务队列、账号租约、同步计划/目标、事件出箱、配额预留、巡检行、会话线程）自 t0243 起不再持久化：任务与计划由进程内 AccountCoordinator/SyncPlanTracker 维护，事件由进程内总线发布（见 `decisions/20261212_single_process_actor_and_17_table_schema.md`）。

## 实体与概念术语表

|概念 (English)|对应数据库表|业务定义与生命周期说明|
|:---|:---|:---|
|**Account**|`accounts`|邮件账户实体。包含邮箱、提供商 (`imap`/`graph`/`memory`/`stub`)、关联凭据引用 (`credential_ref`)、分组与排序位置、配置项、三维健康状态（`credential_state` / `connectivity_state` / `sync_activity`）及版本化 Gmail 标签回填标记（`label_backfill_completed_at`、`label_backfill_version`）。收件别名见 AccountAlias。|
|**AccountAlias**|`account_aliases`|规范化收件别名表。按 `(account_id, alias_email)` 唯一，记录来源 (`legacy_recipient_addresses` 存量承接 / `metadata` 同步期收集）与首见/末见时间；全量+增量精准提取规则归 t0244。|
|**AccountGroup**|`account_groups`|账户分组。支持单层分组、颜色标记与组排序，删除分组时成员账户自动解除关联保留。|
|**AppSetting**|`app_settings`|非敏感实例设置键值表。严禁存放口令、API 密钥或 OAuth 令牌；不再写入 worker 心跳键。|
|**Attachment**|`attachments`|邮件附件元数据。提取自 MIME multipart，关联 `blob_id`，记录文件名、MIME 类型、字节大小与内联 `Content-ID`。|
|**AuthCredential**|`auth_credentials`|单用户登录鉴权单例表。持久化登录密码 `bcrypt` 哈希与全局会话吊销代次 `session_epoch`。|
|**CredentialSecret**|`credential_secrets`|加密凭据存储表。以 `ref` 为主键，使用由 Blob 主密钥派生的 AES-256-GCM 密文存储账户口令、OAuth 令牌与翻译服务 API 密钥（`setting:translation_api_key`）。|
|**Folder**|`folders`|邮件文件夹或标签。以正交三轴建模：`kind`（`container` 物理同步目录 / `view` 派生只读投影）、`selectable`（布尔，IMAP `\Noselect` 为 `false`）与 `remote_state`（`active` / `missing`），维护标准 `role`（`inbox`, `sent`, `drafts`, `trash`, `junk`, `archive`, `all`, `flagged`, `important`, `other`），内联轻量巡检快照 `last_patrol_status`（`{status, last_probe_at, last_probe_failures}`，原 `folder_patrol_status` 表已删）。|
|**FolderStats**|`folder_stats`|文件夹统计缓存表。维护总邮件数 (`total_count`) 与可空未读数 (`unread_count`，含未知读状态邮件时为 `null`)。|
|**Message**|`messages`|逻辑邮件主体元数据。包含所属账户、远端标识、主题、发件人、结构化收件/抄送列表、可空布尔状态 (`is_read`/`is_flagged`/`has_attachments`) 与本地写回意图修订号；内联原始 MIME Blob 引用 `raw_blob_id`、单封远程图片放行 `remote_images_allowed` 与轻量归档状态 `archive_state`/`archive_error`（原 `message_blob_links`、`message_remote_image_allows`、`message_archive_state` 表已删）。|
|**OutgoingMessage**|`outgoing_messages`|个人本地草稿、冻结的待发内容和提交结果。修订号防止覆盖及重复提交。独立于上游已发送目录。|
|**OutgoingFile**|`outgoing_files`|一份草稿拥有的附件标识与原始字节数。文件内容复用加密 Blob，删除草稿只解除该份引用。|
|**MessageBlob**|`message_blobs`|内容寻址加密二进制块表。按 `(content_sha256, key_version)` 去重存储原始 MIME 与附件数据，维护引用计数与 GC 候选时间；引用来自 `messages.raw_blob_id` 与 `attachments.blob_id` 及草稿附件共同核验。|
|**MessageBody**|`message_bodies`|邮件正文解析产物表。独立存储提取出的 `text_plain`、`text_html`、配色提示与脱敏解析错误 (`parse_error`)。|
|**MessageLocation**|`message_locations`|邮件与文件夹的多对多位置关联表。记录邮件在物理容器下的 UID，以及由 Gmail `X-GM-LABELS` 完整快照投影生成的 `kind="view"` 视图成员关系；消息仅在至少存在一个物理容器位置时保留。|
|**MessageSearch**|`message_search`|邮件全文检索投影表。维护主题、发件人、收件人与正文检索文本、生成的 `document` tsvector 列及 PostgreSQL Trigram/FTS 索引（全部声明于 ORM metadata，无漂移白名单）。|
|**RemoteOperation**|`remote_operations`|异步远端写回队列表。记录读状态、星标与移入废纸篓等本地期望，支持幂等合并、CAS 结算与指数退避重试；进程重启后由协调器恢复推送。|
|**SenderRemoteImageAllow**|`sender_remote_image_allows`|跨账号全局发件人远程图片白名单表，按规范化小写 `from_address` 唯一索引。|
|**SyncCheckpoint**|`sync_checkpoints`|文件夹增量同步检查点表。保存协议游标 (`cursor`/`uidvalidity`/`modseq`/`history_id`/`delta_link`)、基线完成标记 (`full_scan_complete`)、周期轮询调度水位 (`last_delta_settled_at`)、计划目标数据完成水位 (`last_delta_data_settled_at`) 与最近对账时间 (`last_reconciled_at`)。|
