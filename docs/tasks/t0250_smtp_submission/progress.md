---
tid: "t0250"
slug: "smtp_submission"
title: "多账号发信接入与发件身份选择"
kind: "entry"
created_at: "2026-12-30T10:37:56+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0250_smtp_submission"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "52fb1494124eced9db38ffc5abd14f606b14edf2"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: ""
conflicts_with: "t0259,t0260,t0264"
spec: "account_connection,inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

集成发信通道、按账号启停和发件选择。草稿、写信窗口和真实邮箱投递由 t0253 验证。微软补授权使用隔离授权回执。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T11:32:12+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0250_code_f0001|important|已修|侧栏提供真实身份选择，导航保留显式选择，失效需重选|sender_picker.tsx|
|t0250_code_f0002|important|已修|发信配置校验失败只返回固定提示|api/app.py|
|t0250_code_f0003|important|已修|提交只读凭据，避免持有发件配置写锁等待微软令牌|accounts/submission.py|
|t0250_code_f0004|important|已修|首次保存复核并锁定账号，删除使用同一行锁|api/senders.py、accounts/service.py|
|t0250_code_f0005|important|已修|批量关联加载，避免逐账号加锁|api/senders.py|
|t0250_code_f0006|important|已修|拒绝重定向，协议异常返回未知|accounts/submission.py|
|t0250_code_f0007|minor|遗留|信封已拆分，授权和编辑校验的进一步整理独立跟进|t0269|
|t0250_test_f0001|important|已修|覆盖实际选择器、跨视图与失效|sender_picker.test.tsx|
|t0250_test_f0002|important|已修|补授权后读取真实持久化凭据调用受控提交端，验证认证失效和关闭|test_microsoft_oauth.py|

### Round 2 (2026-12-30T11:34:11+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0250_code_f0008|important|已修|提交先锁账号再检查发信资格，与编辑、停用、重授权和删除一致。独立数据库事务验证提交期间无法替换身份|accounts/submission.py、test_microsoft_oauth.py|

### Round 3 (2026-12-30T11:39:34+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PG 测试 test_submission、test_microsoft_oauth、test_device_oauth_poll_locking、test_oauth_flow_locking 共 45 项通过。Vitest 发件选择、侧栏与账号表单 96 项通过。前端 build、lint、OpenAPI 双向检查与文档敏感信息检查通过。
- 黑盒：scripts/run_full_stack_e2e.py 启动 FastAPI、Worker、隔离 PostgreSQL 和 IMAP，Chromium 登录、添加账号、编辑并测试失败的 SMTP 连接，状态保持未启用，9 项通过。另用本机隔离 TLS 收件端检查证书拒绝、认证不投递和单次受理。证据见 .scratch/e2e_t0250/round_three.log 和 .scratch/e2e_t0250/smtp3.log。
- review：第 3 轮代码与测试审阅均 PASS，12 项 AC 通过。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成 SMTP 和微软发信接入，支持连接验证、默认身份及显式选择。维护建议见 t0269。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
