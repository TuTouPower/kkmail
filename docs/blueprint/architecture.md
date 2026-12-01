# 架构 (Architecture)

kkmail 是基于 `mail-core` 的现代化自托管多账号邮件客户端，采用前后端分层与单用户全生命周期设计。

更详尽的历史架构规范见 [`docs/archive/legacy_architecture/mail-core-architecture.md`](../archive/legacy_architecture/mail-core-architecture.md)。

## 系统拓扑与进程划分

1. **后端核心 (`src/mail_core/`)**：
    - 框架：FastAPI + SQLAlchemy 2.0 (psycopg) + Alembic。
    - 职责：提供统一 REST API、事务性 Outbox 事件分发、多协议邮件增量同步引擎与工作进程 (Worker)。提交即 NOTIFY 由 SQLAlchemy Session 统一保证：任何写入 `OutboxEvent` 并提交的事务，由 session 事件在 `before_commit` 向 `mail_core_outbox` 发出单次 NOTIFY，避免分散手工调用遗漏。
    - 进程模型：单机自托管默认单进程嵌入式（`docker-compose.embedded.yml`，API + 内嵌 Worker，进程先迁移后启动），多机扩展可选 `docker-compose.mail-core.yml --profile distributed`（独立 API/Worker）；两种形态互斥、共享数据卷。并发预算由 `mail_core/runtime_budget.py` 单一来源派生连接池/IDLE 配额/执行槽位，并为 LISTEN 直连预留。Worker 采用按连接预算并发执行器（执行位数量等于 `total_slots`，后台批量归档限制在途数不超过 `total_slots - background_start_slot`，前台保留至少 `background_start_slot` 槽位即刻消费用户交互与元数据任务；同账号租约任务认领期互斥；单次执行持有唯一 execution_owner 避免租约 fencing 与归档认领冲突；统一全局心跳为在途任务续期；停机在超时内等待在途任务优雅结算）。Worker 内部启动 `JobWakeListener` 监听 `mail_core_jobs` 通道，任务入队事务提交即唤醒空闲等待（1 秒内抢占认领）；监听连接抖动或断开时基于指数退避自动重连，断连期间 Worker 主循环退化为基于空闲退避的定时轮询，保障调度连续性。
2. **前端界面 (`src/frontend/`)**：
    - 技术栈：React 19 + TypeScript + Vite + TanStack React Query + Lucide Icons。
    - 特点：单页应用 (SPA)，由 `mail-core` 同源托管提供；基于 `useInfiniteQuery` 实现游标深翻页，原生集成 SSE 流式状态同步。侧栏按“所有账号／用户自定义分组／账号列表”组织导航，保留六类全局分类、分组分类、每账号分类与真实文件夹访问。邮件详情工具栏操作居中显示并支持已读/未读状态双向响应；邮件列表支持右键上下文菜单（Context Menu）。邮件正文在深色模式下支持智能反转（CSS 滤镜将浅色白底反转为深底，媒体元素二次反转还原色彩，微光轮廓保护透明暗色 Logo），工具栏提供单信原样/深色切换按钮（`MR11`），通用设置支持正文深色偏好持久化。网页壳的侧栏按钮固定在邮件列表标题行；Electron macOS 使用原生标题栏交通灯，侧栏按钮放在其旁边，Windows/Linux 保留系统窗口框架。
3. **桌面集成 (`src/desktop/`)**：
    - 运行环境：Electron 主进程。
    - 职责：进程生命周期管理，启动内置 PostgreSQL 实例与 `mail_core` sidecar 进程，支持 macOS/Linux/Windows 跨平台运行；窗口选项按平台选择原生框架，macOS 自定义标题栏只覆盖网页内容区，不接管系统交通灯。

## 模块分层与数据流

- **API 接入层 (`src/mail_core/api/`)**：

    - 路由声明：统一 `response_model`，输入经 Pydantic 校验。
    - 安全鉴权：Cookie Session 签名与防篡改、Session Epoch 全局失效、CSRF 严格校验、反向代理受信与登录防爆破。

- **业务领域与应用层 (`src/mail_core/mail/application/`, `src/mail_core/accounts/`)**：

    - 账户生命周期、用户自定义单层分组、邮件查询、聚合收件箱游标检索与全文搜索。分组顺序、账号总列表顺序与组内顺序持久化在 PostgreSQL；`GET /api/sidebar/layout` 返回完整布局与 revision，`PUT /api/sidebar/layout` 和默认顺序恢复携 expected_revision，在事务锁下拒绝过期快照并原子保存；账号、分组与布局写入共用 PostgreSQL advisory lock，默认账号顺序按邮箱域名及完整地址确定。
    - `/api/mail/inbox` 支持通过 `folder_role`（默认 `inbox`，支持 `sent`/`drafts`/`trash`/`junk`/`archive` 等）或精确 `folder_id` 联合 `account_id` 或 `group_id` 实现多账号统一、单账号、分组分类及特定文件夹检索；`/api/mail/search` 同样支持全局、单账号、分组或精确文件夹范围，拒绝分组与账号/文件夹混用，保证搜索统计和邮件列表隔离。批量已读按当前分组成员解析；空组保持空结果，不存在分组或歧义范围请求失败关闭。
    - `sync_enabled=false` 的账户不进入全局/分组聚合邮件列表、搜索、统计与批量已读；显式账号/文件夹查询保持直达语义。列表和搜索响应返回每封邮件在所属账号内的全部文件夹位置，按页批量读取，支持准确乐观更新同角色多文件夹计数。
    - 邮件详情保留原始 `to`/`cc` 展示文本，并通过标准邮件地址解析器返回结构化 `to_addresses`/`cc_addresses`；可靠地址单独提供邮箱，无法可靠解析的片段保留文本且不生成复制目标。
    - 批量标记已读在请求开始时固定分组成员集，按 `Message.id` 升序 keyset 每批最多 500 封独立事务提交；中途失败保留已完成批次，重试只处理余下未读邮件，每封远端操作仍经 `remote_operations` 与事务性 Outbox 收敛。
    - 远端文件夹身份由 `remote_id` 确定，`role` 只用于分类查询；同账号多个文件夹即使共享 role，也必须保持独立可访问并在侧栏显示可区分名称。Graph 已取得 well-known Inbox ID 时以该 ID 为准，不将同名自定义文件夹回退为第二个收件箱。
    - 出站写回状态机 (`src/mail_core/sync/remote_push.py`, `src/mail_core/sync/remote_push_errors.py`, `src/mail_core/sync/remote_push_move.py`)：基于 `remote_operations` 队列与单调递增 `revision` 的乐观并发控制 (CAS)；支持多批次自动续跑、瞬时错误与限流退避延迟唤醒、容量错退避共享收敛、跨同步边界的本地字段意图保护与孤儿任务安全对账恢复。推送采用批量管道（一次最多 500 条）：IMAP 单连接复用登录，委托 `src/mail_core/providers/imap_writeback.py` 与 `src/mail_core/providers/imap_wire.py` 按（源文件夹，操作类型，目标值）分组发送 UID 集合 STORE/MOVE 并做 1000 字符区间分块；Graph 使用 JSON batching（单批上限 20 个子请求）；执行期间不设人为时间合并窗口，推送完成后逐条按 revision CAS 独立结算，中途并发变更的操作回到 PENDING 重推。

