# 约定 (Conventions)

模板流程的编号与 Markdown 格式见 `.repo_template/docs/usage.md`「命名与格式」。本文定义 kkmail 编码红线、安全不变量与跨模块工程约定；功能级交互与同步状态机细则分别以 [`docs/specs/`](../specs/) 下各生效规格为唯一权威。

## 一、 核心安全与设计基线

1. **授权模型**：单用户实例、UUID 即能力（Capability）语义以 [`docs/guides/security.md`](../guides/security.md)「授权模型」为准。
2. **邮件 HTML 渲染沙箱与主题边界**：
    - 邮件 HTML 正文只能经由 `src/frontend/src/lib/mailBody.ts` 进行 DOMPurify 过滤与保守主题分类；
    - 必须在带有 CSP 约束的无脚本 `iframe` 沙箱（`srcDoc`，无 `allow-scripts` 与 `allow-same-origin`）中呈现，严禁使用 `dangerouslySetInnerHTML`；
    - 不得为了适配深色模式放宽 `script`、`style`、`meta`、`link` 等安全净化标签；
    - 深色模式下浅色（`light`）邮件默认按全局偏好注入智能反转滤镜（媒体元素二次反转还原原色，工具栏 `MR11` 支持单信切换回原色排版，会话级覆盖存于内存 store），详细规则见 [`docs/specs/inbox_ui_and_search.md`](../specs/inbox_ui_and_search.md)；
    - 邮件文档渲染契约由 `buildMailSrcdoc()` 独占：srcdoc 自带 viewport meta，并对固定宽度容器/表格施加 `width:auto !important; max-width:100% !important` 收敛，保证窄屏内容完整进入视口；宿主页面 viewport 不作用于 srcdoc；
    - 视口与宽度适配不得放松 CSP/sandbox/`no-referrer`/代理重写；选型理由见 [`docs/blueprint/decisions/20261120_mail_document_rendering_contract.md`](decisions/20261120_mail_document_rendering_contract.md)。
3. **前端语义颜色与 Token 纪律**：
    - 前端组件与样式一律引用 `src/frontend/src/design-system/tokens.css` 声明的语义 CSS 变量；
    - `npm test` 与 `src/frontend/scripts/check_css_tokens.mjs` 门禁静态扫描所有源码中的 `var(--...)` 引用，拦截未定义变量与脱离设计系统值。
4. **HTTP 传输与状态机**：
    - 前端写操作一律走 `src/frontend/src/api/client.ts` 的 `apiRequest` / `postJson`；
    - 不安全请求自动带 `X-CSRF-Token`，缺失立即 Fail-Closed；
    - 响应式断点的唯一来源为 `src/frontend/src/design-system/breakpoints.ts`，由 `viewport.ts` 复用；全部 design-system CSS 的 `@media` 与 `@container` 宽度（min/max 与 range 语法）必须经 `check_layout_contracts.mjs` 校验一致，禁止手工同步注释；导航统一走 Zustand store。
5. **工具栏布局契约**：
    - 所有顶部工具栏（阅读页、列表、设置）使用共享 `.app-toolbar` 原语：主信息槽 `.app-toolbar-primary` 为 `flex:1; min-width:0`，列表和设置省略溢出文本，阅读器标题允许换行，操作槽 `.app-toolbar-actions` 为常规 flex 项 `flex:0 0 auto`；
    - 阅读器标题与操作区首行对齐，窄屏通过更多操作访问收起的按钮。含远程图片的邮件在操作行只显一个三态图片图标（`MR16`），尺寸与灰色线条同回复/转发，无正文横幅、常驻文字、蓝色高亮或附加箭头；纯文本和仅内嵌图片不显示；
    - 邮件头直接展示发件人、收件人、抄送和可信收件别名，不设「账户信息」折叠区或发件人省略号菜单；所属账号仅在收件地址中不存在时于收件人附近标明，相同则不重复；合法地址均可复制，窄屏长地址完整换行；
    - 会话默认开启，切信保留本页选择；会话开关仅在确认同账号存在当前邮件之外的关联邮件时显示，空结果、仅当前邮件、同址独立通知与未确认关系不显示，切换模式不重排列表或改变选中目标。
    - 严禁以绝对定位把操作按钮覆盖到主信息之上；窄屏（≤断点）时保持 36px 点击目标，次要信息省略或换行，不得切掉账号地址等主信息；
    - `npm run css:check` 的 `check_layout_contracts.mjs` 同时校验断点单一来源与操作槽不使用绝对定位。
