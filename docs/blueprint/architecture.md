# 架构 (Architecture)

kkmail 是基于 `mail-core` 的自托管多账号邮件客户端，采用前后端分层与单用户全生命周期设计。本文定义系统进程拓扑、模块分层与跨层数据流；各子域详细接口与状态机契约以 [`docs/specs/`](../specs/) 下各生效规格为唯一权威，实体术语以 [`docs/blueprint/domain.md`](domain.md) 为准。

## 系统拓扑与进程划分

1. **后端核心 (`src/mail_core/`)**：
    - **框架与职责**：FastAPI + SQLAlchemy 2.0 (`psycopg`) + Alembic，提供统一 REST API、进程内事件总线实时分发、多协议邮件增量同步引擎与单进程协调器。业务事务提交后经 Session `after_commit` 钩子才广播事件并提交协调器任务，回滚不广播、不执行。
    - **进程与编排模型**：唯一单机单进程容器拓扑（`docker-compose.embedded.yml`，API 与内嵌 Worker 同进程，先执行迁移后对外服务，PostgreSQL 与 Blob 各一个共享数据卷）；`backup` 仅为维护 profile 下的一次性服务（与 `app` 同镜像、只读 Blob 卷），不构成第二种运行拓扑。分布式多容器栈与 Electron 桌面端已于 t0242 永久移除。
    - **单一并发预算**：DB 连接池（默认 `4 + 4`）、IMAP IDLE 配额（默认 `8`）与协调执行槽位（默认 `total_slots = 8`，前台保留起点 `background_start_slot = 2`）均由 `mail_core/runtime_budget.py` 单一来源派生，使单进程最坏连接峰值稳妥落在 Compose PostgreSQL `max_connections = 40` 内（无 LISTEN 长连接）。每账号一个协调器线程串行执行、跨账号并行，任务提交即时唤醒，停机优雅结算在途任务。
2. **前端界面 (`src/frontend/`)**：
    - **技术栈与壳层**：React 19 + TypeScript + Vite + TanStack React Query + Zustand，由 `mail-core` 同源托管。采用三栏响应式工作区（侧栏导航、游标深翻页邮件列表、安全沙箱阅读器），通过 `/api/events` SSE 流式同步状态。阅读器在无脚本 `srcDoc` `iframe` 内渲染净化后的 HTML 正文，支持深色模式智能滤镜反转与单信原色切换（`MR11`）、服务端图片安全代理与浏览器优先/服务端回退的正文翻译。详细交互契约见 [`docs/specs/inbox_ui_and_search.md`](../specs/inbox_ui_and_search.md)。前端仅运行于浏览器，不存在桌面外壳探测、原生标题栏或窗口拖拽区逻辑。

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
    - 远程图片代理（`GET/HEAD /api/mail/messages/{id}/remote-images`）固定以 direct-only 模式运行，结合短期签名 Token、数据库双轨放行实时核验与真实位图文件头校验（PNG/JPEG/GIF/WebP，SVG 一律 415）；邮件详情与代理共用同一授权判定，详情分别给出有效授权及单封/发件人授权依据供三态图标展示，代理每次请求按当前授权复核，撤销发件人授权后仅保留单封授权的邮件仍可加载、其余及旧链接重新拦截；正文内联 `cid:` 附件通过短期 HMAC 签名路由 `/api/mail/attachments/{id}/preview` 流式回传，使全站与正文沙箱 CSP 恒定保持 `img-src 'self' data: cid:` 零浏览器外部出网。

