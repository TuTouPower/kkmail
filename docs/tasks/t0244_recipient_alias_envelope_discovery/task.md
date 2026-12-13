# Task spec

## 背景

用户在多账号日常场景中高频使用自定义域名 Catch-All 路由转发、加号子地址（`+tag`）、Gmail 点号等价变体及微软静态别名，并在左侧栏账号搜索与设置页账号筛选中输入别名快速定位归属主邮箱。由于动态别名在注册外部站点时临时生成，邮件服务商并无预置枚举接口，**必须从入站邮件报头持续自动发现**。

代码审视发现现行收件别名机制存在三处严重缺陷：

1. **增量同步（Delta）完全失明**：别名提取仅存在于首次全量基线扫描 `sync/metadata.py:100-112`，日常收新信走的 `sync/delta.py` 完全未更新别名，导致存量账号新使用的任何别名都无法在侧栏或设置页被搜到；
2. **发信/草稿方向污染**：同步 `sent` / `drafts` 文件夹时未排除，直接把用户历史发信给外部联系人的 `To:` 地址全部错误记录成当前账号自己的别名；
3. **缺少投递信封头且未过滤多人大群发噪音**：IMAP 报头抓取仅拉取 `TO CC`（甚至拉取了已废弃的 `IN-REPLY-TO REFERENCES`），漏掉了 `DELIVERED-TO`、`X-ORIGINAL-TO`、`ENVELOPE-TO`、`X-FORWARDED-TO`——导致经域名转发或 `Bcc` 投递的真实别名漏抓，而多人大群发邮件中的几十个外部抄送陌生人却被整串塞进账号数据中。

本 task 基于 `t0243` 已建好的 `account_aliases` 规范表（无额外数据库结构迁移），全面重构账号收件别名的协议提取、全量/增量统一入库、防污染过滤、微软静态别名同步与管理展示能力。

## 契约区

### 范围

- **IMAP 投递信封头抓取（零额外往返）**：
    - 在 IMAP 报头元数据抓取中移除不再使用的 `IN-REPLY-TO` / `REFERENCES`，增补 `DELIVERED-TO`、`X-ORIGINAL-TO`、`ENVELOPE-TO`、`X-FORWARDED-TO`；
    - 解析器以原始字节容错方式提取并透传单封邮件的投递信封地址集合（`delivered_to_addresses`），同时保留原有 `to_addresses` / `cc_addresses`。
- **Microsoft Graph 静态与入站双通道别名发现**：
    - 授权或同步 Microsoft Graph 账号时，尽力从 `/me` 读取静态别名字段（如 `mail`、`userPrincipalName`、`otherMails`、`proxyAddresses` 中 `smtp:` 条目）写入 `account_aliases`（`source='provider'`）；个人微软账号若服务端不返回或不支持部分扩展字段时平滑降级，绝不阻断授权或收信；
    - 入站增量消息同步同步接入统一别名提取器。
- **统一、防污染的别名提取与去重规则（覆盖全量初始化与日常增量）**：
    - 封装唯一提取函数，在首次基线扫描与日常增量同步两条入库路径共同执行；
    - 严格跳过 `folder.role in ('sent', 'drafts')` 的文件夹；发件人即本账号主邮箱且无入站信封头的邮件不从 `To` 提取别名；
    - 优先级与群发降噪：存在投递信封头（`Delivered-To` / `X-Original-To` / `Envelope-To` / `X-Forwarded-To`）时优先采纳其中合法邮箱地址；无信封头回退读取 `To` 时，仅在单发/小范围收件（`len(to_addresses) + len(cc_addresses) <= 3`）采纳全部合法纯地址，多人大群发仅采纳与本账号主邮箱同域名、`+tag` 变体或 Gmail 点号等价变体的地址，过滤外部群发陌生人；
    - 所有别名统一经标准地址解析器清洗为小写纯 `addr-spec`（去除显示名、引号与尖括号），排除与账号主邮箱 `account.email` 相同的条目，并幂等写入 `account_aliases`（更新 `last_seen_at`）。
- **API 契约与设置页管理入口**：
    - `AccountDTO` 返回干净去重后的 `recipient_addresses`（或统一别名列表，前后端 OpenAPI 强类型对齐），侧栏局部账号搜索与设置页账号筛选直接按新老别名即时命中；
    - 提供手动增删账号别名的接口与设置页账户编辑轻量展示/管理入口（手动添加标记 `source='manual'`，允许删除误抓的历史别名；删除为直接删除行、可复活，不建忽略名单）。
    - 同步更新 `schemas/openapi.json`、`src/frontend/src/api/generated/schema.ts` 及相关 spec/测试。

### 非范围

