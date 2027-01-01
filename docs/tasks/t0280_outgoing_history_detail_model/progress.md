---
tid: "t0280"
slug: "outgoing_history_detail_model"
title: "统一发件箱详情与错误响应契约"
kind: "bug"
created_at: "2026-12-30T19:09:23+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0280_outgoing_history_detail_model"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "ee93284569fcbedc0fc7c97e10fe98898242d25b"
spec_source_sha: "541c0e3f09a275c0f1f4c02744810c0a89b6cccf"
depends_on: ""
conflicts_with: "t0275,t0276,t0277,t0279"
spec: "mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-31T09:26:18+08:00 | promoted: draft -> todo (review_level=full)

- 复现两类历史回执虚构草稿、错误提示不区分来源、摘要过时导致详情仍有编辑入口。历史分支与草稿分支分别使用布尔常量，避免 OpenAPI 字符串映射导致生成类型与真实值不符。仅出站路由统一校验响应，不改投递逻辑。

- 按用户要求只跑相关验证，不执行全量门禁。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T16:39:03+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0280_code_f0001|important|已修|先复现数字游标错误返回 200，限定带时区日期时间，验证偏移与微秒|src/mail_core/api/outgoing.py:96|
|t0280_code_f0002|minor|已修|仅普通草稿进入正文和附件展示组件|src/frontend/src/components/local_outbox.tsx:244|

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PG 出站与分页定向 9 通过，Vitest local_outbox 与 composer 17 通过，OpenAPI 导出校验与生成类型校验、变更文件 oxlint、tsc、Vite 构建和 git diff --check 通过。
- 黑盒：Uvicorn + 隔离 PostgreSQL + Chromium 登录后打开历史回执、比对详情与摘要、校验错误页大小提示、续写普通草稿并重读。历史无写入或编辑入口，续写只执行一次 PUT，无发送。证据 .scratch/e2e_t0280/browser2.log，.scratch/e2e_t0280/pg2.log。
- review：Round 2 代码与测试均 PASS，首轮两项均修复。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 历史回执仅返回只读摘要，普通详情保留草稿；出站校验按输入位置返回统一安全提示。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
