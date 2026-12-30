# Task review t0250（reviewer_focus: 代码）

- task：`t0250_smtp_submission`
- spec：`docs/tasks/t0250_smtp_submission/task.md`
- diff_anchor：`52fb1494124eced9db38ffc5abd14f606b14edf2`
- target：`git diff 52fb1494124eced9db38ffc5abd14f606b14edf2`
- round：1
- reviewed_at：2026-12-30T11:27:46+08:00

reviewed_scope: e8b5845617933a7b

## Findings

### t0250_code_f0001 - 收件上下文没有实际发件身份选择入口

- 严重度：important
- 锚点：AC-0009、AC-0011
- 位置：`src/frontend/src/lib/sender_identity.ts:5`、`src/frontend/src/components/sender_settings.tsx:55`、`docs/specs/inbox_ui_and_search.md:129`
- 问题：selectSender 只有单测调用。账号编辑只展示当前账号和默认设置按钮。聚合入口没有选择动作，也没有跨视图保存已选身份或提示失效的状态。文档已宣称支持这些行为。
- 建议：在收件视图提供可操作的发件身份选择，使用可用候选和独立选择状态，失效时提示重选。无需写信界面。

### t0250_code_f0002 - SMTP 校验失败时可能原样返回密码

- 严重度：important
- 锚点：AC-0003
- 位置：`src/mail_core/accounts/submission.py:28`、`src/mail_core/api/senders.py:67`、`src/mail_core/api/app.py:153`
- 问题：携带 password 但缺少必填 username 时，Pydantic 缺字段错误的 input 是原始请求体。FastAPI 默认 422 处理直接序列化 exc.errors()，校验发生在业务异常捕获前，SecretStr 无法遮盖原始输入。
- 建议：对该接口校验异常仅返回安全字段名和固定提示，排除 input、原始请求体及上下文。

### t0250_code_f0003 - Graph 提交与重新授权并发时可能永久互等

- 严重度：important
- 锚点：行为缺陷，提交无法完成且账号编辑阻塞
- 位置：`src/mail_core/accounts/submission.py:166`、`src/mail_core/accounts/submission.py:187`、`src/mail_core/providers/oauth.py:219`、`src/mail_core/accounts/oauth_flow.py:913`、`src/mail_core/accounts/oauth_flow.py:945`
- 问题：提交事务持 sender 行锁，随后用独立事务等待账号凭据锁。重授权事务先持账号凭据锁，再更新同一 sender 行。外层提交事务在应用内等待内层事务，DB 无完整等待环可供检测。手动替换凭据同样受影响。
- 建议：统一按账号、凭据顺序串行化修改。避免持 sender 写锁时跨事务读取账号凭据。

### t0250_code_f0004 - 删除账号期间首次保存 SMTP 会遗留凭据

- 严重度：important
- 锚点：行为缺陷，账号已删除却保存发信秘密
- 位置：`src/mail_core/api/senders.py:69`、`src/mail_core/api/senders.py:79`、`src/mail_core/accounts/service.py:257`、`src/mail_core/accounts/service.py:270`
- 问题：首次配置尚在等待认证时，删除事务查不到 sender 行，直接删除账号。认证返回后仍写入无外键的 CredentialSecret 并报告成功。
- 建议：保存和删除在读取关联凭据前统一锁定账号并复核存在性，删除时按同一顺序清理。

### t0250_code_f0005 - 发件配置列表对每个账号分别加锁查库

- 严重度：important
- 锚点：行为缺陷，单账号测试 SMTP 时其他账号设置也可能无法打开
- 位置：`src/mail_core/api/senders.py:62`、`src/mail_core/api/senders.py:72`、`src/mail_core/security/credentials.py:354`、`src/frontend/src/components/sender_settings.tsx:21`
- 问题：编辑单个账号请求完整列表，逐个账号执行 advisory lock 和 FOR UPDATE，读完才释放。即使没有配置也要两次 SQL。任一账号测试连接持锁等待网络时，整个列表阻塞。
- 建议：为列表批量只读加载配置，避免遍历加锁。单账号编辑按需取详情。