6. **密钥与凭据规范**：
    - 不预设弱口令或示例密钥，缺失时拒绝启动；
    - 凭据仅经 `CredentialStore` 存储并由 Blob keyring 派生加密；
    - 日志与 `last_error` 必须经 `mail_core.security.redact` 脱敏。

## 二、 Schema 与类型落点

|类型|例子|落点|
|:---|:---|:---|
|**跨服务契约**|`OpenAPI` JSON 模式|`schemas/openapi.json`|
|**前端生成契约**|OpenAPI 生成的 TypeScript 接口|`src/frontend/src/api/generated/schema.ts`（统一经 `scripts/gen-openapi.sh` 再生）|
|**代码内契约**|Pydantic model、TypeScript 领域类型|后端跟模块走（`src/mail_core/api/`, `src/mail_core/mail/domain/`）；前端在 `src/frontend/src/api/schemaTypes.ts`|
|**数据库迁移**|Alembic 数据库版本脚本|`src/mail_core/db/alembic/versions/`|
|**环境配置模板**|环境变量说明与示例|`config/.env.example`（根目录保留 `.env.example` 软链）|

## 三、 原子写与状态防损

- 写入权威状态文件（`docs/pending/pNNN_*.md`、`docs/tasks/*/progress.md`、测试会话与所有权记录、存活戳与初始密码/密钥文件等）必须通过同目录临时文件 + `fsync` + `os.replace` 原子替换，防止进程异常中断留下半写入文件。
- 工具链内部公共 helper：`from repo_task.documents import atomic_write_text`。

## 四、 邮件协议、报头编码与 Gmail 标签约定

1. **IMAP 报头保真与回退顺序**：
    - IMAP 报头元数据扫描必须保持原始字节，严禁在 MIME 解析前全局通过 UTF-8 `replace` 解码；
    - 报头字段解码顺序：优先遵守有效 RFC 2047 charset；无声明或未知字节按严格 UTF-8 → 严格 GB18030（兼容 GBK/GB2312）→ UTF-8 有损替换（`replace`）顺序确定性回退；
    - 损坏或未知字段采用独立降级，不得阻断整页同步，不得污染相邻字段。
2. **收件别名报头抓取与防污染约束（t0244）**：
    - IMAP 元数据 FETCH 只抓 `FROM TO CC SUBJECT MESSAGE-ID DELIVERED-TO X-ORIGINAL-TO ENVELOPE-TO X-FORWARDED-TO`（不再抓 `IN-REPLY-TO`/`REFERENCES`）；投递信封头逐个独立容错解析，坏字节只丢该头地址、不阻断整页，透传为 `delivered_to_addresses` 并保留 `to_addresses`/`cc_addresses`；Graph 入站元数据同字段透传；
    - 全量基线与日常增量必须共用同一别名提取器（`mail/domain/recipient_aliases.py`，在 `sync/metadata.upsert_messages` 一处收口，禁止第二条路径自写提取）：跳过 `folder.role in ('sent','drafts')`；发件人即主邮箱且无可用信封头不从 `To` 提取；信封头优先、收件人 ≤3 时合法 `To` 仅作补充；无信封头 ≤3 全采纳、大群发仅同域名（Gmail 只认点号/`+tag` 等价变体）；统一小写纯 `addr-spec` 并排除主邮箱，幂等 upsert 刷新 `last_seen_at`；手动别名 `source='manual'`、删除为直删行不建墓碑；Graph `/me` 扩展别名字段只作可选读取全吞降级（s0001/d0004），基础 `$select=id,mail` 核验不可牵连；
    - `AccountDTO.recipient_addresses` 只返回清洗去重结果；别名提取禁改 `message_search.to_text` 的邮件级检索语义。
