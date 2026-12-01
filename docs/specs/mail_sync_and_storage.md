---
slug: mail_sync_and_storage
status: active
tasks: [t001, t026, t035, t036, t037, t041, t042, t043, t051, t052, t056, t074, t075, t077, t082, t086, t087, t088, t089, t090, t091, t092, t094, t095, t096, t097, t098, t099, t100, t102, t107, t108, t109, t113]
---
# 邮件增量同步、MIME解析与分块加密存储技术规范 (Mail Sync, Parsing & Storage Specification)

本文档定义 kkmail 多协议邮件同步引擎、Worker 任务调度、MIME 归档解析、安全删除阻断与分块内容寻址加密存储技术规范。

______________________________________________________________________

## 一、 协议同步引擎与状态流转

系统支持从标准 IMAP 服务与 Microsoft Graph API 持续增量同步邮件元数据：

### 1. IMAP 协议同步与异常容错

- **连接与安全性**：统一由 `src/mail_core/net/` 原语建连（覆盖短连接同步、`open_idle_session` 与 OAuth HTTP 客户端策略解析），强制开启 TLS 证书与主机名 SNI 校验，直连实施 Pin-IP SSRF 防护（禁用事后 `getpeername()` 校验），支持 HTTP/HTTPS `CONNECT` 与 SOCKS5/SOCKS5h 代理隧道；连接预算分离为有界 `connect_timeout`（默认 10s，单 IP 尝试上限 5s）与建连/TLS 握手完成后的 `io_timeout`（默认 60s），双栈建连按 IPv4 优先尝试并保留 `TimeoutError` / 远端拒绝语义不被本地 IPv6 `ENETUNREACH` 掩盖；mailbox 文件夹包含空格或特殊字符时自动带双引号转义。
- **目录发现与 RFC 6154 属性映射**：
    - 标准角色映射：`\Sent` / 已发送 映射为 `sent`；`Deleted Messages` / `\Trash` 映射为 `trash`；`\Drafts` 映射为 `drafts`；`\All` 映射为 `all`；`\Flagged` / `\Starred` 映射为 `flagged`；
    - 正交状态与结构节点处理：`folders` 以 `kind`（`container` / `view`）、`selectable`（`bool`）与 `remote_state`（`active` / `missing`）正交建模（`t092` 移除过载 `sync_status`）；带有 `\NoSelect` 属性的目录以 `selectable=false` 结构节点保留并继续处于 `remote_state="active"`，仅用于树形层级展示而不排发邮件同步作业；远端不再返回的 `container` 与 `view` 统一收敛为 `remote_state="missing"` 并发射 `folder_deleted`，当且仅当同账号存在唯一缺失旧行与唯一新增远端同系统角色（`sent` / `drafts` / `trash` / `junk` / `archive` / `all` / `flagged` / `important`，优先匹配当前刚消失的 `active` 行）时执行 1-to-1 原位换绑，保留 `Folder.id`、位置关联与同步基线并同步重写物理容器的 `Message.remote_id` 内嵌目录路径与在途 `RemoteOperation`；
    - Gmail 虚拟标签与角色识别：`ImapProvider` 支持 RFC 6154 `\All` / `\Flagged` / `\Important` 分别映射为 `all` / `flagged` / `important`，已知角色匹配剥离 `[Gmail]/` 前缀；针对 `@gmail.com` / `@googlemail.com` 账号，其 `\All` 与 `\Important` 虚拟汇总标签建模为 `kind="view"` 的只读派生视图（计数与列表由物理目录 `message_locations` / `X-GM-LABELS` 投影），不入同步队列，针对视图的显式同步请求不拉取邮件、由投影收敛。
- **分批拉取与瞬态网络重试**：
    - 单次元数据同步任务最大拉取批次限制为 10 页（约 500 封），避免长时间霸占 Worker 队列；
    - 遇到 `TimeoutError`、`SSLEOFError` 等网络瞬态故障时采用指数退避重试，未达重试上限不污染账号为 `failed` 状态。
