# 02 · 可彻底删除的模块、数据库表、接口与文件清单

在明确\*\*「仅需单机单进程容器化部署 + 浏览器访问、不需要桌面端、无其他用户、允许一次性数据库迁移、无需向后兼容」\*\*之后，仓库中大量为“跨平台桌面端”“多机分布式 Worker”“历史旧库迁移”和“未落地功能”准备的资产可以整块干净切除。

______________________________________________________________________

## 一、 整块删除目录（文件级清退，共 69+ 个独立文件 / ~14,000+ 行）

### A. Electron 桌面端全栈（36 个专属文件 / 8,730 行 + 前后端耦合分支）

1. **直接删除的目录与文件**：
    - `src/desktop/` 整个目录（30 个文件，7,773 行：含 `main.js`、`postgresManager.js`、`startup.js`、`hardening.js`、`windowOptions.js`、`desktopLog.js`、`logRotation.js`、`paths.js`、`preload.js`、打包脚本与全部 `*.test.js`）。
    - `scripts/build-sidecar.sh`（PyInstaller 单文件打包脚本）。
    - `scripts/fetch-pg-binaries.sh`（553 行便携 PostgreSQL 16 跨平台下载与 macOS `@rpath` 修补脚本）及 `tests/scripts/test_fetch_pg_binaries_helpers.sh`。
    - `docs/guides/desktop.md`。
    - `src/frontend/src/lib/desktopShell.ts` 与 `src/frontend/src/lib/desktopShell.test.ts`。
2. **前后端同步剥离的桌面专属分支**：
    - **前端**：
        - `src/frontend/src/App.tsx`：移除 `getDesktopPlatform()`、`isMacDesktop`、`mac-desktop-shell`、`mac-login-drag-region`、`mac-titlebar-controls`（专为 Electron macOS 无边框窗口交通灯预留的顶部拖拽条与按钮位移）。
        - `src/frontend/src/components/MessageList.tsx` / `SettingsModal.tsx`：移除 `isMacDesktop` 侧栏展开按钮隐藏分支（Web 浏览器端统一在工具栏主标题左侧展示侧栏切换按钮）。
        - `src/frontend/src/hooks/useMailCoreRealtime.ts`：移除仅由 Electron `powerMonitor.on('resume')` 注入的 `kkmail:wake` 自定义事件监听（浏览器原生 `online` 与 `visibilitychange` 已完整覆盖休眠唤醒重连）。
        - `src/frontend/src/design-system/components.css` 与 `motion-surfaces.css`：移除所有 `.mac-desktop-shell`、`.mac-titlebar-*`、`.mac-login-drag-region` 与 `-webkit-app-region` 样式规则。
    - **后端**：
        - `src/mail_core/__main__.py` 与 `src/mail_core/config/loader.py`：移除 `KKMAIL_SIDECAR`、`is_sidecar_enabled()`、端口 `0` 裸 socket 预绑定与 `KKMAIL_SIDECAR_READY:...` stdout 协议。
        - `src/mail_core/accounts/oauth_flow.py:76-79`：移除 `if is_sidecar_enabled(): runtime_mode = 'desktop'` 动态 localhost 回调分支（浏览器端保留现有的「内置公共客户端粘贴重定向 URL」「设备码登录」与「配置 `MAIL_CORE_PUBLIC_ORIGIN` 后的标准 Web PKCE 回调」三种纯 Web 方式即可覆盖局域网 HTTP 与公网 HTTPS 全部场景）。
        - `src/mail_core/runtime/bootstrap.py:34-50`：移除 Windows `msvcrt` 文件锁兼容分支；容器化环境统一由环境变量注入密钥，不再需要桌面首次弹窗读取的 `initial-password.txt` 机制（若保留本地裸跑开发便利，也可仅保留极简 `--data-dir`）。
        - `VERSION` 与 `docs/guides/release.md`：移除与 `src/desktop/package.json` 双处版本号同步规则及桌面打包发版门禁。

______________________________________________________________________

### B. 多容器 `distributed` 部署栈与跨进程探针（12+ 个专属文件 / 1,738 行）

> **前置安全条件（必做）**：当前密封加密备份容器与升级前只读 schema 预检只写在 `docker-compose.mail-core.yml` 和 `scripts/deploy_mail_core.sh` 中，而单机 `scripts/deploy_embedded.sh` 缺少这两步。**删除分布式栈之前，必须先在 `Dockerfile.mail-core` 中装入匹配 PostgreSQL 16 的 `postgresql-client`（`pg_dump`/`pg_restore`），并把只读 schema 预检与自动密封备份收口进唯一的单机 `docker-compose.yml` 与 `scripts/deploy.sh`**，确保数据安全丝毫不降级。

