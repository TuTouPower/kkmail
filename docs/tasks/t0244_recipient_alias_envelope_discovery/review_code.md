# Task review t0244（reviewer_focus: 代码）

- task：`t0244_recipient_alias_envelope_discovery`
- spec：`docs/tasks/t0244_recipient_alias_envelope_discovery/task.md`
- diff_anchor：`2afe15a4ef8f400e55de5a877917f917f8e85280`
- target：`git diff 2afe15a4ef8f400e55de5a877917f917f8e85280`
- round：1
- reviewed_at：2026-12-13T08:04:00+08:00

reviewed_scope: 523b80907c20f0f1

## Findings

### t0244_code_f0001 - Microsoft Graph 默认简化授权链路丢弃 `access_token`，静态别名发现从未执行

- 严重度：important
- 锚点：AC-0004（Microsoft Graph 账号在服务端返回 `proxyAddresses` / `otherMails` 时自动提取 `smtp:` 静态别名并入库）
- 位置：`src/mail_core/api/oauth_routes.py:156-193,274-292`；`src/mail_core/mail/application/accounts.py:252,338-355`；`src/frontend/src/components/settings_account_form.tsx:330`
- 问题：`AccountDialog` 新增 Microsoft Graph 账号的默认 UI 流程（`showMicrosoftSimplified`）调用 `POST /api/accounts/oauth/exchange-redirect-url`（`api_exchange_redirect_url`）。尽管 `exchange_redirect_url_for_tokens`（`src/mail_core/accounts/microsoft_oauth.py:190-195`）已在返回值中附带 `access_token`，但 `api_exchange_redirect_url`（第 286-292 行）调用 `_save_redirect_exchange_account` 时将其丢弃，`_save_redirect_exchange_account`（第 164 行）仅构造 `{"client_id": client_id, "refresh_token": refresh_token}`。随后 `create_account_app` 中的 `_persist_provider_aliases`（`accounts.py:343-345`）因 `credentials.get("access_token")` 为空直接提前返回；若命中已存在账号分支调用 `update_account_app`（`oauth_routes.py:183-190`）甚至完全未触发 `_persist_provider_aliases`。此外常规同步阶段也不再拉取 `/me` 静态别名。导致默认 Microsoft Graph 授权路径下组织账号的 `proxyAddresses` / `otherMails` 静态别名完全不会入库。
- 建议：在 `api_exchange_redirect_url` / `_save_redirect_exchange_account` 中保留并使用 `tokens["access_token"]` 拉取静态别名（于事务锁外调用 `fetch_provider_aliases` 后再入库），确保新建与更新既有账号两条分支均以 `source='provider'` 落库（且失败仍平滑降级）。

### t0244_code_f0002 - 日常增量同步写入新别名未发射 `account.updated` 事件，前端账号缓存长期滞后

- 严重度：important
- 锚点：AC-0001（日常增量同步收到新邮件时，新出现的合法收件别名自动写入账号别名集合并立刻体现在账户列表响应、侧栏局部搜索与设置页账号筛选中）
- 位置：`src/mail_core/sync/metadata.py:244-282`；`src/mail_core/mail/storage/account_aliases.py:40-73`；`src/frontend/src/hooks/useMailCoreRealtime.ts:83-100`；`src/frontend/src/api/queries.ts:64-75`
- 问题：日常增量同步（`apply_delta_page` → `upsert_messages` → `_sync_recipient_aliases`）写入新别名行后，仅发射 `sync.progress`、`message.upserted` 与 `folder.stats_updated`，从未发射 `OutboxEventType.ACCOUNT_UPDATED`。而前端 `useMailCoreRealtime.ts:85-100` 仅在 `account.updated` 与 `client.resync_hint` 时才失效 `queryKeys.accounts`（`message.upserted`、`folder.stats_updated` 与 `sync.completed` 均不刷新 `accounts`），且 `queryClient` 配置了 `staleTime = 5 * 60_000` 与 `refetchOnWindowFocus: false`（`queries.ts:64-72`）。因此在已打开的浏览器会话中，增量同步发现新别名并推送新邮件入收件箱后，侧栏局部账号搜索与设置页账号筛选仍停留在旧缓存、无法即时命中新别名。
- 建议：让 `upsert_account_aliases` 返回实际新增的别名集合（区分新插入与仅刷新 `last_seen_at`）；在 `_sync_recipient_aliases` 确实新增至少一条别名时 `emit_event(session, OutboxEventType.ACCOUNT_UPDATED.value, account_id=account_id, ...)`（`add_account_alias_app` / `delete_account_alias_app` 亦可同步发射以支持多标签页实时刷新）。