- **连接健康状态机与结构化故障分类**（t087/t107）：`connectivity_state` 的 `unreachable` 仅在 5 分钟滑动窗口内累计 5 次传输失败且跨度达到 5 分钟时可达，窗口外失败开启新 streak，跨天累计不再升级；`unreachable` 由 Worker 半开只读探测复核（含暂停但凭据有效的账号），AUTH 置凭据失效，TRANSPORT 保持 `unreachable` 并推进指数复探（上限 6 小时），UNKNOWN 只留诊断，CONTROL/容量按 `retry_after` 重试，claim 以唯一 token fencing，探测不触发同步任务；任何传输成功（含 IDLE 建连成功）复位 `connected`，状态迁移通过 `account.updated` 广播；OAuth token 端点永久拒绝码（`invalid_grant` 等）在 400/200 两条路径由生产者映射为 AUTH，AUTH 终止当前任务并停止后续 token/同步请求直到凭据更新；故障分类使用异常类型、HTTP status、errno 与生产者附加的 `failure_code`/`_failure_domain`，禁止自由文本 marker 匹配，磁盘满/句柄耗尽/配置错误不得计入连接健康。
- **Worker 任务强类型执行血缘与后台健康隔离**（t090）：`worker_jobs.execution_origin`（`foreground` / `background`，`NOT NULL` + DB `CHECK` 约束，迁移 `20261125_0006`）作为一等公民持久化执行来源；`enqueue_job` 强制显式传入 `execution_origin`（缺失/非法值立即拒绝，无默认回落前台）；定期收件箱轮询、全夹巡检（`patrol.py`）、IDLE 建连补偿与唤醒（`idle_watcher.py`）、常规批量归档、`remote_push` 目录发现兜底及账号级维护计划的后台 target 均写入类型化 `execution_origin`，并在 `complete_job` 的去重唤醒后继、`reschedule_job` 重排及 `delta`/`engine`/`remote_push` 全部延续与重建分支自动继承（去重合并时前台优先且不篡改已认领的在途后台任务）；`resolve_sync_context` 直接基于 `WorkerJob.execution_origin` 类型化列裁决隔离（维护计划的 foreground 收件箱 target 仍为 foreground），停止从自由 JSON 或 plan 级分类猜测，确保后台传输故障绝不污染账号 `connectivity_state`，永久认证失败（`AUTH`）在有效结算中使凭据失效。巡检的账号级结算还受租约 fencing 约束（t102）。
- **强类型结构化故障模型与白名单诊断投影**（t091）：`StructuredFailure`（`domain`、`error_type`、`phase`、`http_status`、`errno`、`socks_reply`、`retry_after_s`、`symbolic_code`）作为故障分类（`sync/context.classify_failure`）与诊断投影的唯一事实来源；`src/mail_core/net/` 与 Provider/HTTP/IMAP 边界在捕获点附加受控 `FailurePhase`（`dns` / `proxy_connect` / `tcp_connect` / `tls` / `auth` / `http` / `imap`），全链路传递至日志（`logging_config.py`）、`worker_jobs.last_error`（`sync/jobs.py`）与账号健康态 `last_connectivity_error`（`accounts/health.py`），并以 `errno=` / `phase=` / `status=` 白名单投影取代易遭正则误杀的 `"code=<errno>"` 文本回传与二次摘要剥离；`security/redact.py` 收窄至不可信自由文本（日志文本、栈追踪、URL query `?code=`/`?token=`、JSON 凭据、`Authorization`/`Cookie`/JWT/DSN）脱敏边界，非网络 `OSError`（如 `ENOSPC`/`EMFILE`/`EACCES`）与自由文本错误严格不归入 `TRANSPORT`。

### 2. Microsoft Graph 同步

- 通过 `/me/mailFolders/inbox` 权威端点解析真实收件箱 ID；
- Delta 增量拉取仅更新本次明确下发的变更字段；若响应中缺省 `isRead` 或 `flag`，数据库严格保留已有状态，不把缺省视为清空；
- 内容字段（主题、摘要、收件人）若显式返回空值，允许清空本地字段。

______________________________________________________________________

## 二、 任务调度优先级与连接预算治理

1. **Worker 任务调度优先级分层**：
    为避免大目录同步压制即时交互，队列调度按严格优先级梯度运行（数值越小优先级越高）：
    - **10（最高）**：用户按需触发的即时正文归档任务（去重键 `archive_msg:{id}`）；
    - **40**：出站状态写回操作（已读、星标、移入废纸篓）；
    - **50**：初次账号全量目录扫描；
    - **60**：后台正文归档批次续跑；
    - **75**：文件夹定时增量轮询（设去重键 `delta:{account_id}:{folder_id}`，防止任务堆积）；
    - **80**：定期数据对账检查。
2. **连接池预算控制与端点熔断隔离**：
    - 全局与后台网络连接设有硬性槽位控制，通过 PostgreSQL 会话级 Advisory Lock 协同持有；
    - 不可达端点由进程级 `EndpointBulkhead`（按 `(proxy_safe_key, host, port)` 索引，仅统计建连阶段传输超时/不可达失败）提供有界负缓存冷却与单探针半开恢复；冷却窗口内并发请求在获取全局连接槽位前即快速失败并立即释放预算，避免同一受阻服务商的多账号重试耗尽槽位饿死其余健康账号；
    - 容量不足时任务通过 `reschedule_job` 延后执行，不计入失败重试次数。
