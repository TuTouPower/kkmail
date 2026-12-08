# Task review t107（reviewer_focus: 代码）

- task：`t107_failure_domain_and_recovery_authority`
- spec：`docs/tasks/t107_failure_domain_and_recovery_authority/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T00:26:58+08:00

reviewed_scope: 00f521521a778038

## Findings

### t0107_code_f0001 - 归档 MIME 批次吞掉 OAuth 永久 AUTH，账号不会进入失效态

- 严重度：important
- 锚点：AC-0001（OAuth token 端点永久拒绝必须置 `credential_state=invalid` 并停止该账号后续 token 请求与同步重试）
- 位置：`src/mail_core/blobs/archive.py:1088`、`src/mail_core/blobs/archive.py:1471`、`src/mail_core/worker/handlers.py:175`
- 问题：`run_archive_batch` 对 `provider.fetch_mime`/provider 构造的任意异常统一按 `provider_error` 结算，未读取 `StructuredFailure.domain`；批次最终仍返回 `{"status": "ok"}`。而 `_apply_account_health` 对非 `_ACCOUNT_SYNC_JOB_TYPES`（含 `archive_mime_batch`、`remote_operation_push`）直接 return。可复现场景：Graph 账号 refresh token 已被撤销，归档批次对第一封邮件触发 token 端点 `invalid_grant`，异常在 `archive.py` 被吞并只记单条 claim 的 `provider_error`；账号仍保持 `credential_state=valid`，批次继续处理剩余邮件并继续发起 token 请求，UI 不会出现重新授权状态。远程推送结算虽在 spec 非范围，归档 MIME 批次不在排除范围；AC-0001 的“当前任务终止 + 账号失效 + 停止后续 token 请求”在归档路径未实现，因此 AC-0001 打勾不成立。
- 建议：在归档 provider 异常边界读取 `StructuredFailure.from_exception(exc).domain`；AUTH 时终止批次并调用账号级 `mark_credential_invalid`（或在 handler 层把 AUTH 透传为 `provider_error` 后走 `fail_job(max_attempts=1)`），并为 `archive_mime_batch` 补 AUTH 停止重试的 PG/单元测试。

### t0107_code_f0002 - 正常恢复成功不清理半开复探调度键，后续新故障可能沿用旧退避

- 严重度：minor
- 锚点：行为缺陷：半开复探的 `next_at`/`attempts` 会跨连接故障周期残留，导致新的 `unreachable` 周期被旧退避推迟
- 位置：`src/mail_core/accounts/health.py:155`（`record_connectivity_success`）、`src/mail_core/worker/main.py:523`（仅 probe settlement 内清理）
- 问题：`unreachable_probe_attempts`、`unreachable_probe_next_at`、`unreachable_probe_last_error` 只在 `_settle_unreachable_probe_result` 成功/AUTH 分支清理。若一次 TRANSPORT 探测失败写入 `next_at=now+4h`，随后普通同步或 IDLE 成功调用 `record_connectivity_success`，账号转 `connected`，但探测键仍在；之后账号再次进入 `unreachable` 时 `unreachable_probe_due` 以旧的未来 `next_at` 为准，可能在最长 6h 内不发起新的半开探测，并继续展示旧的 `unreachable_probe_last_error` 诊断。这使“每次连接故障周期独立结算”的恢复语义不成立。
- 建议：把半开复探调度键的清理集中到连接健康唯一写入口（至少 `record_connectivity_success`，必要时 `reset_credential`/`mark_credential_invalid`），并补“probe 退避后普通同步成功再重新 unreachable”的回归测试。

### t0107_code_f0003 - `recheck_unreachable_with_probe` 文档仍描述旧的 15 分钟固定复探

- 严重度：minor
- 锚点：文档与实现不一致（AC-0003/AC-0005 的复探口径）
- 位置：`src/mail_core/worker/main.py:640`
- 问题：docstring 仍写 “select due UNREACHABLE accounts (>= 15m or missing stamps)”，但当前候选由显式 `unreachable_probe_next_at`、指数退避（上限 6h）与 legacy failure timestamps 共同决定；维护者会据旧描述误判复探周期。
- 建议：同步 docstring 为 `unreachable_probe_due` / `next_unreachable_probe_delay` 的实际语义。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无（本轮为 Round 1）。
- 本轮新发现：3 条（1 important、2 minor）。
- 未进表的提示：
    - 文件过大：`src/mail_core/worker/main.py` 1235 行（本 task 净增 87）、`src/mail_core/sync/idle_watcher.py` 846 行（净增 14）、`src/mail_core/worker/handlers.py` 515 行（净增 30）、`src/mail_core/providers/oauth.py` 759 行（净增 67）、`src/frontend/src/components/SettingsModal.tsx` 705 行（净增 2）、`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py` 1213 行（净增 391，超过测试 important 阈值）、`tests/mail_core/test_t100_idle_watch_lifecycle.py` 631 行（净增 143）、`tests/mail_core/test_worker_loop.py` 876 行（净增 119）；文件过大按规则不进 finding 表。
    - 复杂度：`_settle_unreachable_probe_result` 约 CC 21、`_handle_job_impl` 约 CC 35、`get_access_token` 约 CC 25；本轮在 `_settle_unreachable_probe_result` 继续增加矩阵分支，建议后续拆分，但未据此单独出 finding。
    - 范围外观察：远程推送结算被 spec 明示为非范围；其 AUTH 未被账号级结算的问题不计入本轮 finding。
- 总体判断：同步/Worker 主路径的 AUTH 终止、半开 claim fencing、暂停账号复探与 IDLE stop 等目标已落地且有有效测试，但归档 MIME 批次仍吞掉 OAuth 永久 AUTH，AC-0001 的“账号失效并停止后续 token 请求”未完整实现；存在未解决 important，FAIL。
- 系统性 follow-up：无；归档 AUTH 结算可在当前 task 内修复，无需另立跨 task 缺口。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。同步/Worker 主路径已实现 AUTH 失效与终止，但归档 MIME 批次吞掉 AUTH，见 f001。
- AC-0002：TICK-VALID，re_verified。400/200 两条路径共用错误码提取与脱敏断言，相关 `test_oauth_transport.py` 用例通过且未回显 response 敏感字段。
- AC-0003：TICK-VALID，re_verified。AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵、指数上限与 claim token fencing 均有实现；重跑新增 6 个 PG 用例通过。
- AC-0004：TICK-VALID，re_verified。恢复发现以 `execution_origin=background` 入队，dedupe 合并保持前台优先，`traffic_class_for_job` 按后台血缘降级连接预算。
- AC-0005：TICK-VALID，re_verified。暂停账号候选/claim/结算覆盖、成功不触发同步、UI paused 状态与 `health.recheck_unreachable` 删除均有实现和测试。
- AC-0006：TICK-VALID，re_verified。`stop()` 统一捕获活跃/closing 资源，共享 deadline 下 abort+join，残活 reader 记录 warning/closing registry；4 个新增 t100 用例通过。
- AC-0007：TICK-VALID，re_verified。`.scratch/t107_full_pg_final.log` 记录 2522 passed/2 skipped，且本轮重跑相关 unit 39+10+19 passed 与新增 PG 用例 6 passed。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2026-12-01T02:19:56+08:00)

reviewed_scope: d660a0f64daf8adc

### 前轮 finding 复核

- t0107_code_f0001：已消除。`src/mail_core/blobs/archive.py:964` 的 `_settle_auth_failure` 在 provider 构建/fetch 的 AUTH 异常处调用 `mark_credential_invalid` 并结算失败账号的活跃 claim；`:1094` 与 `:1129` 进入该分支后 `break`，最终 `:1465` 返回 `provider_error` + `failure_code=auth`，Worker 的 AUTH 分支以 `max_attempts=1` 终止；新增 `tests/mail_core/test_archive_claim_ownership.py::test_archive_permanent_auth_failure_invalidates_account_and_stops_batch` 通过，归档路径的 AC-0001 缺口已修复。
- t0107_code_f0002：已消除。`src/mail_core/accounts/health.py:49` 新增 `_clear_unreachable_probe_state`，`reset_credential`（`:156`）与 `record_connectivity_success`（`:186`）均清理 `unreachable_probe_attempts/next_at/last_error`；`test_connectivity_success_and_credential_reset_clear_stale_probe_state` 通过。旧的跨周期调度键残留已修复。
- t0107_code_f0003：已消除。`src/mail_core/worker/main.py:638` 起的 docstring 已改为 `unreachable_probe_due`、指数退避、暂停账号与四域矩阵语义，与实现一致。

### 本轮新发现

### t0107_code_f0004 - 凭据重新授权不会作废旧半开探测 claim，旧凭据的 AUTH 可再次把账号置 invalid

- 严重度：important
- 锚点：AC-0001（“直到凭据更新”后不应被旧凭据结果再次失效）；AC-0003 的 claim fencing 只覆盖 token，不覆盖凭据版本
- 位置：`src/mail_core/accounts/health.py:147`（`reset_credential` 只清调度键）、`src/mail_core/worker/main.py:503`（结算只读 `unreachable_probe_claim_token`）、`src/mail_core/worker/main.py:590`（AUTH 无条件 `mark_credential_invalid`）
- 问题：可复现竞态是：账号处于 `unreachable` 且半开探测 A 已取得 claim token 并携带旧凭据快照；随后另一个同步任务以 AUTH 将账号置 invalid；用户完成重新授权，`reset_credential` 只清 `unreachable_probe_*` 调度键，未清 `unreachable_probe_claim_token`/`unreachable_probe_claimed_at`；探测 A 随后返回旧 refresh token 的 `invalid_grant`，`_settle_unreachable_probe_result` 的 token 校验仍匹配，且账号此时 `credential_state=valid`、`connectivity_state=unreachable`，于是再次 `mark_credential_invalid`，把刚完成重新授权的凭据重新置为 invalid。结果是用户重新授权成功后仍看到认证失败，且该账号继续停止 token/同步。该路径不是“claim 被两个 Worker 重领”场景，而是凭据版本更新与在途 claim 的竞态；现有测试未覆盖。
- 建议：在 `reset_credential`（或统一的凭据更新入口）清除/作废所有在途半开探测 claim（至少 `unreachable_probe_claim_token` 与 `claimed_at`），或给 claim 记录凭据版本/epoch 并在结算时校验；补“probe claim 在途 + 凭据重新授权 + 旧 AUTH 晚到”回归测试。

## 结论

- 前轮 finding 复核：f001、f002、f003 均已按代码与测试核实消除；本轮新增 f004 为未解决的 important 竞态。
- 本轮新发现：1 条（1 important）。
- 未进表的提示：
    - 文件过大：`src/mail_core/worker/main.py` 约 1248 行（本 task 净增约 100）、`src/mail_core/sync/idle_watcher.py` 约 856 行、`src/mail_core/worker/handlers.py` 约 515 行、`src/mail_core/providers/oauth.py` 约 759 行、`src/frontend/src/components/SettingsModal.tsx` 约 705 行、`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py` 约 1324 行（净增约 498，超过测试 important 阈值）、`tests/mail_core/test_t100_idle_watch_lifecycle.py` 约 631 行、`tests/mail_core/test_worker_loop.py` 约 876 行；按规则不进 finding 表。
    - 复杂度：`_settle_unreachable_probe_result` 约 CC 21、`_handle_job_impl` 约 CC 35、`get_access_token` 约 CC 25；本轮未新增对该问题的独立 finding。
    - 范围外观察：远程推送结算仍为 spec 非范围，未纳入 f004 判定。
- 总体判断：Round 1 的归档 AUTH、复探调度键与文档问题均已真实修复，但凭据更新与在途半开 claim 的竞态仍可把已重新授权的账号重新置 invalid；存在未解决 important，FAIL。
- 系统性 follow-up：无；该竞态可在当前 task 的 claim/credential 版本收口内修复。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。同步、归档归档 MIME、IDLE 主路径均已置 invalid 并停止后续请求，但旧探测 claim 在凭据更新后仍可写 AUTH 并再次失效，见 f004。
- AC-0002：TICK-VALID，re_verified。400/200 两条路径共用错误码提取与脱敏；`test_oauth_transport.py` 的永久码、非永久码与脱敏用例通过。
- AC-0003：TICK-VALID，re_verified。AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵、指数上限与 claim token fencing 有实现；新增 PG/单元定向用例通过。
- AC-0004：TICK-VALID，re_verified。恢复发现以 `execution_origin=background` 入队，dedupe 合并保持前台优先；`traffic_class_for_job(execution_origin=...)` 分支断言通过。
- AC-0005：TICK-VALID，re_verified。暂停账号候选/claim/结算覆盖、成功不触发同步、UI paused 状态与 `health.recheck_unreachable` 删除均有实现和测试。
- AC-0006：TICK-VALID，re_verified。`stop()` 统一捕获活跃/closing 资源，共享 deadline 下 abort+join，残活 reader 记录 warning/closing registry；新增 t100 用例通过。
- AC-0007：TICK-VALID，re_verified。`.scratch/t107_full_pg_final2.log` 记录 2529 passed/2 skipped；本轮另跑 57 个 unit 通过与 9 个定向 PG 用例通过。

coverage = 7 / 7

verdict: FAIL

## Round 3 (2026-12-01T06:19:55+08:00)

reviewed_scope: ad607c0cce6faa00

### 前轮 finding 复核

- t0107_code_f0001：仍已消除。归档 MIME 批次在 provider 构建/fetch 遇到 AUTH 时由 `_settle_auth_failure` 调用 `mark_credential_invalid`、结算活跃 claim，并以 `provider_error` 终止；Round 2 的归档测试继续通过。
- t0107_code_f0002：仍已消除。`_clear_unreachable_probe_state` 覆盖 `unreachable_probe_attempts/next_at/last_error`，`record_connectivity_success`、`reset_credential` 继续清理；相关健康状态测试通过。
- t0107_code_f0003：仍已消除。`recheck_unreachable_with_probe` docstring 与 `unreachable_probe_due`、指数退避、暂停账号、四域结算语义一致。
- t0107_code_f0004：已消除。`CFG_UNREACHABLE_PROBE_CLAIMED_AT`/`CFG_UNREACHABLE_PROBE_CLAIM_TOKEN` 已移入 `accounts/health.py` 并由 `_clear_unreachable_probe_state` 一并清理（`src/mail_core/accounts/health.py:47-60`）；`reset_credential`（`:151-163`）与 `update_account` 的凭据更新恢复路径（`src/mail_core/accounts/service.py:172-180`）都会清除在途 claim；`_settle_unreachable_probe_result` 只接受当前 token（`src/mail_core/worker/main.py:511`），因此凭据更新后的旧 AUTH 无法再次失效账号。新增 `tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py::test_credential_reset_invalidates_inflight_probe_claim_so_late_auth_cannot_reinvalidate` 通过，复现序列已转为保持 valid/connected 状态。

### 本轮新发现

无。对照当前完整 diff 复核归档 AUTH、IDLE permanent-auth 失效、手动凭据更新、半开 claim token fencing、四域矩阵与 IDLE stop；未发现新的 critical/important 或 minor 行为缺陷。

## 结论

- 前轮 finding 复核：f001、f002、f003、f004 均已按当前代码与测试核实消除。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/mail_core/worker/main.py` 1243 行（本 task 净增约 153）、`src/mail_core/sync/idle_watcher.py` 872 行（净增约 72）、`src/mail_core/worker/handlers.py` 515 行、`src/mail_core/providers/oauth.py` 759 行、`src/frontend/src/components/SettingsModal.tsx` 705 行、`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py` 1376 行（净增 554，超过测试 important 阈值）、`tests/mail_core/test_t100_idle_watch_lifecycle.py` 631 行、`tests/mail_core/test_worker_loop.py` 876 行；按规则不进 finding 表。
    - 复杂度：`_settle_unreachable_probe_result` 约 CC 21、`_handle_job_impl` 约 CC 35、`get_access_token` 约 CC 25；未达本轮新增 blocking 条件，仅作提示。
    - 范围外观察：远程推送结算仍为 spec 非范围，不作为本轮 finding。
