# 架构 (Architecture)

kkmail 是基于 `mail-core` 的自托管多账号邮件客户端，采用前后端分层与单用户全生命周期设计。本文定义系统进程拓扑、模块分层与跨层数据流；各子域详细接口与状态机契约以 [`docs/specs/`](../specs/) 下各生效规格为唯一权威，实体术语以 [`docs/blueprint/domain.md`](domain.md) 为准。

## 系统拓扑与进程划分

1. **后端核心 (`src/mail_core/`)**：
    - **框架与职责**：FastAPI + SQLAlchemy 2.0 (`psycopg`) + Alembic，提供统一 REST API、事务性 Outbox 实时分发、多协议邮件增量同步引擎与后台工作进程 (Worker)。SQLAlchemy Session 在 `before_commit` 对写入 `OutboxEvent` 的事务向 `mail_core_outbox` 发送单次 `NOTIFY`，对新增立即可执行 `WorkerJob` 的事务向 `mail_core_jobs` 发送单次 `NOTIFY`。
    - **进程与编排模型**：单机自托管默认采用单进程嵌入式（`docker-compose.embedded.yml`，API 与内嵌 Worker 同进程，先执行迁移后对外服务）；多机或高吞吐场景可选分布式扩展（`docker-compose.mail-core.yml --profile distributed`，独立 `migrate`、`api`、`worker` 容器）；两种形态互斥并共享同一 PostgreSQL 与 Blob 数据卷。
    - **单一并发预算**：DB 连接池（默认 `4 + 4`）、IMAP IDLE 配额（默认 `8`）与 Worker 执行槽位（默认 `total_slots = 8`，前台保留起点 `background_start_slot = 2`）均由 `mail_core/runtime_budget.py` 单一来源派生，使单进程最坏连接峰值（`24`）稳妥落在 Compose PostgreSQL `max_connections = 40` 内。Worker 内置 `JobWakeListener` 即时唤醒、同账号租约任务认领互斥、全局心跳续期、停机优雅结算与主循环看门狗超时自退机制。
2. **前端界面 (`src/frontend/`)**：
    - **技术栈与壳层**：React 19 + TypeScript + Vite + TanStack React Query + Zustand，由 `mail-core` 同源托管。采用三栏响应式工作区（侧栏导航、游标深翻页邮件列表、安全沙箱阅读器），通过 `/api/events` SSE 流式同步状态。阅读器在无脚本 `srcDoc` `iframe` 内渲染净化后的 HTML 正文，支持深色模式智能滤镜反转与单信原色切换（`MR11`）、服务端图片安全代理与浏览器优先/服务端回退的正文翻译。详细交互契约见 [`docs/specs/inbox_ui_and_search.md`](../specs/inbox_ui_and_search.md)。
3. **桌面集成 (`src/desktop/`)**：
    - **生命周期与隔离**：Electron 主进程负责启动仅绑定回环地址的本地 PostgreSQL 16 实例与 `mail_core` sidecar（动态端口 `0` 握手），在 `userData/desktop.log` 维护轮转日志，并通过 `hardening.js` 实施会话级 CSP、禁 `webview` 与仅限顶层主框架同源页面的 `clipboard-sanitized-write` 最小剪贴板授权。详见 [`docs/guides/desktop.md`](../guides/desktop.md) 与 [`src/desktop/README.md`](../../src/desktop/README.md)。

## 模块分层与核心数据流

1. **API 接入与认证层 (`src/mail_core/api/`, `src/mail_core/security/`)**：

    - 全部路由声明强类型 Pydantic 输入与 `response_model`，导出统一 OpenAPI 3.1 契约（`schemas/openapi.json`）。
    - 单用户安全边界支持签名会话 Cookie（`auth_credentials.session_epoch` 每次请求实时查库校验、Fail-Closed 吊销，写请求强制 `X-CSRF-Token`）与 Bearer API Key，配合受信任代理头中间件（`MAIL_CORE_FORWARDED_ALLOW_IPS`）与滑动窗口登录限速。认证细则见 [`docs/specs/auth_and_session.md`](../specs/auth_and_session.md) 与 [`docs/guides/security.md`](../guides/security.md)。

2. **账户、导航与邮件应用层 (`src/mail_core/mail/application/`, `src/mail_core/accounts/`)**：

    - 管理账户生命周期、单层自定义分组、侧栏 `expected_revision` CAS 原子排序布局、多作用域（全局 / 分组 / 单账号 / 精确文件夹）游标分页检索、PostgreSQL Trigram/FTS 全文搜索与分批幂等全部标为已读。
    - `sync_enabled=false` 的停用账户自动排除在全局/分组聚合列表、搜索、统计与批量已读之外，同时保留侧栏组织布局与显式单账号直达能力；邮件 `is_read`、`is_flagged`、`has_attachments` 全链路采用可空布尔类型表达未知状态，统计聚合严格传播 `null`。详见 [`docs/specs/mail_account_navigation_and_read_state.md`](../specs/mail_account_navigation_and_read_state.md)。
    - 供应商接入仅开放标准 IMAP（Google 固定使用 `imap.gmail.com` 应用专用密码）与 Microsoft Graph OAuth 2.0（内置公共客户端粘贴重定向 URL、自定义 PKCE 与受控设备码轮询，`/me` 核验真实身份与邮箱可达性，拒绝 Microsoft IMAP）；所有账户口令、OAuth 令牌与翻译 API 密钥统一经 `CredentialStore`（`credential_secrets` 表 AES-256-GCM）加密存储，永不回显。详见 [`docs/specs/account_connection.md`](../specs/account_connection.md)。

