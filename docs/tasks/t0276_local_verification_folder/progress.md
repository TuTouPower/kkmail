---
tid: "t0276"
slug: "local_verification_folder"
title: "将近期验证码改为所有账号下的本地验证码目录，移除最近搜索与收藏"
kind: "entry"
created_at: "2026-12-30T18:17:48+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0276_local_verification_folder"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "2b8e5f356cb5632464cfafbd7ee1d061dbba874d"
spec_source_sha: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
depends_on: "t0274"
conflicts_with: "t0275,t0277,t0279,t0280"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T18:25:24+08:00 | promoted: draft -> todo (review_level=full)

- 目录只存是否命中，按页提取，正文变更使标记失效。替换旧 24 小时与搜索收藏测试，保留多账号、命中高亮和快筛返回，新覆盖混合位置、翻页、失效、失败重试与专用存储移除。迁移链测试由固定链头改为逐段验证。Chromium 对远程图片报告 CSP 拒绝，网络拦截器未收到外联。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T14:18:40+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0276_code_f0001|important|已修|快筛期间保留目录分页和滚动位置，暂停后台请求|src/frontend/src/App.tsx:267|

Round 2 零 finding。Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：二轮目录组件 2 通过，类型检查与变更文件 lint 通过。隔离 PG 验证码与迁移 26 通过，触发器调整后专项 2 通过。Vitest 定向 6 通过，过期状态调整后 code_folder 2 通过。变更文件 lint、类型、OpenAPI 校验和构建通过。
- 黑盒：二轮定向 Chromium 复验第二页快筛返回滚动位置一致，真实全栈 3 例通过，见 .scratch/e2e_t0276/return.log 和 .scratch/e2e_t0276/return_stack.log。真实 FastAPI、PG、Worker、Chromium 定向验证搜索清理、桌面和手机验证码复制与原信恢复，3 通过，过期显示修复后 2 通过。Chromium 垃圾邮件图片阻断与目录导航 2 通过。证据 .scratch/e2e_t0276/stack_final.log，.scratch/e2e_t0276/expiry.log，.scratch/e2e_t0276/navigation.log，.scratch/e2e_t0276/code_pg_final.log。
- review：PASS，Round 3 两轴均通过，首轮快筛返回问题已修复。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 所有账号下新增本地验证码目录，按时间分页并复用识别规则。删除历史与搜索收藏，仅清理专用存储。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
