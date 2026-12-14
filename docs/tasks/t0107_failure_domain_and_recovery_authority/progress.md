---
tid: "t0107"
slug: "failure_domain_and_recovery_authority"
title: "失败域与后台恢复生命周期权威收口"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0107_failure_domain_and_recovery_authority"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
spec_source_sha: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
depends_on: "t0110"
conflicts_with: "t0108"
spec: "mail_sync_and_storage"
note: "来源：2026-11-30 十天累计改动审阅；OAuth 永久认证失败未入 AUTH、半开恢复破坏后台隔离、暂停账号与 IDLE 关停残留"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t107 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t107 与 t108 登记冲突（worker/main 恢复发现入队同一处）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 107-01：采纳。增加 AUTH 后停止 token 请求与同步重试、API/UI 重新授权状态、非永久错误对照。
- 107-02：采纳。补 AUTH/TRANSPORT/UNKNOWN/CONTROL 结算矩阵、双 Worker claim 过期、旧执行者不回写与重试终止条件。
- 107-03：采纳。选择保留 UNREACHABLE 语义但有界只读复探：成功转 connected，持续失败保持 unreachable 并更新探测时间；候选/claim/结算均覆盖暂停账号，并与凭据失效区分；同步修订 t087 口径。
- 107-04：采纳。活跃会话与既有 closing 资源统一 abort，共享 deadline 显式，不可退出 reader 记录可观测处置；后台永久 AUTH 仍按账号级结算。
- 未采纳项：无。

### 实施笔记（2026-11-30，worktree t107）

- OAuth：`OAuthError` 增加生产者定型 `error_code` 与 `_failure_domain`；400 响应体与 200 `error` 响应体共用 `_oauth_error_code_from_body`/`_oauth_error_code`，永久拒绝码映射 AUTH，错误文本只保留安全错误码，不再回显 `error_description` 或响应原文。
- Worker：AUTH 的 provider_error 与异常边界均以 `fail_job(max_attempts=1)` 终止当前任务；`traffic_class_for_job` 接受 `execution_origin`，后台血缘降级为 BACKGROUND 连接预算。
- 半开恢复：`_claim_unreachable_probe_lease` 返回唯一 token 并写入 `unreachable_probe_claim_token`；结算先校验 token，过期执行者直接返回。新增 AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵、`unreachable_probe_attempts`、`unreachable_probe_next_at`、`unreachable_probe_last_error`，复探指数退避上限 6h。成功恢复发现改为 `execution_origin=background`，暂停账号只恢复连接态不触发同步。
- 暂停账号：候选、claim、结算三处均覆盖 `sync_enabled=false` 且 `credential_state=valid`；invalid 凭据排除。删除无生产调用的 `health.recheck_unreachable`，以 `unreachable_probe_due` / `next_unreachable_probe_delay` 取代。
- IDLE：`IdleWatcherManager.stop()` 统一捕获活跃与 closing 资源，先统一 request_stop + abort，再在显式共享 deadline 内 join 执行线程与 reader；超时残活记录 warning 并保留 closing registry。
- 前端：设置页新增「已暂停·探测失败」健康态与筛选项，与「认证失败」区分。
- Review Round 1 修复：归档 MIME 批次在 provider 构建/fetch 遇到 AUTH 时结算账号失效并终止批次；`record_connectivity_success`/`reset_credential` 清理半开复探调度键；补齐后台流量类、暂停账号失败、CONTROL retry_after、硬编码永久码等测试缺口。
- 同轮自查：IDLE 建连遇到 `PermanentAuthError` 或 AUTH 域异常时同样置凭据失效并停止同步（不再在 blocked 窗口后重试 token）；对应 t061 用例按 t107 语义拆分 capability-blocked 与 auth-blocked。
- Review Round 2 修复：`reset_credential` 与手动凭据更新恢复 `credential_state=valid` 时同时清理/作废在途半开 claim，旧凭据晚到 AUTH 不再把刚重新授权的账号再次置 invalid。
- 测试替换理由：旧 `health.recheck_unreachable` 降级测试随死代码删除整体移除；旧 OAuth 错误文本测试原断言要求回显注入文本，与新脱敏契约冲突，已替换为 400/200 共用脱敏断言。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T00:27:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0107_code_f0001|important|已修|归档 MIME 批次在 provider 构建/fetch 边界读取 AUTH 域，终止批次、账号级失效并返回 provider_error 让 Worker 终止任务|`src/mail_core/blobs/archive.py` `_settle_auth_failure`；`tests/mail_core/test_archive_claim_ownership.py::test_archive_permanent_auth_failure_invalidates_account_and_stops_batch`|
|t0107_code_f0002|minor|已修|连接成功与凭据重置清理半开复探调度键，避免旧退避跨故障周期残留|`src/mail_core/accounts/health.py` `_clear_unreachable_probe_state`；`tests/mail_core/test_account_health_state_machine.py::test_connectivity_success_and_credential_reset_clear_stale_probe_state`|
|t0107_code_f0003|minor|已修|`recheck_unreachable_with_probe` docstring 同步为 `unreachable_probe_due` / 指数退避 / 四域矩阵语义|`src/mail_core/worker/main.py`|
|t0107_test_f0001|minor|已修|补 `execution_origin` 前后台流量类分支断言|`tests/mail_core/test_provider_connection_budget_integration.py`|
|t0107_test_f0002|minor|已修|补暂停账号 TRANSPORT 失败保持 unreachable、推进 attempts/next_at 且不产生同步任务|`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py`|
|t0107_test_f0003|minor|已修|测试内硬编码 AC 五个永久错误码并断言实现集合相等|`tests/mail_core/test_oauth_transport.py`|
|t0107_test_f0004|minor|已修|补 CONTROL `RateLimitedError(retry_after_seconds=37)` 精确结算断言|`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py`|