- **统一出站传输与协议适配 (`src/mail_core/net/`, `src/mail_core/sync/`, `src/mail_core/providers/`)**：

    - 出站传输层 (`src/mail_core/net/`, t089/t106)：所有 HTTP(S) 出站（OAuth token、翻译、Graph/HTTP provider、远程图片代理）强制经 `urlopen_outbound` → `dial_stream` 单一网关，无 stdlib 回退、无第三套图片出站实现；集中提供代理策略解析（`MAIL_CORE_OUTBOUND_PROXY` / `MAIL_CORE_NO_PROXY`、`HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY` / `NO_PROXY` 及账号级 `outbound_proxy` / `proxy_mode` 覆盖，配置由 `MailCoreConfig` 统一注入）、HTTP/HTTPS `CONNECT` 与 SOCKS5/SOCKS5h 隧道握手、直连 Pin-IP SSRF 防护（消除构建期 DNS TOCTOU 与建连后 `getpeername()` 检查，受信任回环/私网代理端点不被误拦；远程图片代理固定 direct-only 并复用同一网关）、非规范数字 IPv4 统一拒绝、每跳重定向重新校验与跨源 `Authorization` 剥离、两段式超时控制（配置化建连总预算 / 单尝试与握手后 I/O 超时分离，IPv4 优先且保留远端 `TimeoutError` 不被本地 `ENETUNREACH` 掩盖）及共享 `EndpointBulkhead` 端点负缓存熔断隔离（冷却期内快速失败且在持槽前拒绝或即时释放 `ConnectionPermit`，防止单一受阻域名拖垮全局 8 槽池）。`DialedIMAP4_SSL` 默认创建安全 TLS 上下文；HTTPS 代理桥泵线程写侧有界超时并在任一侧关闭时回收双侧套接字。
    - 适配器：IMAP（同步、`open_idle_session` 与批操作统一通过 `DialedIMAP4` / `DialedIMAP4_SSL` 走出站建连原语，带 TLS SNI 校验与特殊文件夹转义；`\NonExistent` 过滤，`\Noselect` 保留为 `selectable=false` 的树节点且不排邮件同步任务；Gmail 账号下 `\All` 与 `\Important` 等虚拟全量标签建模为 `kind=view` 的派生只读视图，不进入同步队列；常规 FETCH 携带 `X-GM-LABELS`，标签成员落为 `message_locations`，视图计数与列表由物理目录位置投影得到（t086）；RFC 6154 支持 `\All` / `\Flagged` / `\Important` 分别映射为 `all` / `flagged` / `important`，已知角色匹配剥离 `[Gmail]/` 前缀；目录生命周期拆分为正交的 `kind` / `selectable` / `remote_state`，支持账号切语言等场景下单一系统角色的 1-to-1 原位重绑并统一收敛缺失 `container`/`view` 为 `remote_state='missing'`，t092）、Microsoft Graph v1.0（复用同一显式代理策略解析器，well-known 收件箱别名与子目录递归；默认共享 OAuth JSON transport 对 GET/HEAD 的 503/504、网络断连与 TLS EOF 最多重试 3 次，等待按 1/2/3 秒线性递增；正数 `Retry-After` 可覆盖 503/504 等待，最高 10 秒，其他方法不重放）。
    - 并发保护与容错：基于数据库的租约锁 (`AccountSyncLease`) 与递增 fencing token；Worker 捕获瞬态网络超时（`TimeoutError`、`SSLEOFError` 等）进行指数退避重试，未达重试上限时不污染账户为 `failed` 状态。
    - 同步分批：`sync_folder_metadata` 默认单任务最大页数控制在 10 页（约 500 封），避免大目录单次长时间霸占连接与 Worker 队列。
    - 元数据保真：provider 通过 `RemoteMessageMeta.supplied_fields` 区分完整快照与部分返回字段，metadata upsert 按字段存在性应用；同页 partial/flag 按响应顺序合并，缺省字段不清空本地事实。Graph 内容字段显式空值仍可清空。
    - 未知状态：邮件 read/flag/attachment 使用 nullable 布尔契约贯穿 PostgreSQL、查询 DTO、API 与前端；新建邮件不补 false。文件夹存在未知读状态时未读统计为 null，账号/分组/全局聚合传播未知而保留可知总数。旧库仅迁移已有状态列，无 flag 来源时保留 null。

