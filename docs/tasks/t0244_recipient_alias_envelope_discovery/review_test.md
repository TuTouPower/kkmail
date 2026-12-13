# Task review t0244（reviewer_focus: 测试）

- task：`t0244_recipient_alias_envelope_discovery`
- spec：`docs/tasks/t0244_recipient_alias_envelope_discovery/task.md`
- diff_anchor：`2afe15a4ef8f400e55de5a877917f917f8e85280`
- target：`git diff 2afe15a4ef8f400e55de5a877917f917f8e85280`
- round：1
- reviewed_at：2026-12-13T08:03:34+08:00

reviewed_scope: 523b80907c20f0f1

## Findings

### t0244_test_f0001 - Graph 静态别名 PG 测试 mock 掉被测生产函数，且缺失 OAuth 建账/重授权与 Graph 入站同步链路测试

- 严重度：important
- 锚点：AC-0004（及危险模式「mock 误用」：mock 自己的类/模块/被测逻辑本身）
- 位置：`tests/mail_core/test_t0244_recipient_aliases_pg.py:244-260`、`tests/mail_core/test_t0244_recipient_aliases_unit.py:134-153`、`src/mail_core/accounts/oauth_flow.py:864-877`、`src/mail_core/providers/parsing/graph_delta.py:56,83-85`
- 问题：`test_provider_alias_persist_hook_writes_source_provider` 直接导入私有辅助函数 `_persist_provider_aliases`，并用 `monkeypatch.setattr(ms_oauth, "fetch_provider_aliases", lambda token, primary_email=None: ["static@contoso.com"])` 替换掉了被测生产函数 `fetch_provider_aliases` 本身，导致测试既未执行 `fetch_provider_aliases` / `extract_provider_aliases` / `oauth_flow._call_profile_endpoint`，也未经过 `POST /api/accounts`（OAuth 创建）或 `PATCH /api/accounts/{id}`（OAuth 重新授权 `consume_oauth_flow_for_reauthorize`）。核查 `.scratch/test_runs/825630f66af44a4bb0af852ecf1824a6/coverage.json` 证实 `src/mail_core/accounts/oauth_flow.py:873,876-877` 在全量 2213 项后端测试中 0 次执行；单元测试 `test_fetch_provider_aliases_never_raises_on_http_error_or_omission` 仅直接传入 `profile_get` 回调，未接入 `oauth_flow.set_oauth_http_hooks`；既有 `tests/mail_core/test_microsoft_oauth.py` 的 `profile_get` 夹具只返回基础 `{'id': ..., 'mail': ...}`，未覆盖组织号 `proxyAddresses`/`otherMails` 入库（`source='provider'`）与个人号省略字段或 HTTP 400 降级不阻断授权/建账/重授权的端到端行为。此外，`src/mail_core/providers/parsing/graph_delta.py` 本轮新增了 `delivered_to_addresses` 透传，但全库无任何测试经 `GraphProvider` / `parse_graph_delta` / `parse_graph_metadata_page` 验证 Graph 入站同步写入 `account_aliases`。若 OAuth 建账/重授权接线、`oauth_flow._call_profile_endpoint` 传参或 Graph 入站别名提取存在缺陷，当前全部测试仍会假绿通过。
- 建议：移除 `test_provider_alias_persist_hook_writes_source_provider` 中对 `ms_oauth.fetch_provider_aliases` 的 monkeypatch 与对 `_persist_provider_aliases` 的直接调用；在系统边界通过 `oauth_flow.set_oauth_http_hooks(token_post=..., profile_get=...)` 驱动真实 `POST /api/accounts`（`oauth_flow_id`）与 `PATCH /api/accounts/{id}`（`reauthorize`），覆盖组织号 `/me?$select=...` 返回 `proxyAddresses`/`otherMails` 落库 `source='provider'` 与个人号省略字段/返回 HTTP 400 平滑回退且授权成功；并补充 `GraphProvider` / `parse_graph_delta`（及 `parse_graph_metadata_page`）接入 `apply_delta_page` / `apply_metadata_page` 的 PG 集成测试，验证 `toRecipients`/`ccRecipients`/`delivered_to_addresses` 按统一规则写入 `account_aliases`。

### t0244_test_f0002 - 前端组件与 E2E 测试在编辑弹窗内终止，未验证手动增删别名后实时生效于设置页与侧栏账号搜索

