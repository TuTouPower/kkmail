# Task spec

## 背景

t091 已建立 `StructuredFailure` 单一分类，但生产者仍在丢失失败域：OAuth token 端点对 `invalid_grant` 等永久拒绝返回 400（或 200 响应带 `error` 字段）时只生成通用 `OAuthError`，`StructuredFailure.from_exception()` 得到 `domain=unknown`，账号凭据不会置为 invalid，Worker 永久重试且用户看不到重新授权提示。半开恢复同样在下游重新解释异常：`_settle_unreachable_probe_result` 把任何非 AUTH 探测异常都记为连接失败，容量/控制类 deferral 会把健康账号钉回 UNREACHABLE 并推迟复检；恢复 sweep 在探测成功后把文件夹发现任务标为 FOREGROUND，违反 t090 后台隔离；候选查询过滤 `sync_enabled=true`，暂停账号不再有界复核，`health.recheck_unreachable` 已无生产调用。IDLE `stop()` 只对执行线程仍存活的会话调用 abort/join，执行线程先退出而 provider reader 残留时会话被登记为 closing 却不在本次 stop 等待；已有 closing 资源共用单一 deadline，超时后可跳过后续资源的 abort。

根因是失败域与执行血缘在边界之后被重新推断，而不是由生产者定型、由消费者直接使用；恢复流程没有继承触发它的后台身份，暂停账号与凭据失效也没有独立语义。按开发铁律，废除下游猜测式分类与前台发现旁路，让失败域、执行来源和生命周期资源都有单一权威，并定义可量化的重试终止与用户重新授权状态。

## 契约区

### 范围

- OAuth token 端点：把 `invalid_grant`、`invalid_client`、`unauthorized_client`、`interaction_required`、`consent_required` 等永久拒绝映射为 AUTH 域（`PermanentAuthError` 或显式 `_failure_domain`）；AUTH 的当前任务按凭据失效终止而不是重排，账号置 `credential_state=invalid`，停止该账号后续 token 请求与同步重试，直到凭据更新；API/UI 暴露需要重新授权状态。非永久错误（429、5xx、网络）保持可重试。
- 半开恢复：建立 AUTH/TRANSPORT/UNKNOWN/CONTROL 结算矩阵；只有 TRANSPORT 写连接失败；容量/控制类 deferral 释放 claim、设置 retry_after，不改变 connectivity_state、不推进失败时间戳；UNKNOWN 不写健康状态但保留可观测诊断。claim 到期重领后旧执行者的结果不得写入或清除新 claim；定义重试上限或最迟再探测时间。
- 暂停账号：`sync_enabled=false` 的 UNREACHABLE 账号按有界周期发起只读健康探测（不触发同步），候选、claim、结算三处均覆盖；探测成功转 connected，持续失败保持 unreachable 并更新探测时间，UI 区分“已暂停/探测仍失败”与“凭据已失效”。删除无生产调用的 `health.recheck_unreachable`。
- 恢复发现：需要文件夹发现时以 BACKGROUND 入队；与并发前台请求共用 dedupe key 时按 t090 前台优先规则合并；后台发现失败只隔离后台 TRANSPORT，不污染账号健康；永久 AUTH 仍按账号级结算。
- IDLE 关停：stop 对本次捕获的全部活跃会话与已登记 closing 资源统一执行 abort + join；共享 deadline 必须显式，超时未退出的 reader 记录可观测处置；活跃会话执行线程已退出但 reader 存活时同样清理。

### 非范围