3. **Gmail 身份单一实现与标签投影边界**：
    - Gmail 账号只由 `mail_core/mail/domain/folder_views.py` 的 `is_gmail_account` 判定（邮箱域名 `gmail.com` / `googlemail.com` 或精确 IMAP host 白名单，配置读取顺序 `imap_host` 优先、其次 `host`），禁止 `gmail` 子串匹配；运行时发现与历史回填共用该边界；
    - `X-GM-LABELS` 快照必须区分未提供/截断（`None`，保留派生视图成员）、明确空列表（`()`，清除成员）与完整标签列表（替换成员）；旧 UID 的 delta flag 变化必须重读标签；
    - 派生视图（`kind="view"`）不构成消息存活依据，最后一个物理容器位置消失时连带清理视图位置与消息；标签回填仅在全部目标目录成功后写入 `label_backfill_completed_at` 与 `label_backfill_version`。

## 五、 导航 Scope、布局与前端状态隔离

1. **查询缓存与 Scope 隔离**：
    - 前端邮件列表查询缓存键必须严格按 `[scope_type, scope_id, role, filter, sort, folder_id]` 隔离（区分全局、`group_id` 与 `account_id`），列表缓存谓词严格限定为 `['mail-core', 'inbox', ...]` 与 `['mail-core', 'search', ...]`（经 `isMailListQueryKey` 判定），禁止使用宽泛 `['mail-core']` 前缀扫描修改非列表缓存；统计 key 显式区分 `all`、`account:{id}` 与 `group:{id}`；
    - 分组范围按每次请求数据库当前成员解析，空分组返回空结果与零统计，分组与账号/文件夹混用的歧义请求失败关闭；`sync_enabled=false` 账户排除在全局/分组聚合之外；
    - 读状态乐观更新严格依据邮件 DTO 携带的 `locations: [{folder_id, role}]` 逐目录增减已知统计（`null` 保持未知），禁止按当前视图名猜测；同一邮件状态写操作串行化并与批量「全部标记已读」互斥，本地写期间延后合并 SSE 失效。导航与读状态完整规格见 [`docs/specs/mail_account_navigation_and_read_state.md`](../specs/mail_account_navigation_and_read_state.md)。
2. **侧栏、标题栏与设置工作区纪律**：
    - 侧栏折叠时完全移出 DOM 与网格轨（0px），展开入口恒位于列表/设置标题左侧；产品仅运行于浏览器，不存在桌面外壳、原生标题栏或平台探测逻辑，任何 URL 参数不得授予特殊运行态能力；
    - 账号图标偏好（`none` / `brand` / `initials`）按精确域名匹配离线渲染，严禁运行时向第三方请求头像资源；主题、正文深色默认、账号图标、UI 参考浮标开关与快捷键、侧栏/列表宽度、桌面侧栏折叠、侧栏展开集合与列表排序方向以服务端偏好为权威，浏览器仅保留主题首帧缓存镜像与首次迁移源；
    - 邮件列表采用 `IntersectionObserver` 触底自动加载，原手动加载按钮编号 `data-ui="ML14"` 永久废弃不复用；
    - 设置页草稿（通用时区/超时 vs 翻译服务）与操作反馈（账户、分组、`general`、`translation`、`allowedSenders`、`password`）按卡片严格隔离，保存或报错只作用于触发区域，后台刷新不得覆盖未保存草稿。
3. **本地目录与验证码缓存边界**：
    - 「所有账号」下唯一的本地发件箱与验证码入口与全局分类同级呈现（图标列、文字起点、行高和选中态一致，图标彼此独立且区别于分类与父级，其中验证码使用盾牌勾选图标；含分类一致的折叠按钮与按启用账号子项，两项独立展开并持久化，无顶部重复入口或分组副本），随父级折叠，桌面与手机共用同一侧栏结构；点击标题进入聚合列表，点击账号子项进入服务端账号过滤视图，禁用/删除/重置账号时清除过滤；
    - 验证码目录查询只读取后台已识别结果；前端目录缓存仅在当前登录会话内保留并在目录切换返回时立即显示已有有效记录，退出登录、会话失效或重新登录时清除；收到新信、内容更新、删除、账号状态变化或重连补偿事件时先取消在途查询再使缓存失效，删除、位置失效或账号停用的迟到响应不得恢复旧记录；
    - 验证码目录默认遮码并突出每个候选的复制操作，隐藏偏好保存到服务端，刷新与重新登录保持用户上次选择（未设置时默认隐藏）；主动显示后首行以大号高对比加粗等宽数字与复制图标展示，来源、收件地址与时间保留为辅助信息，深浅色、选中态与窄屏下均不挤压或截断数字；仅调整专用目录，不影响普通列表与阅读器。

