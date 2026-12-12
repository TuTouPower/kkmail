# 01 · 现存真实缺陷、五大最值得质疑的设计决策与代码病灶

本文仅陈述基于当前 `main`（`810f91e0`）源码核实的客观问题。每一项均给出精确文件路径、行号与可复核事实。

______________________________________________________________________

## 一、 当前 `main` 分支上直接存在的功能与工程缺陷（7 项实锤 Bug）

### 1. 【功能断层 + 脏数据污染】收件别名（`recipient_addresses`）在增量同步中完全失效，且在初次同步中误把“发信对象”当成自己别名

你提到日常高频依赖收件别名（如 Catch-All 域名路由、转发别名、`+tag`、Gmail 点号变体）来检索定位账号，但当前实现存在**三处严重逻辑缺陷**：

1. **增量同步（Delta）完全漏写别名**：
    - 别名提取代码**只存在于** `src/mail_core/sync/metadata.py:100-112`（`apply_metadata_page`，仅在新账号首次全量扫描基线或游标失效重建时运行）。
    - 一旦账号完成首次基线（`full_scan_complete = True`），日常所有新收到的邮件全部走 `src/mail_core/sync/delta.py:59-131`（`apply_delta_page`），而 **`delta.py` 中完全没有更新 `account.recipient_addresses` 的代码**。
    - **后果**：存量账号今天在外部网站用一个新别名注册并收到验证邮件，邮件正文全文检索（`message_search.to_text`）能搜到这封信，但**侧栏账号搜索与设置页账号筛选永远搜不到这个新别名对应的账号**。
2. **同步“已发送 / 草稿箱”时把外部收件人全部污染进本账号别名**：
    - `src/mail_core/sync/metadata.py:100-112` 不区分文件夹 `role`，同步 `\Sent`（已发送）和 `\Drafts`（草稿箱）时，同样把 `o.message.to_addresses` 追加进 `account.recipient_addresses`。
    - **后果**：该邮箱历史发出的所有邮件的收件人（同事、客户、外部服务地址）全部被当成这个账号自己的“收件别名”永久存入 `accounts` 表。
3. **IMAP 未抓取投递信封头（`Delivered-To` / `X-Original-To`），且未过滤群发列表与未规范化纯地址**：
    - `src/mail_core/providers/imap.py:435` 抓取的报头字段为：
        `BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)]`
    - 它抓取了毫无用处的 `IN-REPLY-TO` 和 `REFERENCES`，却**漏掉了 `DELIVERED-TO`、`X-ORIGINAL-TO`、`ENVELOPE-TO`、`X-FORWARDED-TO`**。当外部通过 Cloudflare Email Routing / Postfix 转发、邮件列表群发或 `Bcc` 投递到你的别名时，`To:` 头往往不是你的别名（甚至是 `undisclosed-recipients:;` 或几十个群发抄送人），导致真别名漏抓、陌生人群发地址却被整串塞进 `accounts.recipient_addresses` JSONB（每次 `GET /api/accounts` 全量序列化下发）。

______________________________________________________________________

### 2. 【网络双倍下载 + 静默吞错】增量热正文预取因参数名写错 100% 抛 `TypeError`

- **代码位置**：
    - 定义处 `src/mail_core/blobs/archive.py:183`：
        ```python
        def ingest_inline_mime(session: Any, *, message: Message, mime_bytes: bytes) -> bool:
        ```
    - 调用处 `src/mail_core/sync/delta.py:89-91`：
        ```python
        if o.created and raw_mime:
            try: ingest_inline_mime(session, message=o.message, raw_mime=raw_mime)
            except Exception as exc: log.debug('inline mime ingest skipped for %s: %s', o.message.id, exc)
        ```
- **触发链路与后果**：
    - `ImapProvider`（`imap.py:289`）与 `GraphProvider`（`graph.py:37`）均默认设置 `supports_inline_mime_prefetch = True`。
    - 每次增量同步遇到 `1..5` 封 `<= 256 KiB` 的新邮件时，`delta.py:143-158`（`_prefetch_inline_mimes`）会先在增量任务里调用 `provider.fetch_mime(rid)` **把整封邮件原始 MIME 下载一遍**；
    - 随后传入错误关键字参数 `raw_mime=raw_mime`（应为 `mime_bytes=`），**100% 触发 `TypeError`**，被 `except Exception` 以 `log.debug` 静默吞掉并丢弃刚下载的数据；
    - 紧接着 `delta.py:162` 入队 `ARCHIVE_MIME_BATCH`，后台归档任务再连一次远端服务器把同一封邮件**重新下载第二遍**。
    - 更荒谬的是：即便把参数名改成 `mime_bytes`，`ingest_inline_mime` 只写 `MessageBody(is_hot_only=True)` 而不写加密 `MessageBlob` 和 `Attachment`，`MessageArchiveState` 仍停留在 `metadata_synced`，后续 `ARCHIVE_MIME_BATCH` 依然会二次下载整封邮件。

