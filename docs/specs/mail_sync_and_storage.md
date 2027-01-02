---
slug: mail_sync_and_storage
status: active
---
# 邮件增量同步、MIME解析与分块加密存储技术规范 (Mail Sync, Parsing & Storage Specification)

本文档定义 kkmail 多协议邮件同步引擎、单进程单账号协调调度、MIME 一步归档解析、安全删除阻断与分块内容寻址加密存储技术规范。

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
- **任务强类型执行血缘与后台健康隔离**：协调任务的 `execution_origin`（`foreground` / `background`）强制在入队时显式声明，并在去重合并（前台优先且不篡改在途任务）、重试重排与后续派生链路自动继承；后台来源（周期轮询、全夹巡检、IDLE 补偿与唤醒、常规批归档、远程写回目录兜底、维护计划后台目标）的传输错误不污染账号 `connectivity_state`、不触发侧栏全局告警，有效认证拒绝（`AUTH`）仍按账号级结算。

### 2. Microsoft Graph 同步

- 通过 `/me/mailFolders/inbox` 权威端点解析真实收件箱 ID；
- Delta 增量拉取按 `RemoteMessageMeta.supplied_fields` 仅更新本次明确返回的字段；响应缺省 `isRead` 或 `flag` 时保留已有状态，显式返回的空主题、空摘要或空收件人数组按原值清空。

______________________________________________________________________

## 二、 单进程协调调度与瞬态状态治理

1. **单账号串行协调器与固定优先级**：
    - 每账号一个进程内协调器线程串行执行任务，跨账号并行；单一慢速/断连账号不阻塞其他账号。优先级固定为：**0** 单封按需正文补拉（`archive_msg:{id}`）→ **1** `remote_operations` 批量合并写回 → **2** 前台「立即同步」计划任务 → **3** IDLE 推送/周期增量/非收件箱巡检等后台同步 → **5** GC/备份等维护任务；同级内先到先行。
    - 任务入队显式声明 `execution_origin`；同 dedupe 键合并（payload 并集、target_ids 并集、foreground 不降级、claimed 合并记重排后继且不产生并行第二任务）；容量/限流/租约忙碌不消耗失败重试预算，真实失败按指数退避重排（上限沿用既有策略）。
    - 任务与计划结算只在所属事务提交后进入协调器/跟踪器（Session 暂存 → after_commit 应用），回滚不执行、不结算；进程重启后瞬态任务不恢复，由持久化 remote_operations 恢复扫描与周期增量重新驱动。
2. **连接预算与端点熔断隔离**（不变）：出站连接槽位与 `EndpointBulkhead` 负缓存熔断为进程级；容量不足时任务延后且不消耗失败重试预算。
3. **检查点单一水位**：`sync_checkpoints.last_delta_settled_at` 是周期收件箱轮询的唯一调度水位（无完整基线不排 delta；基线就绪且水位为空立即到期并错峰打散；水位已置按轮询间隔判定），仅在真实结算态同事务单调（`GREATEST`）推进。

## 三、 出站状态写回与安全删除阻断

1. **按文件夹批量合并写回与 CAS 结算**：
    - 单次远程写回取出目标账号至多 500 条待处理操作，在单条连接与单个连接槽内按（源文件夹，操作类型，目标值）分组合并（IMAP 使用连续区间压缩 UID STORE/MOVE 并在 1000 字符处分块；Graph 使用单批上限 20 的 JSON batching），不设人为等待窗口；
    - 网络执行前短事务校验进程内 fencing 并将批次置为 `IN_PROGRESS`，返回后逐项按 `revision` CAS 结算；批量异常区分「有逐项结果」「已发出但结果未知」（move/trash 保持 `IN_PROGRESS` 并带 `remote_outcome_unknown` 标记，宽限期后由租约内本地状态对账器收敛，禁止盲目重放）与「明确未执行」（退回 `PENDING` 退避重试）；
    - 入站同步更新远端元数据前检查待推送队列与 60 秒写回保护窗口，仅保护受本地未收敛意图影响的读/旗标字段。