3. **执行跟踪与孤儿清理**：
    - 同步请求目标只绑定真实存在的 WorkerJob 行；重试/回收复用同一行，认领期间到达的新请求在完成时为后继迁移链接；
    - 无基线或 `full_scan_complete=false` 的目录由元数据发现链建立基线，只有完整扫描耗尽后才允许 reconcile 删除收敛；游标失效经保护机制清空检查点后重建，不存在独立的 full-scan 请求或代际状态机（t108）。
4. **增量同步水位权威与瞬态队列生命周期**（t094）：`sync_checkpoints.last_delta_settled_at` 是周期收件箱增量轮询的唯一调度水位，表示最近一次 delta 执行链结算时间（成功、跳过、重试耗尽均推进；续页、限流、容量延期、游标失效转重建、失锁等中间态不推进），以单调推进保证过期执行晚提交也不能回退水位；三状态首次排期契约为「无完整基线或重建中不排 delta（由元数据发现链建立基线）、基线就绪且水位为空时立即到期、水位已置按轮询间隔判定」；周期调度不再读取 `worker_jobs` 终态历史（消除全表扫描），仅以活跃态任务做去重。终态 `worker_jobs` 与已发布 `outbox` 为瞬态传输缓冲，默认保留 24h（代码常量，无产品级开关），回收仅删除已发布连续前缀并原子推进 `pruned_through_seq`，SSE/分发游标落后窗口触发 `resync`；终态任务若其 link 仍关联未结算的同步请求目标则暂不回收，避免重聚合丢失失败结果；大批量回收后按需 `ANALYZE`，并洗净 `from_text` 上重复的 GIN 三元组索引，仅保留 ORM 声明的唯一索引。
5. **同步写路径原子性、锁序与后台目录发现键收口**（t108）：远程推送按逐项 provider 结果结算，已成功分片保持 DONE 并持久化 move/trash 本地状态；批量异常区分“已发出但结果未知”（move/trash 保持 IN_PROGRESS，带未知标记并由推送租约内的本地状态对账器在宽限期后结算（已反映→DONE，未变化→PENDING），不盲目重放）与“明确未执行”（回到 PENDING 并按 retry_after/指数退避重试）；容量异常只 defer 未执行项，不重排已成功项；fencing 丢失立即停止发送且过期执行者不回写。请求目标先锁后链的统一原语（Target→Link）覆盖 `complete_job`、`fail_open_targets`、`converge_stalled_targets`、`reset_links_for_job` 等入口，等待后继的 waiting-only target 也先锁 target 再更新 link。账户级文件夹发现统一使用 `sync:{account_id}` 去重键（用户同步、账号初始化、恢复 sweep、远程 move 兜底），`lease_busy` 带 followup 且不消耗失败预算；`sync_account_folders` / `sync_folder_metadata` 收尾写库异常时在独立事务释放 lease 后原样抛出，释放失败不掩盖原异常，旧 lease 所有者不释放新 lease。
6. **单机运行时资源收敛、巡检探针边界与启动迁移锁释放**（t095, t096）：单机自托管默认以单进程嵌入式编排（`docker-compose.embedded.yml`，API + 内嵌 Worker，进程先迁移后启动），分布式双进程为可选 profile，两种形态互斥、共享数据卷；连接池、IDLE 配额、执行槽位（`total_slots`、`background_start_slot`）均由 `mail_core/runtime_budget.py` 单一来源派生（单机默认 4/4 池、8 IDLE 配额、8 执行槽位、2 前台保留起点），并为 API/后台/维护/LISTEN 直连预留。启动迁移 `run_migrations()` 在执行任何写转换或 Alembic 升级前先结束只读检查事务并销毁 `check_engine`，避免只读检查事务持有 `AccessShareLock` 与后续 DDL `AccessExclusiveLock` 自死锁。全夹巡检以账号级门禁统一：首个账号级传输/认证失败写账号级 patrol 冷却并短路本轮剩余目录（同轮被短路目录仅跳过，既不写入 `folder_patrol_status` 也不累加失败计数；冷却过期后恢复探测成功即清除冷却）。巡检运行状态自 t097 起由独立 `account_patrol_state` 表持有（不再写 `Account.config`）：Provider 构建按账号结算，同轮同账号至多构建一次，构建失败只产生一次账号级结算且零目录写入、零 STATUS；实际目录探测独立记账，只有被探测的目录更新其 `folder_patrol_status`；冷却与半开租约同表存放，半开认领以唯一租约标识做 CAS 抢占、允许到期重领，结算按租约标识 fencing，过期持有者的晚到结果不得清除或覆盖新租约，当前持有者在本轮所选目录处理完成后才清除已恢复账号的冷却；存量 `account.config` 中的旧冷却键由迁移 `20261129_0009` 一次性搬入新表并移除；巡检自有事务只覆盖短时 DB 操作，只读事务与半开认领事务均在 Provider 构建与 STATUS 网络调用前结束，巡检期间的账号配置编辑可正常保存。后台传输失败继续隔离（t090）不污染 `connectivity_state`，巡检 AUTH 在租约接受冷却结算后，于同一事务失效凭据并停用同步，失去结算权的晚到 AUTH 仅记对应目录失败（t102）；单目录错误只影响该目录，共享端点其他账号不受牵连。探针与业务读解耦：`/ready` 全走 Core Connection（`AUTOCOMMIT`，无 ORM Session/ROLLBACK）且只缓存 worker 信号（短 TTL，DB/schema/LISTEN 每次读新值、断开立即失效），Worker 主循环刷新存活戳（未显式配置 `MAIL_CORE_LIVENESS_STAMP` 且已设 `MAIL_CORE_DATA_DIR` 时默认置于数据目录 `worker-liveness.json` 供容器与侧车隔离探测），`/ready` 仅在显式配置戳路径或嵌入式 Worker 启用（`MAIL_CORE_EMBEDDED_WORKER != "0"`）时校验本地戳，分布式 API 不受宿主 `/tmp` 残留影响；三类 healthcheck interval 统一 30s；仅独立心跳等可丢弃状态允许异步提交，邮件/checkpoint/Outbox/同步请求结算及带远端副作用的业务事务保持同步提交。