- 严重度：important
- 锚点：AC-0005（「删除或新增后实时生效于侧栏与设置页账号搜索」）
- 位置：`tests/e2e/recipient_alias.spec.ts:53-69`、`src/frontend/src/components/settings_account_alias.test.tsx:27-67`
- 问题：`settings_account_alias.test.tsx` 仅孤立渲染 `<AccountDialog />`，只断言弹窗内部 `.settings-alias-list` 本地状态更新，未验证 `queryClient.invalidateQueries({ queryKey: queryKeys.accounts })` 触发账号列表缓存刷新，也未连接 `<SettingsPage />` 或 `<Sidebar />` 搜索。`tests/e2e/recipient_alias.spec.ts` 仅在打开编辑弹窗前搜索一次设置页 `搜索账户`（`shop-alias@` 匹配 1 行，且未断言命中行即 `main@custom.example`），在弹窗内新增 `plus-tag@custom.example` 并删除 `shop-alias@custom.example` 后直接在第 68 行结束测试——既未关闭弹窗复测设置页 `搜索账户`（新别名命中、旧别名消失），也完全未测试侧栏局部账号搜索（分组搜索/总账号搜索）在手动增删后的实时生效；`src/frontend/src/components/Sidebar.test.tsx:311-334` 仅覆盖初始静态 `recipient_addresses`。若 `src/frontend/src/components/settings_account_form.tsx:104` 移除或破坏 `queryClient.invalidateQueries({ queryKey: queryKeys.accounts })` 导致设置页筛选与侧栏搜索持有陈旧别名缓存，当前全部前端单测与 E2E 仍会通过。
- 建议：在 `tests/e2e/recipient_alias.spec.ts` 完成弹窗内增删后关闭编辑弹窗，继续验证设置页 `搜索账户` 输入 `plus-tag@` 命中 `main@custom.example`、输入已删除的 `shop-alias@` 匹配 0 行，并验证侧栏局部账号搜索即时命中 `plus-tag@` 且不再命中 `shop-alias@`；在 `src/frontend/src/components/settings_account_alias.test.tsx`（或 `SettingsModal.test.tsx`）中同步补充对 `queryKeys.accounts` 失效刷新与列表过滤结果的断言。

### t0244_test_f0003 - 真实 Dovecot 测试绕过 `ImapProvider.delta_changes` / `sync_folder_delta` 且未断言增量 DTO 响应与 `last_seen_at` 刷新

- 严重度：minor
- 锚点：AC-0001 / AC-0002 / AC-0003（测试完备性与边界清理）
- 位置：`tests/mail_core/test_t0244_imap_envelope_live.py:118-168`、`tests/mail_core/test_t0244_recipient_aliases_pg.py:105-167`
- 问题：`test_dovecot_envelope_baseline_delta_and_sent_isolation` 预先向 Dovecot 投递基线与增量两封邮件并以单次 `provider.fetch_metadata_page(inbox_remote, {"page_size": 500})` 一并取回后手工拼装 `DeltaPage` 传给 `apply_delta_page`（`tests/mail_core/test_t0244_imap_envelope_live.py:118-143`），绕过了真实增量路径（先完成基线 `sync_folder_metadata`，再投递新邮件并执行 `ImapProvider.delta_changes` / `sync_folder_delta`）；同时实测样本只包含带非空 `To:` 的 `Delivered-To` / `X-Original-To`，未在 Dovecot 实测中覆盖 `Envelope-To`、`X-Forwarded-To`、空 `To:` 头与 10 人外域群发过滤；`finally` 清理段若在 `sent_before` 赋值前失败将抛出 `UnboundLocalError`（`tests/mail_core/test_t0244_imap_envelope_live.py:162`）。此外，`test_delta_new_alias_and_idempotent_last_seen`（`tests/mail_core/test_t0244_recipient_aliases_pg.py:105-145`）未验证增量同步后的 `list_accounts_app()` / `GET /api/accounts` 响应，也未实际读取并断言重放增量时 `AccountAlias.last_seen_at` 更新、`first_seen_at` 不变；`test_sent_and_drafts_folders_never_contribute_aliases`（`tests/mail_core/test_t0244_recipient_aliases_pg.py:148-167`）未覆及 `apply_delta_page` 路径。
- 建议：将 `test_t0244_imap_envelope_live.py` 改为先完成基线同步，再向 Dovecot 投递含 `Envelope-To`/`X-Forwarded-To`/空 `To:` 及多人外域群发样本后执行真实 `ImapProvider.delta_changes` / `sync_folder_delta`，并在 `finally` 前初始化 `sent_before`；在 `test_t0244_recipient_aliases_pg.py` 补测增量后 `GET /api/accounts` 响应、`last_seen_at` 刷新及 `sent`/`drafts` 增量隔离。

## 结论