2. **IMAP 删除安全阻断契约**：
    - IMAP 邮件删除优先调用 `UID MOVE` 移入废纸篓目录；
    - 若服务器不支持 `MOVE` 或移动失败，**严禁调用全目录 `EXPUNGE`，严禁回退标记 `\Deleted`**，必须 Fail-Closed 报错阻断，防止清空整个远端文件夹。

______________________________________________________________________

## 四、 MIME 一步归档解析与分块加密存储

1. **一步流式归档与按需补拉**：
    - 增量/新信入库时，常规体积邮件（≤1MiB 且未触及磁盘配额）在同一驻留连接上一步完成：原始 MIME 拉取→AES-256-GCM 写入 BlobStore→解析正文与附件→更新搜索索引与文件夹统计；对同一封新信仅 1 次远端正文拉取，列表出现时正文立即可读。状态内联 `messages.archive_state`（`metadata_synced` → `archive_complete`）与 `archive_error`。
    - 超大或临时失败邮件停留在 `metadata_synced`/`archive_pending`，经后台批归档或用户打开时 `POST /api/mail/messages/{id}/sync-body`（最高优先级按需补拉）补齐；配额受阻标记 `archive_paused_quota`，配额恢复后自动续跑。批量归档对单封失败隔离、继续其余邮件。
    - 原始 MIME 先写入加密 Blob 存储（`messages.raw_blob_id`），再提取 `text_plain`、`text_html` 与附件元数据；远端拉取失败仅记入 `messages.archive_error`，MIME 解析或严格字符集解码失败持久记录脱敏 `MessageBody.parse_error` 并尽力保留可提取正文，前端阅读器将解析告警横幅与可读正文并存展示。
2. **分块 AES-256-GCM 存储 (`KKMS`)、GC 与私有权限边界**：
    - 原始 MIME 与独立附件按流式分块 AES-256-GCM 加密，以 `(content_sha256, key_version)` 内容寻址去重，支持多版本密钥轮换；
    - GC 同时校验 `messages.raw_blob_id` 与 `Attachment.blob_id` 双重引用计数，物理删除前二次核验，异常立即跳过；
    - API、协调器、备份与恢复进程统一使用应用 UID，Blob 文件固定 `0600`、私有目录固定 `0700`，备份容器只读挂载 Blob 卷并经宿主 `0700` staging 校验导出，恢复显式重建目标权限，启动路径不做递归 `chmod`/`chown`。磁盘配额为进程内原子预留计数（保留软/硬上限）。
3. **遗留数据导入与未知状态可空语义**（不变）：历史邮件空白主题/发件人、缺失时区时间与缺失远端寻址均以真实空值或 `null` 保真导入；`Message.is_read`、`is_flagged`、`has_attachments` 全链路采用可空布尔类型，服务商缺失标志时存 `null`，统计与界面严格传播并呈现未知状态（`-`）。

## 五、 进程内实时广播、IDLE 监听与全文件夹 STATUS 巡检

1. **进程内事件总线与提交后广播**：
    - 业务写事务在提交后才经进程内有序环形总线（默认 1000 条）广播增量通知驱动 `/api/events` SSE；事务回滚绝不广播（暂存于 Session、commit 后发布）。
    - 断线/落后窗口时下发 `client.resync_hint`（含 retention_gap/epoch_mismatch/gap_too_large 等原因）触发全量恢复；改密后 `session_epoch` 递增立即切断在线 SSE 流。已无数据库 outbox 写放大、LISTEN/NOTIFY 长连接与定时清扫循环。
2. **收件箱周期错峰轮询与 IMAP IDLE 监听**：
    - 协调器主机周期巡检启用账号的有效收件箱，对超期（默认 1200 秒，`MAIL_CORE_INBOX_POLL_INTERVAL_S`）且未持有有效 IDLE 订阅的收件箱按窗口错峰入队增量（去重键 `delta:{account_id}:{folder_id}`）；
    - `IdleWatcherManager` 在独立配额（单机默认 8，不占任务连接槽）内为已完成基线的 IMAP 收件箱维持 IDLE 长连接，仅将变化信号与建连补偿转化为同去重键增量任务；配额席位按收件箱现存邮件最大服务器到达时间倒序分配（空收件箱居后，同组内启用默认 300 秒滞回防抖）；`idle_policy.py` 纯策略、`IdleWatchSession` 单会话生命周期与 `IdleWatcherManager` 实例归属登记严格分离，仅 `idling`/`changed` 有效订阅跳过周期轮询。