______________________________________________________________________

### 3. 【搜索体验劣化】前端无条件按日期二次重排，直接摧毁全文检索 `ts_rank` 相关度排序

- **代码位置**：
    - 后端 `src/mail_core/search/index.py:90-105` 按全文检索相关度排序并编码复合游标：`ORDER BY ts_rank(ms.document, plainto_tsquery('simple', :q)) DESC, m.sort_time DESC NULLS LAST, ms.message_id DESC`。
    - 前端 `src/frontend/src/components/MessageList.tsx:324-332`：
        ```tsx
        const visible = useMemo(() => {
          return raw
            .filter((m) => { ... })
            .sort((a, b) => compareMailDates(a.date, b.date, sortNewest))
        }, [raw, favoriteCategory, listFilter, sortNewest])
        ```
- **后果**：
    1. 搜索结果在前端被强行按日期重排，服务端计算的 `ts_rank` 权重完全失效（标题精确命中的旧邮件被正文边缘命中的新邮件挤到后面）。
    2. 搜索深翻页加载第 2 页时（相关度更低、但日期可能比第 1 页部分高相关邮件更新），前端把第 1 页和第 2 页混在一起按日期重排，新加载出来的邮件会突然插进列表上方，引发滚动视口跳动。

______________________________________________________________________

### 4. 【门禁已红灯】`test_clean_slate_invariants.py` 的人为 50% 物理行数上限当前在 `main` 直接失败，且含空转假测试

- **代码位置**：`tests/mail_core/test_clean_slate_invariants.py:32-69`
- **实测事实**：
    - 该测试硬编码 `BASELINE_PRODUCTION_LOC = 61_752`、`HARD_LOC_CEILING = 30_876`，断言非测试生产代码总物理行数 `<= 30876`。
    - 12 月 10 日前端视觉与物理动效重构（commit `66369b64`）合入后，当前生产代码实测为 **252 个文件 / 31,989 行**，执行后端单测直接报错：
        `AssertionError: Production LOC 31989 exceeds 50% ceiling 30876`。
    - 同文件第 64–68 行 `test_design_system_stylesheets_pixel_identical_to_baseline` 调用 `git show backup/pre-rebuild-baseline:...`，由于仓库内根本不存在 `backup/pre-rebuild-baseline` 这个 Git 引用，`res.returncode != 0`，`if res.returncode == 0:` 分支永远不执行——是一个**100% 空转的假测试**。

______________________________________________________________________

### 5. 【违反铁律的重复索引】单一基线迁移复活了同列同操作符的重复 GIN 三元组索引，并用白名单掩盖

- **代码位置**：
    - `src/mail_core/db/alembic/versions/20261204_0001_clean_slate_baseline.py:61-63`：
        ```python
        op.execute('CREATE INDEX ix_message_search_from_trgm ON message_search USING GIN (from_text public.gin_trgm_ops)')
        ...
        op.create_index('ix_message_search_from_text_trgm', 'message_search', ['from_text'], postgresql_using='gin', postgresql_ops={'from_text': 'public.gin_trgm_ops'})
        ```
    - `src/mail_core/db/baseline.py:19`：
        ```python
        _BASELINE_ONLY_INDEXES = frozenset({'ix_message_search_account', 'ix_message_search_document', 'ix_message_search_from_trgm', 'ix_message_search_subject_trgm', 'ix_remote_operations_retry'})
        ```
- **后果**：`t094` 专门排查并删除过的 `message_search(from_text gin_trgm_ops)` 双份等价 GIN 索引（直接违反 `docs/blueprint/conventions.md:105`「同表同列同操作符类禁止重复建索引」），在 12 月 4 日合并基线时被重新写回，且为了不让 `verify_baseline_schema()` 报错，被塞进 `_BASELINE_ONLY_INDEXES` 忽略列表，白白造成每封邮件入库时 `from_text` GIN 索引双倍写放大与双倍磁盘占用。

______________________________________________________________________

### 6. 【单机运维缺口】你实际使用的单容器部署脚本 `deploy_embedded.sh` 缺少升级前预检与密封备份，且离线镜像锁已与 `Dockerfile` 失步