- 改测方向复核：无（本 task 未修改或删除任何既有测试文件，仅新增 5 个测试文件并在 `src/frontend/scripts/run_e2e.mjs` 默认列表增补 `recipient_alias.spec.ts`）。
- 本轮新发现：3 条（important 2 条，minor 1 条）。
- 未进表的提示：`src/frontend/src/components/settings_account_alias.test.tsx:47-66` 通过 `listed().join(' ').toContain(...)` 断言包含 `'删除'` 按钮文本的整行文本，建议改为精确比对 `.settings-alias-list li span` 文本列表，并补充空白提交提示与 Enter 提交用例；另外 `src/mail_core/sync/metadata.py` 增量写入新别名时未发射 `account.updated` SSE 事件且 `src/frontend/src/hooks/useMailCoreRealtime.ts` 仅在 `account.updated` / `client.resync_hint` 时失效 `queryKeys.accounts`（当前仅在手动同步或重开设置后刷新），后台增量发现新别名无需整页刷新即自动同步至前端搜索的行为亦缺乏端到端验证。
- 总体判断：存在 2 条阻断级 `important` finding（`t0244_test_f0001` 测 Graph 静态别名时 mock 掉被测生产函数且未覆盖 OAuth 建账/重授权与 Graph 入站同步，`t0244_test_f0002` 未验证手动增删别名后设置页与侧栏搜索实时生效），AC-0004 与 AC-0005 判定 `TICK-VOID`，本轮结论为 `FAIL`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。直接核对 `tests/mail_core/test_t0244_recipient_aliases_pg.py` 与 `tests/mail_core/test_t0244_imap_envelope_live.py` 的增量别名断言、`src/frontend/src/components/Sidebar.test.tsx` 与 `tests/e2e/recipient_alias.spec.ts` 搜索筛选断言（前端单测与定向 E2E 已重跑通过），并核验 `.scratch/test_runs/825630f66af44a4bb0af852ecf1824a6/junit.xml` 中增量 PG 用例通过（全部变更文件 mtime `<= 07:17:34` 早于测试运行区间 `07:18:08-07:45:01`；Dovecot 实测未走 `delta_changes`/`sync_folder_delta` 已单列为 `t0244_test_f0003` minor）。
- AC-0002：TICK-VALID，re_verified。独立重跑 `tests/mail_core/test_t0244_recipient_aliases_unit.py`（15/15 通过，覆盖 `Delivered-To`/`X-Original-To`/`Envelope-To`/`X-Forwarded-To` 解析与坏字节容错），并查证 `tests/mail_core/test_t0244_recipient_aliases_pg.py`（含空 `to_addresses` 信封头用例）与 `tests/mail_core/test_t0244_imap_envelope_live.py` 断言及 `junit.xml` 通过记录。
- AC-0003：TICK-VALID，re_verified。独立重跑 `tests/mail_core/test_t0244_recipient_aliases_unit.py`（验证 `sent`/`drafts` 隔离、自发无信封头跳过、多人大群发同域与 Gmail 点号/`+tag` 规则、清洗小写及排除主邮箱），并查证 `tests/mail_core/test_t0244_recipient_aliases_pg.py` 与 `tests/mail_core/test_t0244_imap_envelope_live.py` 断言及 `junit.xml` 通过记录。
- AC-0004：TICK-VOID，re_verified。核查 `tests/mail_core/test_t0244_recipient_aliases_pg.py:244-260` 仅调用私有函数 `_persist_provider_aliases` 且 monkeypatch 掉了被测生产函数 `fetch_provider_aliases`，`.scratch/test_runs/825630f66af44a4bb0af852ecf1824a6/coverage.json` 显示 `src/mail_core/accounts/oauth_flow.py:873,876-877` 0 次执行，且全库缺失经 `oauth_flow.set_oauth_http_hooks` 驱动 OAuth 建账/重授权（组织号与个人号降级）及 `GraphProvider`/`graph_delta` 入站同步别名落库的测试（见 `t0244_test_f0001`）。
- AC-0005：TICK-VOID，re_verified。已独立重跑 `tests/mail_core/test_openapi_contract.py`（5/5 通过）、`.venv/bin/python scripts/export_openapi.py --check`、`npm run openapi:check`、前端 Vitest（62 文件 702 passed）及 `recipient_alias.spec.ts`（1/1 passed），确认后端手动 CRUD/校验/去重与 OpenAPI 零漂移，但 `src/frontend/src/components/settings_account_alias.test.tsx` 与 `tests/e2e/recipient_alias.spec.ts` 均在编辑弹窗内结束，未验证增删别名后实时生效于设置页与侧栏局部搜索（见 `t0244_test_f0002`）。
- AC-0006：TICK-VALID，trust_prior。遵循高负载下不并发重跑全量 PG 套件的约束，后端全量 PG + Dovecot 套件依据 `.scratch/test_runs/825630f66af44a4bb0af852ecf1824a6/test_summary.json` 与 `junit.xml`（2214 collected / 2213 passed / 1 个 `/dev/shm` 环境 skip，全量变更文件 mtime 均早于运行时间）核验通过；reviewer 独立重跑了 `test_cmd`（`pytest .repo_template/tests -q -m contract` 416 passed + 1 skipped；前端 `npm test` 62 文件 702 passed、`npx tsc -b`、`npm run build`、`npm run lint`、`openapi:check`、`css:check` 全通过；`check_doc_sensitive.py` 43 文件 0 违规）及 `recipient_alias.spec.ts`（1/1 passed；全量 `test:e2e` 32/33 passed，唯一失败 `dropdown_theming.spec.ts` light theme 系并发清理 `.scratch/e2e_artifacts` 导致 trace `ENOENT`，单独重跑该文件 2/2 passed）。

