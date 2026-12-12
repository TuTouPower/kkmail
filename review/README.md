# kkmail 架构审视报告总纲（单机单容器 · 浏览器访问 · 零历史包袱基线）

本目录收录对当前 `kkmail` 仓库（基线 `main @ 810f91e0`）的全量资深架构师审视结论。

结合你明确锁定的最新边界前提，整套审视与重构建议建立在以下**四大真实前提**之上：

1. **唯一部署与访问形态**：**仅保留单机、单进程 Docker 容器化部署 + 浏览器访问**（外加同机/远程 CLI 或 API Key 自动化调用）；**彻底砍掉 Electron 桌面端**，**彻底砍掉多容器分布式（`distributed`）部署栈**。
2. **零兼容与一次性迁移**：当前无其他外部用户，数据库允许直接执行**一次性结构重塑迁移**，不保留任何历史兼容层、双写过渡或废弃脚本。
3. **核心功能与安全底线不变**：严格保留多账号收信（标准 IMAP、Gmail 应用专用密码 + 派生标签视图、Microsoft Graph OAuth/设备码）、三段式侧栏与自定义分组排序、**入站收件别名自动发现与检索**、全文/Trigram 搜索、三态未知读状态（`null` 显示 `—`）、端侧优先/服务端回退简中翻译、智能深色反转、无脚本 `srcDoc` 沙箱 + 服务端位图代理（零第三方浏览器出网）、统一出站网关（代理 + Pin-IP SSRF 防护）、AES-256-GCM 加密存储与独立密钥密封备份恢复。
4. **拒绝数字游戏**：不为凑“删减 50% 行数”指标而做分号挤压或把复杂度转移到别处；每一处删减都对应真实的模块、进程、数据表、索引、网络往返或状态机消亡。

______________________________________________________________________

## 文档导航

|文档|核心内容|
|:---|:---|
|[01_problems_and_defects.md](./01_problems_and_defects.md)|**现存真实 Bug、五大错误设计决策与五类代码病灶**（含增量同步漏抓别名、增量预取必抛 `TypeError` 致双倍下载、前端按日期重排破坏搜索 `ts_rank`、`main` 上已失败的 50% 行数门禁、重复 GIN 索引复活、单机部署脚本漏掉密封备份、离线镜像锁失步等实证）|
|[02_deletion_catalog.md](./02_deletion_catalog.md)|**可彻底删除的模块、数据库表、接口与文件精确目录**（Electron 桌面端全栈、分布式多容器栈、只写不读的会话线程表、零调用 API、旧 SQLite 迁移器与空置 CI 锁，附前置条件与影响边界）|
|[03_clean_redesign_and_alias_architecture.md](./03_clean_redesign_and_alias_architecture.md)|**从零重设计的单容器极简终局架构（删 14 张旧表 + 新增 1 张规范别名表：30 表 → 17 表、单账号内存串行 Actor）** + **账号收件别名（Alias）自动发现的根因修复与精准抓取方案**|

______________________________________________________________________

## 全景裁决速览：保留什么、删除什么、重构什么

### 一、 坚决保留（核心护城河）

- **隐私与安全边界**：单用户签名会话 Cookie（`Secure` 按请求 scheme 自动推导，兼容局域网 HTTP 与反代 HTTPS）+ `session_epoch` 实时吊销 + `X-CSRF-Token` + Bearer API Key；`DOMPurify` + 无脚本/无同源 `srcDoc` `iframe`；服务端位图文件头校验远程图片代理 + HMAC 短期签名 `cid:` 预览；`src/mail_core/net/` 单一出站安全网关；流式分块 AES-256-GCM Blob（`0600`/`0700`）+ `CredentialStore` + 独立密钥密封备份/恢复。
- **高价值领域模型**：Gmail `X-GM-LABELS` 三态快照派生只读视图（`\All` / `\Important`）；文件夹 `kind` / `selectable` / `remote_state` 三轴正交建模与同角色 1-to-1 原位换绑；IMAP 原始字节 `RFC2047 → UTF-8 → GB18030` 容错解码；IMAP 删除禁用全夹 `EXPUNGE` 安全阻断；`is_read` / `is_flagged` / `has_attachments` 可空三态语义；`StructuredFailure` 故障定型与后台传输错误健康隔离。
- **前端体验与设计系统**：`DESIGN.md` 光学层级、`motion/react` 物理动效、`usePopover` / `Select` 主题化弹层原语、360px 窄屏至宽屏三栏响应式几何门禁、浏览器端侧优先 + 服务端（OpenAI 兼容 / Google）回退翻译与本地指纹缓存。

### 二、 直接删除（基于新边界可整块移除的负资产）

仅直接可删的独立文件组就超过 **69 个文件 / 14,000+ 行代码**，外加 **12–14 张数据库表**：

