---
tid: "t0244"
slug: "recipient_alias_envelope_discovery"
title: "重构账号收件别名自动发现（投递信封头、全量与增量统一、去噪与管理）"
kind: "entry"
created_at: "2026-12-12T21:32:24+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0244_recipient_alias_envelope_discovery"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2afe15a4ef8f400e55de5a877917f917f8e85280"
spec_source_sha: "2afe15a4ef8f400e55de5a877917f917f8e85280"
depends_on: "t0243"
conflicts_with: "t0245"
spec: "account_connection,mail_account_navigation_and_read_state"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- Step 0 spike（s0001/d0004）：Microsoft Learn 确认 `/me` 默认属性集不含 `proxyAddresses`/`otherMails`，`proxyAddresses` 仅 `$select` 返回（`SMTP:` 主、`smtp:` 次），`otherMails` 需 `User-Mail.ReadWrite.All`；个人账号实测（Learn Q&A 2024-09/10、StackOverflow 54106149）为 HTTP 200 静默省略，非 400。结论落实现约束：基础核验 `$select=id,mail` 不变，扩展字段独立可选全吞降级；task.md 未知契约条目已改写为结论+验证方式，`preflight --require-verified` PASS 后实施。实验记录 `.scratch/t0244_graph_spike.md`（不入库）。
- 已拍板决策（用户闸门）：删除别名直接删行、可复活，不建忽略名单/墓碑；手动新增 `source='manual'`。
- 统一提取收口在 `sync/metadata.upsert_messages`（基线 apply_metadata_page、delta、label 回填三路径共用），删除 apply_metadata_page 内旧无过滤提取块；纯逻辑 `mail/domain/recipient_aliases.py`：信封头优先、≤3 时合法 To 补充、无信封头 ≤3 全采纳、大群发仅同域名或 Gmail 点号/+tag 等价（Gmail 域不全放行）、自发无信封头跳过、sent/drafts 跳过、清洗排除主邮箱。目录 role 以现行 `Folder.role` 字符串 `sent`/`drafts` 为准核对。
- IMAP FETCH 新增 DELIVERED-TO/X-ORIGINAL-TO/ENVELOPE-TO/X-FORWARDED-TO 并移除 IN-REPLY-TO/REFERENCES（dataclass 字段保留兼容、值置 None）；信封头逐头容错（坏字节地址过滤），透传 `delivered_to_addresses`；Graph 入站同字段透传。
- Graph 静态别名：`fetch_provider_aliases` 独立可选短超时读取（锁外预取，失败全吞）；OAuth 回调/重授权、简化重定向授权及手动 Graph 凭据创建/更新均落 `source='provider'`。
- API/前端：POST `/api/accounts/{id}/aliases` 与 DELETE `/api/accounts/{id}/aliases/{alias:path}` 返回更新后 AccountDTO（422 校验/重复幂等/404），增量发现新别名与手动 CRUD 均发射 `ACCOUNT_UPDATED` SSE 事件触发前端刷新；DTO 读侧清洗去重；设置页编辑账户新增别名列表+手动增删并失效 accounts 查询；侧栏/设置页既有别名搜索逻辑不变、靠 DTO 新数据生效。OpenAPI 与 schema.ts 已再生并通过 openapi:check。未改表结构、未改 message_search.to_text、未碰 compose。
- 验证（Round 1 修复后全量复跑）：全量后端 PG+Dovecot 门禁（`.scratch/test_runs/78f4897960844712979515c9ec998187`，总覆盖率 85%）2216 passed / 0 failed / 1 skipped（`/dev/shm not writable`）；定向 PG+Dovecot 97 passed；单元测试 95 passed / 8 DB-skipped；模板契约 416 passed / 1 skipped；前端 `npm test` 62 文件 702 passed + `tsc -b` + `vite build` + `oxlint` + `openapi:check` + `css:check` 全过；`export_openapi.py --check` / `check_dep_locks.py --check` / `check_doc_sensitive.py` 全过；Playwright stubApi E2E 33/33 passed；全栈真实 PG+Worker E2E 8/8 passed。已由 antigravity（`owner_id=ag-fb0a1450e187`）完成 Round 1 缺陷修复并提交 Round 2 双轴重审。
- 实施笔记范围外事项：无（全量结果若出范围失败按门禁规则另记）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T08:03:34+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0244_code_f0001|important|已修|Graph 简化授权 `exchange_redirect_url_for_tokens` 锁外预读并透传 `provider_aliases`，`_save_redirect_exchange_account` 向创建与更新双分支传入并调用 `_save_provider_aliases` 入库（更新路径同步发射 `account.updated`）。|`src/mail_core/accounts/microsoft_oauth.py:191-200`; `src/mail_core/api/oauth_routes.py:163-193,295`; `src/mail_core/mail/application/accounts.py:226-265,284-346`|
|t0244_code_f0002|important|已修|增量/基线同步仅在 `upsert_account_aliases` 实际新插入别名时发射 `OutboxEventType.ACCOUNT_UPDATED`（含 `payload.aliases_added`）；手动新增与删除别名亦发射 `ACCOUNT_UPDATED`，驱动前端 SSE 失效 `queryKeys.accounts`。|`src/mail_core/sync/metadata.py:280-289`; `src/mail_core/mail/application/accounts.py:430-462`|
|t0244_code_f0003|important|已修|以 PostgreSQL `INSERT ... ON CONFLICT DO UPDATE ... RETURNING xmax = 0` 替代“先查后插”原子完成 upsert 并返回精确 `inserted` 列表；`delete_account_alias` 改为匹配归一化 `alias_email` 直接清理（兼容历史未归一化脏行）。|`src/mail_core/mail/storage/account_aliases.py:48-105`|
|t0244_code_f0004|important|已修|删除路由改为 `{alias:path}` 支持本地部含 `/` 的合法别名；`_clean_addr_spec` 拒绝 ASCII 控制符（`<32`/`127`）、`\ufffd` 与域名 `/?#`；`imap.py` 提取 To/Cc/信封头时统一剔除 `\ufffd`。|`src/mail_core/api/accounts.py:361-373`; `src/mail_core/mail/domain/recipient_aliases.py:17-29`; `src/mail_core/providers/imap.py:599-619`|
|t0244_code_f0005|important|已修|在获取 `SIDEBAR_LAYOUT_LOCK_ID` 与 `Account FOR UPDATE` 锁前（`stage_verified_response`、`exchange_redirect_url_for_tokens` 与 `_prefetch_provider_aliases`）通过 `_call_optional_profile_endpoint`（`timeout=8.0, connect_timeout=5.0, max_retries=0`）预读静态别名，锁内仅写回结果。|`src/mail_core/accounts/oauth_flow.py:474-494,762-765,911-914`; `src/mail_core/accounts/microsoft_oauth.py:191-200,420-424`; `src/mail_core/providers/oauth.py:640,659`; `src/mail_core/mail/application/accounts.py:230-265,290-346,365-415`|
|t0244_code_f0006|minor|已修|将 IMAP 信封头/地址解析提取为模块级纯函数使 `_parse_message_meta_from_fetch` 降至 CC=13；将流别名持久化抽离为 `_persist_flow_aliases` 且移除 `consume_oauth_flow_for_reauthorize` 内联条件分支与 HTTP 调用。|`src/mail_core/providers/imap.py:591-670`; `src/mail_core/accounts/oauth_flow.py:774-792,911-914`|
|t0244_test_f0001|important|已修|移除私有助手直调与对被测函数 `fetch_provider_aliases` 的 monkeypatch，改为通过 `oauth_flow.set_oauth_http_hooks` 经真实 HTTP 路由验证 OAuth 创建/重授权（含 `pg_locks` 咨询锁未持有断言与个人号 400 降级）及简化授权创建/更新，并补充真实 `GraphProvider` 入站 metadata/delta 同步写入 PG 用例。|`tests/mail_core/test_t0244_recipient_aliases_pg.py:429-717`; `tests/mail_core/test_t0244_recipient_aliases_unit.py:134-165`; `tests/mail_core/test_microsoft_redirect_exchange.py:211-235`|
|t0244_test_f0002|important|已修|在 `settings_account_alias.test.tsx` 与 `recipient_alias.spec.ts` 中改为渲染/操作设置页与侧栏全流程，校验空白提交、`422`、Enter 提交、关窗触发 `queryKeys.accounts` 刷新后设置页账户检索与侧栏账号列表检索实时命中新增别名且剔除已删别名。|`src/frontend/src/components/settings_account_alias.test.tsx:29-169`; `tests/e2e/recipient_alias.spec.ts:4-96`|
|t0244_test_f0003|minor|已修|Dovecot 实测改为先完成 `sync_folder_metadata` 基线再 `APPEND` 新邮件走真实 `ImapProvider.delta_changes` + `sync_folder_delta`，补齐 `Envelope-To`/`X-Forwarded-To`/空 `To:`/10 人外域群发与 `finally` 变量初始化；PG 增量用例补充 `ACCOUNT_UPDATED`、`GET /api/accounts` DTO、`last_seen_at` 重放刷新及 `sent`/`drafts` delta 隔离断言。|`tests/mail_core/test_t0244_imap_envelope_live.py:1-190`; `tests/mail_core/test_t0244_recipient_aliases_pg.py:129-302`|