coverage = 5 / 6

verdict: FAIL

## Round 2 (2026-12-13T09:07:53+08:00)

reviewed_scope: 9e174dd733bb5c07

### Findings

本轮零新发现。

### 结论

- 前轮 finding 复核：
    - `t0244_test_f0001`：**已消除**。`tests/mail_core/test_t0244_recipient_aliases_pg.py` 已移除对私有函数 `_persist_provider_aliases` 的直调及对 `ms_oauth.fetch_provider_aliases` 的 monkeypatch，改为 `test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases`（`429-619` 行），通过 `oauth_flow.set_oauth_http_hooks` 经真实 HTTP 路由验证 PKCE 创建/重授权、个人号 `ALIASES_URI` 返回 400 平滑降级与简化授权创建/更新，并在回调中用 `pg_locks` 确认不持有 `SIDEBAR_LAYOUT_LOCK_ID`；`tests/mail_core/test_t0244_recipient_aliases_unit.py:217-231` 补测 `fetch_provider_aliases` 默认经 `oauth_flow._call_optional_profile_endpoint` 走钩子；`tests/mail_core/test_t0244_recipient_aliases_pg.py:621-721` 新增 `test_graph_provider_inbound_metadata_and_delta_extract_aliases`，以真实 `GraphProvider` 验证入站 metadata/delta（含 `delivered_to_addresses`、群发降噪与 `ACCOUNT_UPDATED` 事件）落库。`.scratch/test_runs/78f4897960844712979515c9ec998187/coverage.json` 证实 `src/mail_core/accounts/oauth_flow.py` 重授权别名持久化路径已实际覆盖。
    - `t0244_test_f0002`：**已消除**。`src/frontend/src/components/settings_account_alias.test.tsx:30-173` 改为联合渲染 `<Sidebar />` 与 `<SettingsPage />`，精确断言 `.settings-alias-list li span`、空白提交、服务端 422、Enter 新增与删除后关闭弹窗触发 `queryKeys.accounts` 刷新，并验证设置页 `搜索账户` 与侧栏 `搜索账号列表` 均即时命中新别名且剔除已删别名；`tests/e2e/recipient_alias.spec.ts:4-95` 亦已补充关窗、关闭设置后复测设置页搜索与侧栏搜索实时生效。
    - `t0244_test_f0003`：**已消除**。`tests/mail_core/test_t0244_imap_envelope_live.py:73-207` 改为先完成基线 `sync_folder_metadata`，再向 Dovecot 追加新邮件执行真实 `sync_folder_delta` → `ImapProvider.delta_changes`，覆盖空 `To:` 下 `Delivered-To` / `X-Original-To` / `Envelope-To` / `X-Forwarded-To`、10 人外域群发过滤与 `Sent` 基线/增量隔离，并初始化 `inbox_before`/`sent_before` 消除 `finally` 异常风险；`tests/mail_core/test_t0244_recipient_aliases_pg.py:129-302` 补齐增量后 `ACCOUNT_UPDATED`、`GET /api/accounts` DTO、`last_seen_at` 重放刷新（`first_seen_at` 不变且不重复发事件）及 `sent`/`drafts` `apply_delta_page` 隔离断言。