- 总体判断：所有 Round 1/2 finding 已真实修复，全量 PG 套件 2532 passed/2 skipped，相关定向测试通过；无未解决 critical/important，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。OAuth 永久错误在同步、归档与 IDLE 路径均置 invalid 并停止后续 token/同步请求；凭据更新清理在途 probe claim，旧 AUTH 不再反向失效。
- AC-0002：TICK-VALID，re_verified。400/200 永久错误码路径共用脱敏错误码提取；`test_oauth_transport.py` 与归档定向用例通过，未回显响应敏感字段。
- AC-0003：TICK-VALID，re_verified。AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵、指数上限与 claim token fencing 有实现；新增 claim 在途/重新授权与暂停账号定向 PG 用例通过。
- AC-0004：TICK-VALID，re_verified。恢复发现 `execution_origin=background`，dedupe 合并前台优先，后台流量类分支有测试；后台 AUTH 仍按账号结算。
- AC-0005：TICK-VALID，re_verified。暂停账号候选/claim/结算覆盖、成功不触发同步、UI paused 状态及 `health.recheck_unreachable` 删除均有实现和测试。
- AC-0006：TICK-VALID，re_verified。`stop()` 统一捕获活跃/closing 资源，共享 deadline 下 abort+join，残活 reader 记录 warning/closing registry；t100 用例通过。
- AC-0007：TICK-VALID，re_verified。`.scratch/t107_full_pg_isolated3.log`/`.scratch/test_runs/dbc9c02e6d54425b8f6724425fe0c877` 记录 2532 passed/2 skipped；本轮另跑 4 个定向 PG 用例与 67 个 unit 用例通过。

coverage = 7 / 7

verdict: PASS
