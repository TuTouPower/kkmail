# 03 · 账号收件别名（Alias）精准发现方案与单容器终局架构设计

本文重点回答你提出的收件别名核心问题，并给出契合\*\*「单机单进程容器 + 浏览器访问 + 一次性数据库迁移」\*\*的从零重设计蓝图。

______________________________________________________________________

## 一、 专项深挖：如果不靠手工录入，如何从邮件头**既全面又干净**地拿到账号收件别名？

### 1. 先明确结论：你的判断完全正确——动态别名**必须**从入站邮件头自动发现

在实际多账号使用场景中，别名主要分四类：

1. **自定义域名 Catch-All / 邮件路由转发**（例如 Cloudflare Email Routing、Postfix 虚拟域，把随机生成的 `shop-01@my-domain.example`、`github-reg@my-domain.example` 全部转发到同一个主邮箱）；
2. **加号子地址（Subaddressing）**（如 `name+service@gmail.com`、`name+aws@outlook.com`）；
3. **Gmail 点号等价变体**（如 `f.eng@gmail.com`、`fe.ng@gmail.com`）；
4. **服务商后台绑定的静态别名**（如 Microsoft 365 / Outlook 账户别名）。

除了第 4 类中的 Microsoft Graph 可以在连接账号时通过接口拿到一部分静态别名外，**前 3 类动态/转发别名在任何 IMAP 或 OAuth 接口里都根本不存在“别名列表 API”**——因为别名是在你注册外部网站那一刻随手生成的。因此，**从入站邮件报头自动提取收件别名是唯一可行的自动化途径，这一核心能力绝对应该保留**。

______________________________________________________________________

### 2. 现有代码为什么既“漏抓真别名”又“误抓假别名”？

如 `01_problems_and_defects.md` 所列，现行实现（仅在 `sync/metadata.py:100-112` 把 `message.to_addresses` 原样拼进 `accounts.recipient_addresses`）有三个致命硬伤：

1. **增量失明**：日常收新信走 `sync/delta.py`，而 `delta.py` 根本没写别名提取逻辑——导致**账号初始化之后新用上的别名永远进不了 `recipient_addresses`**。
2. **方向搞反**：没有排除 `role in ('sent', 'drafts')` 的文件夹——把**你发给别人的收件人地址**全当成了**你自己的别名**。
3. **只看 `To:` 不看投递信封头（Envelope Headers），且不过滤群发噪音**：
    - 当邮件经 Cloudflare / 域名转发、邮件列表或 `Bcc` 投递给你时，`To:` 头里经常**根本没有你的别名**（真实投递目标写在 MTA 注入的 `Delivered-To`、`X-Original-To`、`Envelope-To` 或 `X-Forwarded-To` 头里）；
    - 反过来，当有人一封邮件同时 `To:` 了 30 个人时，另外 29 个陌生人的邮箱（甚至带姓名的原始未解析字符串）全被塞进了你的 `recipient_addresses`。

______________________________________________________________________

### 3. 根治方案：高准确度、全生命周期的收件别名发现架构

不增加任何用户操作负担，只需在协议抓取与入库归一化层做以下四步改造，就能让别名发现**既不漏新信/转发信，又不混入陌生人**：

```mermaid
flowchart TD
    In["入站邮件 (仅非 sent / 非 drafts 目录)"] --> Env{"存在投递信封头?<br/>Delivered-To / X-Original-To /<br/>Envelope-To / X-Forwarded-To"}
    Env -->|是: 最权威真实投递目标| ParseEnv["提取纯 addr-spec 并转小写"]
    Env -->|否: 回退读取 To 头| CheckMass{"该封邮件 To+Cc 总人数 <= 3?"}
    CheckMass -->|是: 单发/小范围直投| ParseTo["提取 To 中纯 addr-spec 并转小写"]
    CheckMass -->|否: 群发/公告邮件| SkipNoise["跳过无信封头的群发陌生人地址<br/>(仅保留同域名或 +tag/点号变体)"]
    Graph["Microsoft Graph 授权/刷新"] --> ProxyAddr["读取 /me?$select=mail,userPrincipalName,proxyAddresses<br/>提取全部 smtp: 静态别名"]
    ParseEnv & ParseTo & SkipNoise & ProxyAddr --> Dedup["写入去重别名集合<br/>(metadata 与 delta 共用同一函数)"]
```

#### 具体设计细则

1. **IMAP 报头抓取“一删一换”，零额外网络往返**：
    - 在 `src/mail_core/providers/imap.py:435` 中，删掉因为移除会话线程而不再需要的 `IN-REPLY-TO REFERENCES`，替换为投递信封头：
        ```text
        BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT MESSAGE-ID DELIVERED-TO X-ORIGINAL-TO ENVELOPE-TO X-FORWARDED-TO)]
        ```
    - 字节量几乎持平，不增加任何一次 IMAP 命令往返，却能精准捕获 Cloudflare Email Routing（写 `X-Forwarded-To` / `Delivered-To`）、Gmail（写 `Delivered-To`）、Postfix/Dovecot（写 `X-Original-To` / `Delivered-To` / `Envelope-To`）上的真实收件别名，彻底解决 `Bcc` 与转发邮件漏抓问题。