- **单容器部署缺备份闭环**：
    - 分布式脚本 `scripts/deploy_mail_core.sh` 拥有完整的「只读 schema 预检 → 启动 `backup` 容器生成密封加密备份并校验 → 打 rollback tag → 构建与迁移 → 静态资源校验」流程。
    - 而单机单进程脚本 `scripts/deploy_embedded.sh`（共 58 行）**既没有 schema 预检，也没有升级前自动密封备份**；同时 `Dockerfile.mail-core` 只安装了 `curl` 而未安装 `postgresql-client`（`pg_dump` / `pg_restore` 仅存在于分布式栈专用的 `Dockerfile.mail-core-backup` 中）。
- **离线基础镜像锁失步**：
    - `Dockerfile.mail-core:2,9`（commit `810f91e0`）已改为 `FROM node:26.13.0-alpine` 与 `FROM python:3.15.2-slim`（`mise.toml` 同为 `26.13.0` / `3.15.2`）。
    - 但 `config/base_images.lock` 仍停留在 `node:22-alpine` 与 `python:3.13-slim`；`scripts/check_dep_locks.py:52` 仍写死 `--python-version 3.13`；`docs/guides/deployment.md:51` 也仍写着 `node:22-alpine` / `python:3.13-slim`。

______________________________________________________________________

### 7. 【缓存预热失效】`Sidebar.tsx` 请求全局统计漏传 `includeFolders=true`

- **代码位置**：`src/frontend/src/components/Sidebar.tsx:200-205`：
    ```ts
    const response = await fetchGlobalStats(signal)
    if (response.folder_stats_by_account) {
      for (const [accId, folders] of Object.entries(response.folder_stats_by_account)) {
        queryClient.setQueryData(['mail-core', 'account-folders', accId], folders)
      }
    }
    ```
- **后果**：后端 `GET /api/mail/stats` 的 `include_folders` 默认值为 `False`，`Sidebar.tsx:200` 未传第 4 个参数 `true`，导致 `response.folder_stats_by_account` 恒为 `null`，第 201–205 行的文件夹缓存预热代码永远不会执行；用户展开侧栏账号目录树时仍会逐个账号触发 `/api/mail/accounts/{id}/folder-stats` 请求。

______________________________________________________________________

## 二、 最值得质疑的五个顶层设计决策

1. **在单用户、单容器应用里构建了一整套“多机分布式数据库队列 + 跨进程租约 + Outbox/LISTEN-NOTIFY”中间件**
    - 30 张数据库表中有 **10 张表**（`worker_jobs`、`sync_plans`、`sync_targets`、`sync_runs`、`account_sync_leases`、`message_archive_state`、`blob_quota_reservations`、`folder_patrol_status`、`outbox`、`outbox_publication_state`）纯粹用于在同一个进程内部左手倒右手，配套 `worker/main.py:48` 的 **8 路周期清扫循环**、2 条常驻 `LISTEN` 数据库连接、每 15 秒写库的 `WorkerHeartbeatLoop` 与 `UnifiedClaimHeartbeatLoop`。
    - 这不仅占据了后端一半以上的状态复杂度，也是历史上全表扫描风暴（`t094`）、连接池预算紧张（`t095`）与多表锁序死锁（`t108`、`t113`）的总根源。
2. **用“分号拼行压缩”伪装架构精简，并用测试锁死 `30 张表` 与 `47 个接口`**
    - 实测 `src/mail_core` 144 个 Python 文件虽只有 **14,160 物理行**，但实际包含 **20,431 条 AST 语句**、**1,459 个函数**，其中 **2,547 行用分号 `;` 将多条语句挤在同一行**，**2,121 行单行长度超过 140 字符**。
    - 同时 `test_clean_slate_invariants.py:53,61` 硬写 `assert len(REQUIRED_TABLES) == 30` 和 `assert len(openapi["paths"]) == 47`——既没有减少真实 AST 复杂度，反而阻止后续删除废表和废接口，严重损害报错堆栈定位与代码可读性。
3. **双客户端（Web + Electron 桌面端）与双部署栈（Embedded + Distributed）长期并存**
    - 在你明确只需要“单机单进程容器化 + 浏览器访问”的真实需求下，Electron 主进程、内置便携 PostgreSQL 16 二进制下载与 `@rpath` 修补、PyInstaller 单文件 sidecar 打包、macOS 交通灯无边框标题栏占位、Windows `msvcrt` 文件锁以及分布式 4 容器编排成了纯粹的维护包袱（仅独立文件就占去 ~10,500 行）。
4. **收信“先落空壳元数据、再异步排队拉取 MIME”的双阶段割裂架构**
    - 对常规体积的新邮件不在增量发现的同一条 IMAP/Graph 连接上顺带取回正文，而是先写 `MessageArchiveState(metadata_synced)`、入队 `WorkerJob(archive_mime_batch)`、重新建连认证、认领行锁、预留磁盘配额、心跳续期；导致用户点开刚到的新邮件还要触发 `POST /api/mail/messages/{id}/sync-body` 二次排队转圈。