- **存储与加密层 (`src/mail_core/blobs/`, `src/mail_core/mail/storage/`)**：

    - 原文存储：内容寻址分块 AES-256-GCM 流式加密 (`KKMS`)，支持多版本密钥轮换。
    - 附件与垃圾回收：严格追踪 `MessageBlobLink` 与 `Attachment.blob_id` 双重引用，Fail-Closed 二次校验防误删。
    - 私有数据权限与备份边界 (t075)：API / Worker / 备份 / 恢复统一使用容器镜像的应用 UID；blob 文件固定 `0600`、私有目录固定 `0700`，不依赖进程 umask。备份容器只读挂载 blob 卷，在容器私有目录生成并校验密封包；部署脚本由宿主通过 Docker CLI/API 导出到宿主所有的 `0700` staging，重新规范归属/权限并校验后才原子发布。恢复以目标应用 UID 显式创建私有目录与文件，不继承归档 UID 或 umask；存量权限只经显式维护命令归一化，不由应用启动路径递归修补。
    - MIME 解析错误传递链路：Worker 归档期解析正文、报头或附件文件名失败时，保存 raw MIME 至 BlobStore 确保可恢复性，并持久记录脱敏 `MessageBody.parse_error`；详情 API (`/api/mail/messages/{id}`) 完整返回该字段；前端 `mailCoreToMailDetail` 转换透传至 `MailDetail.parse_error`，`MessageReader` 以可访问 alert 横幅明确提示解析失败及原因，即使存在摘要或部分内容亦不被静默吞掉或伪报为空正文。
    - 数据库迁移执行边界 (t099)：全部迁移入口（CLI 启动、`--migrate-only`、`--check-migrations` 与离线工具 `scripts/migrate_to_unified_baseline.py`）共用 `mail_core.db.baseline.execute_migration` 单一执行器，入口侧只余 URL 解析与策略/模式选择。执行器统一管理三段：只读检查（经 `read_only_connection` 只读连接管理器读取状态、由共享规划器 `plan_migration` 分类、按 `verify_for_plan` 校验，产出的 `MigrationPlan` 是独立于连接的纯值）→ 释放只读连接（引擎销毁后检查事务与物理连接必然结束，任何写连接都在其后才打开，检查锁与写锁不可能重叠）→ 写计划显式分派（空库重放全链初始化、AT_BASELINE 按入口策略收敛、UPGRADE_TO_HEAD 与 LEGACY 经 `upgrade_head_and_verify`、LEGACY 先走窄转换）。入口差异只经 `MigrationPolicy` 表达：空库策略（启动初始化、离线拒绝）、LEGACY 校验失败的入口措辞、转换错误是否重包装、AT_BASELINE 写动作（启动重放链、离线盖印）。窄转换继续在单一写事务内持 advisory lock 从零重验前置条件（不复用检查结果，关闭 TOCTOU 窗口），失败整事务回滚。

## 桌面主进程与安全复制边界

1. **桌面主进程日志基础设施 (`desktop.log`)**：
    - 主进程启动时在 `userData` 目录下建立 `desktop.log` 文件日志并接入 `RotatingLogStream` 轮转；
    - 捕获主进程启动阶段（PID、平台、架构、Electron/Node 版本）、关键生命周期事件及未捕获异常（`uncaughtException` / `unhandledRejection`），并在应用退出时优雅 flush 与 close；
    - 解决桌面端无控制台环境下主进程报错无从排查的缺口。
2. **桌面剪贴板授权与安全边界**：
    - 文本复制授权遵循最小权限原则：Electron 会话加固仅对受信任的本地顶层应用页面（`details.isMainFrame === true` 且请求 URL 匹配 `appOrigin`）开放 `clipboard-sanitized-write` 权限；
    - 邮件内容沙箱隔离：邮件正文所在的无脚本 `iframe` 显式属于子 frame（`isMainFrame === false`），其剪贴板写入请求被严格拒绝，无法写入系统剪贴板；
    - 权限降级与防范：剪贴板读取（`clipboard-read`）、媒体设备（`media`）、定位及通知等无关系统权限无条件保持拒绝；
    - 前端显式入口调用：UI 编号浮标（`UiReferenceOverlay`）、错误边界（`ErrorBoundary`）与邮箱复制控件（`CopyAddress`）均由用户点击后通过标准 `navigator.clipboard.writeText` 写入；缺失或被拒时提供明确失败反馈，不新增 IPC，也不使错误边界二次崩溃。

## 按需邮件正文同步与归档调度治理

1. **按需即时正文归档链路**：
    - 当客户端显式触发（`POST /api/mail/messages/{id}/sync-body`）且正文未归档时，系统将该邮件在 `MessageArchiveState` 的优先级提升为最高（`priority = 0`），并向任务队列入队最高优先级即时归档任务（`priority = 10`，去重键 `archive_msg:{id}`）；`GET /api/mail/messages/{id}` 只读，不改变归档状态或创建任务；
    - `POST /api/mail/messages/{id}/sync-body` 只负责入队并返回 HTTP 202、`message_id` 与 `job_id`；请求进程不执行 MIME 拉取。Worker 完成后更新 `MessageArchiveState` 并保存正文/附件，详情 API 返回 `archive_state` 与脱敏错误是否存在的布尔值；带目标 `message_id` 的 `archive.progress` / `archive.paused_quota` SSE 事件使阅读器刷新状态；
    - 网络拉取失败写入 `MessageArchiveState.last_error`，MIME 解析失败写入 `MessageBody.parse_error`，两类错误在详情与阅读器中保持区分。阅读器呈现排队、处理中、完成、失败或配额暂停状态，失败时允许重新提交任务。