2. **Microsoft Graph 双通道补齐**：
    - 授权或刷新账号身份时，查询 `/me?$select=id,displayName,mail,userPrincipalName,otherMails,proxyAddresses`，将所有 `smtp:` 前缀地址直接作为官方已验证别名入库（哪怕还没收过信也能搜到）；
    - Delta 增量同步时，对入站邮件可在 `$select` 中附带 `internetMessageHeaders`（提取 `Delivered-To` / `X-Forwarded-To`）并结合 `toRecipients`。
3. **严格的“防污染”提取规则（`extract_account_aliases_from_message`，同时接入 `metadata` 与 `delta`）**：
    - **铁律一（排除发信与草稿）**：当前同步文件夹 `folder.role in ('sent', 'drafts')`（或邮件 `from_address` 等于账号自身主邮箱且无入站信封头）时，**绝对不把 `To` 当作本账号别名**。
    - **铁律二（信封头优先，群发降噪）**：
        - 若存在 `Delivered-To` / `X-Original-To` / `Envelope-To` / `X-Forwarded-To`，优先采纳这些单点投递头解析出的合法邮箱（它们代表服务器真正投递给当前邮箱的目标地址）；
        - 若无上述信封头、回退看 `To:` 头：当同一封信 `len(to_addresses) + len(cc_addresses) <= 3` 时采纳 `To:` 中的规范化纯邮箱地址；当属于多人大群发（如 `> 3` 人）时，仅采纳与当前账号主域名相同、`+tag` 变体或 Gmail 点号变体的地址，直接丢弃其余几十个群发抄送同事地址。
    - **铁律三（纯 `addr-spec` 规范化与上限保护）**：统一经 `email.utils.getaddresses` + `_is_reliable_email_address` 提取纯小写邮箱（如 `alias@domain.example`），绝不存入 `"张三 <a@b.com>"` 姓名串，排除等于 `account.email.lower()` 本身的主地址。
4. **存储与检索落点**：
    - 建设独立规范表 `account_aliases(account_id, alias_email, source, first_seen_at, last_seen_at)`（复合主键 `(account_id, alias_email)`，带 `alias_email` Trigram/B-Tree 索引；`source` 区分 `'header'` / `'provider'` / `'manual'`），并在设置页账户编辑弹窗允许查看或手动增删个别特殊别名；
    - `GET /api/accounts` 按账号聚合返回干净的 `aliases: list[str]`，侧栏局部搜索与设置页筛选无需改动任何交互习惯即可毫秒级命中新老别名。

______________________________________________________________________

## 二、 单机单容器 · 浏览器访问终局架构（从零重设计方案）

既然明确**不需要 Electron 桌面端、不需要多机分布式容器栈、无兼容包袱可一次性改库**，整个系统可以卸下约一半的历史防御盔甲，收敛为一个极度清爽的单容器架构。

### 1. 部署与进程拓扑：唯一 `docker-compose.yml`（2 个容器，1 个应用进程）

- **`postgres` 容器**：官方 `postgres:16`（仅绑定 `127.0.0.1:5433` 或仅容器内网互通，不暴露宿主机端口），开启 `pg_trgm` 与 `autoanalyze`。
- **`app` 容器（唯一应用进程）**：
    - 镜像基于 `Dockerfile`（前端构建产物 `/app/frontend/dist` + Python 运行时 + `postgresql-client-16` 用于容器内直接执行 `pg_dump` 密封备份）。
    - 单一 Python 进程启动顺序：`校验环境变量密钥 → 执行数据库基线校验/一次性迁移 → 启动内存单账号同步协调器池（AccountCoordinatorPool） → 启动 Uvicorn 同源托管 REST API + SSE + React SPA`。
    - **唯一部署脚本 `scripts/deploy.sh`**：
        1. 校验 `Dockerfile` `FROM` 标签与 `config/base_images.lock` 完全一致；
        2. 对运行中数据库执行只读预检；
        3. 自动在容器内以应用 UID `10001` 执行 `run_backup` 生成加密密封备份包并导出校验（守住数据安全铁律）；
        4. 构建新镜像、优雅重启 `app` 容器并轮询 `/ready == 200` 与静态资源哈希一致。

### 2. 后台并发模型：进程内“一账号一串行协调器”（取代 7 张 DB 锁/队列表与 8 路清扫循环）

在单进程内，跨进程数据库锁与轮询表完全失去了存在意义：