### t0244_code_f0003 - `upsert_account_aliases` 存在并发唯一键竞态，且 `delete_account_alias` 无法删除历史未清洗别名

- 严重度：important
- 锚点：行为缺陷（并发写入 `account_aliases` 触发 `UniqueViolation` 500/同步中断；历史未清洗别名展示却无法删除并返回 404）
- 位置：`src/mail_core/mail/storage/account_aliases.py:40-93`；`src/mail_core/api/accounts.py:346-358`
- 问题：
    1. `upsert_account_aliases`（`account_aliases.py:52-72`）采用先 `SELECT` 全表到内存字典再 `session.add(...)` 的非原子逻辑，未用 PostgreSQL `ON CONFLICT (account_id, alias_email) DO UPDATE` 也未处理 `IntegrityError`。由于 `POST /api/accounts/{account_id}/aliases` 不持同步租约且可与后台增量/基线同步或并发请求同时写入，PostgreSQL `READ COMMITTED` 下并发插入同一 `(account_id, alias_email)` 会触发 `uq_account_aliases_account_email` 唯一键冲突，导致同步批次异常回滚或接口返回 HTTP 500。
    2. `delete_account_alias`（`account_aliases.py:83-88`）使用 `func.lower(AccountAlias.alias_email) == cleaned` 匹配。对由 `20261212_0002` 迁移从旧 `accounts.recipient_addresses` 保留下来的带尖括号或显示名残留行（如 `<alias@custom.example>`），`list_account_aliases` 在读侧会清洗为 `alias@custom.example` 并呈现于设置页，但用户点击删除时 `func.lower(alias_email) == "alias@custom.example"` 匹配不到该行，导致返回 `404 alias not found`（且重复发现写入小写新行后，删新行仍会从旧行复现）。
- 建议：`upsert_account_aliases` 改用 `sqlalchemy.dialects.postgresql.insert(AccountAlias).on_conflict_do_update(...)` 原子幂等写入；`delete_account_alias` 对该账号行在 Python 侧按 `normalize_addr_spec(row.alias_email) == cleaned` 匹配删除所有等价形态历史行。

### t0244_code_f0004 - `_clean_addr_spec` 放行控制字符与 `\ufffd`，且含 `/` 的合法别名在 `DELETE` 路由永久 404