- 不在本 task 内新增数据库表或修改表结构（`account_aliases` 已在 `t0243` 的一次性迁移中建立）。
- 不改变全文搜索 `message_search.to_text` 的邮件级检索行为（邮件正文/收件人搜索仍可检索发信对象与全部抄送人）。
- 不引入联系人簿、发信人通讯录或外部地址自动补全功能。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：已完成首次基线同步的存量账号在日常增量同步收到新邮件时，新出现的合法收件别名自动写入该账号的别名集合并立刻体现在账户列表响应、侧栏局部搜索与设置页账号筛选中，不再仅限首次全量扫描才生效。
- [x] AC-0002：当入站邮件通过域名转发、邮件列表或 `Bcc` 投递且真实别名位于 `Delivered-To`、`X-Original-To`、`Envelope-To` 或 `X-Forwarded-To` 报头时，IMAP 同步完整提取该真实别名，即使邮件表面 `To:` 头为空或为其他地址也能准确关联到该账号。
- [x] AC-0003：同步 `sent`（已发送）与 `drafts`（草稿箱）目录时绝不将邮件 `To:` 收件人写入本账号别名；多人大群发入站邮件在无投递信封头指向时不会将无关外部域名的陌生人地址污染进账号别名；所有持久化别名均为规范化小写纯邮箱地址且不包含账号自身主邮箱或显示名残留。
- [x] AC-0004：Microsoft Graph 账号在服务端返回 `proxyAddresses` / `otherMails` 时自动提取 `smtp:` 静态别名并入库；当服务端不返回该字段或返回权限/字段不支持时平滑回退，不影响授权成功、身份核验或常规同步。
- [x] AC-0005：用户可在账户设置中查看当前账号已发现的收件别名，并可手动新增或删除指定别名（含输入格式校验与去重）；删除或新增后实时生效于侧栏与设置页账号搜索，且 OpenAPI 与前端生成类型零漂移。
- [x] AC-0006：后端全量 PostgreSQL + 真实 Dovecot IMAP 测试（覆盖投递信封头、增量新别名、已发送隔离、群发降噪与 Graph 桩）及前端 `test_cmd` / `blackbox_verify` 全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001/AC-0002/AC-0003 由真实 Dovecot IMAP 投递含 `Delivered-To` / `X-Original-To` / `Bcc` / `\Sent` / 群发样本的增量与全量 PG 集成测试验证；AC-0004 由 Microsoft Graph 传输夹具（覆盖组织账号与个人账号降级两类响应）验证；AC-0005/AC-0006 由 API 契约测试、前端组件测试与 Playwright E2E 验证。

## 上下文区

- 关联 spec：docs/specs/mail_account_navigation_and_read_state.md
- 来源：用户 2026-12-12 明确反馈（高频使用动态收件别名定位账号）及 `review/01_problems_and_defects.md`、`review/03_clean_redesign_and_alias_architecture.md` 根因核查

### 有意不测

- 真实公网 Cloudflare Email Routing / 真实企业 Entra 租户在线连调：依赖外部账号与公网域名，由标准 RFC 报头夹具、真实本地 Dovecot 与 Graph HTTP 模拟桩完整覆盖协议语义。

### 测试策略

- 真实 IMAP 协议测试：向 Dovecot 收件箱投递带 `Delivered-To`、`X-Original-To`、`X-Forwarded-To` 的转发/Bcc 邮件、含 10 个外域陌生人的群发邮件，并向 `Sent` 目录投递发信样本；分别验证首次扫描与完成后二次投递的增量同步结果，断言真别名入库、已发送与外域陌生人被过滤。
- Graph 契约测试：分别构造返回 `proxyAddresses`（组织号）与省略/拒绝 `proxyAddresses`（个人号）的 `/me` 响应，验证前者写入静态别名、后者无报错平滑回退。
- 前端与全栈回归：测试侧栏局部账号搜索命中新老别名、设置页查看/手动增删别名与重复/非法地址错误提示；运行 `openapi:check`、`test_cmd` 与 `blackbox_verify`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- Microsoft Graph 个人消费级账号 `/me?$select=...,proxyAddresses` 行为（s0001 spike / d0004，已核实）：官方文档确认 `/me` 默认属性集不含 `proxyAddresses`/`otherMails`，`proxyAddresses` 仅 `$select` 时返回（`SMTP:` 主地址、`smtp:` 次地址），`otherMails` 另需 `User-Mail.ReadWrite.All`；个人账号实测为 HTTP 200 静默省略字段而非 400（Microsoft Learn Q&A 2024-10-26、2024-09-26；StackOverflow 54106149）。实现约束：基础 `/me` 身份核验 `$select=id,mail` 不变，扩展字段独立可选请求、失败/400/缺字段全吞降级，绝不破坏授权或收信。验证方式：Graph 桩双形态测试（组织号返回 `smtp:` 入库、个人号省略/400 平滑回退），见测试策略。

### 风险与回退

- 风险：部分邮件服务器在 `Delivered-To` 中可能记录中间转发跳地址而非用户最外层自定义域名别名（此时真实别名在 `X-Original-To` 或单发 `To` 中）；应同时解析全部信封头并在单发场景保留合法 `To` 补充，避免只取第一个信封头导致漏抓外层转发别名。
- 风险：用户删除某个误抓别名后，若后续再次触发全量重建可能重新被旧邮件提取。已拍板（用户闸门 2026-12-13）：删除别名为直接删除行、可复活，不建忽略名单/墓碑；后续同步再次命中合法入站信封头/To 可重新写入，手动新增标记 `source='manual'`。
- 回退：零数据库结构变更，单次实现 commit 可直接 `git revert`。

### 依赖与约束

- 依赖：`t0243`（依赖其建立的 `account_aliases` 表与统一单进程同步管道）。
- 冲突：`t0245`（两者均可能修改前端 `Sidebar` / `SettingsModal` 及 OpenAPI 生成类型，须串行执行）。
- 约束：full review；不泄露任何账户凭据或未脱敏报头原文至日志；遵循统一界面精简文案契约（`t0116`）。

### Finalization 时更新的 blueprint

- `docs/specs/mail_account_navigation_and_read_state.md`：补充账号收件别名自动发现（投递信封头、全量/增量统一、已发送与群发过滤）及手动管理契约，登记本 task。
- `docs/specs/account_connection.md`：补充 Microsoft Graph 静态别名读取与降级边界。
- `docs/blueprint/conventions.md`：记录 IMAP 报头抓取字段与收件别名提取防污染约束。