- 为每个 `sync_enabled=True` 且凭据有效的 `account_id` 维护一个常驻内存对象 `AccountActor`：
    - **天然互斥**：单个 `AccountActor` 内部串行执行该账号的一切远端协议交互，从根源上消灭同账号并发冲突、`account_sync_leases` 租约续期、`fencing_token` 抢锁失败重试以及多表死锁。
    - **驻留会话与统一优先级**：同一账号复用已认证的 IMAP / Graph 连接会话，按固定优先级处理内存信号：
        1. `P0` 用户当前点开邮件的按需正文补拉；
        2. `P1` 本地 `remote_operations` 状态写回（已读/星标/移入废纸篓，自然攒批合并）；
        3. `P2` 用户点击「立即同步」触发的前台视图增量刷新（进度直接存内存并通过 SSE 实时推送给前端，不再写 `sync_plans` / `sync_targets` / `sync_runs` 三张表）；
        4. `P3` IMAP IDLE 实时推送唤醒或周期收件箱增量 + 非收件箱 `STATUS` 巡检。
    - **常规新信一步到位**：增量发现常规体积新邮件（如 `<= 1 MiB`）时，在同一连接会话内直接流式拉取原始 MIME 加密写入 `BlobStore`、解析正文写入 `MessageBody`、提取附件与**收件别名**、更新 `MessageSearch` 与 `FolderStats`——**列表看到新邮件的那一刻正文和别名就已经全部就绪**，彻底告别“先落空壳元数据 → 入队 `worker_jobs` → 认领 `message_archive_state` → 二次建连下载”的繁琐链路（仅对超大邮件延迟按需拉取）。
- **进程内 SSE 广播环**：事务 `after_commit` 直接把事件推入进程内存环形队列唤醒当前在线浏览器的 `/api/events` SSE 流，不再每笔交易写 `outbox` 表、发 `NOTIFY`、跑 60 秒定时清理。

### 3. 纯净的 17 表终态数据库 Schema（对比现行 30 表：删 14 张旧表 + 新增 `account_aliases`）

一次性迁移后，PostgreSQL 仅保留真正承载持久化业务事实的 **17 张表**：

|领域分区|保留的持久化事实表（共 17 张）|说明|
|:---|:---|:---|
|**认证与实例配置（3 张）**|`auth_credentials`、`credential_secrets`、`app_settings`|登录密码哈希与 `session_epoch`、AES-256-GCM 凭据密文库、公开实例设置（不再混存 `worker:heartbeat:*`）|
|**账号、分组与收件别名（3 张）**|`account_groups`、`accounts`、`account_aliases`|单层分组、账号主体与健康三维状态、规范化收件别名表（替代膨胀的 `accounts.recipient_addresses` JSONB）|
|**目录、统计与同步游标（3 张）**|`folders`、`folder_stats`、`sync_checkpoints`|三轴正交文件夹（内联轻量 `last_patrol_status`）、物化三态计数、协议增量游标水位|
|**邮件核心、加密归档与检索（6 张）**|`messages`、`message_locations`、`message_bodies`、`message_blobs`、`attachments`、`message_search`|`messages` 直接内联 `raw_blob_id`（替代 `message_blob_links`）、`remote_images_allowed`（替代 `message_remote_image_allows`）与轻量 `archive_state`（替代 `message_archive_state`）；`message_bodies` 独立分表隔离列表扫描大字段；`message_search` 清理掉重复的 `ix_message_search_from_trgm` 索引并在 ORM 中完整建模全部索引，实现零白名单漂移|
|**持久化出站意图与白名单（2 张）**|`remote_operations`、`sender_remote_image_allows`|未推送完的远端状态变更（跨容器重启不丢用户点击意图）、全局发件人外链图片白名单|

______________________________________________________________________

## 三、 推荐的实施先后顺序（供后续立项决策参考）

如果你决定按本报告动手清理重构，最稳妥、不返工的四步顺序如下：

1. **第一步（砍外设与死资产）**：一次性移除 `src/desktop/` 全栈、桌面打包脚本、前端 macOS 假标题栏分支、`requirements-ci.*`、`migrate_from_legacy_db.py`、5 个零调用接口、`system_metrics.py` 与 `test_clean_slate_invariants.py` 的行数上限死锁；同时把密封备份与只读预检收口进唯一的单机 `docker-compose.yml` + `deploy.sh`，对齐 `Dockerfile` 与 `base_images.lock`。
2. **第二步（修核心体验 Bug 与别名机制）**：落地收件别名精准抓取（补齐 `delta` + 排除 `sent`/`drafts` + 接入 `Delivered-To`/`X-Original-To` + Graph `proxyAddresses`）；删除 `delta.py` 必抛 `TypeError` 的重复预取；删除 `MessageList.tsx` 破坏全文检索 `ts_rank` 的客户端日期重排，收口 `Sidebar.tsx`/`MessageList.tsx` 单请求目录统计与 `usePopover`。
3. **第三步（恢复代码可读性）**：对 `src/mail_core/` 执行一次纯 AST 等价的标准格式化，彻底解开 2,547 行分号拼行代码。
4. **第四步（单进程内核与 Schema 一步到位瘦身）**：将后台 DB 轮询队列/跨进程租约/DB Outbox 重构为进程内 `AccountActor` + 内存 SSE 广播环，配合一次性数据库迁移删除 `threads`、`thread_messages`、重复 GIN 索引及全部瞬态队列表。