______________________________________________________________________

## 三、 出站状态写回与安全删除阻断

1. **写回状态机与未收敛意图保护**：
    - 用户标记已读、星标或删除操作先写入本地数据库并入队 `remote_operations`；
    - 入站同步在更新远端元数据前，检查 60 秒写回保护窗口；若本地存在未完成写回操作，入站同步禁止用远端陈旧快照覆盖本地用户的新状态；
    - 写回任务遇到并发或并发限制时自动调度延迟唤醒任务，杜绝空转或遗漏调度。
2. **IMAP 删除安全阻断契约**：
    - IMAP 邮件删除优先调用 `UID MOVE` 移入废纸篓目录；
    - 若服务器不支持 MOVE 或移动失败，**严禁调用全邮箱 `EXPUNGE`，严禁标记 `\Deleted`**，必须 Fail-Closed 向调用方报错，防止用户误清空整个远程邮箱。

______________________________________________________________________

## 四、 MIME 归档解析与错误可见性

1. **原文持久化与解析解耦**：
    - 归档调度拉取邮件原始 MIME 数据后，立即写入加密存储；
    - MIME 解析器从原文提取纯文本正文（`text_plain`）、富文本正文（`text_html`）与附件元数据；
    - 若 MIME 解析因损坏、字符集或非标格式报错，系统将原始 MIME 完整保留在存储区，并在数据库记录脱敏的 `MessageBody.parse_error`，不中断同批次合法邮件归档。
2. **前端错误渲染与正文并存**：
    - 阅读器感知到 `parse_error` 时渲染醒目的解析错误横幅；
    - 若解析器在报错的同时提取到了部分可读正文，阅读器在错误横幅下方继续渲染正文，保障用户阅读权益。

______________________________________________________________________

## 五、 分块内容寻址与 AES-256-GCM 加密存储

1. **流式分块加密 (`KKMS`)**：
    - 原始邮件 MIME 与独立附件以二进制 Blob 存储；
    - Payload 经分块 AES-256-GCM 加密，并由 SHA-256 计算唯一哈希实现内容寻址与重复数据删除；
    - 支持多版本主密钥轮换。
2. **延迟引用计数与垃圾回收 (GC)**：
    - 存储层同时统计 `MessageBlobLink`（邮件原文）与 `Attachment.blob_id`（独立附件）的引用计数；
    - 执行 GC 物理删除文件前，必须进行数据库事务二次校验；若存在校验异常，立即跳过删除，确保数据零丢失。

______________________________________________________________________

## 六、 遗留数据迁移保真契约

1. **历史数据保真导入**：
    - 旧数据库邮件的主题、发件人等空白字段以真实空值导入，不以占位符覆盖；
    - 邮件收发时间仅在提供商显式提供带时区有效时间时迁入，缺失时严格存为 `null`；
    - 缺少远端不可寻址的迁移邮件，`remote_id` 与 `is_archived` 置为 `null`，禁止伪造生成远端 ID。
2. **未知状态可空语义**：
    - 邮件 `is_read`、`is_flagged`、`has_attachments` 采用 nullable 布尔类型贯穿数据库与前后端；
    - 服务商未提供读状态时存为 `null`，不盲目填充 `false`，列表与统计界面保留未知状态展示。

______________________________________________________________________

## 七、 收件箱定时轮询调度与增量正文自动存库 (t057)