3. **非收件箱目录 STATUS 周期巡检**：
    - 对启用账号下非收件箱的可同步物理目录（`kind="container"`、`selectable=True`、`remote_state="active"`）执行短连接 IMAP `STATUS` 或 Graph 文件夹计数探测（同轮同账号复用单次会话，短事务在网络探测前释放）；
    - 目录探测基线与失败计数内联于 `folders.last_patrol_status`（`{status, last_probe_at, last_probe_failures}`），账号级 300 秒故障冷却维护于进程内存并在本轮短路同账号剩余目录，进程内单飞保证同目录只有一个探针持有者；仅双方均有值的维度发生变化且目录已完成基线（`full_scan_complete=True`）时入队后台增量（优先级 75），有效 `AUTH` 失败在锁保护下置凭据失效并停用同步。

## 六、 同步意图、计划与目标结算契约（进程内 SyncPlanTracker）

1. **单一同步入口与视图作用域对齐**：
    - 生产环境全部同步请求均为增量模式（`mode="delta"`），唯一 HTTP 入口为 `POST /api/mail/sync/intents`，返回计划视图并由前端轮询 `GET /api/mail/sync/plans/{id}`（列表端点 `GET /api/mail/sync/plans` 已删；计划不再持久化，进程重启后旧计划不可查）；
    - 列表页「立即同步」按当前视图生成全 `foreground` 目标：全局/分组/账号收件箱与未读视图解析为范围内启用账号的收件箱，其他角色视图解析为对应角色文件夹，单文件夹视图仅解析为该文件夹，单账号视图解析为该账号收件箱（不附带兄弟文件夹后台目标）；派生视图、不可选节点、缺失文件夹或停用账号返回零目标计划并标注 `zero_target_reason`；
    - 设置页单账号/全局「立即同步」与新账号首次接入生成维护计划：收件箱为 `foreground` 目标，其余可同步目录为 `background` 目标（目录未知时先生成 `foreground` 发现目标，完成后动态扩展同一计划）；四个文件夹发现入口统一使用 `sync:{account_id}` 去重键。
2. **Planner 波次准入与数据水位结算**：
    - `sync/planner.py` 按账号单飞、跨账号并行、`foreground` 优先、limit 上限分波次准入；协调器队列顺序保证同账号串行与优先级次序，波次只决定何时把目标提交为任务；
    - 目标完成仅由底层数据判据决定：`delta` 目标要求 `sync_checkpoints.last_delta_data_settled_at >= requested_at`，`metadata` 目标要求 `full_scan_complete` 且 `last_reconciled_at >= requested_at`，`discovery` 目标要求发现阶段成功结算（跟踪器记录，计划扩展随之发生）；
    - 任务结算（完成/ deferred/失败）在所属事务提交后应用到跟踪器：凭据失效、账号/文件夹删除或停用同步等明确阻断才将目标与计划结算为 `failed`（后台目标未完成前计划保持运行态）；全量历史重扫仅在远端游标失效（`CursorInvalidError`）清空检查点自愈或新目录无基线初始化时触发，且仅在 `full_scan_complete=True` 后才允许对账删除收敛。客户端以 `client_request_id` 幂等：同 ID 同意图返回既有计划，不同意图冲突拒绝。

## 本地草稿与发件箱

本地草稿记录发件身份、地址栏、主题、正文和附件清单。每次写入检查当前修订号，旧版本不能覆盖新内容。附件使用现有加密内容存储，归档引用回收同时计入收件原文、收件附件及本地草稿附件。按原始字节合计，SMTP 每封 10 MiB，Graph 每封 2 MiB，内嵌图同样计入。超限不能发送。服务商还可按编码后的实际邮件大小拒收。