## 六、 UI 稳定编号与下拉弹层原语规范

1. **固定编号分区与声明**：
    - 采用两字母分区前缀 + 两位数字在源码中通过 `data-ui="XXNN"` 显式声明（`LG` 登录、`SB` 侧栏、`ML` 邮件列表、`MR` 阅读器、`ST` 设置）；
    - 重复列表项统一标记在行模板与子区域模板上，不随业务主键或索引动态变化；对应元素移除后编号废弃不复用；
    - 快捷键（Windows/Linux `Ctrl + Shift + .`，macOS `⌘ + Shift + .`）唤出/关闭浮标；点击浮标执行 `preventDefault` 与 `stopPropagation` 并复制 `[UI:XXNN] 区域 · 描述`（不含运行时数据或凭据）；`Esc` 仅退出引用模式并阻断级联关闭。
2. **自定义下拉与弹层原语纪律**：
    - 应用源码禁止原生 `<select>` / `<datalist>`（由 `check_native_select.mjs` 静态拦截源码与 design-system CSS 原生选择器），统一使用 `src/frontend/src/design-system/Select.tsx` 的 `Select` / `Combobox` 原语，仅引用 `--dropdown-*` 语义 token；
    - `Select`、`Combobox`、阅读页图片菜单、邮件列表右键菜单与侧栏分组操作菜单共用 `src/frontend/src/design-system/useDismissLayer.ts` 的同一外部点击/Escape 层级栈，并由 `PopoverSurface` portal 至最近打开的 `dialog`、侧栏容器或 `body`（`fixed` 定位规避滚动裁剪，`Escape` 只关闭栈顶浮层并恢复触发器焦点），禁止另写第二套弹层外部点击/键盘状态机。

## 七、 同步、统计、健康态与错误可见性不变量

1. **同步计划与未知状态红线**：
    - 同步计划完成仅由真实数据水位决定，面向用户的 `safe_error` 必须可理解、可操作，禁止暴露内部调度术语；
    - 入站 `metadata upsert` 与 `delta flag patch` 必须遵守 60 秒本地未收敛写回意图保护窗口，按 `RemoteMessageMeta.supplied_fields` 仅更新显式返回字段；`recompute_folder_stats` 聚合前必须先 `flush` 当前 session；
    - `Message.is_read`、`is_flagged`、`has_attachments` 与 `FolderStats.unread_count` 贯穿全链路保留 `null` 未知语义，严禁以 `false` 或 `0` 补造缺失事实，前端以 `-` 呈现未知计数；IMAP `\Noselect` 节点不排同步任务、不展示未读数。
2. **正交健康与结构化故障分类红线**：
    - 账号健康由 `credential_state`、`connectivity_state`、`sync_activity` 三维正交维护，文件夹生命周期由 `kind`、`selectable`、`remote_state` 三轴正交维护，两层互不覆盖；
    - 协调器任务的 `execution_origin`（`foreground` / `background`）必须在入队时显式声明并在重排/派生链自动继承（同键合并时 foreground 不降级），后台传输错误严禁污染账号 `connectivity_state` 或触发侧栏全局报警；
    - 故障域只由生产者通过 `StructuredFailure` 定型（按异常类型、受控阶段、HTTP 状态码与网络 `errno` 判定），消费者只读 `domain`，严禁对自由文本做关键字猜测，非网络 `OSError` 不计入传输健康；`redact()` 仅作用于不可信自由文本与凭据字段。同步与健康完整状态机见 [`docs/specs/mail_sync_and_storage.md`](../specs/mail_sync_and_storage.md)。
3. **剪贴板复制与 MIME 解析错误可见性**：
    - 前端统一经 `copyTextToClipboard` 使用浏览器剪贴板 API 执行复制，正文 `iframe` 沙箱不授予任何剪贴板权限；不可靠解析的收件人片段（`address === null`）不渲染复制入口；
    - 远端 MIME 拉取网络失败仅记入 `messages.archive_error`（旧记于已删的 `message_archive_state.last_error`），解析或严格解码失败必须保存原始 MIME 并记录脱敏 `MessageBody.parse_error`，阅读器在存在可读正文时将解析错误横幅与正文并存展示，切换邮件立即清空旧错误状态；正文渲染只用详情 `body`，禁止回退列表摘要。