1. **直接删除的文件**：
    - `docker-compose.mail-core.yml`（207 行，`--profile distributed` 多容器编排；将 `docker-compose.embedded.yml` 重命名或作为唯一 `docker-compose.yml`）。
    - `Dockerfile.mail-core-backup`（独立备份镜像）。
    - `scripts/deploy_mail_core.sh`（将其中的预检、密封备份与静态资源核验精华合并进单机部署脚本后删除）及 `tests/scripts/test_deploy_mail_core_*.py`、`tests/mail_core/test_backup_container_permissions.py`。
    - `scripts/mail-core-chaos-lease.sh` 与 `tests/scripts/test_mail_core_chaos_lease.py`、`tests/mail_core/test_worker_process_recovery.py`（测试多操作系统进程并发抢锁与 `SIGKILL` 跨进程租约接管，单进程模型下不再存在多 Worker 进程争抢）。
    - `src/mail_core/worker/healthcheck.py`（独立 Worker 容器专用的 CLI 探针）与 `src/mail_core/liveness.py`（`/tmp/kkmail-worker-liveness.json` 跨进程文件存活戳）、`src/mail_core/worker/heartbeat.py`（每 15 秒往 `app_settings` 写 `worker:heartbeat:*` JSON 的跨进程数据库心跳）——单进程内 `/ready` 直接读取内存中的后台协调器存活布尔值与最后推进单调时钟即可，**零磁盘 IO、零数据库轮询**。

______________________________________________________________________

### C. 历史遗留脚本、空置 CI 锁、只写不读模块与死接口（21+ 个文件 / 3,560 行）

1. **只写不读的邮件会话线程模块（7 个文件 / 549 行）**：
    - `src/mail_core/threading/__init__.py`、`src/mail_core/threading/rules.py`
    - `tests/mail_core/test_threading*.py`（共 5 个测试文件）
    - 移除 `sync/metadata.py:95-98`、`sync/delta.py:94-97` 中的 `assign_thread_for_message` 调用与 `sync/folder_rebind.py:75-76` 的 `thread_messages` 更新 SQL。
2. **坏死的增量热正文预取与 `is_hot_only` 分支**：
    - 移除 `src/mail_core/sync/delta.py` 中的 `_prefetch_inline_mimes`、`INLINE_MIME_MAX_ITEMS`、`INLINE_MIME_MAX_BYTES` 与第 89–91 行必抛 `TypeError` 的 `ingest_inline_mime` 调用。
    - 移除 `src/mail_core/blobs/archive.py` 中的 `ingest_inline_mime`、`MAX_HOT_BODIES = 256`、`_hydrate_hot_body_on_quota_pause` 及 `MessageBody.is_hot_only` 列。
3. **5 个零调用 HTTP 路由及无主系统指标模块（3 个文件 / 508 行 + 路由代码）**：
    - `src/mail_core/system_metrics.py`、`tests/mail_core/test_system_health.py`、`tests/mail_core/test_a346_system_metrics.py` 及 `api/app.py:109-115` 的 `GET /api/system/health`、`/health/metrics`。
    - `api/mail.py:319-323` 的 `POST /api/mail/sync/activity` 及 `sync_plans.py` 中的 `record_account_activity`、`is_account_foreground_active`、`_foreground_activity_until`。
    - `api/mail.py:159-165` 的 `GET /api/mail/folders/{folder_id}/stats` 与 `queries.py:77` 的 `get_folder_stats`。
    - `api/mail.py:308-311` 的 `GET /api/mail/sync/plans`（`list_sync_plans`）。
    - `api/mail.py:294-295` 的 `GET /api/mail/attachments/by-path/{path:path}` 历史 Flask 占位桩。
4. **旧版 SQLite 迁移脚本与无人使用的远程 CI 依赖锁（11 个文件 / 2,503 行）**：
    - `requirements-ci.in`、`requirements-ci.lock`（1,392 行，全仓 0 引用）。
    - `scripts/migrate_from_legacy_db.py`（414 行）及 `tests/scripts/test_migrate_*.py`、`tests/mail_core/test_legacy_migration.py`（共 10 个旧 SQLite 迁移测试文件）。
    - `scripts/migrate_to_unified_baseline.py`（63 行薄包装，`python -m mail_core --check-migrations` / `--migrate-only` 已覆盖同等能力）。