### Round 2 (2026-12-13T09:07:53+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0244_code_f0007|minor|遗留|将部分校验与入口函数布尔展开 CC≥15 的拆分留待后续纯重构清理，不阻塞本轮|t0249|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足（Round 1 FAIL 后全部 AC 撤勾，修复并全量复跑通过后重新逐条打勾 AC-0001～AC-0006；Round 2 双轴 PASS）
- 测试：全量后端 PG+Dovecot 门禁 `.scratch/test_runs/78f4897960844712979515c9ec998187`（2217 collected / 2216 passed / 0 failed / 1 `/dev/shm` skipped，总覆盖率 85%）；定向 PG+Dovecot 97 passed；单元测试 95 passed / 8 DB-skipped；模板契约 `.repo_template/tests -m contract` 416 passed / 1 skipped；前端 `npm test`（62 文件 702 passed + `openapi:check` + `css:check`）、`tsc -b`、`vite build`、`oxlint --deny-warnings`、`export_openapi.py --check`、`check_dep_locks.py --check`、`check_doc_sensitive.py` 全过
- 黑盒：Playwright stubApi E2E `npm run test:e2e` 33 passed（含 `recipient_alias.spec.ts`）；全栈真实 PG+Worker E2E `scripts/run_full_stack_e2e.py` 8 passed
- review：Round 2 双轴 PASS（code/test 均 PASS，`reviewed_scope=9e174dd733bb5c07`，`round=2`）；Round 1 共 9 条 finding（code 5 important + 1 minor、test 2 important + 1 minor）全部已修并在 Round 2 复核消除，Round 2 新增 1 条 minor（`t0244_code_f0007`）已转 `t0249`（`遗留`）
- AC 判定：见 `task.md` 行内打勾（AC-0001～AC-0006 全部已勾）