3. **统一出站传输与协议适配层 (`src/mail_core/net/`, `src/mail_core/providers/`)**：

    - 所有 HTTP(S) 出站（OAuth 令牌、服务端翻译、Microsoft Graph、远程图片代理）与 IMAP/IDLE 连接统一经 `src/mail_core/net/`（`urlopen_outbound` / `dial_stream` / `DialedIMAP4_SSL`）建连：集中执行代理优先级解析、HTTP `CONNECT` 与 SOCKS5/SOCKS5h 隧道握手、直连 Pin-IP SSRF 防护、非规范数字 IPv4 拒绝、逐跳重定向重验与跨源 `Authorization` 剥离、建连/读写两段式超时（IPv4 优先且保留远端超时错误）及 `EndpointBulkhead` 端点负缓存熔断。
    - 远程图片代理（`GET/HEAD /api/mail/messages/{id}/remote-images`）固定以 direct-only 模式运行，结合短期签名 Token、数据库双轨放行实时核验与真实位图文件头校验（PNG/JPEG/GIF/WebP，SVG 一律 415）；正文内联 `cid:` 附件通过短期 HMAC 签名路由 `/api/mail/attachments/{id}/preview` 流式回传，使全站与正文沙箱 CSP 恒定保持 `img-src 'self' data: cid:` 零浏览器外部出网。

4. **同步控制面、调度与写回引擎 (`src/mail_core/sync/`, `src/mail_core/worker/`)**：

    - **计划与目标控制面**：客户端通过唯一同步入口 `POST /api/mail/sync/intents` 创建 `SyncPlan` 与 `SyncTarget`（列表视图仅生成当前视图范围的 `foreground` 目标；设置页与新账号初始化生成收件箱 `foreground` + 其余可同步目录 `background` 维护目标）。`sync/planner.py` 按账号单飞、空闲连接槽波次准入派发 `WorkerJob`，目标仅在 `SyncCheckpoint` 数据水位或发现 `SyncRun` 满足判据时结算为 `satisfied`。
    - **实时与周期收信通道**：已完成基线的 IMAP 收件箱优先由独立配额的 `IdleWatcherManager` 监听变化并入队增量任务，其余收件箱由每 60 秒触发的错峰轮询按 `last_delta_settled_at` 水位调度；非收件箱物理目录由 `patrol.py` 执行短连接 `STATUS`/计数探测（目录基线存于 `folder_patrol_status`，进程内维护账号 300 秒故障冷却）。
    - **正交健康与远程写回**：账号健康拆分为互不污染的 `credential_state`、`connectivity_state`（5 分钟窗口连续 5 次传输失败置 `unreachable`，由半开只读探活复核）与 `sync_activity`，后台任务（`WorkerJob.execution_origin = "background"`）传输错误隔离不外溢；文件夹生命周期拆分为正交的 `kind` / `selectable` / `remote_state` 并支持同系统角色 1-to-1 原位换绑与 Gmail `X-GM-LABELS` 视图投影；远程状态写回按单连接每批最多 500 条分组合并推送并逐条按 `revision` CAS 结算。完整同步与写回状态机契约见 [`docs/specs/mail_sync_and_storage.md`](../specs/mail_sync_and_storage.md)。

5. **加密存储、备份与数据库基线层 (`src/mail_core/blobs/`, `src/mail_core/backup/`, `src/mail_core/db/`)**：

    - **流式加密存储与 MIME 归档**：原始 RFC 822 MIME 与附件以流式分块 AES-256-GCM（`KKMS`）按内容哈希去重落盘（文件 `0600`、目录 `0700`），GC 执行双重引用二次核验；MIME 解析失败保留原始 Blob 并将脱敏原因写入 `MessageBody.parse_error`，与拉取网络错误 `MessageArchiveState.last_error` 严格解耦。
    - **密封备份与恢复**：`backup/` 将 `pg_dump` 与 `blobs.tar` 封装为独立密钥（`MAIL_CORE_BACKUP_KEY`）加密的密封包，恢复时校验完整性并以目标应用 UID 重建目录与文件权限。
    - **数据库基线执行器**：所有启动与离线迁移入口共用 `mail_core.db.baseline.execute_migration`：先通过独立只读连接（`SET TRANSACTION READ ONLY`）完成版本分类与 `compare_metadata` 全量 30 张 ORM 表结构核验，关闭只读连接后再对空库或合法基线（`20261204_0001`）执行写操作，漂移或未知版本数据库一律 Fail-Closed 拒绝启动。
