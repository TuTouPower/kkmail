# Task review t0249（reviewer_focus: 通用）

- task：`t0249_alias_account_flow_cc_split`
- spec：`docs/tasks/t0249_alias_account_flow_cc_split/task.md`
- diff_anchor：`a7640db56f12dd755f8d434c1d7240b9bc771293`
- target：`git diff a7640db56f12dd755f8d434c1d7240b9bc771293`
- round：1
- reviewed_at：2026-12-13T10:36:10+08:00

reviewed_scope: ee132b87cfe314bc

## Findings

### t0249_gen_f0001 - `_expire_create_flow_if_needed` 与既有 `_expire_flow_if_needed` 名称近同、落库语义相反

- 严重度：minor
- 锚点：行为缺陷（维护期误用风险）：同名前缀的两个 helper 一个只做拒绝判定、一个会改写存储状态
- 位置：`src/mail_core/accounts/oauth_flow.py:685`（新增）与 `src/mail_core/accounts/oauth_flow.py:603`（既有）
- 问题：`_expire_flow_if_needed(store, flow_id, sess_key)` 会真的把 `status` 置 `expired`、清 `staged_credentials`/`code_verifier`/`client_secret` 与 `oauth_state:<state>`；新增 `_expire_create_flow_if_needed(flow, store=..., principal=..., clean_id=...)` 名字几乎相同，但只在 `time.time() >= expires_at` 时清 active 指针并抛 `ValueError`，不写回任何过期态。当前调用点行为正确（拆分前后经差分复核一致），但后续维护者按名字推断「调用即已过期」而把创建路径改为复用存储型 helper，或在存储型 helper 上补充分支时，会得到未落库的过期流程：flow 仍是 `authorized`、`staged_credentials` 仍在 store 中，同一 `flow_id` 再次提交时命中 `oauth_flow.py:699` 的「尚未完成或授权结果已被使用」错误文案，而不是过期文案。
- 建议：把新增 helper 改成语义明确的名字（如 `_reject_expired_create_flow`），或在其 docstring 中声明「只做拒绝判定，不写流程状态；状态型过期见 `_expire_flow_if_needed`」。

## 结论

- 本轮新发现：1 条（minor，非阻断）
- 未进表的提示：
    - 拆分已达成 spec 范围的目标函数复杂度收敛（旧 → 新：`consume_oauth_flow_for_create` 27 → 7、`update_account_app` 21 → 5、`_clean_addr_spec` 19 → 7、`extract_provider_aliases` 15 → 4，均 \<15）。
    - `update_account_app` 的拆分超出 spec 点名的 `prefetched_aliases`（同时抽出 `group_arg` 解析、`prior_sync_enabled` 加锁读取、reauthorize 分支、更新后副作用），经 7 场景新旧实现差分（锁序事件序列、outbox 事件、commit、DTO、`LookupError` 分支）零差异，未判问题。
    - `consume_oauth_flow_for_reauthorize`（`src/mail_core/accounts/oauth_flow.py:818`）仍是高分支函数，不在本 task 范围，零行为变化；建议后续单独立项拆分，非阻断。
    - 后端全量 PG 套件仍在后台运行（`.scratch/t0249_backend_full.log` 约 12%）。本 PASS 依据的是已完成的定向 PG 运行产物 `.scratch/test_runs/fc1b767bb26444d3aeb132bdeb43d601/junit.xml`（97 tests / 0 failed / 0 errors / 0 skipped，起始 `10:23:33`、完成 `10:24:51`，晚于源码最后修改 `10:22:36`），全量结果仍须由 `finish` 门禁确认。
