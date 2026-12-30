# Task review t0250（reviewer_focus: 测试）

- task：`t0250_smtp_submission`
- spec：`docs/tasks/t0250_smtp_submission/task.md`
- diff_anchor：`52fb1494124eced9db38ffc5abd14f606b14edf2`
- target：`git diff 52fb1494124eced9db38ffc5abd14f606b14edf2`
- round：1
- reviewed_at：2026-12-30T11:27:00+08:00

reviewed_scope: e8b5845617933a7b

## Findings

### t0250_test_f0001 - 发件身份选择测试未触达实际选择与导航

- 严重度：important
- 锚点：AC-0009、AC-0010、AC-0011
- 位置：`src/frontend/src/lib/sender_identity.test.ts:4`、`src/frontend/src/components/sender_settings.tsx:21`、`tests/e2e/full_stack.spec.ts:664`
- 问题：只有测试调用 selectSender。测试直接传入两条主地址、视图 ID 和已选 ID，未经过候选生成或导航。即使界面从未提供选择、切换时丢失选择或把收件别名列为候选，断言仍通过。设置页按编辑账号显示地址，浏览器只验证连接失败。
- 建议：在实际身份选择入口加载两个可发账号、只收信账号和收件别名。验证候选、单账号与聚合默认值、刷新、显式选中完整地址、切换视图及失效后要求重选。无需实现写信窗口。

### t0250_test_f0002 - 授权后提交绕过实际凭据和账号资格读取

- 严重度：important
- 锚点：AC-0005、AC-0008
- 位置：`tests/mail_core/test_microsoft_oauth.py:520`、`tests/mail_core/test_submission.py:109`、`src/mail_core/accounts/submission.py:181`
- 问题：补授权测试止于 available 标记。提交测试自行构造已启用配置，替换凭据存储和 OAuthTokenClient.get_access_token，固定返回随机令牌。受控 HTTP 端未核验令牌，仅返回 202、超时和 400。即使保存后无法取到补授权令牌，或认证失效被归为拒收，测试照常通过。
- 建议：从补授权保存后的账号调用 submit_for_account，仅在外部协议边界模拟服务，核验实际令牌、提交目的和请求次数。区分授权失效、明确拒绝和超时，停用后断言零新增请求。

## 结论