- 严重度：important
- 锚点：行为缺陷（`\x00` 引发 PostgreSQL 500、损坏 `To:` 头 `\ufffd` 被持久化入库、已入库含 `/` 别名无法删除）
- 位置：`src/mail_core/mail/domain/recipient_aliases.py:13-28`；`src/mail_core/providers/imap.py:615-622`；`src/mail_core/api/accounts.py:361-373`
- 问题：
    1. `_clean_addr_spec` 仅检查 `ch.isspace()` 与 `<>()[]\\",:;`，未拦截 ASCII 控制字符（`\x00`–`\x1f`、`\x7f`）、Unicode 替换符 `\ufffd` 以及域名段中的 `/` 等非法主机名字符（同时 `imap.py:615-622` 的 `to_addresses`/`cc_addresses` 未像第 631 行 `_envelope_addrs` 那样过滤 `\ufffd`）。实测 `normalize_addr_spec('a\x00b@example.com')` 返回 `'a\x00b@example.com'`（入库 PostgreSQL 触发 `DataError` 500），`normalize_addr_spec('\ufffd@example.com')` 返回 `'@example.com'`（含 `\ufffd` 的坏字节 `To:` 头会被当成别名持久化），`normalize_addr_spec('a@b/c.com')` 亦被放行。
    2. `_clean_addr_spec` 放行 local-part 含 `/` 的邮箱（`normalize_addr_spec('a/b@example.com') == 'a/b@example.com'`），`POST /api/accounts/{id}/aliases` 与入站同步均可将其持久化；但删除路由声明为 `@router.delete("/api/accounts/{account_id}/aliases/{alias}")`（未用 `:path`），实测调用前端发出的 `DELETE /api/accounts/.../aliases/a%2Fb%40example.com` 被 Starlette 路由直接拒绝为 `404 {"detail":"Not Found"}`，导致此类已入库别名无法被删除。
- 建议：在 `_clean_addr_spec` 中拒绝控制字符（`ord(ch) < 32 or ord(ch) == 127`）、`\ufffd` 以及域名段内的 `/`/`?`/`#` 等非法字符；同时将删除接口改为 `{alias:path}`（或通过 query/request body 传参），确保含合法 `/` local-part 的别名也可被删除。

### t0244_code_f0005 - `create_account_app` 与 `consume_oauth_flow_for_reauthorize` 在持有全局 DB 咨询锁与账户行锁期间同步发起外网 HTTP 请求

- 严重度：important
- 锚点：行为缺陷（持有 `SIDEBAR_LAYOUT_LOCK_ID` 事务级咨询锁与 `Account FOR UPDATE` 行锁期间执行可达分钟级重试的外网 HTTP I/O）
- 位置：`src/mail_core/mail/application/accounts.py:234-252,284-308`；`src/mail_core/accounts/oauth_flow.py:455-471,864-877`；`src/mail_core/accounts/microsoft_oauth.py:24-45`
- 问题：在 `create_account_app` 获取全局 `pg_advisory_xact_lock(SIDEBAR_LAYOUT_LOCK_ID)`（第 234 行）后第 252 行调用 `_persist_provider_aliases`，以及 `update_account_app` 获取全局咨询锁与 `Account FOR UPDATE` 行锁（第 284、297 行）后在 `consume_oauth_flow_for_reauthorize`（`oauth_flow.py:864-877`）内同步调用 `fetch_provider_aliases`。`fetch_provider_aliases` 调用 `_call_profile_endpoint` → `urllib_json_request`（默认 60s 超时且 503/504/传输错误重试 3 次）。当 Graph `/me` 抖动或超时时，数据库事务会长时间阻塞全实例所有账户增改、分组操作、侧栏布局保存及令牌轮换；且 `_call_profile_endpoint` 未透传账户 `outbound_proxy` / `proxy_mode` 配置。
- 建议：将 `fetch_provider_aliases`（建议短超时、不阻塞重试）前移至获取数据库锁之前（如 OAuth 回调/轮询验签阶段 `stage_verified_response` / `exchange_code` / `exchange_redirect_url_for_tokens`，或在进入 `_run_in_session` 与锁之前）执行，事务锁内仅写入已取回的静态别名列表。

### t0244_code_f0006 - `consume_oauth_flow_for_reauthorize` 与 `_parse_message_meta_from_fetch` 圈复杂度超阈值（≥ 15）且本 task 继续增加分支