- 总体判断：纯内部拆分保持校验规则、异常类型与抛出顺序、排序去重语义及 OAuth 副作用时机不变；仅一条命名可读性 minor，无需阻断。
- 系统性 follow-up：建议 `t0250` 或后续 `oauth_reauthorize_cc_split`（拆分 `consume_oauth_flow_for_reauthorize` 的高分支校验编排），非阻断。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。用锚点版 `recipient_aliases.py` 与新实现做差分比对：`_clean_addr_spec`/`normalize_addr_spec` 覆盖控制字符（`\x00`/`\x1f`/`\x7f`）、`\ufffd`、空白、`<>()[]\\",:;`、域段 `/?#`、本地段/域段首尾点与连续点、`>`320 长度、`@` 计数、显示名与引号形式共 40+ 输入零差异（`src/mail_core/mail/domain/recipient_aliases.py:48`）；`KKMAIL_TEST_MODE=unit pytest tests/mail_core/test_t0244_recipient_aliases_unit.py` 16 passed；PG 产物中 `test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases`（`tests/mail_core/test_t0244_recipient_aliases_pg.py:429`）通过，断言组织账户 `recipient_addresses` 精确等于 `['org.other@example.net','org.sales@contoso.com']`，且个人账户别名端点 400 时账户创建成功、`recipient_addresses == []`。
- AC-0002：TICK-VALID，re_verified。`extract_provider_aliases` 新旧差分覆盖 `mail`/`userPrincipalName`/`otherMails`（含 `None`、非字符串、重复）、`proxyAddresses`（`SMTP:`/`smtp:`、`sip:` 忽略、无冒号、空值）、缺字段与 `profile` 为 `None`/字符串/列表、`primary_email` 取 `None`/大小写变体/`dict` 等组合，输出零差异（`src/mail_core/mail/domain/recipient_aliases.py:183`）；PG 产物中 `test_delta_new_alias_emits_account_updated_updates_dto_and_refreshes_last_seen`（同文件 `:129`）通过，重复应用同一 delta 断言不产生 `account.updated`，`test_baseline_envelope_alias_written_and_shown_in_dto`、`test_graph_provider_inbound_metadata_and_delta_extract_aliases` 亦通过。
- AC-0003：TICK-VALID，trust_prior。契约与签名部分已独立复核：`python scripts/export_openapi.py --check` 报 `matches live OpenAPI (45 paths)`，`consume_oauth_flow_for_create` / `update_account_app` / `_clean_addr_spec` / `extract_provider_aliases` 签名与公开导出未变（新增均为 `_` 前缀私有 helper），`update_account_app` 拆分经 7 场景新旧差分零差异、`set -k` 锁序单测 4 passed；`consume_oauth_flow_for_create` 经 17 场景差分（过期/已消费/状态/intent/provider 不匹配/缺邮箱或离线凭据/邮箱已存在/组不存在/缺 tenant）异常类型、文案、store 终态、别名收集、active 指针清理与 `validate_connection` 入参完全一致；`t0244` 的 PG 集成部分不属本轮可复跑范围（PG 门禁占用），依据实施侧产物 `.scratch/test_runs/fc1b767bb26444d3aeb132bdeb43d601/junit.xml`（97 passed、0 failed、0 skipped，涵盖 8 项 `test_t0244_recipient_aliases_pg` 与全部 OAuth/锁序用例）。

coverage = re_verified / 总 AC 数 = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 2 (2026-12-13T10:37:40+08:00)

reviewed_scope: bec865b02cb9c659

- round：2
- target：`git diff a7640db56f12dd755f8d434c1d7240b9bc771293`

### 前轮 finding 复核

- t0249_gen_f0001：已消除（不采信处置表自述，按 diff 核实）。`src/mail_core/accounts/oauth_flow.py:685` 现名为 `_assert_create_flow_not_expired`，docstring（`oauth_flow.py:690-694`）声明「Reject an expired create flow without writing any flow state … Stateful expiry (rewriting `status`/dropping staged secrets) is `_expire_flow_if_needed`」，与既有状态型 helper（`oauth_flow.py:603`）区分明确；函数体（`oauth_flow.py:695-700`）与轮 1 被审版本逐字一致（倒置比较、清 active 指针、同一 `ValueError` 文案），调用点已同步改为 `oauth_flow.py:779`。全仓 grep 旧名仅命中本报告与 `progress.md` 记录，模块私有、无 `__all__`、`tests/` 零引用，更名不构成契约或行为变化。
- 变更范围核对：`git status --short` 仍只有 3 个源文件 + `task.md` / `progress.md` + 本报告；`src/mail_core/mail/application/accounts.py`（mtime `10:22:36`）与 `src/mail_core/mail/domain/recipient_aliases.py`（mtime `10:22:14`）相对轮 1 未变，`task.md`（mtime `10:25:03`）三条 AC 仍勾选、未撤回；`git diff a7640db5` 的 oauth_flow.py 两个 hunk 与轮 1 仅差该 helper 的名称与 docstring，未发现修复过程引入的新问题。

