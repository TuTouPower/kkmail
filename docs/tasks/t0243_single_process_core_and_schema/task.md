# Task spec

## 背景

在 `t0242` 确立单机单进程容器为唯一运行形态后，后端核心仍背负着面向“多机分布式 Worker 集群”设计的沉重架构包袱：

1. **伪分布式协调栈与高频数据库轮询**：在单进程内部仍通过 `worker_jobs`、`account_sync_leases`、`sync_plans`、`sync_targets`、`sync_runs`、`message_archive_state`、`blob_quota_reservations`、`folder_patrol_status`、`outbox`、`outbox_publication_state` 共 10 张瞬态/协调表以及每 15 秒写 `app_settings` 的数据库心跳、2 条 `LISTEN/NOTIFY` 长连接和 8 路定时清扫循环进行进程内“左手倒右手”；
2. **只写不读死表与重复索引**：`threads` / `thread_messages` 与 `src/mail_core/threading/` 在每封邮件同步时执行多次查询、Savepoint 与写表，却在全仓零读取、零 API 暴露、零 UI 展示；`message_search.from_text` 存在 `ix_message_search_from_trgm` 与 `ix_message_search_from_text_trgm` 两份完全等价的 GIN 三元组索引，并被 `baseline.py` 漂移白名单掩盖；
3. **两阶段收信割裂与坏死重复预取**：常规新邮件先落空壳元数据再排队重新建连下载正文，导致点开刚到的新信仍需等待二次同步；而 `delta.py:90` 的 `_prefetch_inline_mimes` 因传入错误参数名 `raw_mime=` 100% 抛出 `TypeError` 被静默吞掉，造成 `<= 256 KiB` 增量新信 100% 双倍网络下载；
4. **死接口、重复解析与不可读的分号压缩代码**：存在 6 个零调用 HTTP 端点及 `system_metrics.py`、`sync/retention.py` 手工 `ANALYZE` 钩子；`blobs/archive.py` 与 `mail/application/queries.py` 复制了两套 `HTMLParser` 摘要提取器；`src/mail_core/` 存在 2,547 行分号拼行压缩，严重损害堆栈可读性与长期维护。

用户已明确当前仅单用户使用，**允许执行一次性破坏性数据库重塑迁移、零历史兼容包袱**。本 task 一次性将后端收敛为「单进程内存单账号串行协调器 + 一步流式正文归档 + 内存实时事件广播 + 17 表纯净终态 Schema」。

## 契约区

### 范围

- **一次性数据库 Schema 收敛（30 表 → 17 张持久化业务事实表，零兼容层）**：
    - 彻底删除 14 张表：`threads`、`thread_messages`（含 `messages.thread_id`）、`message_blob_links`、`message_remote_image_allows`、`message_archive_state`、`account_sync_leases`、`blob_quota_reservations`、`worker_jobs`、`sync_plans`、`sync_targets`、`sync_runs`、`folder_patrol_status`、`outbox`、`outbox_publication_state`；
    - 将原 1:1 关联内联至主表：`messages` 内联 `raw_blob_id`（外键至 `message_blobs`）、`remote_images_allowed`（默认 `false`）、轻量 `archive_state` 与 `archive_error`；`folders`（或 `sync_checkpoints`）内联轻量 `last_patrol_status`；
    - 新增规范化收件别名表 `account_aliases(account_id, alias_email, source, first_seen_at, last_seen_at)`（先承接存量 `accounts.recipient_addresses` 清洗数据并移除原 JSONB 列，供 `t0244` 接入全量+增量精准提取）；
    - 删除重复索引 `ix_message_search_from_trgm`，将 `message_search` 与 `remote_operations` 全部有效索引完整声明进 ORM metadata，清空 `baseline.py` 的 `_BASELINE_ONLY_INDEXES` 漂移掩盖白名单，并提供一次性升级与降级验证迁移。
- **单进程内存单账号串行协调内核（`AccountCoordinator` / Actor 池）**：
    - 为每个启用且凭据有效的账号维护进程内唯一串行协调器，复用驻留 IMAP/Graph 连接会话并天然消除同账号并发冲突；
    - 按固定优先级调度进程内任务队列：单封按需正文补拉 → `remote_operations` 批量合并写回 → 前台视图「立即同步」计划 → IMAP IDLE 实时推送 / 周期收件箱增量与非收件箱目录 `STATUS` 巡检；
    - 保留全部现有同步领域语义：三维正交健康状态（`credential_state` / `connectivity_state` / `sync_activity`）、`StructuredFailure` 生产者定型、后台传输错误不污染全局健康、半开只读探活、三轴正交文件夹与同系统角色 1-to-1 原位换绑、Gmail `X-GM-LABELS` 三态快照派生视图、IMAP 删除禁用全夹 `EXPUNGE`、`RemoteOperation` 持久化防崩溃丢失及 60s/因果防闪回保护；
    - 手动同步接口保持既有 `POST /api/mail/sync/intents` 与 `GET /api/mail/sync/plans/{plan_id}` 视图作用域契约，底层由进程内 `SyncPlanTracker` 维护进度并通过 SSE 实时广播；
    - 进程内有序环形事件总线直接驱动 `/api/events` SSE 推送（断线/落后窗口仍发 `client.resync_hint`），删除数据库 `outbox` 写放大、`LISTEN/NOTIFY` 连接及定时清扫循环；
    - 磁盘配额控制改为进程内原子计数器（保留软/硬配额上限与 GC 双重引用核验）；`/ready` 直接检查数据库连接、schema 版本与进程内协调器运行态，删除 `worker/heartbeat.py`、`worker/healthcheck.py`、`liveness.py` 及 `app_settings` 中 `worker:heartbeat:*` 写入。