### t0250_code_f0006 - Graph 异常响应未可靠判为未知

- 严重度：important
- 锚点：AC-0008
- 位置：`src/mail_core/accounts/submission.py:123`、`src/mail_core/net/http_client.py:154`
- 问题：提交后只收到损坏状态行时，http.client.BadStatusLine 属于 HTTPException，未被 OSError 捕获。另有 max_redirects=0 被提升为 1，302 后续 GET 若返回 202，会误报原 POST 已受理。
- 建议：拒绝跟随提交重定向，对协议解析失败及非原始提交响应返回 unknown。

### t0250_code_f0007 - 多个已复杂函数继续增加分支

- 严重度：minor
- 锚点：圈复杂度 ≥15 且新增分支
- 位置：`src/mail_core/accounts/microsoft_oauth.py:339`、`src/mail_core/accounts/oauth_flow.py:282`、`src/mail_core/accounts/service.py:202`、`src/mail_core/accounts/submission.py:53`、`src/frontend/src/components/settings_account_form.tsx:496`
- 问题：按函数体分支与短路近似，stage_verified_response 34、start_oauth_flow 46、update_account 33、envelope 17、AccountDialog 81。
- 建议：按权限核验、信封解析、账号表单职责拆分。

## 结论

- 本轮新发现：7 条。
- 未进表的提示：净增超限文件为 src/frontend/src/components/settings_account_form.tsx 513 行、src/mail_core/accounts/microsoft_oauth.py 441 行、src/mail_core/accounts/oauth_flow.py 962 行、src/mail_core/accounts/service.py 600 行、tests/e2e/full_stack.spec.ts 690 行。OpenAPI 与生成类型排除。submit 约 11、SenderSettings 约 12，begin_device_authorization、consume_oauth_flow_for_reauthorize 已超 15 但未增加分支。
- 总体判断：静态复核安全、正确性、接口契约、资源、架构、异常处理及文档，发现身份交互缺失、秘密回显和并发等阻断问题。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。src/mail_core/api/senders.py:90 按账号停用，未触及原收信配置。
- AC-0002：TICK-VALID，re_verified。src/mail_core/api/senders.py:23 提供预填，src/mail_core/accounts/submission.py:41 逐项匹配端点才复用秘密。
- AC-0003：TICK-VOID，re_verified。src/mail_core/api/senders.py:67 校验失败有秘密回显风险，见 f0002。
- AC-0004：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:136 先检查资格再投递，151 至 156 行区分拒收结果。
- AC-0005：TICK-VALID，re_verified。src/mail_core/accounts/oauth_flow.py:371 按需扩展授权，src/mail_core/accounts/microsoft_oauth.py:382 校验原账号。
- AC-0006：TICK-VALID，re_verified。src/mail_core/accounts/microsoft_oauth.py:339 缺授权提前失败，src/mail_core/accounts/oauth_flow.py:945 仅确认保存后修改资格。
- AC-0007：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:119 序列化完整 MIME，125 行将 202 标记为受理。
- AC-0008：TICK-VOID，re_verified。src/mail_core/accounts/submission.py:130 未涵盖响应协议异常，见 f0006。
- AC-0009：TICK-VOID，re_verified。src/frontend/src/lib/sender_identity.ts:5 未接入实际入口，见 f0001。
- AC-0010：TICK-VALID，re_verified。src/mail_core/api/senders.py:49 只以账号主地址和启用状态判断候选资格，未读取别名。
- AC-0011：TICK-VOID，re_verified。src/frontend/src/components/sender_settings.tsx:55 只展示编辑账号，缺少跨视图选择状态，见 f0001。
- AC-0012：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:58 严格匹配主地址，184 行重新读取账号，别名与搜索路径未改。

coverage = 12 / 12

verdict: FAIL

## Round 2 (2026-12-30T11:34:11+08:00)

reviewed_scope: 73abfd0c548f5315

## Findings

### t0250_code_f0008 - Graph 资格检查和凭据读取之间可切换授权