- 同步数据投影、Gmail 标签视图与远程推送结算。
- OAuth 授权码/设备码交互 UI 的具体布局。
- 连接预算算法与 bulkhead 容量参数本身。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：OAuth token 端点返回 HTTP 400 `invalid_grant` 时，`StructuredFailure` 为 AUTH 域，当前任务按凭据失效终止而非重排，账号 `credential_state` 置为 invalid，API/UI 暴露需要重新授权状态；该账号不再发起后续 token 请求与同步重试，直到凭据更新。`invalid_client`、`unauthorized_client`、`interaction_required`、`consent_required` 同样归类 AUTH；429/5xx/网络错误仍可重试。
- [x] AC-0002：OAuth token 端点返回 200 但响应体含 `error` 永久拒绝码时，与 AC-0001 同样进入 AUTH；400 与 200 两条路径共用同一脱敏断言，错误文本与日志不包含 refresh token、client secret 或响应原文中的敏感字段。
- [x] AC-0003：半开探测按 AUTH/TRANSPORT/UNKNOWN/CONTROL 矩阵结算：AUTH 置凭据失效；TRANSPORT 记录连接失败并按上限推进；UNKNOWN 只留诊断不改健康；CONTROL/容量只释放 claim 并按 retry_after 重试。claim 到期被两个 Worker 重领时，旧执行者的结果不得回写、不得清除新 claim；重试上限或最迟再探测时间可验证。
- [x] AC-0004：半开恢复成功后需要文件夹发现时，入队任务 `execution_origin=background`；与并发前台请求共用 dedupe key 时按 t090 前台优先规则合并；后台发现失败不会以 FOREGROUND 身份污染账号连接状态或占用前台连接槽位；后台永久 AUTH 仍触发账号级凭据失效。
- [x] AC-0005：`sync_enabled=false` 且 `connectivity_state=unreachable` 的账号在时钟推进后进入有界只读复探；探测成功转 connected，持续失败保持 unreachable 但更新探测时间；复核不触发任何同步任务；UI 区分暂停/探测失败与凭据失效；候选、claim、结算均覆盖暂停账号；`health.recheck_unreachable` 不再作为无调用死代码存在。
- [x] AC-0006：`IdleWatcherManager.stop()` 对活跃会话与已登记 closing 资源统一 abort；执行线程已退出但 provider reader 仍存活的活跃会话也被 abort 与 join；共享关停时限内合作退出的 reader 全部 join，超时未退出的 reader 有明确日志/状态处置，stop 不静默跳过。
- [x] AC-0007：后端完整 PG 套件与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。OAuth 用 stub 响应覆盖 400/200 错误体；半开恢复用 PG、假时钟、双 Worker 与 stub provider；IDLE 关停用受控 provider/reader 线程。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `StructuredFailure.from_exception(OAuthError(status=400, phase=http))` 为 `domain=unknown`，`account_failure_kind()` 返回 `none`。Codex 审阅 107-01..107-04 已纳入本规格（见 progress.md）。

### 有意不测

- 真实 Microsoft/Google 账号的令牌撤销：由 token 端点 stub 覆盖，真实外部行为不纳入自动门禁。
- 真实网络故障下的半开时序：用可控异常、假时钟与 PG 时序测试替代。
- 真实浏览器重新授权 UI：只验收 API/状态投影，具体 UI 交互由账户设置 task 承担。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- OAuth：新增 400 `invalid_grant`、200 error body、invalid_client、429/5xx 对照用例，断言失败域、账号健康、停止重试与脱敏。
- Worker：扩展 `test_t095_watchdog_and_unreachable_recovery.py` 覆盖四域矩阵、容量 deferral、双 Worker claim 过期、background origin、front/background 同 key 合并、暂停账号复探。
- IDLE：新增活跃会话执行线程先退出、reader 残活、活跃+closing 同时存在、reader 超时未退出的 stop 用例。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。OAuth 错误码语义、半开 claim 与 IDLE 生命周期已在仓库与上游文档中核实。

### 风险与回退

- 风险：AUTH 范围扩大可能把临时 token 端点错误误判为永久失效；暂停账号复探增加少量外部请求；IDLE stop 可能延长关闭时间；共享 deadline 可能留下不可退出的 reader。
- 回退：撤回实现 commit；OAuth 保持原分类，半开恢复保持原行为，IDLE 关停恢复 t100/p110 路径。

### 依赖与约束

- 依赖 t091/t095/t097/t100/t102 的现有失败域、半开租约与 IDLE 生命周期实现。
- 依赖 t110 作为共享 full PG 基线（翻译 API 测试签名修复）。
- 约束：失败域只由生产者定型，消费者不得基于异常文本或异常类型名再分类；后台恢复不得使用 FOREGROUND；claim 结算必须校验当前 lease 持有者。

### Finalization 时更新的 blueprint

- `docs/blueprint/decisions/YYYYMMDD_failure_domain_as_single_authority.md`：失败生产者定型、消费者只读域与 AUTH 后停止重试的决策。
- `docs/blueprint/architecture.md`：Worker 恢复流程的 execution_origin 继承、front/background 合并与账号健康权威。
- `docs/blueprint/conventions.md`：账号健康章节补充 AUTH/TRANSPORT/UNKNOWN/CONTROL 结算规则与暂停账号复探语义。