## 八、 账户供应商、统一出站网关与单机运行时红线

1. **供应商协议与凭据行锁**：
    - Google 仅支持标准 IMAP（`imap.gmail.com` + 应用专用密码），Microsoft 仅支持 Graph OAuth 2.0 / Device Code（创建、编辑、导入与 provider 构建均拒绝可识别 Microsoft IMAP）；OAuth 保存与令牌轮换遵守「组织级 Advisory Lock → Account 行锁 → Credential / OAuth 流程锁」顺序及 `credential_edit` 行锁，详见 [`docs/specs/account_connection.md`](../specs/account_connection.md)。
2. **统一出站安全网关 (`src/mail_core/net/`)**：
    - 所有 IMAP/IDLE、远程图片代理与 OAuth/翻译/Graph HTTP 请求必须经 `src/mail_core/net/` 单一网关建连，**严禁**直接调用裸 `imaplib.IMAP4_SSL`、`socket.create_connection`、stdlib `urlopen` 或用建连后 `sock.getpeername()` 充当 SSRF 检查；
    - 代理配置统一由 `MailCoreConfig` 快照注入（`net` 层禁止直读 `os.environ`），异常与日志只输出脱敏 `safe_key()`；私网/回环字面量与非规范数字 IPv4（如 `127.1`、十进制整数、十六进制/八进制）默认拒绝，重定向逐跳重验并剥离跨源 `Authorization`；多 IP 按 IPv4 优先回退且保留远端超时错误；`EndpointBulkhead` 在申请连接槽位前熔断受阻端点；
    - 远程图片代理固定 direct-only，白名单仅限真实文件头校验通过的 PNG/JPEG/GIF/WebP（SVG 一律返回 415），保持全站 `img-src 'self' data: cid:` 零浏览器外部出网；内联附件仅经短期 HMAC 签名路由 `/api/mail/attachments/{id}/preview`（`nosniff` + `inline`）无 Cookie 流式读取。
3. **单机并发预算、探针分离与提交耐久性**：
    - DB 连接池、IDLE 配额与协调执行槽位默认值只由 `mail_core/runtime_budget.py` 一处定义（无 LISTEN 连接预算），禁止跨模块重复硬编码；
    - 内嵌协调器启用态只由 `mail_core.config.loader.resolve_embedded_worker()` 裁决；`/ready` 检查 DB 连接、schema 版本与进程内协调器运行态，失败时立即 `invalidate()` 就绪缓存（不再写 `worker:heartbeat:*` 键、不再读写存活戳）；
    - 唯一 `docker-compose.embedded.yml` 固定容器名、宿主端口（`5433`/`37281`）与共享卷名，`app` 服务硬编码启用内嵌 Worker 与自动迁移，杜绝同库双启 Worker；维护 profile 的 `backup` 服务仅一次性运行密封备份，不启动常驻计算进程；
    - 邮件、检查点、同步结算与远端写回事务必须同步提交（禁止全局关闭 `synchronous_commit`）；事件与协调任务一律在事务提交后才广播/执行；同表同列同操作符类禁止重复建索引，全部有效索引必须声明进 ORM metadata（零漂移白名单）。

## 九、 正文翻译与界面简洁性约定