2. **Worker 任务调度优先级治理与并发执行器 (t063)**：
    - 针对文件夹定时空转轮询导致的归档饥饿，调整任务优先级分层：按需归档任务为 **10**，出站写回操作为 **40**，初次目录扫描为 **50**，后台批量正文归档续批为 **60**，文件夹定时空转增量轮询为 **75**，定期对账任务为 **80**；
    - 执行器由原单线程串行执行改为大小等于 `total_slots` 的并发执行池，彻底消除单账号慢网络长任务堵死全队列的队头阻塞缺陷；
    - 严格匹配连接槽 8/6 规则：后台批量归档任务（`archive_mime_batch` 无 `message_id`）最多同时占用 `total_slots - background_start_slot` 个执行位，剩余执行位永久为前台即时任务（按需即时归档、写回、元数据扫描）保留；
    - 租约任务认领期排他：同账号在途执行租约类任务（`sync_account_folders`、`sync_folder_metadata`、`sync_folder_delta`、`reconcile_folder`、`remote_operation_push`）时，该账号其他租约任务跳过认领，绝不引发同账号内部 `lease_busy` 自锁或争抢；不同账号并行执行；同账号非租约归档任务可与租约任务安全并行。
    - 定时增量空转轮询增加去重键（`delta:{account_id}:{folder_id}`），防止单个文件夹在短时间内重复入队堆积，彻底解除增量轮询对后台批量正文归档的压制。
3. **账号内收件箱优先与重排优先级保持 (t074)**：
    - 账号级文件夹发现（`sync_account_folders`）派生的子任务中，收件箱（`role="inbox"`）的 priority 严格小于同账号其他文件夹：delta 为 **55**（其他文件夹 60）、无基线初始化的 metadata 为 **45**（其他文件夹 50）。同一发现事务内所有子任务 `created_at` 并列，次序只能靠 priority 数值严格更小保证，不依赖入队循环或 provider 返回顺序；
    - delta 与 metadata 在租约冲突、限流、连接预算不足、临时 provider 错误、fencing 冲突与分页未耗尽等重新排期路径中，后续任务必须保持原任务的 priority：worker handler 把已认领任务的 `job.priority` 透传给同步函数，同步函数的 `priority` 参数默认仍为类型默认值（delta 60 / metadata 50），直接调用方行为不变；metadata 的 cursor-invalid 重建保持显式 **40** 不随透传降低，`sync_account_folders` 自身的容量/限流重排不在此列；
    - 账号不存在 `role="inbox"` 文件夹时不产生优先任务；视图同步不再附带兄弟文件夹后台目标（t113），只有账号级维护计划才以收件箱 foreground + 其余文件夹 background 展开；
    - priority 是跨账号的全局数值：收件箱 55/45 同时也排在其他账号的普通 delta（60）之前，该跨账号副作用已知并接受。

## 供应商账户配置与 Microsoft OAuth 授权

供应商品牌存于 `Account.config.provider_profile`，协议仍由 `imap`/`graph` 路由；设置页共享添加/编辑表单，品牌预设不覆盖用户连接参数。账户 DTO 只返回白名单连接信息，OAuth 秘密不回显。Microsoft IMAP 在账户入口及 provider factory 被拒绝。`DbCredentialStore` 的 `credential_edit` 在当前事务锁定加密行，账户局部更新与 OAuth 刷新共用该锁。

Google 账户仅通过标准 IMAP 接入：服务器 `imap.gmail.com`，凭据为 Google 账户的应用专用密码。不提供 Gmail API 或 Google OAuth 路径，不存在 `gmail` 协议。

OAuth 最终保存统一按 sidebar 组织锁 → 账户（编辑）→ 流程 → 凭据/活跃指针顺序取锁，新增与重新授权均先取组织锁。活跃指针写入及条件清空共用引用 advisory lock；授权码以相同锁原子领取，避免缺行锁竞争。

Microsoft Graph 同时提供授权码 + PKCE 和设备码流程，复用相同 `oauth_flow` 会话绑定、加密状态与最终消费。供应商协议位于 `microsoft_oauth.py`，设备码步骤在 `device_oauth.py`；不新增第二套账户提交或令牌缓存。Microsoft 桌面回调使用 `localhost` 动态端口（仅该主机名享有微软忽略端口规则），Web 回调继续来自可信 HTTPS Origin。

设备码仅通过原认证会话带 CSRF 的 `POST /api/accounts/oauth/flows/{id}/poll` 驱动；服务端在同一跨进程流程锁内判断 `next_poll_at` 并执行到期的一次请求，多次前端查询不会增加供应商轮询频率。等待、slow_down/429、拒绝、取消及期限均由后端收敛，有效期取供应商期限与 10 分钟较短值。长 device_code 只存在加密流程中，短 user_code 与官方验证 URI 返回原会话，所有 OAuth 响应禁止缓存。

两种微软方式均申请 Graph 委托 Mail.ReadWrite、User.Read 和 offline_access；不解析 Access Token。通过 `/me` 的 `id` 与 `mail` 及 inbox 可访问性核实身份，不用 UPN 猜邮箱。成功暂存后必须显式保存；重新授权精确核对原邮箱、已存微软用户 ID、客户端及租户，旧 Graph 无用户 ID 时以真实邮箱建立身份，保留分组与同步偏好。远端身份与租户保存在账户 config，不改邮件身份或恢复 Microsoft IMAP。

## 收件箱定时轮询调度与增量正文自动存库 (t057)