4. **同步控制面、调度与写回引擎 (`src/mail_core/sync/`, `src/mail_core/worker/`)**：

    - **单账号串行协调器**：`sync/coordinator.py` 的 AccountCoordinatorPool 为每个账号维护一个进程内串行线程（跨账号并行、慢账号不阻塞其他账号），按固定优先级调度：单封按需正文补拉 → `remote_operations` 批量合并写回 → 前台「立即同步」→ IMAP IDLE 推送/周期增量/非收件箱巡检。任务经 Session 暂存、事务提交后入队，回滚不执行；同键任务合并（target_ids 并集、foreground 不降级、claimed 合并记重排后继）。
    - **计划跟踪器**：手动同步契约不变（`POST /api/mail/sync/intents` 建计划、`GET /api/mail/sync/plans/{id}` 查进度；列表端点已删）。`SyncPlanTracker`（进程内）维护计划/目标，planner 波次准入（前台优先、每账号每波一个、limit 上限）沿用旧语义，目标完成仍由 checkpoint 数据水位判据决定，结算在事务提交后应用。
    - **实时与周期收信**：IDLE 长连接变化信号直接入协调器（去重键 `delta:{account_id}:{folder_id}`）；周期增量按 `last_delta_settled_at` 水位错峰调度；非收件箱目录由 patrol 以短连接 `STATUS` 探测，基线快照内联 `folders.last_patrol_status`，账号级 300 秒故障冷却在进程内。半开探活（unreachable 账号只读探测恢复）由协调器主机周期执行。
    - **正交健康与远程写回**：账号健康拆分为互不污染的 `credential_state`、`connectivity_state`（5 分钟窗口连续 5 次传输失败置 `unreachable`，由半开只读探活复核）与 `sync_activity`，后台任务（`execution_origin = "background"`）传输错误隔离不外溢；文件夹生命周期拆分为正交的 `kind` / `selectable` / `remote_state` 并支持同系统角色 1-to-1 原位换绑与 Gmail `X-GM-LABELS` 视图投影；远程状态写回按单连接每批最多 500 条分组合并推送并逐条按 `revision` CAS 结算，重启后由持久化 `remote_operations` 恢复。完整同步与写回状态机契约见 [`docs/specs/mail_sync_and_storage.md`](../specs/mail_sync_and_storage.md)。

5. **加密存储、备份与数据库基线层 (`src/mail_core/blobs/`, `src/mail_core/backup/`, `src/mail_core/db/`)**：

    - **流式加密存储与一步 MIME 归档**：常规新信（≤1MiB）在增量发现时于同一驻留连接一步拉取、AES-256-GCM（`KKMS`）分块加密落盘、解析正文/附件并更新搜索与统计（单封仅 1 次远端拉取）；超大或受阻邮件标记待补拉并按需/后台补齐。Blob 按内容哈希去重（文件 `0600`、目录 `0700`），GC 对 `messages.raw_blob_id` 与 `attachments.blob_id` 双重引用二次核验；MIME 解析失败保留原始 Blob 并将脱敏原因写入 `MessageBody.parse_error`，与拉取错误 `messages.archive_error` 严格解耦。磁盘配额为进程内原子预留计数 + 软/硬上限。
    - **密封备份与恢复**：`backup/` 将 `pg_dump` 与 `blobs.tar` 封装为独立密钥（`MAIL_CORE_BACKUP_KEY`）加密的密封包，恢复时校验完整性并以目标应用 UID 重建目录与文件权限。
    - **数据库基线执行器**：所有启动与离线迁移入口共用 `mail_core.db.baseline.execute_migration`：先通过独立只读连接（`SET TRANSACTION READ ONLY`）完成版本分类与 `compare_metadata` 全量 19 张 ORM 表结构核验（无漂移白名单），关闭只读连接后再对空库或旧基线（`20261204_0001` → `20261212_0002` → `20261230_0003` 增量迁移）执行写操作，漂移或未知版本数据库一律 Fail-Closed 拒绝启动。

## 发信接入

账号接入保留原 IMAP 和 Microsoft Graph 收信路径。SMTP 单独经统一出站网关进行证书校验及认证，Graph 按需补充委托授权后使用固定服务商投递地址。发信配置按账号独立加密，默认发件偏好仅保存账号标识。账号删除时同步清理发信凭据。

用户界面偏好通过受会话与 CSRF 保护的偏好接口保存到既有 `app_settings` 版本化文档，服务端为权威；浏览器本地仅保留主题首帧缓存镜像与首次迁移源，写入失败给出可见错误并可重试；会话模式、搜索词、单封临时覆盖与导航状态仍不持久化。