- 严重度：minor
- 锚点：代码质量（圈复杂度标准：函数 CC ≥ 15 且本 task 新增分支/嵌套）
- 位置：`src/mail_core/accounts/oauth_flow.py:746-887`；`src/mail_core/providers/imap.py:591-673`
- 问题：`consume_oauth_flow_for_reauthorize`（AST 非布尔分支 24 / 含布尔 52）在本 task 第 864–877 行内联增加 `if provider_profile == "microsoft"`、`try/except` 与 `if aliases` 分支；`_parse_message_meta_from_fetch`（AST 非布尔分支 21 / 含布尔 29）在本 task 第 624–635 行内联嵌套定义 `_envelope_addrs()` 并新增多层循环与异常分支，进一步放大了高复杂度函数体。
- 建议：将 `_envelope_addrs(headers)` 抽为 `imap.py` 模块级纯函数，并将 Graph 静态别名拉取从 `consume_oauth_flow_for_reauthorize` 移出至锁外辅助函数。

## 结论

- 本轮新发现：6 条（`important` 5 条，`minor` 1 条）。
- 未进表的提示：
    - **7 视角正交扫描确认**：安全（路由均受 `require_auth` 保护，未向日志或响应泄露凭据或未脱敏报头原文）、正确性（命中 `f0001`–`f0005`）、契约/类型/Breaking（`export_openapi.py --check` 与 `openapi:check` 零漂移，新增端点与既有响应兼容）、性能/资源（`f0005` 锁内外网 IO 已入表；`list_accounts_app` 沿用既有每账号查询 `account_aliases`，未新增 N+1 回归）、架构/可维护性（`f0006` 已入表；`sync/metadata.py` 单一提取入口无重复路径；`message_search.to_text` 未受影响）、健壮性/可观测（`f0002`–`f0004` 已入表）、文档/规格一致性（`docs/specs/account_connection.md` 声称创建与重新授权两条路径均执行静态别名读取，与 `f0001` 缺口一并修正）。
    - **文件膨胀提示（仅列触及且净增行数的非生成源码）**：`src/mail_core/providers/imap.py`（1674 行，净增 14 行，≥ 800 阈值）、`src/mail_core/accounts/oauth_flow.py`（887 行，净增 14 行，≥ 800 阈值）、`src/frontend/src/design-system/components.css`（1933 行，净增 3 行，≥ 800 阈值）、`src/mail_core/api/accounts.py`（514 行，净增 36 行，≥ 400 阈值）、`src/frontend/src/components/settings_account_form.tsx`（509 行，净增 48 行，≥ 400 阈值）、`src/mail_core/mail/application/accounts.py`（496 行，净增 48 行，≥ 400 阈值）、`src/mail_core/accounts/microsoft_oauth.py`（427 行，净增 34 行，≥ 400 阈值）；生成物 `schemas/openapi.json` 与 `src/frontend/src/api/generated/schema.ts` 按规则排除。
    - **圈复杂度提示（10 ≤ CC < 15 或仅布尔展开达标）**：`src/mail_core/mail/domain/recipient_aliases.py:84` `extract_message_aliases`（AST 非布尔 12 / 含布尔 14）、`extract_provider_aliases`（非布尔 12 / 含布尔 15）、`_clean_addr_spec`（非布尔 9 / 含布尔 17）、`src/mail_core/sync/metadata.py:244` `_sync_recipient_aliases`（非布尔 8 / 含布尔 10）、`src/mail_core/providers/parsing/graph_delta.py:23` `_meta_from_graph`（非布尔 9 / 含布尔 25）。
    - **未尽事项说明**：`npm --prefix src/frontend run test:e2e` 因本地环境 `http://localhost:4173` 端口已被占用未能重跑黑盒 E2E；`test_t0244` 全套 22 项真实 PG + Dovecot 测试、`pytest .repo_template/tests -q -m contract`（416 passed, 1 skipped）、`npm --prefix src/frontend test`（62 文件 702 passed + `openapi:check` + `css:check`）、`tsc -b`、`oxlint --deny-warnings`、`check_dep_locks.py --check` 与 `check_doc_sensitive.py` 均由 reviewer 独立复跑通过。