1. **Worker 独立错峰巡检调度器**：
    - 废除任务执行尾部的 30 秒自调度逻辑，由 Worker 主循环的 `_schedule_periodic_sync_once` 每 60 秒定期巡检；
    - 对所有 `sync_enabled=True` 账号的有效收件箱（`role="inbox"`、`kind="container"`、`selectable=True`、`remote_state="active"`），以 `SyncCheckpoint.last_delta_settled_at` 为唯一水位依据按三状态契约判定到期（无基线或 `full_scan_complete=false` 不排期、基线就绪且水位为空立即到期、水位已置则按默认 1200 秒 / 20 分钟间隔判定，环境变量 `MAIL_CORE_INBOX_POLL_INTERVAL_S` 可调），且无在途 `pending`/`claimed` 任务时，自动入队 `SYNC_FOLDER_DELTA`（`priority = 75`）；
    - 批量超期任务采用时间窗口错峰打散（Stagger），将各任务的 `run_after` 均匀分散在轮询周期内，避免多账号（如 300 邮箱）并发触发服务商连接风控与本地队列雷暴。
2. **增量收信连带正文自动存库流水线**：
    - 增量同步（`sync_folder_delta`）拉取新邮件元数据并持久化入库后（`upserted > 0`），自动在同事务中入队 `ARCHIVE_MIME_BATCH`（`priority = 60`，去重键 `archive_mime_batch:{account_id}`）；
    - Worker 消费该归档任务拉取完整 RFC 822 MIME 数据流，加密落入 Blob 存储并解析正文，直接将提取出的 HTML/纯文本持久化写入 PostgreSQL `message_bodies` 表，彻底闭环自动收信并提取具体内容存库链路。

## IDLE 收件箱实时监听与全文件夹 STATUS 周期巡检 (t061)

1. **IDLE 唤醒通道（信号与拉取分离）**：
    - Worker 进程内 `IdleWatcherManager` 为符合条件的 IMAP 账号维持至多一条收件箱 IDLE 长连接；IDLE 只作新邮件到达信号，唤醒后入队既有 `SYNC_FOLDER_DELTA`（去重键 `delta:{account_id}:{folder_id}`），实际拉取仍走 delta 流水线（基线门禁、账号租约、fencing 不变），watcher 不直接读写邮件数据；每次会话成功建立（首连、断线重连、凭据或席位重建）后先入队一次同去重键的收件箱补偿 delta，覆盖无活动会话窗口内到达的邮件；入队失败按有界退避重试，预算耗尽则释放 IDLE 席位让 t057 轮询兜底并在下次重连继续补偿，不终止 watcher；
    - 长连接走独立配额（由 `mail_core/runtime_budget.py` 单一来源派生，单机默认 8，与账号总数无关），不占用 `connection_slots` 的 8 个任务槽位；配额席位只按邮件数据分配：以收件箱内现存邮件的服务器到达时间（INTERNALDATE）最大值倒序为主序，空收件箱账号整体居后（组内按其他文件夹到达时间、账号创建时间、账号 id 定序），同组内带滞回防抖；持有 IDLE 的账号跳过 t057 收件箱轮询、让位后恢复轮询；
    - 无 IDLE 能力、永久认证失败、反复断线退避中的账号自动降级为纯轮询，watcher 异常不影响调度主循环，也不把账号标记为永久 failed；watcher 状态经 `AppSetting` 的 `worker:idle_state` 记录暴露。
    - 职责三分（t100）：席位策略是无 I/O 的纯函数模块 `mail_core/sync/idle_policy.py`（候选排序、滞回、退避曲线、配额配置）；单账号会话 `IdleWatchSession` 单独拥有其 provider 连接的建立、续订、重连、变化通知与有界补偿入队；`IdleWatcherManager` 只拥有席位分配、关闭中资源登记与状态发布。会话的状态提交与席位释放以实例归属为约束——只有当前登记在该账号名下的会话实例的报告才被管理器采纳，迟到的旧会话不得覆盖或拆毁其继任者。席位占用与订阅有效严格区分：活动会话与关闭中资源（执行线程或 provider reader 线程未退出）共同计入配额占用，席位只在两者都退出后才可转让；而 t057 轮询跳过集合只认已提交状态中的有效订阅（`idling` / `changed`），退避中或关闭中的会话即使仍占席位也立即恢复该账号轮询。Worker 停止后管理器不再接纳新会话。
2. **全文件夹 STATUS 周期巡检与状态彻底隔离 (A14)**：
    - Worker 调度周期内对全部非收件箱、可同步物理目录（`kind="container"`、`selectable=True`、`remote_state="active"`）做短连接 STATUS 探测（IMAP STATUS 不 SELECT 不 FETCH；Graph 以文件夹计数接口探测），探测连接走任务槽位预算；
    - 探测基线与巡检时钟独立存储于 `FolderPatrolStatus` 模型（`folder_patrol_status` 表），与 `SyncCheckpoint.cursor` 协议同步游标彻底解耦分离，随文件夹级联删除；仅在文件夹全量扫描已完成（`SyncCheckpoint.full_scan_complete`）且具备基线时参与变化判定，UIDVALIDITY 重建或未完成全量扫描时不触发 delta 入队；
    - 账号级巡检运行状态（冷却与半开租约）独立存储于 `AccountPatrolState` 模型（`account_patrol_state` 表，随账号级联删除）：冷却不再寄居 `Account.config`，半开租约以唯一标识 fencing 结算，本轮所选目录完成后才按租约清除已恢复账号的冷却，巡检 AUTH 只有在同一事务内写入冷却成功后才使凭据失效并停用同步（t102），存量旧键由迁移 `20261129_0009` 搬入新表；Provider 构建失败与目录探测失败分别在账号级与目录级记账（t097）；
    - 仅双方均有值的维度参与变化判定，无变化零入队，变化才以 `priority = 75` 入队 delta；单轮上限与最久未探测轮转治理规模，单夹失败隔离不影响其余文件夹；
    - 集中配置提供 IDLE 与巡检两个独立开关，两者都关即回到 t057 现状。