1. **Worker 周期错峰巡检调度**：
    - Worker 主循环定期执行巡检，对所有启用账号的有效收件箱（`role="inbox"`、`kind="container"`、`selectable=True`、`remote_state="active"`），按设定期限（默认 1200 秒 / 20 分钟，环境变量 `MAIL_CORE_INBOX_POLL_INTERVAL_S`）检查超期状态；
    - 超期且无在途任务者自动入队 `SYNC_FOLDER_DELTA`，多任务按轮询周期均匀错峰排期（`run_after` 分散），杜绝单点易断的尾递归自调度与瞬时雷暴。
2. **增量收信连带全文存库**：
    - 增量同步拉取新邮件入库后（`upserted > 0`），自动在同事务中入队 `ARCHIVE_MIME_BATCH`；
    - 归档流水线下载原始 MIME 并将解析提取出的 HTML/纯文本直接写入 PostgreSQL `message_bodies` 表，实现全自动收信与具体内容入库。

______________________________________________________________________

## 八、 IDLE 监听与全文件夹 STATUS 巡检契约 (t061)

1. **IDLE 唤醒通道**：
    - 每账号至多一条 IDLE 长连接、只 SELECT 收件箱、仅对已完成基线的文件夹建立；服务器未在 CAPABILITY 宣告 IDLE 时不发 IDLE，该账号保持轮询；
    - IDLE 收到变化通知后仅入队 `SYNC_FOLDER_DELTA`（既有去重键 `delta:{account_id}:{folder_id}`），不直接读写邮件数据、不绕基线门禁 / 租约 / fencing；每次会话成功建立（首连、断线重连、凭据或席位重建）后先入队一次同去重键的收件箱补偿 delta，覆盖无活动会话窗口内到达的邮件，已存在 pending / claimed 任务时合并；补偿入队失败按有界退避重试，预算耗尽则释放 IDLE 席位让 t057 轮询兜底并在下次重连继续补偿，不终止监听、不把账号标记 failed，不具备 IDLE 能力或永久认证失败的账号不补偿并保持轮询；连接在 28 分钟内主动 DONE 重入，断线按指数退避（基数与上限可配）加抖动重连；账号禁用、凭据变更（指纹变化）或收件箱失去同步资格（`selectable=False` 或 `remote_state!="active"`）时立即关闭对应会话；
    - IDLE 长连接使用独立配额（单机默认 8，由 `mail_core/runtime_budget.py` 统一派生），不占用 `connection_slots` 任务槽位；持有 IDLE 的账号跳过收件箱周期轮询，让位后恢复。配额席位只按邮件数据排序（2026-10-28 用户拍板，取代原检查点活动时间口径）：主序为账号收件箱内现存邮件的服务器到达时间最大值（IMAP INTERNALDATE，即 `Message.sort_time`，非发件人 Date 头）倒序；收件箱为空的账号整体排在所有非空账号之后，组内依次按其他文件夹邮件到达时间最大值倒序、账号 `created_at` 倒序、账号 id 升序定序。滞回只在同组内按可比到达键生效：挑战者须比最弱在位者新出滞回窗（默认 300 秒）才换人，无可比键时不换人（稳定序），跨组顶替不受滞回保护。
2. **全文件夹 STATUS 巡检与状态隔离 (A14)**：
    - 覆盖全部非收件箱、可同步物理目录（`kind="container"`、`selectable=True`、`remote_state="active"`、`sync_enabled` 账号）；探测为短连接 STATUS（IMAP）或文件夹计数读取（Graph），不做全量 metadata 扫描；
    - 基线快照与巡检状态存入独立 `FolderPatrolStatus`（`folder_patrol_status` 表，含 `last_status` / `last_probe_at` / `last_probe_failures`），与 `SyncCheckpoint.cursor` 协议同步游标彻底解耦；随文件夹级联删除；
    - 变化判定仅比较基线与探测双方均有值的维度（服务商缺 UIDNEXT 时以总数 / 未读组合判定）；无任何可解析条目的探测按失败处理，不按无变化放行；无变化零入队，变化入队 delta（`priority = 75`）；未基线（`full_scan_complete != True`）文件夹仅记录基线不入队；单夹探测失败隔离并下轮重试；与 IDLE / 轮询的入队共享同一 delta 去重键，收敛幂等。

______________________________________________________________________

## 九、 全量基线与日常增量同步边界契约

1. **新账户首次接入强制全量基线**：
    - 新增账户成功后系统自动入队初始同步（`_enqueue_initial_sync` $\\rightarrow$ `SYNC_ACCOUNT_FOLDERS`）；
    - 文件夹发现阶段严格检查 Checkpoint 状态，对无基线或 `full_scan_complete != True` 的目录派发 `SYNC_FOLDER_METADATA` 全量扫描，确保历史邮件完整导入。