### Round 2 (2026-12-01T02:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0107_code_f0004|important|已修|`reset_credential`/手动凭据更新清理并作废在途半开 claim，旧凭据晚到 AUTH 不再二次失效账号|`src/mail_core/accounts/health.py` `_clear_unreachable_probe_state`；`src/mail_core/accounts/service.py`；`tests/mail_core/test_t095_watchdog_and_unreachable_recovery.py::test_credential_reset_invalidates_inflight_probe_claim_so_late_auth_cannot_reinvalidate`|
|t0107_test_f0005|important|已修|同一竞态的回归用例覆盖 claim 在途 + 凭据恢复 + 旧 AUTH 晚到；t061 IDLE auth 语义拆分与手动凭据恢复测试均通过|同上；`tests/mail_core/test_account_credentials_unit.py`|

### Round 3 (2026-12-01T05:20:00+08:00)

Round 3 零 finding：code reviewer 与 test reviewer 均 PASS，确认 Round 1/2 的归档 AUTH、复探调度键、IDLE AUTH、在途 claim 与凭据恢复竞态均已修复；AC 逐条 TICK-VALID。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端完整 PG 套件 `scripts/run-mail-core-tests.sh run` **2532 passed, 2 skipped**（3049.97s；跳过项：`/dev/shm` 不可写、Electron 集成模式未启用）；`pytest .repo_template/tests -q -m contract` 通过；`(cd src/frontend && npm test && npx tsc -b && npm run build)` 通过（60 文件 661 passed）；`(cd src/desktop && npm test)` 通过；`python3 scripts/check_doc_sensitive.py docs --check` 0 违规；定向回归 `-k "test_oauth or test_t091 or test_t090 or test_t097 or test_t095 or test_t100 or test_worker_loop or test_sync_retry or test_sync_background or test_provider_connection_budget or test_account_health or test_t102 or test_sync_backend_handler_isolation"` 259 passed。因并行 worktree 会关闭共享测试容器，最终全量复跑使用独立 compose project/端口与 `pg_dump`/`pg_restore` 代理容器映射；相关临时测试脚本改动已还原，不属交付内容。
- 黑盒：`npm --prefix src/frontend run test:e2e` 29 passed。
- review：code/test Round 3 均 PASS（`review_code.md` / `review_test.md`），无未解决 critical/important。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 失败域由生产者定型：OAuth 永久拒绝码在 400/200 两条路径映射 AUTH，AUTH 终止当前任务并停止后续 token/同步；半开恢复按四域矩阵结算并以 claim token fencing，恢复发现继承 background 血缘；暂停账号进入有界只读复探；IDLE stop 统一 abort+join 活跃与 closing 资源。
- 删除 `health.recheck_unreachable`；新增 `unreachable_probe_due` / `next_unreachable_probe_delay` 与 `Account.config` 复探键。
- 遗留：无。

### 长期文档闭环

- specs_index: `docs/specs/mail_sync_and_storage.md` front matter `tasks` 已登记 t107，并同步 t087 连接健康/复探口径。
- blueprint：新增 `docs/blueprint/decisions/20261130_failure_domain_as_single_authority.md`；更新 `architecture.md` 与 `conventions.md` 的账号健康、恢复血缘与暂停复探规则。