- 总体判断：存在 5 条阻塞级 `important` 缺陷（Graph 简化授权丢弃 `access_token` 致静态别名不入库、增量发现新别名未发射 `account.updated` 致前端缓存滞后、并发 upsert 唯一键竞态与历史别名删除 404、`DELETE` 含 `/` 别名 404 与 `\x00`/`\ufffd` 校验漏洞、持 DB 全局咨询锁发同步 HTTP 请求），且 AC-0001 与 AC-0004 打勾不成立，判定 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`sync/metadata.py:244-282` 与 `account_aliases.py:40-73` 在增量同步写入新别名后未发射 `OutboxEventType.ACCOUNT_UPDATED`，而 `useMailCoreRealtime.ts:83-100` 仅在收到 `account.updated`/`client.resync_hint` 时失效 `staleTime=5min` 的 `queryKeys.accounts`，导致浏览器会话内侧栏局部搜索与设置页账号筛选无法立刻命中新别名（见 `t0244_code_f0002`）。
- AC-0002：TICK-VALID，re_verified。核查 `imap.py:591-673,1092-1097` 与 `recipient_aliases.py:84-125` 并在真实 PostgreSQL + Dovecot 环境复跑 `scripts/run-mail-core-tests.sh run -k "test_t0244" --no-cov`（22 passed），确认 `Delivered-To`、`X-Original-To`、`Envelope-To`、`X-Forwarded-To` 均完整提取并入库。
- AC-0003：TICK-VALID，re_verified。核查 `sync/metadata.py:256`、`recipient_aliases.py:99-125`、`account_aliases.py:23-73` 并复跑 `test_t0244` 22 项测试，确认 `sent`/`drafts` 目录与大群发外部地址被隔离且常规持久化输出为小写纯 `addr-spec` 并排除主邮箱（`\x00`/`\ufffd` 异常字符校验缺口已单列为 `t0244_code_f0004`）。
- AC-0004：TICK-VOID，re_verified。核查 `api/oauth_routes.py:156-193,274-292` 与 `mail/application/accounts.py:252,338-355`，默认 Microsoft 简化授权路径 `POST /api/accounts/oauth/exchange-redirect-url` 丢弃了 `tokens["access_token"]`，导致 `_persist_provider_aliases` 始终跳过且更新分支未调用，静态别名未入库（见 `t0244_code_f0001`）。
- AC-0005：TICK-VALID，re_verified。核查 `api/accounts.py:342-373`、`settings_account_form.tsx:97-134,493-501`，复跑 `export_openapi.py --check`、`npm --prefix src/frontend run openapi:check`、`settings_account_alias.test.tsx` 与 `test_manual_alias_api_crud_and_resurrection` 均通过（并发竞态、历史行与含 `/` 别名边界缺陷见 `t0244_code_f0003`/`t0244_code_f0004`）。
- AC-0006：TICK-VALID，trust_prior。reviewer 独立复跑通过 `test_t0244` 真实 PG+Dovecot 22 项、前端 `vitest` 702 项、`tsc -b`、`oxlint`、`openapi:check`、`css:check` 与模板契约 416 项；全量 2213 项 PG 测试依赖 `.scratch/test_runs/825630f66af44a4bb0af852ecf1824a6/test_summary.json`，`blackbox_verify` 因本地 `4173` 端口被占未独立复跑，暂信实施侧记录。

coverage = 5 / 6

verdict: FAIL

## Round 2 (2026-12-13T09:06:47+08:00)

- task：`t0244_recipient_alias_envelope_discovery`
- spec：`docs/tasks/t0244_recipient_alias_envelope_discovery/task.md`
- diff_anchor：`2afe15a4ef8f400e55de5a877917f917f8e85280`
- target：`git diff 2afe15a4ef8f400e55de5a877917f917f8e85280`
- round：2
- reviewed_at：2026-12-13T09:06:47+08:00

reviewed_scope: 9e174dd733bb5c07

## Findings

### t0244_code_f0007 - 部分新增或扩分支函数的布尔展开圈复杂度达阈值（≥ 15）

- 严重度：minor
- 锚点：代码质量（圈复杂度标准：含短路布尔分支计数 ≥ 15 且本 task 新增/新建分支）
- 位置：`src/mail_core/accounts/oauth_flow.py:685`（`consume_oauth_flow_for_create`）；`src/mail_core/mail/application/accounts.py:272`（`update_account_app`）；`src/mail_core/mail/domain/recipient_aliases.py:13,132`（`_clean_addr_spec`、`extract_provider_aliases`）
- 问题：按 AST 含短路布尔运算符计数，`consume_oauth_flow_for_create`（含布尔 28 / 非布尔 14，新增 `collected_aliases` 收集分支）、`update_account_app`（含布尔 21 / 非布尔 13，新增 `prefetched_aliases` 三元分支与保存分支）、`_clean_addr_spec`（含布尔 22 / 非布尔 11，由多组扁平 `or` 校验组成）与 `extract_provider_aliases`（含布尔 15 / 非布尔 12）达到或超过 15；其中前两者亦涉及多条件入口编排，后续维护成本略高，但均无逻辑或状态缺陷。
- 建议：将 `update_account_app` 的 `prefetched_aliases` 解析提取为独立 helper，后续如需扩展规则时再行拆分校验表。

## 结论

- 前轮 finding 复核：
    - `t0244_code_f0001`：**已消除**。`src/mail_core/accounts/microsoft_oauth.py:190-200` 在 `exchange_redirect_url_for_tokens` 中已调用 `fetch_provider_aliases` 并返回 `provider_aliases`；`src/mail_core/api/oauth_routes.py:156-196,289-296` 与 `src/mail_core/mail/application/accounts.py:226-265,284-346` 已打通简化授权的新建与已有账号更新两条路径并落库 `source='provider'`。
    - `t0244_code_f0002`：**已消除**。`src/mail_core/mail/storage/account_aliases.py:48-87` 通过 `RETURNING AccountAlias.alias_email, (xmax = 0)` 返回仅包含新插入行的 `AliasUpsertResult.inserted`；`src/mail_core/sync/metadata.py:279-289`（及 `accounts.py:402-462`、`oauth_flow.py:786-792`）在确实新增或删除别名时发射 `OutboxEventType.ACCOUNT_UPDATED`，驱动 `useMailCoreRealtime.ts:91-93` 即时刷新 `queryKeys.accounts`。
    - `t0244_code_f0003`：**已消除**。`src/mail_core/mail/storage/account_aliases.py:60-87` 改用 PostgreSQL `pg_insert(AccountAlias).on_conflict_do_update(constraint="uq_account_aliases_account_email", set_={"last_seen_at": now})` 实现原子幂等写入；第 90-105 行 `delete_account_alias` 改用 `normalize_addr_spec(row.alias_email) == cleaned` 匹配该账号全部等价历史行一并删除。
    - `t0244_code_f0004`：**已消除**。`src/mail_core/mail/domain/recipient_aliases.py:13-35` 已拒绝 ASCII 控制字符（`ord(ch) < 32` / `127`）、`\ufffd` 及域名内 `/`/`?`/`#`；`src/mail_core/providers/imap.py:599-605` 的 `_extract_header_addresses` 已同步过滤 `"\ufffd" not in a`；`src/mail_core/api/accounts.py:361` 已改为 `{alias:path}` 且 `delete_account_alias_app`（`accounts.py:444-464`）对非法输入统一返回 422（`TestClient` 实测 `a%2Fb%40example.com` 与 `a/b@example.com` 均正常进入路由）。
    - `t0244_code_f0005`：**已消除**。Graph `/me` 静态别名读取已全部前移至事务与数据库锁外（`microsoft_oauth.py:190-200,420-431` 与 `accounts.py:230-238,290-298,365-383`），并经 `oauth_flow.py:474-494` 的 `_call_optional_profile_endpoint` 使用 `timeout=8.0`、`connect_timeout=5.0`、`max_retries=0`（`providers/oauth.py:640`），DB 咨询锁与行锁内仅执行持久化写入。
    - `t0244_code_f0006`：**已消除**。`imap.py:599-648` 抽出了 `_extract_header_addresses` 与 `_extract_envelope_addresses` 模块函数，`_parse_message_meta_from_fetch` 复杂度降至非布尔 10 / 含布尔 13；`oauth_flow.py:774-792,911-914` 抽出了 `_persist_flow_aliases`，`consume_oauth_flow_for_reauthorize` 不再新增内联 HTTP 分支。
- 本轮新发现：1 条（`minor` 1 条，`t0244_code_f0007`；无 `critical` / `important`）。
- 未进表的提示：
    - **7 视角正交扫描确认**：安全（所有路由受 `require_auth` 保护，控制字符与 `\ufffd` 拦截完备，无凭据或未脱敏报头泄漏）、正确性（`f0001`–`f0005` 全部闭环，未发现新逻辑/并发缺陷）、契约/类型/Breaking（`export_openapi.py --check` 与 `openapi:check` 零漂移，`{alias:path}` 与原 OpenAPI 契约完全一致）、性能/资源（锁外短超时零重试请求，`ON CONFLICT` 单语句批量 upsert）、架构/可维护性（`f0007` 非阻断 `minor`）、健壮性/可观测（新增/删除/增量发现均按需发射 `account.updated`）、文档/规格一致性（`docs/specs/`、`docs/blueprint/conventions.md` 与 `check_doc_sensitive.py` 一致通过）。
    - **文件膨胀提示（触及且净增行数的非生成源码/测试）**：`src/mail_core/providers/imap.py`（1685 行，净增 25 行，≥ 800 阈值）、`src/mail_core/accounts/oauth_flow.py`（924 行，净增 51 行，≥ 800 阈值）、`src/frontend/src/design-system/components.css`（1933 行，净增 3 行，≥ 800 阈值）、`src/mail_core/providers/oauth.py`（705 行，净增 0 行，仅改参数签名未净增）、`src/mail_core/mail/application/accounts.py`（572 行，净增 124 行，≥ 400 阈值）、`src/mail_core/api/accounts.py`（514 行，净增 36 行，≥ 400 阈值）、`src/frontend/src/components/settings_account_form.tsx`（509 行，净增 48 行，≥ 400 阈值）、`src/mail_core/accounts/microsoft_oauth.py`（439 行，净增 46 行，≥ 400 阈值）、`src/mail_core/sync/metadata.py`（406 行，净增 13 行，≥ 400 阈值）、`tests/mail_core/test_t0244_recipient_aliases_pg.py`（721 行，新建 ≥ 600 测试文件阈值）；生成物 `schemas/openapi.json` 与 `src/frontend/src/api/generated/schema.ts` 按规则排除。
    - **圈复杂度提示（10 ≤ CC < 15）**：`src/mail_core/mail/domain/recipient_aliases.py:50,89` `parse_address_list`（含布尔 10 / 非布尔 7）与 `extract_message_aliases`（含布尔 14 / 非布尔 12）；`src/mail_core/providers/imap.py:622` `_parse_message_meta_from_fetch`（含布尔 13 / 非布尔 10）；`src/mail_core/sync/metadata.py:244` `_sync_recipient_aliases`（含布尔 11 / 非布尔 9）。
    - **复验方式与协同约束说明**：为避免与并行 Test Reviewer 争抢 Docker PostgreSQL 与 4173 端口，本轮未并发重跑 `scripts/run-mail-core-tests.sh` 与 `npm run test:e2e`，改为直接核验最新全量 run `.scratch/test_runs/78f4897960844712979515c9ec998187/`（`test_summary.json` 2216 passed / 0 failed / 1 `/dev/shm` skipped，`junit.xml` mtime `2026-12-13 08:57:08+08:00` 晚于全部 `src/` 与 `tests/` 文件修改时间，含 62 条 `t0244`/`redirect_exchange` 用例全部通过）并由 reviewer 独立运行无外设单测与前端全量构建/检查。