2. **所有同步请求统一为增量模式**：
    - 生产 HTTP/应用层只产生 `mode="delta"` 请求（含文件夹发现）；不存在的 `mode="full"` 请求与 `requested_generation`/`scan_generation` 代际状态机已删除，历史 full 请求由迁移统一收敛为 delta；
    - 唯一同步入口为 `POST /api/mail/sync/intents`：邮件列表头部按当前视图提交视图 intent（account / group / all / folder 作用域），设置页「立即同步」与新账号初始化提交维护 intent（`maintenance_account` / `maintenance_all`）；所有 intent 的 `mode` 严格为 `delta`，返回同一 `SyncPlan` 模型。前端轮询 `GET /api/mail/sync/plans/{id}` 直至 plan 终态，同步中图标旋转、成功无提示、失败才报错；批量同步的失败在全部 plan 结算后一次性逐户报错，失败账户保持勾选；不存在 `/api/accounts/{id}/sync` 或 `/api/accounts/sync-all` 专用端点；
    - 发现或遍历目录时，对已有基线（`full_scan_complete == True`）的有效文件夹仅排入轻量增量任务 `SYNC_FOLDER_DELTA`，几秒内秒级完成，杜绝日常操作误触全量扫描导致历史重扫风暴及新邮件发现被长时间阻断。
3. **全量重扫严格限定为异常自愈**：
    - 仅在增量同步遇到远端游标彻底失效（`CursorInvalidError`）时，系统才由保护机制清空 Checkpoint 并在隔离控制下启动全量重建，禁止日常常规入口发起非必要的全量历史扫描。
4. **同步完成判定由数据水位驱动（t113）**：
    - 用户可见单位为 `SyncPlan`，计划拥有若干 `SyncTarget`；每个 target 的完成只由数据判据决定：delta 由 `sync_checkpoints.last_delta_data_settled_at` 覆盖 target 请求时刻、metadata 由 `full_scan_complete` 加 `last_reconciled_at`、discovery 由已完成的目录发现 `SyncRun` 代次；
    - 执行尝试 `SyncExecution` 显式记录 `satisfied` / `deferred` / `continued` / `superseded` / `failed`；容量、限流、租约冲突与分页未耗尽只结束当前尝试，target 保持 open 并由 planner 排下一次执行，任何执行结束都不会单独使 target satisfied；
    - 只有数据确实无法推进（凭据失效、账户/文件夹删除、同步停用）才判 target/plan 失败，且错误文案面向用户；无任务推进时由有界收敛给出可操作的重试提示，不留永久悬挂计划。

______________________________________________________________________

## 十、 事务性 Outbox 事件与任务入队即时唤醒契约 (t062)

1. **统一 Outbox 事件提交唤醒**：
    - 任何经应用 session 写入 `OutboxEvent` 并提交的事务，由 SQLAlchemy Session 事件监听器在 `before_commit` 向 `mail_core_outbox` 发送单次 `NOTIFY`；
    - 同一事务内写入多条 `OutboxEvent` 仅发一次通知；事务回滚时不产生通知；非 PostgreSQL 方言下为空操作；`pg_notify` 执行失败不阻断业务事务提交，按既有节流口径记录告警。
2. **统一任务入队与加速唤醒**：
    - 任何经应用 session 使 `WorkerJob` 立即可执行（新增 `run_after <= now` 的任务，或去重合并将 PENDING 任务的 `run_after` 提前至当前时刻）并提交的事务，在 `before_commit` 向 `mail_core_jobs` 通道发送单次 `NOTIFY`；未来任务（延迟重试、退避重排）不触发通知。
3. **Worker 任务监听与轮询降级**：
    - Worker 主循环启动 `JobWakeListener` 监听 `mail_core_jobs` 通道；收到通知立即打断当前空闲退避等待（`_wait_for_next_poll`），1 秒内完成新任务认领与执行；
    - 监听连接异常断开时自动退避重连；断连期间 Worker 主循环不中断，自动退化为既有的定时轮询机制，保障调度高可用与连续性。

______________________________________________________________________

## 十一、 Worker 并发执行器与前台容量保障契约 (t063)

1. **执行位与 8/6 流量分类准入**：
    - Worker 采用全局并发执行模型，执行位并发上限严格等于集中配置的 `total_slots`（默认 8），废除原串行批量认领与 `worker_claim_batch` 配置；
    - 执行位空闲即尝试按优先级（`priority` 升序、`created_at` 升序）认领单个任务，并在完成后立刻唤醒下一轮认领；
    - 后台批量归档任务（`archive_mime_batch` 且不含 `message_id`）在途并发数硬性限制在 `total_slots - background_start_slot`（默认 6）以内，剩余执行位（至少 `background_start_slot` 个）永久保障给前台即时任务（按需即时正文归档、远端写回、元数据扫描），彻底消除后台长任务引起的队头饥饿。
