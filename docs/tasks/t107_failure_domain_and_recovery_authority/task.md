# Task spec

## 背景

t091 已建立 `StructuredFailure` 单一分类，但生产者仍在丢失失败域：OAuth token 端点对 `invalid_grant` 等永久拒绝返回 400（或 200 响应带 `error` 字段）时只生成通用 `OAuthError`，`StructuredFailure.from_exception()` 得到 `domain=unknown`，账号凭据不会置为 invalid，Worker 永久重试且用户看不到重新授权提示。半开恢复同样在下游重新解释异常：`_settle_unreachable_probe_result` 把任何非 AUTH 探测异常都记为连接失败，容量/控制类 deferral 会把健康账号钉回 UNREACHABLE 并推迟复检；恢复 sweep 在探测成功后把文件夹发现任务标为 FOREGROUND，违反 t090 后台隔离；候选查询过滤 `sync_enabled=true`，暂停账号不再有界复核，`health.recheck_unreachable` 已无生产调用。IDLE `stop()` 只对执行线程仍存活的会话调用 abort/join，执行线程先退出而 provider reader 残留时会话被登记为 closing 却不在本次 stop 等待。

根因是失败域与执行血缘在边界之后被重新推断，而不是由生产者定型、由消费者直接使用；恢复流程也没有继承触发它的后台身份。按开发铁律，废除下游猜测式分类与前台发现旁路，让失败域、执行来源和生命周期资源都有单一权威。

## 契约区

### 范围

- OAuth token 端点：把 `invalid_grant`、`invalid_client`、`unauthorized_client`、`interaction_required`、`consent_required` 等永久拒绝映射为 AUTH 域（`PermanentAuthError` 或显式 `_failure_domain`），安全诊断保留、令牌不进入错误文本。
- 半开恢复：只有 TRANSPORT 域异常写连接失败；容量/控制类 deferral 只释放 claim 与设置 retry_after，不改变 connectivity_state、不推进失败时间戳；恢复成功后需要发现时以 BACKGROUND 入队。
- 暂停账号：`sync_enabled=false` 的 UNREACHABLE 账号仍有有界复核路径（只做健康探测，不触发同步），或显式废除该状态语义并同步 AC；删除无生产调用的 `health.recheck_unreachable`。
- IDLE 关停：stop 对本次捕获的全部活跃会话与已登记 closing 资源统一执行 abort + join；执行线程已退出但 reader 存活时也必须清理。

### 非范围

- 同步数据投影、Gmail 标签视图与远程推送结算。
- OAuth 授权码/设备码交互 UI。
- 连接预算算法与 bulkhead 容量参数本身。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：OAuth token 端点返回 HTTP 400 `invalid_grant` 时，`StructuredFailure` 为 AUTH 域，账号 `credential_state` 置为 invalid，后续同步不再无限重试；`invalid_client`、`unauthorized_client`、`interaction_required`、`consent_required` 同样归类 AUTH。
- [ ] AC-002：OAuth token 端点返回 200 但响应体含 `error` 永久拒绝码时，与 AC-001 同样进入 AUTH；错误文本与日志不包含 refresh token、client secret 或响应原文中的敏感字段。
- [ ] AC-003：半开探测遇到 `ProviderCapacityUnavailable` 等容量/控制类 deferral 时，不调用 `record_connectivity_failure`、不推进失败时间戳、不把账号钉回 UNREACHABLE；仅释放 claim 并按 retry_after 重试。
- [ ] AC-004：半开恢复成功后需要文件夹发现时，入队任务 `execution_origin=background`；该任务失败不会以 FOREGROUND 身份污染账号连接状态或占用前台连接槽位。
- [ ] AC-005：`sync_enabled=false` 且 `connectivity_state=unreachable` 的账号在一个有界周期后不再永久停留 UNREACHABLE（降级或恢复为 connected），且复核过程不触发同步任务；`health.recheck_unreachable` 不再作为无调用死代码存在。
- [ ] AC-006：`IdleWatcherManager.stop()` 对执行线程已退出但 provider reader 仍存活的活跃会话执行 abort 与 join，stop 返回时不存在该会话的存活 reader 线程。
- [ ] AC-007：后端完整 PG 套件与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。OAuth 用 stub 响应覆盖 400/200 错误体；半开恢复用 PG 与 stub provider；IDLE 关停沿用受控 provider/reader 线程测试。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `StructuredFailure.from_exception(OAuthError(status=400, phase=http))` 为 `domain=unknown`，`account_failure_kind()` 返回 `none`。

### 有意不测

- 真实 Microsoft/Google 账号的令牌撤销：由 token 端点 stub 覆盖，真实外部行为不纳入自动门禁。
- 真实网络故障下的半开时序：用可控异常与 PG 时序测试替代。

### 测试策略

- OAuth：新增 400 `invalid_grant`、200 error body、invalid_client 等参数化用例，断言失败域、账号健康与脱敏。
- Worker：扩展 `test_t095_watchdog_and_unreachable_recovery.py` 覆盖容量 deferral、background origin、暂停账号复核。
- IDLE：新增活跃会话执行线程先退出、reader 残活的 stop 用例，禁止手动预登记 closing 绕过路径。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。OAuth 错误码语义与现有半开/IDLE 契约已在仓库与上游文档中核实。

### 风险与回退

- 风险：AUTH 范围扩大可能把临时 token 端点错误误判为永久失效；暂停账号复核可能增加少量外部请求；IDLE stop 延长关闭时间。
- 回退：撤回实现 commit；OAuth 保持原分类，半开恢复保持原行为，IDLE 关停恢复 t100/p110 路径。

### 依赖与约束

- 依赖 t091/t095/t097/t100/t102 的现有失败域、半开租约与 IDLE 生命周期实现。
- 约束：失败域只由生产者定型，消费者不得基于异常文本或异常类型名再分类；后台恢复不得使用 FOREGROUND。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_failure_domain_as_single_authority.md`：失败生产者定型与消费者只读域的决策。
- `docs/blueprint/architecture.md`：Worker 恢复流程的 execution_origin 继承与账号健康权威。
- `docs/blueprint/conventions.md`：账号健康章节补充 AUTH/TRANSPORT/CONTROL 结算规则。