- 总体判断：Round 1 全部 5 条 `important` 与 1 条 `minor` 均已在当前代码中彻底消除且未引入阻塞回归，仅余 1 条非阻断 `minor`（`t0244_code_f0007`），全部 6 条 AC 均成立，判定 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `sync/metadata.py:244-289`、`account_aliases.py:48-87` 与 `useMailCoreRealtime.ts:91-93`，增量写入新别名时发射 `account.updated` 失效 `queryKeys.accounts`；复跑前端 `vitest`（含 `settings_account_alias.test.tsx`，62 文件 702 passed）并核验最新 PG+Dovecot 运行 `.scratch/test_runs/78f4897960844712979515c9ec998187/junit.xml`（mtime 晚于全部源码）通过 `test_delta_new_alias_emits_account_updated_updates_dto_and_refreshes_last_seen` 与 `test_dovecot_envelope_baseline_delta_and_sent_isolation`。
- AC-0002：TICK-VALID，re_verified。核查 `imap.py:591-675,1101-1105` 与 `recipient_aliases.py:89-129`，复跑 `test_t0244_recipient_aliases_unit.py` 全过并核验 `78f4897960844712979515c9ec998187/junit.xml` 通过真实 Dovecot 信封头测试，确认 `Delivered-To`、`X-Original-To`、`Envelope-To`、`X-Forwarded-To` 完整提取入库。
- AC-0003：TICK-VALID，re_verified。核查 `sync/metadata.py:256`、`recipient_aliases.py:13-35,104-129` 与 `imap.py:599-605`，实测拒绝 `\x00`/`\ufffd`/域内 `/` 并过滤 `To`/`Cc` 坏字节，复跑 `test_t0244_recipient_aliases_unit.py` 并核验 `78f4897960844712979515c9ec998187/junit.xml` 通过 `sent`/`drafts` 隔离与大群发去噪测试。
- AC-0004：TICK-VALID，re_verified。核查 `microsoft_oauth.py:18-51,190-200,420-431`、`oauth_routes.py:156-196,289-296`、`oauth_flow.py:474-494,762-792,911-914` 与 `mail/application/accounts.py:226-346,365-414`，复跑 `test_microsoft_redirect_exchange.py` 与 `test_t0244_recipient_aliases_unit.py`（unit 51 passed, 1 skipped）并核验 `78f4897960844712979515c9ec998187/junit.xml` 通过 `test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases`。
- AC-0005：TICK-VALID，re_verified。核查 `api/accounts.py:342-373`、`mail/application/accounts.py:417-464`、`account_aliases.py:90-105` 与 `settings_account_form.tsx:97-134,493-501`，使用 `TestClient(app)` 实测 `a%2Fb%40example.com` 与 `a/b@example.com` 删除路由均正常命中，复跑 `export_openapi.py --check`、`openapi:check`、`vitest`（含 `settings_account_alias.test.tsx`）全过。
- AC-0006：TICK-VALID，trust_prior。reviewer 独立复跑通过 `test_t0244_recipient_aliases_unit.py` + `test_microsoft_redirect_exchange.py`（51 passed, 1 skipped）、前端 `npm test`（62 文件 702 passed + `openapi:check` + `css:check`）、`tsc -b`、`oxlint --deny-warnings`、`export_openapi.py --check` 与 `check_doc_sensitive.py`；全量 2216 项 PG + Dovecot 套件依据 `.scratch/test_runs/78f4897960844712979515c9ec998187/test_summary.json`（mtime 晚于全部源码），`blackbox_verify` E2E 因协同约束未并发重跑，暂信最新交付记录。

coverage = 5 / 6

verdict: PASS