## 同步模式边界治理与新账号全量隔离

1. **新账号全量基线约束**：新账户首次接入必须通过 `SYNC_ACCOUNT_FOLDERS` 识别目录，对无 `full_scan_complete` Checkpoint 的文件夹触发 `SYNC_FOLDER_METADATA` 全量历史拉取，建立完整基线。
2. **所有同步请求统一为增量模式**：生产 HTTP/应用层（含文件夹发现）只产生 `mode="delta"` 请求；无入口的 `mode="full"` 请求与 `requested_generation` / `scan_generation` 代际状态机已删除（t108），历史 full 请求与活跃 job payload 由迁移 `20261201_0012` 收敛为普通 delta/discovery 执行。文件夹发现层若检测到该目录已具备基线，自动流转为 `SYNC_FOLDER_DELTA`，几秒内秒级完成，彻底杜绝日常操作误触历史全量扫描而阻断新邮件发现。
3. **全量重扫异常自愈隔离**：全量历史重新拉取仅限远端游标失效（`CursorInvalidError`）时由 `invalidate_checkpoint_for_rebuild` 清空检查点后经 `SYNC_FOLDER_METADATA` 重建；仅当该文件夹元数据分页耗尽（`full_scan_complete=true`）后才允许入队 reconcile 删除收敛，半扫失败不触发对账。

## 账号健康状态机与 Worker 统一重试调度 (t076)

1. **账号健康状态机三维正交模型**：
    - 账号级单一 `sync_status`（`idle` / `running` / `failed` / `auth_failed`）彻底移除，由 `src/mail_core/accounts/health.py` 统一维护四个正交字段：`credential_state`（`valid` / `invalid`，`invalid` 时 `sync_enabled=false`）只由认证结果决定，`connectivity_state`（`connected` / `degraded` / `unreachable`）只由传输可达性决定，`sync_activity`（`idle` / `syncing`）只表示是否有同步任务在途，链路诊断写入脱敏 `last_connectivity_error`；三者互不推导、互不覆盖，OpenAPI 与前端 `AccountOut` / `AccountSummary` 契约随新四字段收敛。
    - 传输层网络抖动、超时与限流只作用于 `connectivity_state`，不得污染凭据态，也不外溢为账号认证失败或侧栏全局报警；后台静默同步故障同理不外溢。连接态熔断以连续 5 次失败且跨越 5 分钟窗口为阈值才置 `unreachable`，任一次链路成功即复位 `connected`，单次抖动只置 `degraded`。
    - Folder 级生命周期由正交三轴表达（`t092` 拆除过载 `folders.sync_status`）：`kind`（`container` / `view`）、`selectable`（`bool`，表达 IMAP `\Noselect` 节点）与 `remote_state`（`active` / `missing`，统一表达远端存续）；仅可选择且远端存在的物理目录（`kind="container"`、`selectable=True`、`remote_state="active"`）进入同步与轮询/巡检，派生视图（`kind="view"`）只做投影检索且统计/列表过滤 `remote_state="active"`，账号健康状态变更不得触碰文件夹状态。
2. **Worker 统一重试调度**：
    - 协议适配器与传输层不再各自实现重试或自行判定账号状态，瞬时错误统一回归 Worker 任务框架：由 `account_failure_kind` 分类故障来源，`WorkerJob.execution_origin`（`foreground` / `background` 非空持久化列，迁移 `20261125_0006`）作为任务执行血缘一等公民——`enqueue_job` 强制显式声明并在 `complete_job` / `reschedule_job` / `delta` / `engine` / `remote_push` 中自动继承，`resolve_sync_context` 直接依据该类型化列裁决后台隔离（不再依赖自由 payload 或 plan 级分类猜测），`reschedule_job(count_failure=True)` 保留原 job ID、递增 `failure_attempts` 并按指数退避重排。
    - 失败是否影响账号健康状态由 Worker 框架集中裁定：后台静默任务失败不触发侧栏全局报警，认证类失败才更新 `credential_state`，链路类失败累计到熔断阈值才更新 `connectivity_state`，同步任务在途状态仅由 `sync_activity` 反映；凭据态与连接态始终正交，不因单次抖动互相污染。
    - 失败域只由生产者定型（t107）：OAuth token 端点在 400 响应体与 200 `error` 响应体把永久拒绝码映射为 AUTH，`StructuredFailure` 消费者只读 `domain`；AUTH 终止当前 WorkerJob 而非重排，账号置 `credential_state=invalid` 并停止后续 token/同步/巡检/半开复探，直到凭据更新。
    - 半开恢复继承触发它的后台身份（t107）：成功后的目录发现以 `execution_origin=background` 入队，与前台同 dedupe key 合并时前台优先；后台来源同时使用 BACKGROUND provider 连接预算，后台 TRANSPORT 不污染账号健康，后台 AUTH 仍按账号级结算。半开结算按 AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵处理，claim 以唯一 token fencing，过期执行者不得回写或清除新 claim；复探指数退避上限 6 小时。
    - 暂停账号（`sync_enabled=false` 且凭据有效）仍以有界只读探测维持 `unreachable` 复核，候选、claim、结算三处均覆盖；成功转 `connected`，持续 TRANSPORT 失败保持 `unreachable` 并更新探测时间，探测不触发任何同步任务。`IdleWatcherManager.stop()` 对活跃与 closing 资源统一 abort + join，共享显式 deadline，残活 reader 记录 warning 并保留 closing registry。