- 改测方向复核：无。仅新增测试，未删除、反转或弱化既有断言。PG 条件与项目环境一致，`.scratch/pg2.log` 记录 44 项通过，无跳过。失败保存判断同时核对原凭据与启用状态。未见独占、阈值放宽、静默错误或程序赋值替代交互。
- 本轮新发现：2 条。
- 未进表的提示：SMTP 登录替身仅证明路由保存行为，另有 TLS 进程证据支持认证与单次接收。建议补充错误密码提示及 Graph MIME 中 To、Cc 的逐项核对。
- 总体判断：真实浏览器和 TLS 进程证据有效。身份选择、Graph 授权到提交链路缺少可信验证。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0250/verified.log` 第 2、9 项验证无 SMTP 配置可同步、默认关闭，test_smtp_connect_only_does_not_save_or_disclose_password 核对按账号停用。
- AC-0002：TICK-VALID，re_verified。test_smtp_endpoint_change_requires_new_secret 覆盖四种参数变化，test_smtp_connect_only_does_not_save_or_disclose_password 验证预填及换主机时未建连。
- AC-0003：TICK-VALID，re_verified。`.scratch/e2e_t0250/smtp.log` 记录证书拒绝及仅 EHLO、AUTH，浏览器验证失败反馈，接口测试核对秘密未返回。
- AC-0004：TICK-VALID，re_verified。test_smtp_result_and_privacy 核对三类结果与拒收地址，test_disabled_does_not_submit 核对禁用，smtp.log 记录一次 DATA。
- AC-0005：TICK-VOID，re_verified。test_sending_consent_is_optional_and_bound_to_original_account 只读状态，后续提交绕过已保存凭据，见 f0002。
- AC-0006：TICK-VALID，re_verified。test_device_reauthorization_checks_identity_and_preserves_original_on_failure_pg、test_microsoft_errors_are_actionable_and_never_echo_secrets 与补授权测试覆盖身份失败、拒绝、缺权、原凭据保留及关闭状态。
- AC-0007：TICK-VALID，re_verified。test_graph_submission_and_unknown_result 解码实际提交 MIME，核对中文主题、正文、密送及 202 对应 accepted。
- AC-0008：TICK-VOID，re_verified。test_graph_submission_and_unknown_result 绕过认证且未产生认证失效响应，无法证明与拒绝、结果不明可区分，见 f0002。
- AC-0009：TICK-VOID，re_verified。默认偏好有接口回读，实际单账号与聚合入口选择无验证，见 f0001。
- AC-0010：TICK-VOID，re_verified。sender_identity.test.ts 直接提供两条主地址，无法证明候选过滤，见 f0001。
- AC-0011：TICK-VOID，re_verified。sender_identity.test.ts 手动保留选择参数，未观测展示、导航与失效行为，见 f0001。
- AC-0012：TICK-VALID，re_verified。test_identity_and_recipient_validation 拒绝伪造别名，test_disabled_does_not_submit 拒绝无资格账号，原别名发现与检索路径及测试未改。

coverage = 12 / 12

verdict: FAIL

## Round 2 (2026-12-30T11:33:53+08:00)

reviewed_scope: 73abfd0c548f5315

## Findings

无新增发现。

## 结论

- 前轮 finding 复核
    - t0250_test_f0001 已消除。`src/frontend/src/components/Sidebar.tsx:940` 已接入选择器。`src/frontend/src/components/sender_picker.test.tsx:14` 渲染生产组件，点击候选，通过导航状态切换视图，更新响应后验证失效提示。仅替代 HTTP 边界。
    - t0250_test_f0002 已消除。`tests/mail_core/test_microsoft_oauth.py:493` 经过授权、保存和新 DB 会话，调用 submit_for_account，使用生产凭据读取及令牌客户端。受控 HTTP 端核验认证头，依次返回 202 和 401。关闭后再次提交被拒，请求数仍为 2。原协议单测中令牌替身仅用于隔离报文和响应分类。
- 改测方向复核：无。相对基线只新增测试，未删除、跳过或弱化既有断言。PG 条件与隔离环境一致，`.scratch/pg3.log` 记录 45 项通过，`.scratch/frontend3.log` 记录 96 项通过。未发现增大超时、条件放行、静默错误或替代约定交互。
- 本轮新发现：0 条。
- 未进表的提示：初次授权与补授权使用相同模拟访问令牌，建议区分取值，便于单独识别误用旧令牌。Graph MIME 可补充 To 和 Cc 断言。
- 总体判断：两项阻断均已消除。已核对本轮真实 Chromium 全栈及 TLS 进程日志，身份选择和 Graph 提交由组件与 PG 集成测试分别验证。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0250/round_two.log` 第 2、9 项验证未配置发信仍同步及默认关闭，test_smtp_connect_only_does_not_save_or_disclose_password 验证按账号停用。
- AC-0002：TICK-VALID，re_verified。test_smtp_endpoint_change_requires_new_secret 逐项变更连接参数，test_smtp_connect_only_does_not_save_or_disclose_password 验证 Gmail 预填及换主机拒绝连接。
- AC-0003：TICK-VALID，re_verified。`.scratch/e2e_t0250/smtp2.log` 记录证书拒绝和仅认证会话，full_stack.spec.ts:664 验证失败反馈，接口测试核对 422 与列表不含秘密。
- AC-0004：TICK-VALID，re_verified。test_smtp_result_and_privacy 覆盖三类受理结果与拒绝地址，test_disabled_does_not_submit 核对禁用，smtp2.log 记录单次 DATA。
- AC-0005：TICK-VALID，re_verified。test_sending_consent_is_optional_and_bound_to_original_account 从只收信账号补申请 Mail.Send，同身份授权保存后经真实凭据读取提交，受控端返回 202。
- AC-0006：TICK-VALID，re_verified。test_device_reauthorization_checks_identity_and_preserves_original_on_failure_pg、test_microsoft_errors_are_actionable_and_never_echo_secrets 与补授权测试验证拒绝、身份不符、缺权、保留旧凭据及关闭后零新增提交。
- AC-0007：TICK-VALID，re_verified。test_graph_submission_and_unknown_result 解码提交 MIME，检查中文主题、正文、密送及 202 映射为 accepted。
- AC-0008：TICK-VALID，re_verified。test_sending_consent_is_optional_and_bound_to_original_account 验证 401 提示重新授权，test_graph_submission_and_unknown_result 核对 400、超时及请求次数，test_graph_uncertain_protocol_and_refuses_redirect 覆盖协议异常。
- AC-0009：TICK-VALID，re_verified。sender_picker.test.tsx:22 验证聚合默认和单账号优先，sender_identity.test.ts:8 验证无默认时不代选，补授权测试设置默认后从新请求回读。
- AC-0010：TICK-VALID，re_verified。sender_picker.test.tsx:27 对候选列表精确断言仅两条可用主地址，排除只收信账号和别名，test_identity_and_recipient_validation 同时验证别名拒绝。
- AC-0011：TICK-VALID，re_verified。sender_picker.test.tsx:28 点击选项后切回聚合视图仍展示选中地址，移除该身份后提示重新选择。
- AC-0012：TICK-VALID，re_verified。test_identity_and_recipient_validation 拒绝伪造发件人，test_sending_consent_is_optional_and_bound_to_original_account 验证停用后不再外发，收件别名发现与账号搜索路径及既有测试未改。