5. **前后端维护两套镜像的统计、过滤、排序与并发状态机**
    - 后端已有 `FolderStats` 与 `_query_inbox_stats` 权威聚合，前端却在 `queries.ts`（676 行）、`MessageList.tsx`（794 行）和 `Sidebar.tsx`（1,264 行）里重造了 350 行读写互斥与多缓存计数增减器、两套 N 账号并发 `folder-stats` 降级扇出、三处故障账号豁免公式，以及破坏搜索排序的客户端二次重排。

______________________________________________________________________

## 三、 重复逻辑、过度抽象与“生成了却无人使用”汇总表

|类别|具体项目|代码位置与实证|
|:---|:---|:---|
|**生成了却从来没人使用**<br>（只写不读 / 零调用）|1. **邮件会话线程子系统**（`threads`、`thread_messages`、`messages.thread_id`）|每同步一封信在 `metadata.py:95-98`、`delta.py:94-97` 执行多条 `SELECT` + `SAVEPOINT` + `INSERT`（`threading/rules.py`），`folder_rebind.py:75-76` 专门写 SQL 迁移它；但**全仓 0 个 API 字段返回、0 个查询读取、0 个前端界面展示**|
|**生成了却从来没人使用**|2. **5 个零调用 HTTP 端点及后台指标模块**|• `POST /api/mail/sync/activity`（`api/mail.py:319`）及 `_foreground_activity_until` / `is_account_foreground_active`（`sync_plans.py:78-85`）：前后端均 0 调用<br>• `GET /api/mail/folders/{folder_id}/stats`（`api/mail.py:159`）：0 调用<br>• `GET /api/system/health` 与 `/health/metrics`（`api/app.py:109-115`）及整份 `system_metrics.py`：0 调用<br>• `GET /api/mail/sync/plans`（`api/mail.py:308`）：0 调用|
|**生成了却从来没人使用**|3. **永远为 `0` 的 Worker 活跃任务计数**|`worker/heartbeat.py:59` 定义 `set_active_jobs()`，全仓 0 调用，每 15 秒写进 `app_settings` 的 `active_jobs` 永远是 `0`|
|**生成了却从来没人使用**|4. **空置的远程 CI 锁与旧版 SQLite 迁移套件**|`requirements-ci.in` / `requirements-ci.lock`（1,392 行，0 引用）；`scripts/migrate_from_legacy_db.py`（414 行 + 10 个测试文件，仅用于从分叉前旧项目 SQLite 导数据）|
|**重复逻辑**|1. **3 套 HTML 纯文本摘要提取器**|`blobs/archive.py:33-58`（`_PlainTextExtractor`）、`mail/application/queries.py:40-64`（复制粘贴的 `_BodyPreviewParser`）、前端 `lib/previewText.ts`|
|**重复逻辑**|2. **2 套亮度公式不一致的邮件深浅色分类器**|后端 `blobs/archive.py:59-78`（Rec.709 阈值 `0.32`，不区分无背景 `plain` 与浅色 `light`）vs 前端 `lib/mailBody.ts:89-128`（Rec.601 阈值 `0.6`，区分 `plain`/`light`/`dark`）|
|**重复逻辑**|3. **3 处故障账号豁免与目录统计降级扇出**|后端 `queries.py:179-185`、前端 `MessageList.tsx:175-237`、前端 `Sidebar.tsx:199-250`|
|**重复逻辑**|4. **4 套弹层外部点击 / Escape 关闭状态机**|违反 `conventions.md` §六.2 单一原语约定：除 `design-system/usePopover.ts` 外，`MessageList.tsx:354-369`（右键菜单）、`sidebarUtils.ts:168-256`（`useScopedSearchDismiss`）、`Sidebar.tsx`（分组菜单/新建表单）各写一套|
|**过度抽象**|1. **SQLAlchemy Session 手工 `ANALYZE` 事务追踪器**|`sync/retention.py`（110 行）挂载 `after_commit` / `after_transaction_end` 追踪嵌套 Savepoint 行数来跑 `ANALYZE`，完全重复造 PostgreSQL `autovacuum/autoanalyze` 的轮子|
|**过度抽象**|2. **冗余 DTO 字段与薄透传包装**|`AccountDTO.account_type` 与 `provider` 恒等重复；`mail/application/accounts.py` 对 `accounts/service.py` 逐函数薄包装；后端测试膨胀至 **338 个文件 / 73,877 行**（生产代码的 5.16 倍），大量以历史审阅号 `test_a104_*` 命名并直接 `read_text()` 断言源码字符串|