- **常规新邮件一步流式归档**：
    - 删除坏死的 `_prefetch_inline_mimes`、`ingest_inline_mime` 与 `MessageBody.is_hot_only` / `MAX_HOT_BODIES`；
    - 增量/新信入库时，对常规体积邮件（`<= 1 MiB` 且未触及磁盘配额）在同一驻留连接上直接流式拉取原始 MIME、AES-256-GCM 写入 `BlobStore`、解析正文与附件、更新 `MessageSearch` 与 `FolderStats`；超大或受配额/临时网络失败阻断的邮件标记待补拉并在用户打开（`POST /api/mail/messages/{id}/sync-body`）或后台重试时补齐；保留 MIME 解析失败原文落盘与 `MessageBody.parse_error` 独立可见契约。
- **清理死模块、死接口与代码可读性恢复**：
    - 删除 `src/mail_core/threading/`、`folder_rebind.py` 线程 SQL、`src/mail_core/system_metrics.py`、`src/mail_core/sync/retention.py` 手工 Session `ANALYZE` 钩子；
    - 删除 6 个零调用端点：`POST /api/mail/sync/activity`（及 `_foreground_activity_until`）、`GET /api/mail/folders/{folder_id}/stats`、`GET /api/system/health`、`GET /health/metrics`、`GET /api/mail/sync/plans`、`GET /api/mail/attachments/by-path/{path:path}`；
    - 合并 `blobs/archive.py` 与 `mail/application/queries.py` 两份重复的 HTML 纯文本摘要解析器；
    - 对 `src/mail_core/` 执行标准多行格式化，彻底消除历史分号同行挤压（恢复清晰栈回溯行号与可读 diff）；重新生成 `schemas/openapi.json` 与 `src/frontend/src/api/generated/schema.ts`。

### 非范围

- 不在本 task 内修改 IMAP `HEADER.FIELDS` 抓取信封头与收件别名提取过滤规则（归属 `t0244`；本 task 仅建好 `account_aliases` 表并完成存量数据一次性承接）。
- 不在本 task 内重构前端 `MessageList.tsx` 搜索重排、`Sidebar.tsx` 统计预热与浮层原语（归属 `t0245`；本 task 仅同步 OpenAPI 生成类型并保持现有前端可正常编译运行）。
- 不改变任何用户认证、会话 `session_epoch` 实时校验、CSRF、出站安全网关、远程图片代理、翻译服务及加密 Blob 存储/密封备份格式。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：数据库一次性迁移至 17 张持久化业务事实表（包含规范化 `account_aliases`，移除会话线程表、10 张伪分布式队列/租约/计划/Outbox 表及 2 张 1:1 冗余表），`message_search` 不再存在重复 `from_text` GIN 索引，且 `verify_baseline_schema` 在不依赖漂移索引白名单的前提下通过零漂移校验；已有账号、邮件、正文、附件、凭据、分组、白名单与未完成远端操作数据在迁移前后完整保留。
- [x] AC-0002：同账号下的按需正文拉取、远程状态写回、手动刷新、IDLE 推送与非收件箱巡检在单进程内严格串行互斥且不同账号可并行；单一慢速或断连账号不阻塞其他正常账号的收信与交互；进程内优先顺序满足“按需正文 → 远端写回 → 前台同步 → 后台同步/巡检”。
- [x] AC-0003：常规体积（`<= 1 MiB`）新邮件在增量同步发现阶段在同一连接内一步完成加密原文归档、正文解析、附件提取与搜索索引更新，邮件出现在列表时正文立即可读且对同一封新邮件仅发起 1 次远端正文拉取（彻底消除双重下载与静默 `TypeError`）；超大或临时失败邮件仍可通过 `POST /api/mail/messages/{id}/sync-body` 按需补拉，MIME 损坏仍保留原文并显式暴露 `parse_error`。
- [x] AC-0004：本地已读、星标、移入废纸篓操作在崩溃/重启后由持久化 `remote_operations` 自动恢复推送并保持批量合并与防旧同步覆盖语义；IMAP 不支持 `MOVE` 时仍 Fail-Closed 拒绝对目录执行 `EXPUNGE`；Gmail `\All` / `\Important` 派生视图、三轴目录状态、系统角色原位换绑与三维正交账号健康（含后台错误隔离与半开探活）行为保持完整不回归。
- [x] AC-0005：通过 `/api/events` SSE 订阅的浏览器客户端在业务写事务提交后即时收到增量通知（无需数据库 `outbox` 写表与 `LISTEN` 连接），落后或重连时下发 `client.resync_hint` 触发恢复；`/ready` 正确反映数据库、schema 与进程内协调器就绪状态，不再向 `app_settings` 写入心跳键值。
- [x] AC-0006：6 个零调用接口不再暴露（访问返回 404），会话线程、系统指标与手工 Session `ANALYZE` 冗余逻辑已移除；HTML 预览纯文本提取仅有单一权威实现；OpenAPI 与前端生成类型同步一致无漂移；后端 Python 生产代码均符合标准多行可读格式，不再存在分号同行挤压。
- [x] AC-0007：后端全量 PostgreSQL + 真实 Dovecot IMAP 测试套件、加密备份跨库恢复演练、前端 `test_cmd` 与全栈端到端测试全部通过，原有安全边界零放松。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001 由隔离 PostgreSQL 真实迁移测试与 `verify_baseline_schema` 验证；AC-0002/AC-0003/AC-0004/AC-0005 由真实 PostgreSQL + Dovecot IMAP 集成测试及单测验证；AC-0006 由静态检查与 OpenAPI 漂移门禁验证；AC-0007 由全量后端 PG 套件、前端单测/构建、备份恢复演练与全栈 Playwright E2E 验证。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：用户 2026-12-12 架构审视决策与 `review/` 审计结论（单进程内存内核、一步流式正文归档、一次性 17 表 Schema 收敛与代码反压缩）