2. **同账号租约任务认领期排他**：
    - 涉及账号级租约互斥的任务类型（`sync_account_folders`、`sync_folder_metadata`、`sync_folder_delta`、`reconcile_folder`、`remote_operation_push`）在认领 SQL 级别进行排他判定：若目标账号已有同类任务处于 `CLAIMED`，该账号其余租约任务跳过认领；
    - 不同账号的租约任务并行执行；同账号的非租约归档任务可与该账号租约任务并行执行；
    - 执行层将资源 `owner_id`（账号租约、归档状态认领）细化为单次执行唯一的 `execution_owner = f"{worker_id}:{job_id}"`，同进程并发任务互不覆盖租约 fencing 或归档认领。
3. **全局统一心跳与优雅停机**：
    - 由单条全局后台心跳循环（`UnifiedClaimHeartbeatLoop`）定时为所有在途任务刷新 `locked_at`，杜绝长任务被僵死回收机制误杀；
    - 停机收到中断信号后停止认领新任务，并在超时内等待在途任务正常提交结算；超时未完成者保持 `CLAIMED` 交由僵死回收机制接管。

______________________________________________________________________

## 十二、 远程写回按文件夹批量合并提交契约 (t064)

1. **单连接复用与自然合并**：
    - 一次远程写回推送取出目标账号至多 500 条待处理操作，在执行时刻直接按（源文件夹，操作类型，目标值）在内存中分组合并，不引入人为的时间等待窗口；
    - 一次推送针对每个账号只建立 1 个网络连接并持有 1 个连接槽 permit，全部分组复用该连接完成全部命令；
    - 每个源文件夹只执行 1 次 SELECT 与 UIDVALIDITY 校验；若某个源文件夹 UIDVALIDITY 不符，仅该文件夹操作失败，其余文件夹操作正常推进。
2. **命令分组与分块规则**：
    - 标记类（已读 / 未读 / 星标 / 取消星标）：每组发送一条 UID 集合 STORE，以服务端返回的逐 UID FLAGS 校验生效；响应缺失者自动以一条 UID 集合 FETCH 补查，不存在或未生效者独立失败，不影响同组其他操作；
    - 移动 / 删除类：每组发送一条 UID 集合 MOVE，按 COPYUID 映射源 UID 与目标 UID；废纸篓目录每次推送至多解析一次；
    - UID 集合自动压缩为连续区间表示（如 `1:10,15,20:25`），超过 1000 字符时安全分块为多条命令依次下发；
    - Microsoft Graph：使用 JSON batching，每个批请求限制至多 20 个子请求，单子请求 429 限流仅延后对应操作。
3. **分批状态流转与 CAS 结算**：
    - 网络执行前在短事务内校验 fencing 并将整批置为 `IN_PROGRESS`；网络调用后逐条按 `revision` 进行 CAS 结算；
    - 推送期间若某操作被用户再次修改（revision 递增），结算时安全退回 `PENDING` 并排队后续推送重跑；
    - 网络调用后若租约 fencing 丢失，操作保持 `IN_PROGRESS` 留待后台对账，严禁写 DONE。超过 500 条者由后继任务自动续跑直至全部完成。

## 十三、 账号内收件箱优先与同步链重排优先级保持契约 (t074)

1. **发现派生子任务的收件箱优先**：
    - 账号级同步完成文件夹发现后，收件箱（`role="inbox"`）的 delta 任务 priority 为 55，同账号其他文件夹为 60；账号无已完成基线走初始化时，收件箱 metadata 任务 priority 为 45，同账号其他文件夹为 50；
    - 同一发现事务内子任务 `created_at` 相同，收件箱先被认领、先完成只能由 priority 数值严格更小保证；收件箱 delta 完成时其新邮件已写入消息表。
2. **重排保持原优先级**：
    - delta 因账号租约占用、限流、连接预算不足、临时 provider 错误、fencing 冲突或分页未耗尽重新排期时，后续任务 priority 等于原任务 priority（周期轮询 75、文件夹级手动 20、收件箱 55 均不回落到默认 60）；
    - metadata 因账号租约占用、限流、连接预算不足或分页未耗尽重新排期（含分页续页）时，后续任务 priority 等于原任务 priority；cursor-invalid 重建保持显式 40；
    - worker handler 将已认领任务的 priority 透传至同步函数；同步函数不传参时保持现有默认（delta 60 / metadata 50）。
3. **边界与回退**：
    - 不抢占已认领（CLAIMED）的同账号任务；账号级日常手动/即时刷新请求已由 A21 解耦为收件箱优先结算（详见第十五节），历史全文件夹等待终态逻辑仅保留在无有效收件箱的新账号初次发现回退场景；
    - 账号不存在 `role="inbox"` 文件夹时不产生优先任务，全部文件夹保持现有优先级且同步正常完成；
    - priority 为跨账号全局数值，收件箱 55/45 亦先于其他账号普通 delta（60）被认领，该副作用已接受；`sync_account_folders` 自身的容量/限流重排与新发现/复活文件夹 metadata（50）相对收件箱 delta（55）的跨类型次序不在本契约内。