### 本轮新发现

- 0 条。

### 未进表的提示

- 重命名后行为等价已独立复核：新旧 `consume_oauth_flow_for_create` 差分 17 场景（含 `expires_at=0` 过期分支、已消费、状态/intent/provider 不匹配、缺邮箱或离线凭据、邮箱已存在、组不存在、缺 tenant）异常类型与文案、store 终态、别名收集、active 指针清理、`validate_connection` 入参零差异；`_assert_create_flow_not_expired` cc=4，`consume_oauth_flow_for_create` cc=7，全部 \<15。
- `update_account_app` 7 场景（sync+group、sync only、sync 相同、仅 rename、reauthorize、clear_group、账号不存在）新旧差分在把随机 UUID 归一后零差异（锁序事件序列、outbox 事件、commit、DTO、`LookupError` 分支一致）；`_resolve_prefetched_aliases` 27 组合差分零差异。
- 后端全量套件仍在后台运行（`.scratch/t0249_backend_full.log` 约 48%）。该进程 `10:29` 启动、早于本轮 `10:34:45` 的私有函数改名，其已导入的模块为轮 1 版本；定向 97 项 PG 产物 `.scratch/test_runs/fc1b767bb26444d3aeb132bdeb43d601/junit.xml`（`10:23:33`–`10:24:51`）同样早于改名。两处证据与当前内容的差异仅为私有函数名与 docstring（调用点同步、测试无该符号引用），行为等价已由上述差分与单测覆盖；建议 `finish` 阶段对最终内容再记录一次套件结果。
- 本轮复跑：`KKMAIL_TEST_MODE=unit pytest`（t0244 别名单测、锁序、accounts API、oauth flow 锁）38 passed / 4 skipped（PG 项按门禁跳过）；`python scripts/export_openapi.py --check` 报 `matches live OpenAPI (45 paths)`。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/mail/domain/recipient_aliases.py` 相对轮 1 未改（mtime `10:22:14`），轮 1 已完成的 `_clean_addr_spec`/`normalize_addr_spec` 40+ 边界输入（控制字符、U+FFFD、空白、`<>()[]\\",:;`、域段 `/?#`、首尾点与连续点、>320 长度、`@` 计数）新旧差分本轮复跑仍零差异；`tests/mail_core/test_t0244_recipient_aliases_unit.py` 16 passed；PG 侧 `test_graph_oauth_create_reauthorize_and_redirect_persist_static_aliases`（`tests/mail_core/test_t0244_recipient_aliases_pg.py:429`）在改名前的定向运行中通过，断言账号 `recipient_addresses` 精确值与个人账户 400 时仍创建成功。
- AC-0002：TICK-VALID，re_verified。`extract_provider_aliases` 及其 helper 本文件未变，本轮复跑 `mail`/`userPrincipalName`/`otherMails`/`smtp:` proxyAddresses（含重复、`None`、非字符串、`sip:` 与非 `smtp:` 忽略、`profile` 为 `None`/`str`/`list`、`primary_email` 为空/大小写/`dict`）差分为零；PG 侧 `test_delta_new_alias_emits_account_updated_updates_dto_and_refreshes_last_seen`（`tests/mail_core/test_t0244_recipient_aliases_pg.py:129`）重复 delta 断言不再产生 `account.updated`，与 `test_baseline_envelope_alias_written_and_shown_in_dto`、`test_graph_provider_inbound_metadata_and_delta_extract_aliases` 均通过。
- AC-0003：TICK-VALID，trust_prior。`python scripts/export_openapi.py --check` 通过（45 paths，无漂移），四个目标函数签名与公开导出未变，新增均为 `_` 前缀私有 helper；`consume_oauth_flow_for_create` 17 场景与 `update_account_app` 7 场景差分零差异、锁序单测 4 passed。`t0244` PG 集成部分受本轮 PG 门禁占用限制未复跑，依赖 `.scratch/test_runs/fc1b767bb26444d3aeb132bdeb43d601/junit.xml`（97 passed / 0 failed / 0 skipped，涵盖 8 项 `test_t0244_recipient_aliases_pg`）；该产物早于本轮 `10:34:45` 的私有函数改名，差异仅为名称与 docstring，更名后的过期拒绝路径已由 17 场景差分覆盖。

coverage = re_verified / 总 AC 数 = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS
