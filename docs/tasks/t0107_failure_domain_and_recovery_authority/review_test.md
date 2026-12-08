# Task review t107（reviewer_focus: 测试）

- task：`t107_failure_domain_and_recovery_authority`
- spec：`docs/tasks/t107_failure_domain_and_recovery_authority/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T00:07:45+08:00
    reviewed_scope: 00f521521a778038

## Findings

### t0107_test_f0001 - 后台执行血缘降级为 BACKGROUND 流量类的分支没有测试

- 严重度：minor
- 锚点：AC-0004「后台发现失败不会以 FOREGROUND 身份……占用前台连接槽位」
- 位置：`src/mail_core/providers/connection_slots.py:107`；`tests/mail_core/test_provider_connection_budget_integration.py:415`
- 问题：`traffic_class_for_job` 新增的 `execution_origin=background -> BACKGROUND` 分支没有任何断言。现有 `test_traffic_class_derived_from_job_type_and_message_id` 只覆盖 archive 的 job_type/message_id 分支，以及不带 origin 的 FOREGROUND 默认值。若该分支被删除或写错，后台恢复发现仍会占用前台保留槽位，而全部测试仍为绿。
- 建议：在 `test_traffic_class_derived_from_job_type_and_message_id` 增加 `traffic_class_for_job("sync_folder_delta", execution_origin="background") is TrafficClass.BACKGROUND`，并保留同 job type 的 foreground origin 仍为 FOREGROUND 的对照。

### t0107_test_f0002 - 暂停账号的探测失败结算路径没有测试

- 严重度：minor
- 锚点：AC-0005「持续失败保持 unreachable 但更新探测时间」
- 位置：`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py:830`；同文件 `:1116`
- 问题：暂停账号只测了探测成功（`test_unreachable_recovery_discovery_is_background_and_paused_probe_starts_no_sync`）；持续失败与指数退避只在默认 `sync_enabled=true` 账号上验证（`test_unreachable_transport_recheck_backoff_is_bounded_and_capped`）。若结算对 `sync_enabled=false` 账号回归为不记录失败或提前返回，现有测试不会失败。
- 建议：给退避测试增加 `sync_enabled=False` 的账号，或单独断言暂停账号 TRANSPORT 失败后仍为 UNREACHABLE、`unreachable_probe_attempts` 与 `unreachable_probe_next_at` 推进，且不产生同步任务。

### t0107_test_f0003 - OAuth 永久错误码测试的输入来自被测实现常量

- 严重度：minor
- 锚点：AC-0001 / AC-0002 明确列出的五个永久错误码
- 位置：`tests/mail_core/test_oauth_transport.py:221`、`:260`
- 问题：两条 `pytest.mark.parametrize` 都使用 `sorted(PERMANENT_OAUTH_ERROR_CODES)`。若实现误删 `invalid_client`、`consent_required` 等 AC 明确要求的码，测试用例会同步消失而不是变红，测试对 AC 码表的覆盖不具备独立性。
- 建议：测试内硬编码 AC 要求的五个码作为参数，并额外断言 `PERMANENT_OAUTH_ERROR_CODES` 与期望集合相等；这样实现删码会直接失败。

### t0107_test_f0004 - CONTROL 结算的 retry_after 提示未被验证

- 严重度：minor
- 锚点：AC-0003「CONTROL/容量只释放 claim 并按 retry_after 重试」
- 位置：`src/mail_core/worker/main.py:577`；`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py:973`
- 问题：容量 deferral 用例只构造 `ProviderCapacityUnavailable`，断言 `next_at - now <= 60`（默认容量延迟）。没有任何用例让 CONTROL 异常携带显式 `retry_after_seconds` 并断言结算采用该值；若实现忽略提示、始终用默认延迟，测试仍通过。
- 建议：增加 `RateLimitedError(retry_after_seconds=...)`（或带 `retry_after_seconds` 的可控异常）探测失败用例，断言 `unreachable_probe_next_at` 精确等于 `now + retry_after`，并同时断言 claim 被释放、健康状态不变。

## 结论

- 前轮 finding 复核：无（本轮为 Round 1）。
- 改测方向复核：本轮无「迁就实现」改测。
    - 旧 OAuth 错误文本测试被替换：旧断言要求错误文本回显 `Injected-Header`/`error_description`，与新 AC-0002 的响应原文/敏感字段脱敏契约冲突；新测试断言错误文本精确等于错误码，并覆盖 400/200 两条路径、五个永久码与 refresh token/client secret 不泄露，属更强覆盖而非弱化。
    - 旧 `health.recheck_unreachable` 降级测试被删除：该函数按 spec 要求整体删除，已无生产调用；替换为 `unreachable_probe_due`/`next_unreachable_probe_delay` 的单元测试和 T095 的 AUTH/TRANSPORT/UNKNOWN/CONTROL、claim fencing、暂停账号、退避上限等 PG 行为测试，覆盖不弱于原测试。
    - `test_unreachable_without_inbox_or_timestamps_probes_discovery_and_dedupes` 只新增 `execution_origin` 断言；`settings_redesign.test.tsx` 的期望列表变化对应 AC-0005 新增的「已暂停·探测失败」态，并为原 unreachable 夹具补 `sync_enabled: true` 以保持原测试意图。均为规格驱动的新增断言，未削弱旧断言。
- 本轮新发现：4 条（均为 minor）。
- 未进表的提示：OAuth 错误路径未用 caplog 单独断言日志，但当前日志仅记录错误码/类型，未发现原文泄露路径；真实网络故障与真实令牌撤销按上下文区「有意不测」不纳入。AC-0007 的全量 PG 套件未由 reviewer 完整重跑，见下方复验方式。
- 总体判断：所有 ticked AC 均有真实测试或可核对证据，两处旧测试替换/删除均有 spec 依据且覆盖不弱于原覆盖；仅有 4 条 minor，无 blocking。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_oauth_http_400_permanent_rejections_are_auth` 覆盖五个永久码并断言 AUTH/HTTP 400/符号码；`test_permanent_oauth_error_invalidates_account_and_terminally_fails_job` 验证任务 FAILED、凭据 invalid、sync 停用；`test_invalid_credential_skips_provider_job_before_credential_store` 验证后续任务在凭据存储前被跳过；前端 invalid 映射已由 `settings_redesign` 用例覆盖。
- AC-0002：TICK-VALID，re_verified。`test_oauth_200_error_body_permanent_rejections_are_auth` 覆盖 200 error body，`test_oauth_permanent_error_text_is_code_only_and_never_echoes_response_fields` 断言文本精确为错误码且不含 `rt-secret`/`Injected-Header`/provider description；400 路径同断言错误码与秘密不泄露。
- AC-0003：TICK-VALID，re_verified。`test_unreachable_probe_auth_failure_marks_credential_invalid`、`test_unreachable_probe_unknown_failure_keeps_health_and_records_diagnostic`、`test_unreachable_probe_capacity_deferral_releases_claim_without_health_change`、`test_unreachable_transport_recheck_backoff_is_bounded_and_capped` 覆盖四域；`test_unreachable_stale_executor_result_cannot_overwrite_reclaimed_lease` 覆盖 token fencing；退避上限 6h 可验证。
- AC-0004：TICK-VALID，re_verified。`test_unreachable_recovery_discovery_is_background_and_paused_probe_starts_no_sync` 断言恢复发现 `execution_origin=background`；`test_unreachable_without_inbox_or_timestamps_probes_discovery_and_dedupes` 验证同 dedupe key 下既有前台任务保留；后台永久 AUTH 由既有 background lineage 用例覆盖。前台连接槽位分支见 f001 的 minor 缺口。
- AC-0005：TICK-VALID，re_verified。`test_unreachable_recovery_discovery_is_background_and_paused_probe_starts_no_sync` 验证暂停账号被探测、成功转 CONNECTED 且不产生同步任务；`settings_redesign.test.tsx` 断言「已暂停·探测失败」与「认证失败」区分；源码检索确认 `health.recheck_unreachable` 已删除。
- AC-0006：TICK-VALID，re_verified。`test_stop_cleans_active_session_whose_execution_thread_exited_but_reader_lives`、`test_stop_aborts_active_and_closing_resources_together`、`test_stop_deadline_logs_lingering_reader_and_records_closing` 分别覆盖活跃 reader 残活、活跃+closing、超时未退出 reader 的 abort/join/日志/registry 处置。
- AC-0007：TICK-VALID，trust_prior。`progress.md` 记录后端完整 PG 套件 2522 passed、2 skipped 与前端/模板/桌面/敏感扫描门禁通过；reviewer 独立复跑定向后端 93 个用例（含新增 12 个）、前端 Vitest 全量 661 个用例与 `npx tsc -b` 通过，但未重跑完整 2524 个 PG 用例。

coverage = 6 / 7

verdict: PASS

## Round 2 (2026-12-01T02:30:43+08:00)

reviewed_scope: d660a0f64daf8adc

- 前轮 finding 复核：
    - t0107_test_f0001：已消除。`tests/mail_core/test_provider_connection_budget_integration.py:432-439` 现在对每个前台 job type 断言 `execution_origin="background"` 返回 `BACKGROUND`，且 `execution_origin="foreground"` 仍为 `FOREGROUND`；新增分支已有直接覆盖。
    - t0107_test_f0002：已消除。`test_paused_unreachable_probe_transport_failure_keeps_unreachable_and_advances`（`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py:1216`）以 `sync_enabled=False` 账号断言仍为 UNREACHABLE、`unreachable_probe_attempts=1`、`unreachable_probe_next_at=now+15m` 且不产生任何 WorkerJob。
    - t0107_test_f0003：已消除。`tests/mail_core/test_oauth_transport.py:193-202` 硬编码五个 AC 永久码，`test_permanent_oauth_code_table_matches_the_contract` 断言 `PERMANENT_OAUTH_ERROR_CODES == frozenset(_AC_PERMANENT_OAUTH_CODES)`；400/200 参数化已改用该硬编码列表，实现删码会直接变红。
    - t0107_test_f0004：已消除。`test_unreachable_probe_control_deferral_uses_explicit_retry_after`（同文件 `:1276`）使用 `RateLimitedError("slow down", retry_after_seconds=37.0)`，精确断言 `unreachable_probe_next_at == now + 37s`，同时断言 failure timestamps 不变与 claim 释放。

### t0107_test_f0005 - 凭据重新授权与在途半开探测 claim 的竞态没有测试

- 严重度：important
- 锚点：AC-0001「直到凭据更新」；可观察失败：重新授权成功后账号再次被旧探测 AUTH 置为 invalid
- 位置：`tests/mail_core/test_account_health_state_machine.py:156`（本轮新增 reset 测试）；`src/mail_core/accounts/health.py:147`；`src/mail_core/worker/main.py:509`、`:590`
- 问题：本轮新增的 `test_connectivity_success_and_credential_reset_clear_stale_probe_state` 只验证 `reset_credential` 清理 `unreachable_probe_attempts/next_at/last_error`，没有验证 `unreachable_probe_claim_token`/`claimed_at` 被作废。当前 `reset_credential` 也不清理这两个 key；若半开探测 A 已在旧凭据上取得 claim 并持旧快照，用户重新授权把账号恢复为 valid 后，A 返回旧 `invalid_grant` 仍能通过 token 校验，并在 `_settle_unreachable_probe_result` 的 AUTH 分支再次 `mark_credential_invalid`，使刚恢复的账号重新失效并停止同步。现有测试无法发现该竞态（与 code review Round 2 f004 指向同一行为）。
- 建议：补「probe claim 在途 + 重新授权 `reset_credential` + 旧 AUTH 晚到」回归测试，并在凭据更新入口清除/作废 `unreachable_probe_claim_token`/`unreachable_probe_claimed_at`（或给 claim 记录凭据版本/epoch 并在结算时校验）；按该测试红灯修实现后再恢复 AC-0001 打勾。
- 改测方向复核：本轮无「迁就实现」改测。
    - t061 `test_ac004_no_idle_capability_skips_catchup_and_keeps_polling` 的 auth 分支由旧的 valid/`enqueued=1` 改为 invalid/`enqueued=0`，属 t107 AC-0001/AC-0004 的规格变化（永久 AUTH 必须停止被拒凭据的后续同步），不是拿实现输出当预期；`no_idle` 分支仍保留 valid/connected/`enqueued=1`，并新增 `oauth_auth` 覆盖 `OAuthError`，旧 capability-blocked 覆盖未丢失。
    - 旧 OAuth 文本测试替换与旧 `health.recheck_unreachable` 降级测试删除沿用 Round 1 结论；本轮新增 archive AUTH 与 IDLE auth 测试均为规格驱动的行为补充，未发现删除/反转/弱化既有断言。