1. **整套 Electron 桌面端体系**（36+ 个专属文件 / ~8,730 行 + 前后端散布分支）：`src/desktop/` 全部 30 个文件、`scripts/build-sidecar.sh`、`scripts/fetch-pg-binaries.sh`、`docs/guides/desktop.md`、前端 `desktopShell.ts` 及 `.mac-desktop-shell` / `.mac-titlebar-*` 假标题栏拖拽区、后端 `KKMAIL_SIDECAR` 握手、`runtime/bootstrap.py` 的 Windows `msvcrt` 锁与桌面动态 localhost OAuth 分支。
2. **整套多容器 `distributed` 部署与跨进程协调外设**（12+ 个专属文件 / ~1,738 行）：`docker-compose.mail-core.yml`、`Dockerfile.mail-core-backup`、`scripts/deploy_mail_core.sh`、`scripts/mail-core-chaos-lease.sh`、独立 Worker 容器探针 `worker/healthcheck.py`、`liveness.py`、`worker/heartbeat.py`（每 15 秒写 `app_settings` 的 JSON 心跳）。*（注：删除前先把密封备份与 schema 预检收口进唯一的单容器部署脚本，详见 `02_deletion_catalog.md`）*。
3. **只写不读的会话线程子系统**：`threads` 表、`thread_messages` 表、`messages.thread_id` 列、`src/mail_core/threading/`、`folder_rebind.py` 线程迁移 SQL 及 5 个线程测试文件。
4. **坏死且造成双倍网络下载的增量热正文预取**：`sync/delta.py` 的 `_prefetch_inline_mimes`、`MessageBody.is_hot_only` 与 `MAX_HOT_BODIES` 淘汰逻辑。
5. **5 个零调用 API 路由及无主监控模块**：`POST /api/mail/sync/activity`（及 `_foreground_activity_until`）、`GET /api/mail/folders/{folder_id}/stats`、`GET /api/system/health`、`/health/metrics` + `src/mail_core/system_metrics.py`、`GET /api/mail/sync/plans`。
6. **历史遗留与失效门禁**：`requirements-ci.in` / `requirements-ci.lock`（1,392 行，全仓 0 引用）；`scripts/migrate_from_legacy_db.py`（414 行 SQLite 导入器 + 10 个测试文件）；`test_clean_slate_invariants.py` 中的 `HARD_LOC_CEILING = 30876` 行数上限断言与不存在的 `backup/pre-rebuild-baseline` 空转测试；基线中重复的 `ix_message_search_from_trgm` GIN 索引；`sync/retention.py` 的 SQLAlchemy Session 手工 `ANALYZE` 钩子。

### 三、 核心重构方向

1. **修复并升级“账号收件别名自动发现”机制**（解决你关心的核心痛点）：
    - 补齐 `sync/delta.py` 完全漏掉别名抓取的严重断层；排除 `\Sent`（已发送）与 `\Drafts`（草稿箱）防止把“收信对方”当成自己别名；IMAP 报头抓取用 `DELIVERED-TO X-ORIGINAL-TO ENVELOPE-TO X-FORWARDED-TO` 替换无用的 `IN-REPLY-TO REFERENCES`（零额外网络开销即可抓准 Catch-All 转发与 Bcc 别名），Graph 授权时顺带读取 `/me` 的 `proxyAddresses`；过滤群发多收件人噪音并统一规范化为小写纯邮箱地址。
2. **修复前端搜索排序与统计重复扇出**：
    - 删除 `MessageList.tsx` 对搜索结果的客户端日期重排（恢复服务端 `ts_rank` 相关度排序）；统一让 `Sidebar.tsx` 与 `MessageList.tsx` 走单次 `GET /api/mail/stats?include_folders=true`，删除前端两套 N 账号并发 `folder-stats` 回退循环与三处重复故障豁免逻辑；将剩余自定义浮层收口至 `usePopover`。
3. **单容器部署与密封备份合一 + 锁文件对齐**：
    - 将 `docker-compose.embedded.yml` 升格为唯一 `docker-compose.yml`，在镜像内内置匹配版本的 `pg_dump`/`pg_restore`，让唯一部署脚本具备“只读 schema 预检 → 自动密封加密备份 → 零停机构建 → 容器自迁移启动 → `/ready` 核验”完整闭环；同步对齐 `Dockerfile`、`config/base_images.lock` 与 `check_dep_locks.py` 的 Python/Node 版本。
4. **解开后端 2,547 行分号挤压，并向“单进程单账号内存串行协调器 + 17 表纯净 Schema”收敛**：
    - 先用标准格式化器解开为凑行数上限而压缩的分号单行代码；再利用单机单进程优势，一次性迁移裁撤跨进程数据库锁表、瞬态任务轮询表与数据库 Outbox 表。