## 十四、 私有数据权限与备份导出边界契约 (t075)

1. **应用数据所有者与权限**：API、Worker、备份与恢复进程使用明确且稳定的应用 UID；blob 文件为 `0600`、私有目录为 `0700`，不随进程 umask 漂移。
2. **备份身份与宿主导出**：备份容器以应用 UID 运行、blob 卷只读，在容器私有工作目录生成并校验密封包，不直接写宿主 bind mount；宿主通过 Docker CLI/API 将包导出到 `0700` staging，规范化归属/权限并在校验通过后原子发布，失败不得留下可被 rollback 引用的半成品。
3. **恢复权限**：恢复以目标应用 UID 显式创建私有目录与文件，不继承归档中的 UID/mode；同一归档在 umask `022` 与 `077` 下得到相同 owner/mode，恢复后应用可读取、写入并再次备份。
4. **存量归一化**：历史 mode 漂移只经显式维护命令修复；默认以应用 UID 运行只归一化 mode，条目异属主时拒绝并提示；需要修复 owner 时必须以 root + `CHOWN/FOWNER/DAC_OVERRIDE` 显式提供目标 `--target-uid/--target-gid` 执行受控 chown。应用与 Worker 启动路径不执行递归 `chmod`/`chown`；无关 UID 始终不可读取 blob 或遍历私有目录。

______________________________________________________________________

## 十五、 同步意图/计划/目标/执行契约 (SyncIntent → SyncPlan → SyncTarget → SyncExecution, t113)

1. **视图同步 = 同步当前视图正在显示的数据范围**：
    - 前端所有「立即同步」入口由同一个视图作用域解析器生成 intent；列表查询与同步共用该作用域真相。作用域覆盖 `account` / `group` / `all` / `folder` 及 `folder_role`；
    - 所有收件箱与所有未读（全局、分组或账号级）解析为对应作用域内各启用账号的收件箱；其余角色分类解析为该作用域内该角色的全部文件夹（同角色多别名全部纳入）；文件夹视图解析为该文件夹；账号视图解析为该账号的收件箱；
    - 未读、已标记、搜索与排序只是列表过滤，不改变同步目标；视图 intent 产生的 target 全部为 foreground，不附带兄弟文件夹后台 target；
    - 派生只读视图、不可选结构节点、已消失文件夹与同步停用账号解析为零 target，并由 plan 的 `zero_target_reason` 给出明确状态。
2. **账号级维护意图保留 A21 拓扑**：
    - 设置页单账号/全局「立即同步」与新账号初始化提交维护 intent；每个 intent 只产生一个 plan：收件箱 foreground + 其余可同步文件夹 background（账号目录未知时先产生 foreground discovery target，发现完成后由 planner 扩展该 plan）；
    - 不存在 parent/child 同步请求、`background_request_id`、`background_state` 或第二个用户可见请求；维护计划的全部 target 共享同一个 plan 身份。
3. **planner 与准入控制**：
    - planner 是唯一把 queued target 变成 WorkerJob 的位置；按账号 lane 单飞（同账号同一时刻只跑一个 target），不同账号可并行；foreground 先于 background；
    - 每次 Worker tick 按当前空闲连接槽准入；group/all 与维护范围按波次展开，产生数量受全局连接预算约束，不再一次性 enqueue 账号×文件夹级 job 风暴；
    - 去重 job 可同时承载多个 target，`SyncExecution` 逐 target 结算；target 到达已认领执行时由 planner 重新排下一次执行，不创建虚假后继绑定。
4. **数据驱动完成与显式执行结果**：
    - delta target 仅由 checkpoint 数据水位覆盖请求时刻而 satisfied；调度水位（`last_delta_settled_at`）用于下一轮调度，不伪造数据完成；
    - metadata target 仅由 baseline + reconcile 完成；discovery target 仅由已完成的目录发现代次完成；
    - 执行结果 `deferred`（容量/限流/租约）、`continued`（分页/交接到初始化）、`superseded`（失效游标/被替代）与 `failed` 都不会单独满足 target；仅当数据判据满足时 execution 记为 `satisfied`。
5. **前端可观测性**：
    - 同步按钮等待 plan 终态，进度来自 plan/target 状态；后台 target 未 satisfied 时 plan 不得显示 complete；
    - 不存在 120 秒等待上限、`background_request_id` / `background_state` / 父子请求轮询或拼接文案；轮询以连续失败预算而不是 deadline 收敛。