仅已登录网页会话可管理个人草稿与确认投递。发送前检查身份、收件人、附件归属和字节数。经 10 秒等待再核对后才提交。撤销成功回到可编辑的待发送状态，过期撤销不会改变状态。对同一修订的重复请求不能产生第二次提交。服务重启和备份恢复不会重放等待中或已在途的发送。

明确拒收可编辑，部分拒收只允许重试明确被拒的地址。结果不确定时先核对服务商记录，禁止自动重发。全部受理的记录在本地发件箱分页前排除，历史回执保留只读。收到受理结果不等于邮件送达。已发送目录继续独立同步服务商副本，未发现副本不触发补发或重复保存。草稿和提交结果随数据库备份。存在本地邮件时禁止通过降级直接删表。

## 同账号会话与回复标识

新信和历史信复用本地归档报头。默认读取当前账号的直接关联链，按标识查询父子关系，分批补齐旧信，不要求全量远端回填。不依赖主题相似度。无法确定父信、同标识对应多封或引用冲突时不推断关联。缺少可用 Message-ID 仍可回复，不补造原信标识。回复带上可核实的父信标识，转发不继承回复链。

## 原始邮件与附件预览

查看原信可对照报头与 MIME 原文，正文继续可读。原文缺失时展示获取进度或错误。普通附件保留下载入口。PDF、PNG、JPEG、GIF、WebP 及纯文本可通过浏览器新标签页访问，最终展示或保存由浏览器决定。类型不可靠或不支持时只下载，不调用站外服务。

## 存储页

设置中只统计 kkmail 自身文件用量，不读取、返回或展示所在文件系统的整盘总量、已用、可用、进度条和磁盘未知状态。首要数值为按内容摘要去重后的文件用量，同时保留按引用合计、去重节省、草稿和本地发件箱附件明细以及各收信账号原信与附件合计和附件占比。统计沿用归档记录中的加密文件字节数，包含在用加密原信及附件，明确不含数据库、日志和待清理文件；多目录归属不会重复计费，共享文件按引用计入合计、去重后只计一次。草稿和发件箱文件单独统计，不计入收信账号。空账号用量为零、附件占比显示横线，无账号时显示空状态；统计不可用或刷新失败时明确提示未知且可重试，不以零或过期数值冒充当前结果。打开和刷新只重新读取统计，不探测或遍历归档文件，不修改业务数据、触发清理或改变配额；归档写入配额仍按应用目录用量和已预留字节独立判断。

## 本地验证码索引

索引仅记录邮件是否已检查、是否命中及变更重检优先级，不另存明文验证码。后台协调器在无人访问时独立分批识别启用账号有效位置的历史、新到和变更邮件，限制每批工作量，服务重启后从持久检查标记延续进度；新到邮件先于历史积压识别，已检查邮件的内容变更、正文补齐或移除优先于普通积压。主题、摘要或正文变化使旧命中失效，结果始终与最新内容一致。待检查待办索引只包含启用账号有效位置中的未检查邮件，不滞留停用账号、仅废纸篓或失效目录的历史行；账号启停、目录角色/状态变化/归属变更、位置增删与邮件账号重赋同步维护待办资格，目录/账号状态变更与位置维护按目录、账号、消息层级顺序加锁，消息账号重赋在已锁消息行上串行锁定目标账号并按最新账号归属重算资格；并发交错下双方事务在有限时间内完成且不发生死锁，最终资格始终与当前账号启停与有效位置一致，资格恢复后自动重新进入后台识别，已检查邮件不占用待办索引。升级迁移修正既有资格并回退与重做均保留邮件、位置、验证码标记与待办索引，不丢失数据。目录查询与翻页只读取已落库结果，不推进识别、不请求远端邮件、不修改服务商文件夹或已读状态；停用账号和不可展示位置不消耗批次，查询仅返回启用账号中仍存在有效位置的命中邮件。

## 历史回执与重试草稿

部分拒收或明确失败的记录进入重新编辑时，原投递结果以独立标识保留。历史详情只有只读摘要，包含发件身份、主题、时间、状态和已有拒收地址。删除重试草稿不影响历史回执。历史回执不允许保存、删除、发送或撤销。普通详情保留草稿内容，能否修改仍取决于当前状态与修订号。