- 本轮新发现：1 条（1 important，f005）。
- 未进表的提示：`test_ac004_no_idle_capability_skips_catchup_and_keeps_polling` 名称仍含 `keeps_polling`，对 auth 参数已不准确（docstring 已说明），属命名遗留，不影响断言。OAuth 错误日志未用 caplog 单独断言，但当前日志路径仅记录错误码/类型；AC-0007 全量 PG 套件未由 reviewer 完整重跑，见下方复验方式。
- 总体判断：Round 1 四条 minor 均已真实修复，t061 语义变更与 archive/IDLE 自查修复有规格依据；但 f005 的凭据重新授权/在途 claim 竞态仍可让用户重新授权后再次失效，现有测试未覆盖，属未解决 important，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。同步、归档与 IDLE 主路径的 AUTH 终止测试成立，但重新授权与在途半开探测 claim 的竞态无测试，旧探测 AUTH 可在凭据更新后再次置 invalid，见 f005。
- AC-0002：TICK-VALID，re_verified。`test_oauth_200_error_body_permanent_rejections_are_auth` 与 400 参数化共用五个硬编码错误码；`test_oauth_permanent_error_text_is_code_only_and_never_echoes_response_fields` 断言错误文本精确为错误码且不含 `rt-secret`/`Injected-Header`/provider description。
- AC-0003：TICK-VALID，re_verified。AUTH/TRANSPORT/UNKNOWN 四域测试仍在；`test_unreachable_probe_control_deferral_uses_explicit_retry_after` 精确验证 37 秒 CONTROL `retry_after`；`test_unreachable_stale_executor_result_cannot_overwrite_reclaimed_lease` 覆盖旧执行者 token fencing；退避上限 6h 可验证。
- AC-0004：TICK-VALID，re_verified。`test_unreachable_recovery_discovery_is_background_and_paused_probe_starts_no_sync` 断言恢复发现 `execution_origin=background`；`test_traffic_class_derived_from_job_type_and_message_id` 覆盖 background 血缘降级为 BACKGROUND 流量类；`test_unreachable_without_inbox_or_timestamps_probes_discovery_and_dedupes` 验证同 dedupe key 前台优先；后台永久 AUTH 由 archive/IDLE 新用例与既有 background lineage 用例覆盖。
- AC-0005：TICK-VALID，re_verified。暂停账号成功探测与 `test_paused_unreachable_probe_transport_failure_keeps_unreachable_and_advances` 失败探测均有 PG 断言（UNREACHABLE、attempts/next_at 推进、零同步任务）；`settings_redesign.test.tsx` 断言「已暂停·探测失败」与「认证失败」区分；源码检索确认 `health.recheck_unreachable` 已删除。
- AC-0006：TICK-VALID，re_verified。`test_stop_cleans_active_session_whose_execution_thread_exited_but_reader_lives`、`test_stop_aborts_active_and_closing_resources_together`、`test_stop_deadline_logs_lingering_reader_and_records_closing` 继续覆盖活跃 reader 残活、活跃+closing、超时未退出 reader 的 abort/join/日志/registry 处置。
- AC-0007：TICK-VALID，trust_prior。`progress.md` 记录后端完整 PG 套件 2529 passed、2 skipped 与前端/模板/桌面/敏感扫描门禁通过；reviewer 独立复跑本轮新增/受影响 23 个用例全部通过、新增/修改测试文件中的 154 个用例在测试阶段通过（其后环境清理阶段测试 PostgreSQL 被外部关闭，未产生断言失败），未重跑完整 2529 个 PG 用例。

coverage = 6 / 7

verdict: FAIL

## Round 3 (2026-12-01T06:19:35+08:00)

reviewed_scope: ad607c0cce6faa00

- 前轮 finding 复核：
    - t0107_test_f0005：已消除。新增 PG 用例 `test_credential_reset_invalidates_inflight_probe_claim_so_late_auth_cannot_reinvalidate`（`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py:1328`）真实取得 probe claim、调用 `reset_credential`、再以旧 token 晚到 AUTH 结算；断言账号保持 `credential_state=valid`、`sync_enabled=True`、claim token/claimed_at 已清除，证明旧凭据结果被 fencing。`_clear_unreachable_probe_state` 已包含两个 claim key（`src/mail_core/accounts/health.py:49`），手动凭据更新入口 `src/mail_core/accounts/service.py:173` 也调用 `reset_credential`。
    - t0107_test_f0001：已消除状态保持。`tests/mail_core/test_provider_connection_budget_integration.py:432-439` 仍覆盖 `execution_origin=background`/foreground 的流量类分支。
    - t0107_test_f0002：已消除状态保持。`test_paused_unreachable_probe_transport_failure_keeps_unreachable_and_advances` 仍覆盖暂停账号失败结算。
    - t0107_test_f0003：已消除状态保持。OAuth 五个永久码硬编码与集合相等断言仍在。
    - t0107_test_f0004：已消除状态保持。`test_unreachable_probe_control_deferral_uses_explicit_retry_after` 仍精确断言 37 秒 retry_after。