### 结果摘要

- 完成账号收件别名多通道发现与防污染闭环：IMAP 元数据 FETCH 增补 `DELIVERED-TO` / `X-ORIGINAL-TO` / `ENVELOPE-TO` / `X-FORWARDED-TO` 并以模块级容错解析器提取透传；统一入口 `mail/domain/recipient_aliases.py` 与 `sync/metadata.py` 在全量/增量/标签回填路径严格隔离 `sent`/`drafts`、过滤大群发陌生人与坏字节控制符并原子 `ON CONFLICT` 写入 `account_aliases`（新插入及手动增删均发射 `ACCOUNT_UPDATED` SSE 事件）；Graph 在锁外短超时预读 `/me` 静态别名且降级容错，入站同步接入统一提取器；新增 `POST /api/accounts/{id}/aliases` 与 `DELETE /api/accounts/{id}/aliases/{alias:path}` 及设置页编辑/搜索联动；遗留：`t0249`（`t0244_code_f0007` minor 高圈复杂度函数拆分）。

### 长期文档闭环

- specs_index：`account_connection`、`mail_account_navigation_and_read_state` 已登记 `t0244` 并更新静态/动态别名契约；`docs/blueprint/conventions.md` 已更新 IMAP FETCH 报头与防污染约束；formal spike `s0001`（`status: completed`，`report.md` 采纳结论并关联 `t0244`）与 finding `d0004` 已闭环。