- 严重度：important
- 锚点：AC-0012。失效身份可继续用新凭据提交。
- 位置：`src/mail_core/accounts/submission.py:204`、`src/mail_core/accounts/submission.py:125`、`src/mail_core/accounts/service.py:202`、`src/mail_core/providers/oauth.py:219`
- 问题：取消 sender 行锁后，提交先读取 enabled=true。此时另一事务手动替换 Graph refresh_token 并停用发信，提交事务随后用相同 credential_ref 在独立事务读取新凭据。新凭据若能取得令牌，即向 /me/sendMail 提交，跳过针对新授权的身份核对。这个时序会把旧资格与新令牌组合，超出已在途请求的范围。
- 建议：提交路径先锁账号行，再读资格和取令牌，与账号编辑、重授权、停用保持同一顺序，不再持 sender 行锁等待账号凭据。

## 结论

- t0250_code_f0001 已消除。src/frontend/src/components/Sidebar.tsx:940 接入选择器，src/frontend/src/components/sender_picker.tsx:21 保留显式身份。
- t0250_code_f0002 已消除。src/mail_core/api/app.py:154 对 SMTP 校验错误返回固定提示。
- t0250_code_f0003 原互等已消除。src/mail_core/accounts/submission.py:181 只读配置。并发替换凭据的新问题另见 f0008。
- t0250_code_f0004 已消除。src/mail_core/api/senders.py:88 与 src/mail_core/accounts/service.py:257 在写入和删除前锁同一账号。
- t0250_code_f0005 已消除。src/mail_core/api/senders.py:63 预载关联行，src/mail_core/security/credentials.py:110 通过同会话主键读取。
- t0250_code_f0006 已消除。src/mail_core/accounts/submission.py:135 拦截重定向，141 行处理协议异常。
- t0250_code_f0007 信封校验已拆分，其余分支复杂度留待 t0269。
- 本轮新发现：1 条。
- 未进表的提示：净增超限文件另有 src/frontend/src/components/Sidebar.tsx 1184 行、tests/mail_core/test_microsoft_oauth.py 601 行。第一轮提示的其余文件行数未变，继续排除生成物。新选择器未达 15 分支阈值。
- 总体判断：静态复核安全、正确性、接口、性能、架构、异常和文档，凭据并发替换仍会破坏授权边界。
- 系统性 follow-up：t0269。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。src/mail_core/api/senders.py:104 按账号停用，保留收信凭据。
- AC-0002：TICK-VALID，re_verified。src/mail_core/api/senders.py:23 预填域名，src/mail_core/accounts/submission.py:45 核验旧凭据绑定参数。
- AC-0003：TICK-VALID，re_verified。src/mail_core/api/senders.py:84 仅登录并关闭，src/mail_core/api/app.py:154 屏蔽原始校验输入。
- AC-0004：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:147 核对启用状态，162 至 167 行区分 SMTP 结果。
- AC-0005：TICK-VALID，re_verified。src/mail_core/accounts/oauth_flow.py:371 按需申请，src/mail_core/accounts/microsoft_oauth.py:382 校验原身份。
- AC-0006：TICK-VALID，re_verified。src/mail_core/accounts/microsoft_oauth.py:339 提前拒绝缺权响应，src/mail_core/accounts/oauth_flow.py:945 确认后保存。
- AC-0007：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:130 保留 MIME，136 行仅把 202 视为受理。
- AC-0008：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:135 拒绝跳转，137 至 142 行区分认证失败、拒收和未知状态。
- AC-0009：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:21 使用账号上下文或默认偏好，src/mail_core/api/senders.py:118 持久化偏好。
- AC-0010：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:19 仅保留可用主账号，src/mail_core/api/senders.py:49 读取主地址。
- AC-0011：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:25 提示失效并保留独立选择，28 行显示完整地址。
- AC-0012：TICK-VOID，re_verified。src/mail_core/accounts/submission.py:204 未锁定账号，权限与实际凭据可不一致，见 f0008。

coverage = 12 / 12

verdict: FAIL

## Round 3 (2026-12-30T11:38:50+08:00)

reviewed_scope: d4e7db8b02b6945b

## Findings

无新增发现。

## 结论