- 改测方向复核：本轮无「迁就实现」改测。
    - 新增 `tests/mail_core/test_account_credentials_unit.py:180`、`:209` 的手动凭据更新恢复测试直接驱动 `update_account`，断言 invalid→valid 及显式 `sync_enabled=False` 覆盖自动恢复，属于 AC-0001「直到凭据更新」的规格驱动补充，不是改旧预期迁就实现。
    - t061 auth 分支保持 Round 2 的规格驱动拆分（capability-blocked 仍保持轮询；permanent/oauth auth 停止同步），旧 capability 断言未丢失；archive/IDLE auth 用例仍直接验证账号失效与批次终止。
- 本轮新发现：0 条。
- 未进表的提示：`test_ac004_no_idle_capability_skips_catchup_and_keeps_polling` 名称仍含 `keeps_polling`，对 auth 参数不准确（docstring 已说明），属命名遗留，不影响断言。AC-0007 的全量 PG 套件未由 reviewer 重新跑完；本轮独立复跑新增/受影响 9 个用例全部通过。
- 总体判断：Round 2 f005 的重新授权/在途 claim 竞态已由 PG 回归测试与生产重置路径共同覆盖，Round 1–2 的 minor 均保持修复；未发现新的 critical/important，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_credential_reset_invalidates_inflight_probe_claim_so_late_auth_cannot_reinvalidate` 覆盖凭据更新与旧 probe AUTH 竞态；`test_update_account_credentials_restores_invalid_credential_and_sync`/`..._explicit_sync_pause...` 覆盖手动凭据恢复；400/200 永久码、worker 终止与 archive/IDLE auth 测试仍在。
- AC-0002：TICK-VALID，re_verified。400 与 200 路径共用硬编码五个永久码，`test_oauth_permanent_error_text_is_code_only_and_never_echoes_response_fields` 断言错误文本只含错误码且不泄露响应敏感字段。
- AC-0003：TICK-VALID，re_verified。AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵测试仍在，`test_unreachable_probe_control_deferral_uses_explicit_retry_after` 精确验证 37 秒 retry_after，`test_unreachable_stale_executor_result_cannot_overwrite_reclaimed_lease` 覆盖 token fencing，退避上限 6h 可验证。
- AC-0004：TICK-VALID，re_verified。`test_unreachable_recovery_discovery_is_background_and_paused_probe_starts_no_sync` 断言恢复发现 background origin；`test_traffic_class_derived_from_job_type_and_message_id` 覆盖 background 流量类；`test_unreachable_without_inbox_or_timestamps_probes_discovery_and_dedupes` 覆盖前台优先合并；后台 AUTH 由 archive/IDLE 用例覆盖。
- AC-0005：TICK-VALID，re_verified。暂停账号成功与失败探测 PG 用例均存在，断言 UNREACHABLE、attempts/next_at 推进且不产生同步任务；`settings_redesign.test.tsx` 断言「已暂停·探测失败」与「认证失败」区分；`health.recheck_unreachable` 已删除。
- AC-0006：TICK-VALID，re_verified。`test_stop_cleans_active_session_whose_execution_thread_exited_but_reader_lives`、`test_stop_aborts_active_and_closing_resources_together`、`test_stop_deadline_logs_lingering_reader_and_records_closing` 覆盖活跃 reader 残活、活跃+closing、超时未退出 reader 的 abort/join/日志/registry 处置。
- AC-0007：TICK-VALID，trust_prior。`progress.md` 记录后端完整 PG 套件 2532 passed、2 skipped 与前端/模板/桌面/敏感扫描门禁通过；reviewer 独立复跑本轮新增/受影响 9 个用例全部通过，但未重跑完整 2532 个 PG 用例。

coverage = 6 / 7

verdict: PASS
