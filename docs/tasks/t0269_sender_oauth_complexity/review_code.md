# Task review t0269（reviewer_focus: 代码）

- task：`t0269_sender_oauth_complexity`
- spec：`docs/tasks/t0269_sender_oauth_complexity/task.md`
- diff_anchor：`a392fc05b1e51f07900d43ef798aea52ed3a7557`
- target：`git diff a392fc05b1e51f07900d43ef798aea52ed3a7557`
- round：1
- reviewed_at：2026-12-30T17:59:13+08:00

reviewed_scope: 7e1ee516c046936e

## Findings

无（0 条）。

## 结论

- 本轮新发现：0 条
- 未进表的提示：文件过大（按阈值规则不进 finding 表）：`src/mail_core/accounts/oauth_flow.py` 1011 行、本 task 净增 49 行；`src/mail_core/accounts/service.py` 620 行、净增 20 行；`src/frontend/src/components/settings_account_form.tsx` 538 行、净增 25 行；`src/mail_core/accounts/microsoft_oauth.py` 476 行、净增 35 行，均超 400 行提示线，前者超 800 行线，均为存量大文件上继续拆分函数，未新建超限文件本身。复杂度：`stage_verified_response` 手算 CC 约 12（≥10 提示线），但分支数未因本 task 增加（原分支逐一迁入辅助函数），未达「≥15 且本 task 增加」的 minor 条件，不出 finding。`progress.md` 自述快速 E2E 2 failed 与基线同签名一事属测试层判定，转 test reviewer，不在代码轴重复出条。
- 总体判断：四处拆分均为行为等价机械提取，授权用途、作用域/身份核验顺序、凭据暂存构建、客户端类型与密钥解析、凭据行锁与事务回滚顺序、前端字段校验与处理器语义逐项与锚点一致，无 critical / important / minor finding。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`stage_verified_response` 拆分后顺序不变：作用域解析（`microsoft_oauth.py:321-333`）、Graph `/me` 与邮箱核验在同一 try 内（`microsoft_oauth.py:336-367`）、过期检查先于暂存构建（`microsoft_oauth.py:452-456`），与锚点逐行对照一致；创建意图的邮箱已存在拒绝在 `microsoft_oauth.py:448-451` 原样保留。
- AC-0002：TICK-VALID，re_verified。`enable_sending` 时缺 `mail.send` 先于收信权限集失败且文案「保留原收信授权」不变（`microsoft_oauth.py:328-333`），scope 不足次序与 refresh token 检查次序未变（`microsoft_oauth.py:430-437`）；补授权的邮箱/微软用户 ID、client_id 一致性与租户解析校验在 `_reauthorize_identity_failure`（`microsoft_oauth.py:370-389`）原样，且仅在身份核验成功后、`flow.update(status="authorized")` 落盘前执行，失败仍走 `_fail_flow` 不触碰原凭据。
- AC-0003：TICK-VALID，re_verified。`_apply_account_credential_changes`（`service.py:140-177`）与锚点内联块逐行等价：`credential_edit` 上下文内 merge → validate → auth 配置变更时剔除 access_token/expires_at → saved 回写，上下文外依次 `set_sender(enabled=False)`（graph）与 INVALID 时 `reset_credential`；`update_account` 的 sidebar advisory lock 先于账户行锁、凭据块仍在 display_name/group/sync_enabled/config 落盘之前（`service.py:191-194,222-230`），锁序与回滚边界不变。
- AC-0004：TICK-VALID，re_verified。`OauthCredentialFields`（`settings_account_form.tsx:23-33`）保留全部字段的 `htmlFor`/`id` 配对（`account-client-id` 等）、设备码下仅 client_id 的过滤、`required={!hasAccount && !oauthAuthorized && ...}` 与占位符语义（`hasAccount=Boolean(account)`，`settings_account_form.tsx:519`）；`handleOauthFieldChange`（`settings_account_form.tsx:365`）与原内联处理器同序执行 clearActiveFlow（refresh_token 除外）、client_secret 非空清清除标记、setOauth；`AccountAliasSection`（`settings_account_form.tsx:34-52`）保留别名删除按钮 aria-label、回车提交且 preventDefault、aliasError 呈现，与原内联块一致。

coverage = 4 / 4

verdict: PASS