网页只开放经过会话和防跨站校验的配置及身份查询。内部投递从持久化账号重读启用状态和发件资格，校验信封及发件身份。受理不代表送达，部分拒收返回拒绝地址，提交后未知结果不自动重试。提交由本地发件箱负责。编辑保存只产生待发送内容，显式发送才启动投递。全部受理的回执留库并从本地目录隐藏。服务端冻结确认版本并延迟 10 秒，撤销和提交竞争同一封信的状态。等待期间关页不取消任务。重启时将等待和在途项标记为待核实，禁止自动重放。

## 回复、转发和会话展示

会话默认开启，原信渲染独立于历史请求。会话按账号从本地已存邮件和报头取证，以报头标识索引沿父子边查询，归档时保存回复关系，旧原文每次最多补齐 32 封。用明确的 Message-ID 与 In-Reply-To 或 References 末项形成连接，去重遍历防止循环。前端切换按钮只依据会话查询确认当前邮件之外存在同账号关联邮件；空结果、仅当前邮件、同址独立通知或关系未确认时不显示，查询失败保留原信并反馈错误，快速切信按邮件标识隔离请求与显示状态。会话只改变阅读器，不接管搜索、分页或单封操作；模式偏好独立于关联判断，切换不重排列表、不改变选中邮件，回复、转发与标记仍作用于当前邮件。引用使用本地文字并过滤实例专用图片链接。转发只复制普通附件到独立草稿，不共享可编辑的原信状态。

## 验证码提示

列表、详情和验证码目录共用本地规则。仅读主题、正文开头或已有摘要，不联网识别、不额外存储验证码。提示词附近的 4 至 8 位数字作为可选项，跳过常见历史引用。纯数字格式和不常见语言可能无法识别，原文始终可读。启用账号的历史来信按有效位置筛选，与普通列表分页独立。消息只记录未检查、有候选、无候选三态与变更重检优先级，不写入独立明文码库。后端协调器在无人浏览时按批补齐历史、新到和变更邮件，重启延续持久进度，新信与内容变更优先于历史积压；主题、摘要或正文更新及正文移除会使旧标记失效。待办索引只覆盖启用账号有效位置中的未检查邮件，资格随账号、目录和位置变化同步维护并在并发写入下保持一致，资格恢复后自动重新进入识别，停用或不可展示历史不占用索引；迁移回填既有资格并保留降级数据。目录查询只读已落库结果并报告是否仍有积压，不推进识别、不请求远端或修改已读；可选 `account_id` 筛选在游标与条数限制前按邮件所属账号过滤，非法参数被拒绝。

## 存储用量口径

设置页只统计 kkmail 自身文件用量，接口契约与响应不包含整盘总量、已用、可用或磁盘探测。一次只读查询基于归档记录中的加密文件字节数统计在用原文、独立附件和发信文件：按引用计逻辑用量，按内容摘要合并为去重用量，两者之差为去重节省；首要展示去重用量，并保留逻辑合计、草稿、本地发件箱附件和各收信账号原信与附件合计及附件占比。包含在用加密原信及附件，不含数据库、日志、临时文件、待清理文件、无引用内容或其他应用；邮件目录位置不参与计数，多目录不重复计算同一封邮件。统计不读取文件系统容量，不遍历或改写归档文件，不修改业务数据、不触发清理或改变配额。归档写入配额独立按应用目录用量与已预留字节判断，保持软/硬上限与 GC 双重引用核验，不依赖存储统计结果。

## 本地发件箱分页

本地发件箱先排除全部受理记录，可选 `account_id` 依据内容发信账号在限制前过滤，再按更新时间、记录标识倒序取页。可见记录使用部分 B-tree 索引反向读取，查询使用固定状态谓词，预备语句无需猜测隐藏状态。页内再从内容提取发信账号、主题与历史回执标记，正文与附件清单只供详情读取。普通全量排序索引仍会在首屏跨过连续已受理记录，因此不重复维护。