## 同步控制面：意图/计划/目标/执行与数据驱动结算 (t113)

1. **一等公民模型**：`SyncIntent → SyncPlan → SyncTarget → SyncExecution`。用户可见单位是 plan；plan 拥有若干 target；execution 是可重试、可延后、可被替代的尝试。background 是 target/execution 的调度属性，不再是独立子请求。
2. **视图作用域单一真相**：前端 `resolveViewScope` 同时供列表查询与同步 intent 使用；后端 `sync_scope.resolve_intent_targets` 是唯一的 scope→target 解析器。视图同步只同步当前视图显示范围，target 全部 foreground，不附带兄弟文件夹后台目标；账号级维护（设置页/初始化）产生唯一 plan：收件箱 foreground + 其余可同步文件夹 background。
3. **planner 准入**：`sync/planner.py` 是唯一把 queued target 变成 WorkerJob 的位置；按账号 lane 单飞、不同账号并行、foreground 优先；每次 tick 以空闲连接槽为预算按波次准入，去重 job 可承载多个 target，杜绝账号×文件夹 job 风暴。同账号单飞不再依赖 `exclude_busy_lease_accounts`。
4. **数据驱动完成**：delta target 由 `sync_checkpoints.last_delta_data_settled_at` 覆盖请求时刻满足；metadata target 由 `full_scan_complete` + `last_reconciled_at` 满足；discovery target 由已完成的目录发现 `SyncRun` 代次满足。execution 结果显式记录 `satisfied` / `deferred` / `continued` / `superseded` / `failed`，只有数据判据满足才允许 target satisfied。
5. **可观测性**：前端轮询 plan（`GET /api/mail/sync/plans/{id}`）读取 plan/target 计数；后台 target 未 satisfied 前 plan 不得 complete；不存在 parent/child 请求、`background_request_id` / `background_state`、120 秒上限或父子轮询文案。
6. **迁移**：`20261201_0013` 将旧 `sync_requests` / `sync_request_targets` / `sync_request_target_jobs` 数据折叠为 plan/target/execution（后台子请求并入父 plan），并删除旧表；downgrade 重建旧表并回填当前状态。

## 同步写路径原子性、锁序与后台发现键权威 (t108)

1. **远程推送逐项结算与三态分类**：provider 批量结果按 item 落库；已成功分片保持 DONE 并同步持久化 move/trash 本地状态。批量异常按“有逐项结果 / 已发出但结果未知 / 明确未执行”分类：move/trash 未知项保持 IN_PROGRESS 并写入 `remote_outcome_unknown` 标记；`reconcile_unknown_remote_operations` 在推送租约内、宽限期后按本地同步状态消费（已反映→DONE，未变化→PENDING），回收器永不盲目重放；幂等 flag 写可安全重试；未执行尾部回到 PENDING 并按 retry_after/指数退避。容量异常是派发前控制失败，整批未执行项 defer，已成功结果不重排；fencing 丢失立即停止发送，过期执行者不得回写，也不得清除新 claim。
2. **统一 Target→Execution→Plan 锁序原语**：`settle_job_executions`、`fail_open_targets`、`converge_stalled_targets`、`bind_executions_for_job` 与 `refresh_plans` 一律按 `WorkerJob → SyncTarget（UUID 升序）→ SyncExecution（UUID 升序）→ SyncPlan（UUID 升序）` 顺序加锁，禁止逆序取锁。
3. **账户租约异常安全与统一发现键**：`sync_account_folders` / `sync_folder_metadata` 收尾写库块异常时回滚本事务并在独立事务释放当前 lease 后原样抛出；cleanup 失败只告警，不掩盖原异常；旧 lease 所有者无法释放新 lease。四类文件夹发现入口（用户同步、账号初始化、恢复 sweep、远程 move 兜底）统一使用 `sync:{account_id}`；`lease_busy` 入队 followup 且不消耗失败预算。迁移 `20261201_0012` 将存量 `sync-folders:` 活跃 job 合并到 `sync:` 键。

## 同步水位权威与瞬态队列生命周期 (t094)

1. **检查点单一水位权威与三状态首次排期**：
    - `sync_checkpoints.last_delta_settled_at` 是周期收件箱增量调度的唯一水位，表示「最近一次 delta 执行链结算时间」；`schedule_periodic_inbox_sync` 仅读取检查点判定到期，彻底移除对 `worker_jobs` 终态历史的全表反推查询，仅查询活跃态任务（`pending`/`claimed`）做去重。
    - 三状态首次排期契约：无 checkpoint 或 `full_scan_complete=false`（含重建中）不排 delta，由元数据发现链建立基线；基线就绪且 `last_delta_settled_at IS NULL` 立即到期首次排期并按轮询窗口错峰打散；水位已置按轮询间隔判定。
    - 结算事务原子推进与单调约束：仅 delta 执行链真实结算态（`ok` 且 `exhausted=true` 且无 `followup_scheduled`、`skipped`、`sync_disabled`、以及重试耗尽/reclaim 超限终态失败）在同一结算事务内单调（`GREATEST`）推进水位并受 `fencing_token` 单调保护；续页、限流、容量延期、失锁与 `cursor_invalid` 转重建等中间态不推进水位。
2. **瞬态队列生命周期与回收资格**：
    - `worker_jobs` 终态行（`done`/`failed`）与已发布 `outbox` 行均为瞬态传输缓冲而非审计归档，统一固定 24 小时保留窗口（`src/mail_core/sync/retention.py` 代码常量，无产品级 env 开关），单批清理上限 5,000 行，每 60 秒回收周期排空积压。
    - `worker_jobs` 回收资格排除仍关联 open target/plan 的终态行，避免慢目录完成重聚合时丢失失败结果。
    - `outbox` 仅删除已发布连续前缀中超出 24 小时窗口的行，未发布行（`publication_seq IS NULL`）永不删除；删除与 `OutboxPublicationState.pruned_through_seq` 推进同事务完成，SSE 重放或分发游标落后于 `pruned_through_seq` 时发送 `client.resync_hint` 触发全量重同步收敛。
