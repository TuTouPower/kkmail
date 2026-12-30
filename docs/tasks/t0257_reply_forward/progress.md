---
tid: "t0257"
slug: "reply_forward"
title: "回复、转发与基础会话聚合"
kind: "entry"
created_at: "2026-12-30T10:38:22+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0257_reply_forward"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "ca7e49a93ba00e6a13dab4e5b525b0a444b63503"
spec_source_sha: "52fb1494124eced9db38ffc5abd14f606b14edf2"
depends_on: "t0253"
conflicts_with: "t0259,t0260,t0264,t0268"
spec: "inbox_ui_and_search,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

原迁移测试锁定三段迁移，整项移除。新用例覆盖回复关系列、发件箱前置迁移、单一基线、表集合和旧队列禁用。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T12:33:44+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0257_code_f0001|critical|已修|归档解析异常须确认，复核旧信显式附件|archive.py|
|t0257_code_f0002|important|已修|附件数量与字节预算共同限制|correspondence.py|
|t0257_code_f0003|important|已修|隔离解密失败并提示核实地址|correspondence.py|
|t0257_code_f0004|important|已修|重复或冲突标识禁止回填|reply_links.py|
|t0257_code_f0005|important|已修|引用标记转义后按文字投递|outgoing.py|
|t0257_code_f0006|important|已修|归档保存关联，历史按批次补齐|models.py|
|t0257_code_f0007|important|已修|一次加载附件与摘要|correspondence.py|
|t0257_code_f0008|minor|已修|声明并生成响应类型|outgoing.py|
|t0257_test_f0001|important|已修|实际选中后展开另一封，验证标星目标及返回顺序|MessageReader.test.tsx|

### Round 2 (2026-12-30T12:37:44+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0257_code_f0009|important|已修|限定当前批次行锁并跳过已锁行|correspondence.py|
|t0257_code_f0010|important|已修|有原文待核验时只排除冲突，不建立关系|correspondence.py|
|t0257_code_f0011|minor|已修|提取旧版附件复核|correspondence.py|
|t0257_test_f0002|important|已修|搜索后实际进入会话，加载下一页，再切回单封并返回首行|MessageList.test.tsx|

### Round 3 (2026-12-30T12:39:11+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PostgreSQL 下回复、发件箱及迁移 29 项通过，修复并发回填后单独复跑回复 10 项通过。列表、回复、写信与阅读器 Vitest 122 项通过，前端 build、lint、OpenAPI 检查通过。
- 黑盒：隔离数据库、Worker、FastAPI 与 Chromium 的 scripts/run_full_stack_e2e.py 共 11 项通过。选择邮件，切换会话再回单封，核对回复主题、引用和本地保存结果。 证据见 `.scratch/e2e_t0257/third_stack.log`。
- review：第 3 轮 PASS
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 回复、回复全部、转发及按明确报头关联的同账号会话已交付。附件不完整时必须确认，旧信按需分批核实。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
