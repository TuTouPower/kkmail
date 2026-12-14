---
tid: "t0197"
slug: "mobile_http_login_secure_cookie_silent_bounce"
title: "手机浏览器经 .local 域名 http 登录后静默回登录框：会话 Cookie 带 Secure 被丢弃"
kind: "bug"
created_at: "2026-11-13T22:20:48+08:00"
created_at_source: "git-backfill"
status: "dropped"
delivery_mode: ""
resolution: "combined"
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "transferred to t0079: 已立项 t079（cookie_secure_scheme_derived）取代本条建议修复方向：用户 2026-11-13 拍板不用 HTTPS、接受局域网 http 明文，正解为 Secure 属性改为由连接协议推导、删除 MAIL_CORE_COOKIE_SECURE 配置项并补登录回验闭环"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t079；resolution=transferred；reason=已立项 t079（cookie_secure_scheme_derived）取代本条建议修复方向：用户 2026-11-13 拍板不用 HTTPS、接受局域网 http 明文，正解为 Secure 属性改为由连接协议推导、删除 MAIL_CORE_COOKIE_SECURE 配置项并补登录回验闭环；本条所记 MAIL_CORE_COOKIE_SECURE=0 临时解法条目作废。
- 迁移来源：原 p078

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。