- 改测方向复核：无。本轮仅在 `tests/mail_core/test_microsoft_redirect_exchange.py:82-111` 整体替换 `test_exchange_uses_public_client_form_and_returns_tokens_and_email` 为 `test_exchange_uses_public_client_form_returns_tokens_email_and_aliases`，写明 `# REPLACED AGAIN (t0244 static alias discovery)` 归因，完整保留原有断言并新增 `ALIASES_URI` 调用序列与 `provider_aliases` 返回值断言，属于合法规格更新与断言增强；另 5 个测试文件均为本 task 新增与增强。
- 本轮新发现：0 条。
- 未进表的提示：无（Round 1 所提 `.settings-alias-list li span` 精确断言、空白/Enter 提交与增量发射 `account.updated` SSE 事件均已在本轮补齐并覆盖）。
- 总体判断：Round 1 全部 finding（2 条 `important`、1 条 `minor`）已彻底修复，危险模式扫描 0 命中，AC-0001～AC-0006 测试与验证证据完整可信，本轮结论为 `PASS`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `scripts/run-mail-core-tests.sh run -k "t0244" --no-cov`（25/25 通过，含真实 PG 下 `test_delta_new_alias_emits_account_updated_updates_dto_and_refreshes_last_seen` 断言 `ACCOUNT_UPDATED`、`GET /api/accounts` DTO、`last_seen_at` 刷新与 `first_seen_at` 不变，及真实 Dovecot `sync_folder_metadata` → `APPEND` → `sync_folder_delta` 增量落库），并重跑前端 `npm test` 与 `test:e2e` 验证侧栏与设置页别名搜索。
- AC-0002：TICK-VALID，re_verified。独立重跑 `tests/mail_core/test_t0244_recipient_aliases_unit.py`（16/16 通过）与真实 PG+Dovecot `-k "t0244"`（25/25 通过），验证 `Delivered-To`、`X-Original-To`、`Envelope-To`、`X-Forwarded-To` 全部 4 种信封头、坏字节容错及空 `To:` 投递在真实 Dovecot 基线与增量同步下完整入库。
- AC-0003：TICK-VALID，re_verified。独立重跑 `tests/mail_core/test_t0244_recipient_aliases_unit.py` 与真实 PG+Dovecot `-k "t0244"`（25/25 通过），验证 `sent`/`drafts` 在基线与增量两条路径均严格隔离、自发无信封头跳过、10 人外域群发降噪（Dovecot 实测、PG 与 Graph 入站）、小写纯 `addr-spec` 清洗、排除主邮箱与原子去重。
- AC-0004：TICK-VALID，re_verified。独立重跑 `tests/mail_core/test_t0244_recipient_aliases_unit.py`、`tests/mail_core/test_microsoft_redirect_exchange.py` 与真实 PG `-k "t0244"`（25/25 通过），确认 `test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases` 与 `test_graph_provider_inbound_metadata_and_delta_extract_aliases` 经 `oauth_flow.set_oauth_http_hooks` 与真实 `GraphProvider` 覆盖组织号 `source='provider'` 落库（锁外预读 `pg_locks` 校验无咨询锁）、个人号 400/省略平滑回退不阻断授权及 Graph 入站同步。
- AC-0005：TICK-VALID，re_verified。独立重跑 PG CRUD 测试（含 `:path` 本地部含 `/`、控制符/`\ufffd`/域名 `/` 422、历史脏行删除与删后复活）、`tests/mail_core/test_openapi_contract.py`（5/5 通过）、`.venv/bin/python scripts/export_openapi.py --check`、前端 `npm test`（含 `settings_account_alias.test.tsx` 联测 `<Sidebar />` + `<SettingsPage />`）及 `npm --prefix src/frontend run test:e2e`（33/33 通过，含 `recipient_alias.spec.ts` 关窗与关设置后实测设置页与侧栏搜索实时生效）。
- AC-0006：TICK-VALID，trust_prior。未并发重跑全量 2217 项后端套件，全量 PG+Dovecot 结果依据 `.scratch/test_runs/78f4897960844712979515c9ec998187/test_summary.json`、`junit.xml` 与 `coverage.json`（2217 collected / 2216 passed / 1 个 `/dev/shm` 环境 skip，全量变更文件 mtime `<= 08:24:41` 早于运行区间 `08:27:02-08:57:08`）核验通过；reviewer 同时独立重跑了真实 PG+Dovecot `-k "t0244"`（25/25 passed）、`test_cmd`（`pytest .repo_template/tests -q -m contract` 416 passed + 1 skipped；前端 `npm test` 62 文件 702 passed + `tsc -b` + `vite build` + `oxlint` + `openapi:check` + `css:check`；`check_doc_sensitive.py` 43 文件 0 违规）及 `blackbox_verify`（`npm --prefix src/frontend run test:e2e` 33/33 passed）。

coverage = 5 / 6

verdict: PASS