### 有意不测

- 多机多容器并发 Worker 抢锁场景：单机单进程模型下该运行形态已在 `t0242` 永久废除，原多进程竞争测试按 TDD 规则整体删除并写明理由。

### 测试策略

- 一次性迁移测试：构建含真实账号、分组、邮件、正文、附件、Blob、未完成 `remote_operations`、白名单与旧 `threads`/`worker_jobs`/`outbox`/`recipient_addresses` 的 30 表旧库快照，执行升级验证数据零丢失、表数收敛为 17、重复索引消失、`verify_baseline_schema` 报 0 差异，并验证从空库初始化与密封备份恢复均通过。
- 单账号协调器与一步流式归档测试：使用真实 Dovecot IMAP 与内存/Graph 桩验证常规新信 1 次连接即完成正文归档与搜索入库（`fetch_mime` 调用次数 == 1）、超大邮件延迟按需补拉、慢账号隔离不阻塞健康账号、手动同步视图作用域与进度收敛、重启后未推送 `remote_operations` 自动排空。
- SSE 进程内广播测试：验证事务提交后实时推送、事务回滚绝不推送、改密后 `session_epoch` 递增立即切断在线 SSE 流、落后游标下发 `client.resync_hint`。
- 协议与安全回归：全量运行 IMAP/Graph 协议契约、Gmail 派生视图与标签回填、出站 SSRF/代理网关、远程图片代理、Blob GC 双重引用与备份恢复演练、前端全量与全栈 E2E。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。所有 IMAP/Graph 协议操作、加密 Blob 格式与单进程运行模型均已在现有代码库中实证核实。

### 风险与回退

- 风险：核心同步引擎与数据库结构同步重塑改动面大，须严守事务边界（事件广播只能在数据库 `commit` 成功后触发，防止回滚幻影事件；`remote_operations` 与 `sync_checkpoints` 必须保持同步提交耐久性）。
- 风险：旧测试中存在大量直接查询 `worker_jobs` / `outbox` / `account_sync_leases` / `threads` 内部表的白盒用例；按 TDD 规则整体替换或删除失效白盒用例并保留全部行为级覆盖，严禁就地篡改断言。
- 回退：生产数据升级前强制持有经验证的加密密封备份包，失败时停止新容器、按密封备份恢复数据库并回滚代码 commit。

### 依赖与约束

- 依赖：`t0242`（先移除桌面端、分布式多容器栈与失效的 50% 物理行数门禁，消除跨进程与桌面端耦合）。
- 约束：full review；全量数据库结构变更仅在本 task 一次性完成，零向后兼容双写；保留所有安全边界与 `0600`/`0700` 权限约定。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：重写同步控制面、单进程内存单账号协调器、进程内 SSE 广播与单阶段流式归档架构说明。
- `docs/blueprint/domain.md`：将领域术语表精确更新为 17 张持久化实体表（移除 14 张已删表，新增 `AccountAlias` 与主表内联列说明）。
- `docs/blueprint/conventions.md`：同步删除已废除的 `worker_jobs.execution_origin` 队列列与 `outbox` 通知表述，更新单进程协调与零重复索引红线。
- `docs/specs/mail_sync_and_storage.md`：重写任务调度、一步流式正文归档、进程内同步计划跟踪与实时唤醒章节并登记本 task。
- `docs/blueprint/decisions/20261212_single_process_actor_and_17_table_schema.md`：记录放弃伪分布式数据库队列转向单进程单账号协调器与 17 表终态 Schema 的长期架构决策。
