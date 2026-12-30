---
tid: "t0264"
slug: "message_links"
title: "邮件直达、原文查看、浏览器预览与手机滑动"
kind: "entry"
created_at: "2026-12-30T10:38:27+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0264_message_links"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "0d2140b2f7f213c9458f22d8dfa2ade69379a414"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: ""
conflicts_with: "t0250,t0253,t0257,t0259,t0260,t0268"
spec: "inbox_ui_and_search,mail_sync_and_storage"
note: "reopened from 098b876007aa (onto=t0260_verification_code_copy): 已批准修复验证码显隐偏好持久化门禁失败并重验后继; reopened from 51bc4e2e5820 (onto=t0260_verification_code_copy): 按用户批准修复验证码发布门禁及重验后继，补齐近期验证码分隔线主题变量"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T15:05:11+08:00 | reopened from 098b876007aa (attempt 1, onto=t0260_verification_code_copy): 已批准修复验证码显隐偏好持久化门禁失败并重验后继
- 2026-12-30T15:17:52+08:00 | reopened from 51bc4e2e5820 (attempt 2, onto=t0260_verification_code_copy): 按用户批准修复验证码发布门禁及重验后继，补齐近期验证码分隔线主题变量

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T14:00:13+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0264_code_f0001|important|已修|普通预览排除内嵌附件|mail.py|
|t0264_code_f0002|important|已修|完整逐块校验内容和 UTF-8 尾部|browser_files.py|
|t0264_code_f0003|minor|遗留|集中布局与状态判断|t0272|
|t0264_test_f0001|important|已修|已登录阅读器打开首屏外目标|MessageReader.test.tsx|
|t0264_test_f0002|important|已修|验证异步切换和不可获取提示|message_tools.test.tsx|
|t0264_test_f0003|important|已修|验证非零位置恢复和无下载入口|message_tools.test.tsx|
|t0264_test_f0004|important|已修|真实 PDF 与大附件对照|full_stack.spec.ts|
|t0264_test_f0005|important|已修|虚拟滚动后目标及失败反馈|MessageList.test.tsx|

### Round 2 (2026-12-30T14:12:57+08:00)

Round 2 零 finding。

### Round 3 (2026-12-30T15:08:21+08:00)

Round 3 零 finding。

### Round 4 (2026-12-30T15:21:01+08:00)

Round 4 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：重放后仅继承近期验证码分隔线修复，前端相关 134 项、CSS 校验、构建和 lint 通过。原文、附件、手势实现未变，前轮接口及大附件验证通过。
- 黑盒：scripts/run_full_stack_e2e.py 在隔离 IMAP、PostgreSQL、FastAPI、Worker 和 Chromium 上 15 项通过。复制链接、对照原文、在新标签页预览纯文本并独立下载、验证未登录拒绝、另一窄屏上下文登录直达后返回并横滑显示删除。 同一 PDF 在两种 Chromium 偏好下分别由内置查看器打开和自动下载，伪装文件强制下载。 证据见 `.scratch/e2e_t0264/reopened.log`。
- review：重开后第 4 轮 PASS
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 已交付邮件直达、只读原文、浏览器新标签页及手机滑动操作。遗留见 t0272。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