1. **翻译引擎、端点规范化与密钥密文边界**：
    - 翻译由前端 `TranslationProvider` 在宿主顶层页面按用户点击触发：浏览器内置 `Translator` 可用（含 `downloadable`/`downloading` 触发语言包下载）时优先端侧执行，否则回退服务端；目标语言固定简体中文（端侧 `zh`，API `zh-CN`）；`LanguageDetector` 仅在 `available` 时调用（不触发下载），否则仅对非拉丁字符做区间兜底、拉丁文本直接回退服务端；
    - 前端仅提交净化的可见纯文本片段（空白片段本地恒等回填，URL/验证码占位保护后还原，单批按 `/api/mail/translation/limits` 码点上限切分，总预算 10 分钟、上限 200 批），译文通过 `mailTranslation.ts` 写回可见文本节点后再次经 `prepareMailHtml` / `buildMailSrcdoc` 沙箱渲染；
    - 服务端翻译端点接受 OpenAI 兼容 base URL（根路径补 `/v1/chat/completions`，`/v1` 补 `/chat/completions`）或完整 `.../chat/completions` 地址并回显规范化结果，未知路径直接拒绝；「允许私有/回环端点」（`translation_allow_private_hosts`）默认关闭且仅作用于翻译服务出站，关闭时写入拒绝或运行期 fail-closed（HTTP 403 `translation_private_target_blocked`）均零出站；
    - 翻译 API 密钥**仅限**在「设置 → 通用 → 翻译服务」密码框（`type="password"`）录入并写入 `CredentialStore`（`credential_secrets` 表固定键 `setting:translation_api_key`），严禁写入 `app_settings` 明文表或读取环境变量密钥，接口仅返回 `translation_api_key_configured` 布尔值且永不回显密钥。
2. **远程图片图标与全局界面文案纪律**：
    - 阅读器远程图片控制收敛为操作行唯一图标按钮（`MR16`），按服务端授权依据展示拦截/单封/发件人三态：带斜线图片「远程图片已拦截」、普通图片「已允许本封图片」、叠图「已允许此发件人的图片」；悬停提示、可访问名称与菜单同步取当前状态，按钮原位不动，切换原文/译文不改变授权状态；
    - 菜单由 `usePopover` 管理开合、键盘选择、焦点恢复与外部点击收起，提供「仅加载本封图片」与符合条件时的「始终允许此发件人」；打开菜单不加载图片，提交中防重复，失败保留原状态并就近提示可重试，迟到响应不影响另一封邮件；未放行时零远程请求，放行后仅走本站代理，撤销发件人授权按实时授权复核旧链接；
    - 全局界面（设置页、账户弹窗、登录页、邮件列表、阅读器、错误边界与 OAuth 回调落地页）统一使用自解释纯字段名与精简状态短语，「唤出快捷键」在行右侧直接展示键值，长篇供应商凭据获取步骤统一收归独立按需帮助弹窗。

## 普通搜索与多选

普通搜索沿用既有排名、翻页与目录范围。当前页额外批量读取实际命中片段，只以文本节点显示。完整发件地址可作为普通查询命中对应邮件，保留命中上下文、翻页与打开原信能力；不提供发件人菜单或按地址快筛入口。查询不持久化搜索词。启动只移除旧搜索功能专用的 mail-search-tools 记录，保留其他偏好。

多选以点击时加载且可见的邮件 ID 为准，后到行不自动加入。沿用单封读状态和标星的顺序控制，按批执行后刷新列表与统计，失败项单独保留。离开范围后旧回执不得改变新选择。

## 阅读器直达、原文与文件

复制链接使用本站片段和邮件 UUID。登录成功后按标识单独定位，不依赖列表分页，不接收外站返回地址。原文从已校验的本地归档读取，以文本节点显示。普通附件的浏览器打开入口沿用邮件登录要求，独立于邮件内嵌图片签名，扩展名、声明类型与内容特征不一致时强制下载。横滑仅在窄屏、非多选时显示操作，点击后沿用已有单封处理。

## 本地发件箱游标和刷新

按服务端更新时间与唯一标识降序读取。下一页沿用最后一条已展示记录的原始时间戳和标识，不截断微秒。额外读取一条判断是否还有下一页。刷新从首屏按新游标重读已加载范围，若已到末尾则补齐被新记录挤出的旧行。撤销或删除成功后先取消在途读取，再更新目标并重新校验列表。详情失败只重试读取。

## 出站详情与校验反馈

出站详情用必填布尔字段 `history` 区分两种响应。值为 `true` 时仅返回历史摘要，值为 `false` 时必须包含 `draft`。客户端直接使用生成的响应联合类型，历史回执不得进入写信流程。

出站路由的校验错误统一返回 HTTP 422 和字符串字段 `detail`。路径、分页、筛选、修订号、原信操作以及草稿请求体使用各自的固定提示，不回显非法输入、凭据、正文或附件数据。其他路由继续使用各自的错误契约。