3. **部分索引与批量统计收敛**：
    - `worker_jobs` 通过部分索引 `ix_worker_jobs_terminal_cleanup (updated_at) WHERE status IN ('done', 'failed')` 支撑清理、通过 `ix_worker_jobs_dedupe_active` 支撑活跃去重；迁移 `20261128_0008` 删除基线遗留重复 `ix_message_search_from_trgm`，保持 `message_search.from_text` 仅存唯一 `gin_trgm_ops` GIN 索引。
    - 按需统计刷新：单次清理删除不少于 1,000 行时对对应队列表（`worker_jobs`/`outbox`）执行 `ANALYZE`；批量消息变更累计达到 1,000 行时按需对 `message_search`、`messages` 与 `message_bodies` 执行 `ANALYZE`（进程内受 300 秒最小间隔限频），日常短 delta 不重复刷新统计。

## 远程图片放行存储与正文内联图片 Signed URL 预览 (t066)

1. **远程图片放行模型**：
    - `message_remote_image_allows`：主键 `message_id` 外键关联 `messages.id`（`ondelete="CASCADE"`），记录用户针对单封邮件的放行授权；
    - `sender_remote_image_allows`：唯一索引 `from_address`，记录全局跨账号的发件人白名单；
    - 邮件详情接口根据上述两表联合计算返回 `remote_images_allowed: bool` 与 `can_allow_sender: bool`。
2. **正文内联附件 Signed URL 架构**：
    - 后端通过 `sign_inline_image_preview_token` 为内联位图签发确定性 HMAC-SHA256 Token（绑定 `version`、`purpose`、`attachment_id`、时间戳，15 分钟失效）；
    - 挂载独立无 Cookie 预览端点 `GET/HEAD /api/mail/attachments/{id}/preview`，仅凭有效 Token 鉴权放行流式响应；响应强制设置 `Content-Disposition: inline`、`X-Content-Type-Options: nosniff`，严格校验真实位图魔数（排除 SVG 及可执行文件）；
    - 前端在离线 DOM 解析正文将 `<img src="cid:...">` 重写为此签名 URL，浏览器在严格沙箱 iframe（无 `allow-same-origin`）内原生流式拉取图片，彻底杜绝前端 Base64 内存膨胀。

## 服务端安全图片代理与零外部出网架构 (t068)

1. **零外部出网安全基线与彻底消解 CSP 继承死锁**：
    - 根据 HTML Standard policy container 与 CSP3 规范（`d003`），沙箱 `srcdoc` 强制继承宿主应用 CSP，且 Electron 桌面端对全 session 响应强制下发 `img-src 'self' data: blob:`；
    - 采用现代 Webmail 工业级标准架构（Gmail / ProtonMail / Fastmail 等）：宿主 SPA、桌面端及邮件沙箱 iframe 的 CSP 统一且永久定格为 `'self' data: cid:`，全站全程零浏览器直连外部出网，第三方追踪器无法探知用户真实 IP、浏览器指纹或网络环境。
2. **服务端安全图片代理 (Image Proxy)**：
    - 独立挂载无 Cookie 代理端点 `GET/HEAD /api/mail/messages/{id}/remote-images`，使用 `itsdangerous`（专用 salt）强绑定 `version=1`、`purpose="remote-image"`、`message_id`、`url` 与时间戳；
    - 每次代理请求实时核验目标邮件在数据库中的放行状态（单封放行或发件人白名单），撤销白名单立即生效（403）；
    - 严密 SSRF 防护门禁：严格排除私网、回环、链路本地、云元数据（169.254.169.254）、CGNAT、保留段与 IPv4-mapped IPv6；直连安全 IP 且保留 TLS SNI 证书核验，彻底免疫 DNS Rebinding；限制最多 3 跳重定向且逐跳重新安全核验；
    - 多 IP 回退：DNS 解析出的全部安全 IP 按 IPv4 优先逐个尝试连接，单个 IP 不可达（如容器无 IPv6 出口）不直接失败；整次连接共享 15s 总预算，每个 IP 实际超时取「5s 单 IP 上限」与「剩余预算」的较小值，预算耗尽立即停止并归入超时（504）；
    - 资源边界与魔数核验：限制最大读取 10 MiB（超限立即断开）、5s 连接 / 15s 总读取超时；按真实文件头校验 PNG/JPEG/GIF/WebP；所有 SVG 响应一律 415，服务端不保留静态扫描放行路径；HTML/JS/可执行格式一律 415；
    - 错误分类：非法目标 400、Token 无效 401、未放行 403、消息不存在 404、上游非 2xx/DNS/连接/TLS 失败 502、连接或读取超时 504、超限 413、格式拒绝 415；响应体不回显内部 IP 或异常栈。
3. **正文外链 URL 代理重写**：
    - 服务端详情接口在已放行状态下按 HTML5 属性语义提取正文外链 URL（支持无引号/单双引号、字符引用解码、协议相对补全、大小写不敏感，覆盖 `img[src]` 与行内 style `url(...)`），签发 `remote_images: [{ url, proxy_url }]`（上限 200 个）；
    - 前端 `prepareMailHtml` 在放行后以同一规范化语义匹配并重写 `img[src]` 及行内样式 `background-image: url(...)` 为本站代理 URL，在严格沙箱内流式加载解码。