5. **无效门禁与手工 `ANALYZE` 钩子**：
    - 删除 `tests/mail_core/test_clean_slate_invariants.py` 中的 `HARD_LOC_CEILING` 物理行数上限断言、`len(REQUIRED_TABLES) == 30`、`len(openapi["paths"]) == 47` 死锁断言，以及引用不存在分支 `backup/pre-rebuild-baseline` 的空转测试。
    - 删除 `src/mail_core/sync/retention.py` 中挂载在 SQLAlchemy `Session` 上的 `_TxMessageStatsState` 手工 `ANALYZE` 事务钩子（交还 PostgreSQL 原生 `autoanalyze`）。

______________________________________________________________________

## 二、 数据库表与索引删减清单（一次性迁移：删 14 张冗余表，30 张表 → 16 张存量表 + 1 张规范别名表 = 17 张表）

在单机单进程模型 + 一次性迁移前提下，现有 **30 张 ORM 表**中的 **14 张表**可以彻底移除（分“立即可删无争议死表”与“单进程内存收敛后退役的协调表”两档）：

|档位|待删表名 / 索引|当前用途|为什么在单机单进程下完全不需要|
|:---|:---|:---|:---|
|**第一档：零消费者死表与重复索引**<br>（随时直接删）|`threads`<br>`thread_messages`<br>（及 `messages.thread_id`）|会话线程归并|全仓 **0 读取、0 API 暴露、0 UI 视图**，且产品永久不做写信/回复；每封新信白白承受多次查询与 Savepoint 开销|
|**第一档**|索引 `ix_message_search_from_trgm`|`from_text` 三元组索引|与同表同列同操作符的 `ix_message_search_from_text_trgm` **100% 重复**（违反 `conventions.md:105`），删除后查询计划完全不变、写入减负一半|
|**第二档：1:1 冗余拆分表**<br>（合并进主表列）|`message_blob_links`|`message_id → blob_id` 1:1 关联|主键就是 `message_id`（1 封邮件最多 1 个原始 MIME Blob），直接内联为 `messages.raw_blob_id` 外键列即可，GC 引用核验更直观|
|**第二档**|`message_remote_image_allows`|单封邮件放行外链图片|主键就是 `message_id`，直接内联为 `messages.remote_images_allowed` 布尔列（默认 `false`），读取详情少一次表查询|
|**第三档：伪分布式协调与瞬态队列表**<br>（随单进程内存协调器落地一次性裁撤）|`account_sync_leases`|跨进程账号排他租约与 fencing|单进程内每个 `account_id` 由唯一内存 `AccountActor` 串行执行，进程内 `Lock` 天然互斥，不可能出现双 Worker 并发踩踏|
|**第三档**|`blob_quota_reservations`|跨 Worker 并发写磁盘配额预占|单进程内由 `BlobStore` 内存原子计数器校验软硬配额，无需建表 + PostgreSQL Advisory Lock + 定时清扫过期预留|
|**第三档**|`worker_jobs`|数据库轮询任务队列（`SKIP LOCKED` + 24h 清理）|单进程内同步调度直接在内存优先级通道派发；需跨重启持久化的只有 `sync_checkpoints`（游标）和 `remote_operations`（未完成用户写回）|
|**第三档**|`sync_plans`<br>`sync_targets`<br>`sync_runs`|手动刷新四层持久化跟踪 + 停滞目标清扫|手动「立即同步」的进度仅在当前页面转圈期间（数秒至数十秒）有意义，由内存 `SyncTracker` 按 `plan_id` 维护并通过 SSE 推送终态即可，无需落 3 张表|
|**第三档**|`message_archive_state`|逐封邮件 MIME 归档认领锁、心跳与 15 分钟超时回收|收信同连接流式归档常规邮件后，仅需在 `messages`（或 `message_bodies`）保留轻量 `archive_state` + `archive_error` 两列记录超大/失败待补拉邮件，无需独立认领锁表|
|**第三档**|`folder_patrol_status`|非收件箱 `STATUS` 巡检上次快照|直接合并为 `folders`（或 `sync_checkpoints`）上的轻量 `last_status_snapshot` JSONB 列或由常驻 `AccountActor` 内存持有|
|**第三档**|`outbox`<br>`outbox_publication_state`|跨进程 `LISTEN/NOTIFY` 事件中转与 24h 修剪|单进程内 API 与后台同步共享内存空间，事务提交后直接写入进程内有序环形缓冲区广播给 SSE 连接，彻底消灭每次业务写事务的额外插表、`NOTIFY` 与定时修剪|
