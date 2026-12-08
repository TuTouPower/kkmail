# 20261130 失败域作为单一权威与恢复血缘收口

## 背景

t091 建立了 `StructuredFailure` 单一分类，但 OAuth token 端点对 `invalid_grant` 等永久拒绝只产生通用 `OAuthError`，下游 `from_exception()` 得到 `domain=unknown`，账号凭据不会失效，Worker 永久重试。半开恢复、暂停账号复探与 IDLE 关停也在边界之后重新推断失败域或执行来源：非 AUTH 探测异常一律记为连接失败，容量 deferral 把健康账号钉回 `unreachable`，恢复发现以 FOREGROUND 入队，暂停账号没有有界复核，IDLE `stop()` 只等待执行线程而遗漏 reader。

## 决策

1. **失败域由生产者定型**：OAuth token 端点在 400 响应体和 200 `error` 响应体两处解析受控错误码，`invalid_grant` / `invalid_client` / `unauthorized_client` / `interaction_required` / `consent_required` 直接标记 AUTH（`_failure_domain` + `OAuthError.code`）；消费者只读 `StructuredFailure.domain`，不再基于异常文本或类型名二次分类。429 / 5xx / 网络错误保持 CONTROL / TRANSPORT 可重试语义。

2. **AUTH 终止当前执行**：AUTH 结算置 `credential_state=invalid`、`sync_enabled=false`，当前 WorkerJob 以 `fail_job(max_attempts=1)` 终止而不是重排；后续 token 请求、同步任务、patrol、IDLE、归档 MIME 批次与半开复探候选都排除 invalid 凭据，直到重新授权或凭据更新。归档 MIME 批次在 provider 构建/fetch 边界读取 AUTH 域，失效所属账号、释放同批其他账号 claim 并以 `provider_error` 终止批次。凭据更新（OAuth 重新授权或手动凭据修改）恢复 `credential_state=valid`、清理在途半开 claim 与复探调度键，避免旧凭据的晚到 AUTH 再次失效账号。

3. **半开探测四域矩阵**：AUTH 置凭据失效；TRANSPORT 记录连接失败并推进指数复探（上限 6h）；UNKNOWN 只写 `unreachable_probe_last_error` 诊断，不改连接态与失败时间戳；CONTROL/容量只释放 claim 并按 `retry_after` 重试。claim 携带唯一 token，结算必须匹配当前 token，过期执行者不得回写或清除新 claim。

4. **恢复血缘继承后台身份**：半开恢复成功后需要目录发现时以 `execution_origin=background` 入队；与前台请求同 dedupe key 时由既有合并规则保留前台优先。后台执行来源同时把 provider 流量降级为 BACKGROUND 连接预算，不占前台保留槽位；后台 TRANSPORT 不污染账号健康，后台 AUTH 仍按账号级结算。

5. **暂停账号有界只读复探**：`sync_enabled=false` 且凭据有效的 `unreachable` 账号进入候选/claim/结算三处，只做只读探测，不触发任何同步任务；成功转 `connected`，持续 TRANSPORT 失败保持 `unreachable` 并更新探测时间。UI 用「已暂停·探测失败」与「认证失败」区分暂停探测失败和凭据失效。删除无生产调用的 `health.recheck_unreachable` 空降级路径。

6. **IDLE 关停统一资源清单**：`IdleWatcherManager.stop()` 在显式共享 deadline 内对本次捕获的活跃会话与已登记 closing 资源统一 abort + join，包括执行线程已退出但 reader 残活的会话；超时未退出的 reader 记录 warning 并保留在 closing registry。

## 影响

- 可观察契约见 `docs/tasks/t0107_failure_domain_and_recovery_authority/task.md`。
- `health.recheck_unreachable` 删除；新增 `unreachable_probe_due` / `next_unreachable_probe_delay` 与 `Account.config` 复探键。
- `traffic_class_for_job` 新增 `execution_origin` 参数：后台来源的同步任务使用 BACKGROUND 连接预算。
- 语义失效的旧测试（15 分钟空降级、FOREGROUND 恢复发现、旧 OAuth 错误文本含 description）按 TDD 规则整体替换并注明理由。