coverage = 12 / 12

verdict: PASS

## Round 3 (2026-12-30T11:38:54+08:00)

reviewed_scope: d4e7db8b02b6945b

## Findings

无新增发现。

## 结论

- 前轮 finding 复核
    - t0250_test_f0001 保持消除。Sidebar 接入生产选择器，sender_picker.test.tsx 验证候选、点击、导航及身份失效。
    - t0250_test_f0002 保持消除。test_sending_consent_is_optional_and_bound_to_original_account 保留凭据回读、受控端认证头、401 及停用后请求数断言。
    - 针对 t0250_code_f0008，`src/mail_core/accounts/submission.py:206` 在读取资格前锁账号，`tests/mail_core/test_microsoft_oauth.py:541` 在受控端用独立事务尝试锁定同一账号，精确核对 SQLSTATE 55P03。原实现无锁时该探测将成功，导致测试失败。测试验证提交时持锁，获取锁与读取资格的先后次序经静态核对。
- 改测方向复核：无。本轮增加独立事务断言，无延时猜测、重试、跳过或弱化。原 PG 条件由隔离环境满足，`.scratch/pg4.log` 记录 45 项通过。未见删测、恒真断言、绕过关键交互或静默错误。
- 本轮新发现：0 条。
- 未进表的提示：沿用第二轮关于区分模拟令牌和补充 To、Cc 断言的建议。
- 总体判断：当前范围测试可信，真实 Chromium 与 TLS 日志覆盖本次发信设置和受控投递。并发测试使用真实 PG 行锁。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0250/round_three.log` 第 2、9 项确认只收信账号同步及发信默认关闭，test_smtp_connect_only_does_not_save_or_disclose_password 核对账号停用。
- AC-0002：TICK-VALID，re_verified。test_smtp_endpoint_change_requires_new_secret 逐项核验连接参数，test_smtp_connect_only_does_not_save_or_disclose_password 核验预填及换主机未建立连接。
- AC-0003：TICK-VALID，re_verified。`.scratch/e2e_t0250/smtp3.log` 记录证书拒绝及仅认证会话，full_stack.spec.ts:664 检查失败提示，接口测试核验校验错误与列表均不含密码。
- AC-0004：TICK-VALID，re_verified。test_smtp_result_and_privacy 覆盖三类受理结果和拒绝地址，test_disabled_does_not_submit 核对禁用，smtp3.log 记录单次 DATA。
- AC-0005：TICK-VALID，re_verified。test_sending_consent_is_optional_and_bound_to_original_account 验证按需补授权、同一账号保存后读取实际凭据提交及受控端 202。
- AC-0006：TICK-VALID，re_verified。test_device_reauthorization_checks_identity_and_preserves_original_on_failure_pg、test_microsoft_errors_are_actionable_and_never_echo_secrets 与补授权测试核验身份错误、拒绝、缺权、旧凭据保留与关闭后零新增请求。
- AC-0007：TICK-VALID，re_verified。test_graph_submission_and_unknown_result 解码提交 MIME，核验中文主题、正文、密送及 202 受理语义。
- AC-0008：TICK-VALID，re_verified。补授权集成测试验证 401 提示重新授权，test_graph_submission_and_unknown_result 验证拒收、超时及请求次数，test_graph_uncertain_protocol_and_refuses_redirect 核验协议异常。
- AC-0009：TICK-VALID，re_verified。sender_picker.test.tsx:22 检查聚合默认和单账号优先，sender_identity.test.ts:8 验证无默认时不代选，补授权测试通过新请求回读默认偏好。
- AC-0010：TICK-VALID，re_verified。sender_picker.test.tsx:27 精确核对两条可用主地址，排除只收信账号与别名，test_identity_and_recipient_validation 另核验拒绝别名。
- AC-0011：TICK-VALID，re_verified。sender_picker.test.tsx:28 显式选择后切换聚合视图保留完整地址，移除选中账号后提示重选。
- AC-0012：TICK-VALID，re_verified。test_identity_and_recipient_validation 拒绝伪造地址，test_sending_consent_is_optional_and_bound_to_original_account 验证同账号锁冲突及关闭后拒绝提交，收件别名发现和账号检索路径与既有测试保留。

coverage = 12 / 12

verdict: PASS
