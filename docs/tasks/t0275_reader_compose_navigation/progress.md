---
tid: "t0275"
slug: "reader_compose_navigation"
title: "合并邮件标题与操作栏，调整会话、写信和本地发件箱入口"
kind: "entry"
created_at: "2026-12-30T18:17:23+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0275_reader_compose_navigation"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a6548e76ee80dc9a9400354a4d6d2c99a3002ee2"
spec_source_sha: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
depends_on: "t0274"
conflicts_with: "t0276,t0280"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T18:25:24+08:00 | promoted: draft -> todo (review_level=full)

- 先复现可见项被已受理记录挤占、两封会话读出全部 250 行关系。增加回复边与待补齐索引，按当前关系读取。迁移只增索引，回退只删新增索引。

- 原发件箱弹窗、独立草稿、已受理入口及手动开启会话测试依赖已删除交互，替换为分栏、详情只读、历史隐藏、默认会话与菜单交互覆盖。原迁移测试绑定旧链头，改由完整链、索引和表集合验证。同步三份规格和架构。

- 用户要求仅跑相关测试，偶发失败不重跑。实景测试在前 14 例通过后中断，含本任务相关场景，未重跑全套。后续只跑定向用例。

- 首轮复核后补充冷启动发件人、远端目录隔离、缺失与重复父标识覆盖。修复前共享缺失父标识的单次查询返回 1503 行。修复后仅从同账号唯一节点向下展开，实测小样本与添加 3000 封无关邮件的 EXPLAIN ANALYZE 扫描上限通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T11:39:42+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0275_code_f0001|important|已修|新建邮件等待身份首次解析|src/frontend/src/components/composer.tsx:61|
|t0275_code_f0002|important|已修|仅向唯一节点查子项|src/mail_core/mail/application/correspondence.py:109|
|t0275_code_f0003|minor|已修|明确标题换行和窄屏操作|docs/blueprint/conventions.md:23|
|t0275_test_f0001|important|已修|验证远程目录记录、计数与写操作|tests/mail_core/test_outgoing_pg.py:257|
|t0275_test_f0002|important|已修|捕获真实查询并核验扫描计划|tests/mail_core/test_correspondence.py:213|

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：二轮修复后定向 PG 5 通过，composer 5 通过，lint 通过。首轮PostgreSQL 会话、出站与迁移 32 通过，别名专项 1 通过；Vitest 相关组件 197 通过，补充后 local_outbox 单文件 4 通过；变更前端 lint、构建、布局、OpenAPI 校验通过。
- 黑盒：二轮修复后单 worker 定向运行 IMAP 建号、发件箱分栏及默认会话 3 通过，证据 .scratch/e2e_t0275/stack_targeted.log 与 .scratch/e2e_t0275/related_pg.log。首轮FastAPI + Worker + PostgreSQL + Chromium，登录、写信、最小化、刷新、分栏查看、手机返回与续写、取消回复、回复引用、发件人筛选和地址直达通过（.scratch/e2e_t0275/full.log 前 14 例，非全套结论）。Chromium 360px 与 1440px 标题及工具栏几何、点击和复制地址 3 例通过（.scratch/e2e_t0275/toolbar.log）。
- review：代码、测试 Round 2 均 PASS，首轮 5 项均已修复。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 标题与操作区合并，默认会话按关联边查询。写信入口移到中栏，本地发件箱按列表、详情分栏展示，已受理记录保留可查。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