- t0250_code_f0001 已消除。src/frontend/src/components/Sidebar.tsx:940 挂载选择器，显式选择由独立状态保存。
- t0250_code_f0002 已消除。src/mail_core/api/app.py:154 保留 SMTP 专用校验提示。
- t0250_code_f0003 已消除。src/mail_core/accounts/submission.py:181 仍只读发件配置，取令牌前未持发件凭据行锁。
- t0250_code_f0004 已消除。src/mail_core/api/senders.py:88 与 src/mail_core/accounts/service.py:257 统一先锁账号。
- t0250_code_f0005 已消除。src/mail_core/api/senders.py:63 批量预载发件凭据。
- t0250_code_f0006 已消除。src/mail_core/accounts/submission.py:135 拦截重定向，141 行处理 HTTP 协议异常。
- t0250_code_f0007 已拆分信封校验，其他复杂度遗留由 t0269 跟进。
- t0250_code_f0008 已消除。src/mail_core/accounts/submission.py:206 在读取发件资格前刷新并锁定账号。手动替换凭据、重新授权及停用分别在 src/mail_core/accounts/service.py:153、src/mail_core/mail/application/accounts.py:401、src/mail_core/api/senders.py:101 先锁同一行。tests/mail_core/test_microsoft_oauth.py:547 使用第二个事务尝试 NOWAIT 取锁。
- 本轮新发现：0 条。
- 未进表的提示：超限文件 src/frontend/src/components/Sidebar.tsx 1184 行、src/frontend/src/components/settings_account_form.tsx 513 行、src/mail_core/accounts/microsoft_oauth.py 441 行、src/mail_core/accounts/oauth_flow.py 962 行、src/mail_core/accounts/service.py 600 行、tests/e2e/full_stack.spec.ts 690 行、tests/mail_core/test_microsoft_oauth.py 611 行。排除生成的 OpenAPI 和类型。新锁未增加控制流分支，复杂度提示沿用第二轮。
- 总体判断：静态复核权限、协议、接口契约、性能与资源、架构、异常处理及文档，未见剩余阻断项。发信期间账号写操作会等待该账号提交事务结束。
- 系统性 follow-up：t0269。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。src/mail_core/api/senders.py:104 仅关闭当前账号外发，收信凭据未修改。
- AC-0002：TICK-VALID，re_verified。src/mail_core/api/senders.py:23 提供预设，src/mail_core/accounts/submission.py:45 仅原端点和用户名匹配时复用凭据。
- AC-0003：TICK-VALID，re_verified。src/mail_core/api/senders.py:84 登录后关闭，src/mail_core/accounts/submission.py:106 分类提示，src/mail_core/api/app.py:154 隐藏校验输入。
- AC-0004：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:147 拒绝无资格账号，162 至 167 行区分接受、部分及全部拒收。
- AC-0005：TICK-VALID，re_verified。src/mail_core/accounts/oauth_flow.py:371 按需申请权限，src/mail_core/accounts/microsoft_oauth.py:382 核对原账号身份。
- AC-0006：TICK-VALID，re_verified。src/mail_core/accounts/microsoft_oauth.py:339 提前拒绝缺权响应，src/mail_core/accounts/oauth_flow.py:945 仅确认保存时更新发信资格。
- AC-0007：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:130 发送完整 MIME，136 行将 202 标为已受理。
- AC-0008：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:135 拒绝跳转，137 至 142 行区分认证、拒收与未知，不重发。
- AC-0009：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:21 按视图和显式选择解析身份，src/mail_core/api/senders.py:118 持久化默认账号。
- AC-0010：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:19 只保留可用身份，src/mail_core/api/senders.py:49 仅取账号主地址。
- AC-0011：TICK-VALID，re_verified。src/frontend/src/components/sender_picker.tsx:25 失效时提示重选，28 行展示完整选择地址，导航不改 senderId。
- AC-0012：TICK-VALID，re_verified。src/mail_core/accounts/submission.py:206 先锁账号再读授权，62 行核对唯一主地址，收件别名与搜索逻辑未改。

coverage = 12 / 12

verdict: PASS
